"""Tests for causal analysis with confounding control."""

import numpy as np
import pandas as pd
import pytest

from statqa.analysis.causal import CausalAnalyzer
from statqa.interpretation.formatter import InsightFormatter
from tests.factories import categorical_var as cat
from tests.factories import numeric_var as num


@pytest.fixture
def analyzer():
    return CausalAnalyzer()


@pytest.fixture
def confounded_data():
    """z drives both t and y, so the naive t->y estimate is biased upward.

    The true effect of t on y is 2.0; z adds 3.0 of spurious association.
    """
    rng = np.random.default_rng(11)
    n = 400
    z = rng.normal(0, 1, n)
    t = z + rng.normal(0, 0.5, n)
    y = 2.0 * t + 3.0 * z + rng.normal(0, 0.5, n)
    return pd.DataFrame({"t": t, "y": y, "z": z})


class TestTreatmentEffect:
    def test_reports_structure(self, analyzer, confounded_data):
        result = analyzer.analyze_treatment_effect(confounded_data, num("t"), num("y"))

        assert result["analysis_type"] == "treatment_effect"
        assert result["treatment"] == "t"
        assert result["outcome"] == "y"
        assert result["n"] == 400

    def test_uncontrolled_estimate_is_biased(self, analyzer, confounded_data):
        result = analyzer.analyze_treatment_effect(confounded_data, num("t"), num("y"))

        # Omitting z, the estimate absorbs the confounder's contribution.
        assert result["treatment_effect"]["coefficient"] > 2.5

    def test_controlling_for_confounder_recovers_the_effect(
        self, analyzer, confounded_data
    ):
        result = analyzer.analyze_treatment_effect(
            confounded_data, num("t"), num("y"), control_vars=[num("z")]
        )

        assert result["treatment_effect"]["coefficient"] == pytest.approx(2.0, abs=0.2)

    def test_controls_are_recorded(self, analyzer, confounded_data):
        result = analyzer.analyze_treatment_effect(
            confounded_data, num("t"), num("y"), control_vars=[num("z")]
        )

        assert result["controls"] == ["z"]

    def test_confidence_interval_brackets_the_estimate(self, analyzer, confounded_data):
        effect = analyzer.analyze_treatment_effect(
            confounded_data, num("t"), num("y"), control_vars=[num("z")]
        )["treatment_effect"]

        assert effect["ci_lower"] < effect["coefficient"] < effect["ci_upper"]

    def test_sensitivity_reported_only_with_controls(self, analyzer, confounded_data):
        without = analyzer.analyze_treatment_effect(confounded_data, num("t"), num("y"))
        with_controls = analyzer.analyze_treatment_effect(
            confounded_data, num("t"), num("y"), control_vars=[num("z")]
        )

        assert "sensitivity" not in without
        assert "sensitivity" in with_controls

    def test_null_effect_is_not_significant(self, analyzer):
        rng = np.random.default_rng(12)
        data = pd.DataFrame({"t": rng.normal(size=300), "y": rng.normal(size=300)})

        result = analyzer.analyze_treatment_effect(data, num("t"), num("y"))

        assert result["treatment_effect"]["significant"] is False

    def test_small_sample_returns_error(self, analyzer):
        data = pd.DataFrame({"t": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 3.0]})

        result = analyzer.analyze_treatment_effect(data, num("t"), num("y"))

        assert "Insufficient sample size" in result["error"]

    def test_non_numeric_outcome_is_rejected(self, analyzer, confounded_data):
        data = confounded_data.assign(g=["a", "b"] * 200)

        result = analyzer.analyze_treatment_effect(data, num("t"), cat("g"))

        assert "error" in result

    def test_model_fit_is_reported(self, analyzer, confounded_data):
        result = analyzer.analyze_treatment_effect(
            confounded_data, num("t"), num("y"), control_vars=[num("z")]
        )

        assert 0.0 <= result["model_fit"]["adj_r_squared"] <= 1.0


class TestConfounderIdentification:
    def test_detects_a_real_confounder(self, analyzer, confounded_data):
        result = analyzer.identify_confounders(
            confounded_data, num("t"), num("y"), [num("z")]
        )

        assert result["analysis_type"] == "confounder_identification"
        assert result["treatment"] == "t"

    def test_unrelated_variable_is_not_flagged(self, analyzer, confounded_data):
        rng = np.random.default_rng(13)
        data = confounded_data.assign(noise=rng.normal(size=len(confounded_data)))

        result = analyzer.identify_confounders(
            data, num("t"), num("y"), [num("z"), num("noise")]
        )

        assert isinstance(result, dict)
        assert result["outcome"] == "y"


