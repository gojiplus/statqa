"""Linear associations with and without user-selected controls."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm

from statqa.metadata.schema import Variable
from statqa.utils.cleaning import blank_missing_codes_frame


class CausalAnalyzer:
    """Analyzer for causal relationships with confounding control.

    Note: These are *observational* analyses and do not establish true causation
    without strong assumptions. Results should be interpreted as associations
    controlling for measured confounders.
    """

    def __init__(
        self,
        significance_level: float = 0.05,
        min_sample_size: int = 30,
        robust_se: bool = True,
    ) -> None:
        """Initialize the causal analyzer.

        Args:
            significance_level: Alpha level for hypothesis tests
            min_sample_size: Minimum sample size required
            robust_se: Use heteroskedasticity-robust standard errors

        Raises:
            ValueError: If the significance level is outside (0, 1).
        """
        if not 0 < significance_level < 1:
            raise ValueError("significance_level must be between zero and one")
        self.alpha = significance_level
        self.min_n = min_sample_size
        self.robust_se = robust_se

    def analyze_treatment_effect(
        self,
        data: pd.DataFrame,
        treatment_var: Variable,
        outcome_var: Variable,
        control_vars: list[Variable] | None = None,
    ) -> dict[str, Any]:
        """Estimate treatment effect on outcome with optional controls.

        Args:
            data: DataFrame with variables
            treatment_var: Treatment/exposure variable
            outcome_var: Outcome variable
            control_vars: List of control/confounder variables

        Returns:
            Treatment effect analysis results as dictionary
        """
        # Prepare data
        var_names = [treatment_var.name, outcome_var.name]
        if control_vars:
            var_names.extend([v.name for v in control_vars])

        if len(set(var_names)) != len(var_names) or not data.columns.is_unique:
            return {"error": "Use distinct columns for treatment, outcome and controls"}
        if not all(
            v.is_numeric() for v in [treatment_var, outcome_var, *(control_vars or [])]
        ):
            return {
                "error": "Use numeric variables. Encode categories as separate numeric indicators first."
            }
        subset = data[var_names].copy()
        subset = self._clean_data(
            subset, [treatment_var, outcome_var] + (control_vars or [])
        )
        subset = subset.dropna()

        if len(subset) < self.min_n:
            return {
                "error": f"Insufficient sample size (n={len(subset)}, min={self.min_n})"
            }

        result: dict[str, Any] = {
            "analysis_type": "treatment_effect",
            "treatment": treatment_var.name,
            "outcome": outcome_var.name,
            "controls": [v.name for v in (control_vars or [])],
            "n": len(subset),
        }

        subset = subset.astype(float)
        if (
            not np.isfinite(subset.to_numpy()).all()
            or subset[outcome_var.name].nunique() < 2
        ):
            return {"error": "Regression requires finite values and a varying outcome"}

        adjusted = self._linear_regression(
            subset, treatment_var.name, outcome_var.name, control_vars
        )
        if "error" in adjusted:
            return adjusted
        result.update(adjusted)
        if control_vars:
            # Both fits use the same complete cases, including the controls.
            naive = self._linear_regression(
                subset, treatment_var.name, outcome_var.name, None
            )
            if "error" in naive:
                return naive
            result["sensitivity"] = self._sensitivity_analysis(naive, adjusted)

        return result

    def identify_confounders(
        self,
        data: pd.DataFrame,
        treatment_var: Variable,
        outcome_var: Variable,
        potential_confounders: list[Variable],
    ) -> dict[str, Any]:
        """Screen candidates for two marginal associations.

        This cannot distinguish confounders from mediators or establish that
        adjustment is appropriate. Select controls using the study design.

        Args:
            data: DataFrame with variables
            treatment_var: Treatment variable
            outcome_var: Outcome variable
            potential_confounders: List of potential confounders to test

        Returns:
            Variables grouped by the two tests and any untested candidates
        """
        result: dict[str, Any] = {
            "analysis_type": "confounder_identification",
            "treatment": treatment_var.name,
            "outcome": outcome_var.name,
            "tested_variables": [v.name for v in potential_confounders],
            "associated_with_both": [],
            "not_significant_on_both": [],
            "untested": [],
        }

        for var in potential_confounders:
            # Test association with treatment
            from statqa.analysis.bivariate import BivariateAnalyzer

            biv_analyzer = BivariateAnalyzer(
                significance_level=self.alpha, min_sample_size=self.min_n
            )

            treat_assoc = biv_analyzer.analyze(data, var, treatment_var)
            outcome_assoc = biv_analyzer.analyze(data, var, outcome_var)

            if (
                not treat_assoc
                or not outcome_assoc
                or "error" in treat_assoc
                or "error" in outcome_assoc
            ):
                result["untested"].append(var.name)
                continue

            # Check if significantly associated with both
            treat_sig = self._is_significant(treat_assoc)
            outcome_sig = self._is_significant(outcome_assoc)

            if treat_sig and outcome_sig:
                result["associated_with_both"].append(
                    {
                        "variable": var.name,
                        "label": var.label,
                        "treatment_association": treat_sig,
                        "outcome_association": outcome_sig,
                    }
                )
            else:
                result["not_significant_on_both"].append(
                    {
                        "variable": var.name,
                        "reason": "At least one association did not reach the significance threshold",
                    }
                )

        return result

    def _linear_regression(
        self,
        data: pd.DataFrame,
        treatment_name: str,
        outcome_name: str,
        control_vars: list[Variable] | None,
    ) -> dict[str, Any]:
        """Run linear regression and extract results."""
        # Prepare variables
        y = data[outcome_name]
        x_vars = [treatment_name]
        if control_vars:
            x_vars.extend([v.name for v in control_vars])

        # A pseudoinverse can yield plausible slopes even when infinitely
        # many coefficient vectors give the same predictions.
        x = data[x_vars].copy()
        x.insert(0, None, 1.0)  # Variable names are strings, so None cannot collide.
        if len(x) <= x.shape[1] or np.linalg.matrix_rank(x.to_numpy()) < x.shape[1]:
            return {
                "error": "Regression requires independent predictors, an intercept and residual degrees of freedom"
            }

        # Fit model
        model = (
            sm.OLS(y, x).fit(cov_type="HC3") if self.robust_se else sm.OLS(y, x).fit()
        )

        # Extract treatment effect
        treatment_coef = model.params[treatment_name]
        treatment_se = model.bse[treatment_name]
        treatment_p = model.pvalues[treatment_name]
        treatment_ci = model.conf_int(alpha=self.alpha).loc[treatment_name]
        if not np.isfinite(
            [treatment_coef, treatment_se, treatment_p, *treatment_ci]
        ).all():
            return {"error": "Treatment inference is unavailable for this model"}

        result = {
            "model": "linear_regression",
            "treatment_effect": {
                "coefficient": float(treatment_coef),
                "std_error": float(treatment_se),
                "p_value": float(treatment_p),
                "confidence_level": 1 - self.alpha,
                "ci_lower": float(treatment_ci[0]),
                "ci_upper": float(treatment_ci[1]),
                "significant": bool(treatment_p < self.alpha),
            },
            "model_fit": {
                "r_squared": float(model.rsquared),
                "adj_r_squared": float(model.rsquared_adj),
                "f_statistic": float(model.fvalue),
                "f_pvalue": float(model.f_pvalue),
            },
        }

        # Control variable effects
        if control_vars:
            controls_info = {}
            for var in control_vars:
                if var.name in model.params.index:
                    controls_info[var.name] = {
                        "coefficient": float(model.params[var.name]),
                        "p_value": float(model.pvalues[var.name]),
                        "significant": bool(model.pvalues[var.name] < self.alpha),
                    }
            result["control_effects"] = controls_info

        # Diagnostics
        result["diagnostics"] = {
            "condition_number": float(np.linalg.cond(x)),
            "multicollinearity_warning": bool(np.linalg.cond(x) > 30),
        }

        return result

    def _sensitivity_analysis(
        self, naive: dict[str, Any], adjusted: dict[str, Any]
    ) -> dict[str, Any]:
        """Compare the two fitted slopes without attributing a cause."""
        before = naive["treatment_effect"]
        after = adjusted["treatment_effect"]
        delta = after["coefficient"] - before["coefficient"]
        baseline = before["coefficient"]
        percent = 100 * (delta / abs(baseline)) if baseline else None
        if percent is not None and not np.isfinite(percent):
            percent = None
        return {
            "naive_effect": {k: before[k] for k in ("coefficient", "p_value")},
            "adjusted_effect": {k: after[k] for k in ("coefficient", "p_value")},
            "coefficient_change": {
                "difference": delta,
                "percent_change": percent,
                "direction": "positive"
                if delta > 0
                else "negative"
                if delta < 0
                else "none",
            },
            "model_comparison": {
                "r_squared_increase": adjusted["model_fit"]["r_squared"]
                - naive["model_fit"]["r_squared"],
            },
        }

    def _clean_data(
        self, data: pd.DataFrame, variables: list[Variable]
    ) -> pd.DataFrame:
        """Replace each variable's missing codes with NaN."""
        return blank_missing_codes_frame(data, variables)

    def _is_significant(self, analysis_result: dict[str, Any]) -> bool:
        """Check if analysis result shows significant association."""
        # Check various p-value locations
        if "p_value" in analysis_result:
            return analysis_result["p_value"] < self.alpha
        if "pearson" in analysis_result:
            return analysis_result["pearson"]["significant"]
        if "chi_square" in analysis_result:
            return analysis_result["chi_square"]["significant"]
        if "t_test" in analysis_result:
            return analysis_result["t_test"]["significant"]
        if "anova" in analysis_result:
            return analysis_result["anova"]["significant"]
        return False
