"""Tests for temporal analysis."""

from datetime import UTC, datetime

import numpy as np
import pandas as pd
import pytest

from statqa.analysis.temporal import TemporalAnalyzer
from statqa.metadata.schema import Variable, VariableType


@pytest.fixture
def year_var():
    return Variable(name="year", label="Year", var_type=VariableType.NUMERIC_DISCRETE)


@pytest.fixture
def value_var():
    return Variable(name="v", label="Value", var_type=VariableType.NUMERIC_CONTINUOUS)


@pytest.fixture
def yoy(year_var, value_var):
    # 2003 repeats 2002's value, so its change is a genuine zero rather than
    # missing -- the distinction a truthiness check would collapse.
    data = pd.DataFrame(
        {"year": [2000, 2001, 2002, 2003], "v": [100.0, 110.0, 99.0, 99.0]}
    )
    return TemporalAnalyzer().year_over_year_change(data, year_var, value_var)


def test_first_year_has_no_change(yoy):
    assert yoy["years"]["2000"]["yoy_absolute"] is None
    assert yoy["years"]["2000"]["yoy_percent"] is None


def test_subsequent_years_report_absolute_change(yoy):
    assert yoy["years"]["2001"]["yoy_absolute"] == pytest.approx(10.0)
    assert yoy["years"]["2002"]["yoy_absolute"] == pytest.approx(-11.0)


def test_subsequent_years_report_percent_change(yoy):
    assert yoy["years"]["2001"]["yoy_percent"] == pytest.approx(10.0)
    assert yoy["years"]["2002"]["yoy_percent"] == pytest.approx(-10.0)


def test_zero_change_is_zero_not_missing(yoy):
    assert yoy["years"]["2003"]["yoy_absolute"] == pytest.approx(0.0)
    assert yoy["years"]["2003"]["yoy_percent"] == pytest.approx(0.0)


def test_values_are_preserved(yoy):
    assert [yoy["years"][y]["value"] for y in sorted(yoy["years"])] == [
        100.0,
        110.0,
        99.0,
        99.0,
    ]


def test_too_few_years_returns_error(year_var, value_var):
    data = pd.DataFrame({"year": [2000], "v": [1.0]})

    result = TemporalAnalyzer().year_over_year_change(data, year_var, value_var)

    assert "error" in result


def test_yoy_blanks_missing_codes():
    year_var = Variable(
        name="year",
        label="Year",
        var_type=VariableType.NUMERIC_DISCRETE,
        missing_values={9999},
    )
    value_var = Variable(
        name="v",
        label="Value",
        var_type=VariableType.NUMERIC_CONTINUOUS,
        missing_values={-1, 999},
    )
    data = pd.DataFrame(
        {
            "year": [2000, 2000, 2001, 2001, 9999],
            "v": [100.0, 999.0, 120.0, -1.0, 500.0],
        }
    )

    result = TemporalAnalyzer().year_over_year_change(data, year_var, value_var)

    assert set(result["years"]) == {"2000", "2001"}
    assert result["years"]["2000"]["value"] == pytest.approx(100.0)
    assert result["years"]["2001"]["value"] == pytest.approx(120.0)
    assert result["years"]["2001"]["yoy_absolute"] == pytest.approx(20.0)
    assert result["years"]["2001"]["yoy_percent"] == pytest.approx(20.0)


@pytest.fixture
def rising():
    """A clear upward trend with mild noise."""
    rng = np.random.default_rng(41)
    years = list(range(2000, 2024))
    return pd.DataFrame(
        {"year": years, "v": [i * 2.0 + rng.normal(0, 0.5) for i in range(len(years))]}
    )