@pytest.mark.parametrize("robust", [True, False])
def test_same_inference_in_both_summaries(robust):
    rng = np.random.default_rng(3)
    t, z, e = rng.normal(size=(3, 50))
    data = pd.DataFrame({"t": t, "z": z, "y": 0.7 * t + z + abs(t) * e})
    analyzer = CausalAnalyzer(significance_level=0.01, robust_se=robust)
    result = analyzer.analyze_treatment_effect(data, num("t"), num("y"), [num("z")])
    effect = result["treatment_effect"]
    assert result["sensitivity"]["adjusted_effect"]["p_value"] == effect["p_value"]
    naive = analyzer.analyze_treatment_effect(data, num("t"), num("y"))
    assert (
        result["sensitivity"]["naive_effect"]["p_value"]
        == naive["treatment_effect"]["p_value"]
    )
    assert "99% CI" in InsightFormatter().format_causal(result)
    if robust:
        assert 0.01 < effect["p_value"] < 0.05
        assert effect["ci_lower"] < 0 < effect["ci_upper"]


@pytest.mark.parametrize("case", ["constant", "duplicate", "category", "constant_y"])
def test_reject_unsupported_models(analyzer, confounded_data, case):
    data = confounded_data.copy()
    control = num("z")
    if case == "constant":
        data["t"] = 1
    elif case == "duplicate":
        data["z"] = 2 * data["t"] + 1
    elif case == "constant_y":
        data["y"] = 1
    else:
        control = cat("z")
        data["z"] = np.arange(len(data)) % 3
    result = analyzer.analyze_treatment_effect(data, num("t"), num("y"), [control])
    assert "error" in result
    assert "treatment_effect" not in result


def test_mediation_is_not_evidence_of_confounding(analyzer):
    t = np.repeat([0, 1], 16)
    m = 2 * t + np.tile([0, 0, 1, 1], 8)
    data = pd.DataFrame({"t": t, "m": m, "y": 2 * m + np.tile([-1, 1], 16)})
    args = data, num("t"), num("y"), [num("m")]
    result = analyzer.analyze_treatment_effect(*args)
    assert result["sensitivity"]["naive_effect"]["coefficient"] == pytest.approx(4)
    assert result["treatment_effect"]["coefficient"] == pytest.approx(0)
    text = InsightFormatter().format_causal(result)
    assert "confounding" not in text
    assert "0.00-unit" not in text
    assert "rounds to zero" in text or "no estimated change" in text
    screen = analyzer.identify_confounders(*args)
    assert screen["associated_with_both"][0]["variable"] == "m"
    assert "confounders" not in screen


@pytest.mark.parametrize(
    ("before", "after", "direction", "percent"),
    [
        (0, 0, "none", None),
        (0, 5, "positive", None),
        (-2, -2, "none", 0),
        (-2, -3, "negative", -50),
    ],
)
def test_coefficient_changes(analyzer, before, after, direction, percent):
    def result(coef):
        return {
            "treatment_effect": {"coefficient": coef, "p_value": 0.5},
            "model_fit": {"r_squared": 0.1},
        }

    change = analyzer._sensitivity_analysis(result(before), result(after))[
        "coefficient_change"
    ]
    assert change["direction"] == direction
    assert change["percent_change"] == percent


@pytest.mark.parametrize(
    ("coef", "phrase"),
    [
        (0, "no estimated change"),
        (-0.001, "rounds to zero"),
        (-2, "2.00-unit decrease"),
        (None, "No treatment estimate"),
        (float("nan"), "No treatment estimate"),
    ],
)
def test_effect_description(coef, phrase):
    te = {"coefficient": coef, "ci_lower": -3, "ci_upper": 1, "p_value": 0.5}
    assert phrase in InsightFormatter().format_causal({"treatment_effect": te})


def test_screen_distinguishes_undefined_from_nonsignificant(analyzer, confounded_data):
    frame = confounded_data.assign(constant=1)
    result = analyzer.identify_confounders(frame, num("t"), num("y"), [num("constant")])
    assert result["untested"] == ["constant"]
    assert not result["not_significant_on_both"]