class TestTrend:
    def test_detects_an_increasing_trend(self, rising, year_var, value_var):
        result = TemporalAnalyzer().analyze_trend(rising, year_var, value_var)

        assert result["mann_kendall"]["trend"] == "increasing"

    def test_reports_a_positive_slope(self, rising, year_var, value_var):
        result = TemporalAnalyzer().analyze_trend(rising, year_var, value_var)

        assert result["linear_trend"]["slope"] > 0

    def test_slope_is_per_year_with_many_rows_per_year(self, year_var, value_var):
        # Survey waves: 500 respondents in each of two years ten years apart,
        # with the mean rising by 10, so the trend is 1 per year. Fitting
        # against row position would report about 10 / 500 per row instead.
        rng = np.random.default_rng(0)
        data = pd.DataFrame(
            {
                "year": np.repeat([2000, 2005, 2010], 500),
                "v": np.concatenate(
                    [rng.normal(m, 5, 500) for m in (50.0, 55.0, 60.0)]
                ),
            }
        )

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0, abs=0.05)
        assert result["linear_trend"]["slope_unit"] == "per unit of year"

    def test_slope_respects_uneven_spacing(self, year_var, value_var):
        years = [2000, 2001, 2002, 2010, 2020]
        data = pd.DataFrame({"year": years, "v": [3.0 * (y - 2000) for y in years]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(3.0)

    def test_dated_series_reports_slope_per_day(self, value_var):
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        data = pd.DataFrame(
            {
                "d": pd.date_range("2020-01-01", periods=10, freq="7D").astype(str),
                "v": [0.7 * i for i in range(10)],
            }
        )

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(0.1)
        assert result["linear_trend"]["slope_unit"] == "per day"

    def test_flat_series_has_no_significant_trend(self, year_var, value_var):
        data = pd.DataFrame({"year": range(2000, 2024), "v": [5.0] * 24})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["mann_kendall"]["trend"] != "increasing"

    def test_too_few_periods_returns_error(self, year_var, value_var):
        data = pd.DataFrame({"year": [2000, 2001], "v": [1.0, 2.0]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert "error" in result

    def test_many_rows_in_too_few_periods_returns_error(self, year_var, value_var):
        # Three rows, one year: there is no time variation to fit a slope on.
        data = pd.DataFrame({"year": [2000, 2000, 2000], "v": [1.0, 2.0, 3.0]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result == {"error": "Insufficient time periods"}

    def test_n_periods_counts_distinct_times(self, year_var, value_var):
        data = pd.DataFrame({"year": np.repeat([2000, 2001, 2002], 4), "v": range(12)})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["n_periods"] == 3

    def test_years_stored_as_objects_are_numbers_not_dates(self, year_var, value_var):
        # pandas reads integers as nanoseconds since 1970 if asked for dates.
        data = pd.DataFrame(
            {"year": pd.Series([2000, 2001, 2002], dtype=object), "v": [1.0, 2.0, 3.0]}
        )

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0)
        assert result["linear_trend"]["slope_unit"] == "per unit of year"

    def test_timestamps_with_different_utc_offsets(self, value_var):
        # A daylight saving change gives one series two offsets.
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        data = pd.DataFrame(
            {
                "d": [
                    "2024-01-01T12:00:00-05:00",
                    "2024-01-11T12:00:00-05:00",
                    "2024-05-01T12:00:00-04:00",
                ],
                "v": [0.0, 10.0, 121.0 - 1 / 24],
            }
        )

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0)
        assert result["linear_trend"]["slope_unit"] == "per day"

    def test_compact_dates_are_dates_when_the_variable_says_so(self, value_var):
        # As numbers, 20240131 -> 20240201 is a step of 70, not one day.
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        data = pd.DataFrame(
            {"d": ["20240131", "20240201", "20240202"], "v": [1.0, 2.0, 3.0]}
        )

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0)
        assert result["linear_trend"]["slope_unit"] == "per day"

    def test_compact_dates_read_from_a_csv_with_a_blank(self, value_var):
        # read_csv makes 20240131 a float when the column has a missing value.
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        data = pd.DataFrame(
            {
                "d": [20240131.0, 20240201.0, 20240202.0, np.nan],
                "v": [1.0, 2.0, 3.0, 4.0],
            }
        )

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0)

    def test_datetime_objects_with_mixed_precision(self, value_var):
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        times = [
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 2, microsecond=1000, tzinfo=UTC),
            datetime(2024, 1, 3, tzinfo=UTC),
        ]
        data = pd.DataFrame({"d": pd.Series(times, dtype=object), "v": [1.0, 2.0, 3.0]})

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["linear_trend"]["slope"] == pytest.approx(1.0)

    def test_one_time_written_three_ways_is_one_period(self, year_var, value_var):
        data = pd.DataFrame({"year": ["1", "01", "1.0"], "v": [1.0, 2.0, 3.0]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result == {"error": "Insufficient time periods"}

    def test_rows_are_ordered_by_time_not_by_text(self, year_var, value_var):
        # As text, "10" sorts before "2", which reversed first and last.
        data = pd.DataFrame({"year": ["1", "10", "2"], "v": [1.0, 3.0, 2.0]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["time_range"] == {"start": "1", "end": "10"}
        assert result["change_metrics"]["absolute_change"] == 2.0
        assert result["mann_kendall"]["tau"] == pytest.approx(1.0)

    def test_rows_are_ordered_by_instant_across_an_offset_change(self, value_var):
        # 01:45 EDT comes before 01:15 EST on the day clocks go back.
        date_var = Variable(name="d", label="Date", var_type=VariableType.DATETIME)
        data = pd.DataFrame(
            {
                "d": [
                    "2024-11-03T01:45:00-04:00",
                    "2024-11-03T01:15:00-05:00",
                    "2024-11-03T01:30:00-05:00",
                ],
                "v": [1.0, 2.0, 3.0],
            }
        )

        result = TemporalAnalyzer().analyze_trend(data, date_var, value_var)

        assert result["change_metrics"]["absolute_change"] == 2.0
        assert result["linear_trend"]["slope"] > 0

    def test_non_finite_times_are_dropped_like_missing_ones(self, year_var, value_var):
        data = pd.DataFrame({"year": ["1", "2", "3", "inf"], "v": [1.0, 2.0, 3.0, 4.0]})

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["n_periods"] == 3
        assert result["linear_trend"]["slope"] == pytest.approx(1.0)

    def test_non_finite_values_are_dropped_like_missing_ones(self, year_var, value_var):
        # The infinite value's row is the only one whose time is not a number.
        data = pd.DataFrame(
            {"year": ["1", "2", "3", "2004-01-01"], "v": [1.0, 2.0, 3.0, np.inf]}
        )

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["n_periods"] == 3
        assert result["linear_trend"]["slope"] == pytest.approx(1.0)

    def test_a_zero_slope_has_no_direction(self, year_var, value_var):
        # Every year averages 2, so the fitted slope is exactly zero.
        data = pd.DataFrame(
            {"year": np.repeat([2000, 2001, 2002], 2), "v": [1.0, 3.0] * 3}
        )

        result = TemporalAnalyzer().analyze_trend(data, year_var, value_var)

        assert result["linear_trend"]["slope"] == 0.0
        assert result["linear_trend"]["direction"] == "no trend"


class TestGroupedTrend:
    def test_reports_each_group(self, year_var, value_var):
        rng = np.random.default_rng(42)
        years = list(range(2000, 2020))
        frame = pd.DataFrame(
            {
                "year": years * 2,
                "v": [i + rng.normal(0, 0.3) for i in range(len(years))]
                + [100 - i + rng.normal(0, 0.3) for i in range(len(years))],
                "g": ["up"] * len(years) + ["down"] * len(years),
            }
        )
        group_var = Variable(
            name="g", label="Group", var_type=VariableType.CATEGORICAL_NOMINAL
        )

        result = TemporalAnalyzer().analyze_grouped_trend(
            frame, year_var, value_var, group_var
        )

        assert isinstance(result, dict)
        assert result["analysis_type"]

    def test_blanks_missing_codes_in_group_and_value(self, year_var):
        value_var = Variable(
            name="v",
            label="Value",
            var_type=VariableType.NUMERIC_CONTINUOUS,
            missing_values={999},
        )
        group_var = Variable(
            name="g",
            label="Group",
            var_type=VariableType.CATEGORICAL_NOMINAL,
            missing_values={-1},
        )
        frame = pd.DataFrame(
            {
                "year": [
                    2000,
                    2001,
                    2002,
                    2003,
                    2000,
                    2001,
                    2002,
                    2003,
                    2000,
                    2001,
                    2002,
                ],
                "v": [10.0, 20.0, 30.0, 40.0, 50.0, 999.0, 999.0, 999.0, 5.0, 6.0, 7.0],
                "g": [1, 1, 1, 1, 2, 2, 2, 2, -1, -1, -1],
            }
        )

        result = TemporalAnalyzer().analyze_grouped_trend(
            frame, year_var, value_var, group_var
        )

        assert set(result["groups"]) == {"1"}
        assert result["groups"]["1"]["n_periods"] == 4


class TestChangePoints:
    def test_finds_a_level_shift(self, year_var, value_var):
        # Flat at 0, then flat at 20: the break is in the middle.
        values = [0.0] * 15 + [20.0] * 15
        frame = pd.DataFrame({"year": range(2000, 2030), "v": values})

        result = TemporalAnalyzer().detect_change_points(frame, year_var, value_var)

        assert result["analysis_type"] == "change_point_detection"
        assert result["change_point"] == {
            "time": "2015",
            "p_value": 0.0,
            "magnitude": 20.0,
            "significant": True,
        }

    def test_blanks_missing_codes_before_segmentation(self, year_var):
        value_var = Variable(
            name="v",
            label="Value",
            var_type=VariableType.NUMERIC_CONTINUOUS,
            missing_values={999},
        )
        # Constant series with sentinel 999 codes at the end should not register
        # as a level shift.
        frame = pd.DataFrame(
            {
                "year": range(2000, 2012),
                "v": [10.0] * 8 + [999.0] * 4,
            }
        )

        result = TemporalAnalyzer().detect_change_points(frame, year_var, value_var)

        assert result["change_point"]["significant"] is False

    def test_too_few_points_returns_error(self, year_var, value_var):
        frame = pd.DataFrame({"year": [2000, 2001], "v": [1.0, 2.0]})

        result = TemporalAnalyzer().detect_change_points(frame, year_var, value_var)

        assert "error" in result
