"""Temporal analysis for time series data.

Analyzes trends and patterns over time:
- Trend detection (Mann-Kendall, linear regression)
- Seasonal decomposition
- Change point detection
- Year-over-year changes
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from statqa.metadata.schema import Variable, VariableType
from statqa.utils.cleaning import blank_missing_codes_frame
from statqa.utils.stats import mann_kendall_trend


def _time_axis(time: pd.Series, as_dates: bool) -> tuple[np.ndarray, str]:
    """Return the time values as numbers, and the unit a slope is per.

    A date variable is parsed as dates even when its values look like numbers
    (``20240131``). Otherwise a column whose every value parses as a number,
    including numbers stored as strings or objects, is numeric, and anything
    else is parsed as dates. A column that does not parse raises
    ``ValueError`` from ``pd.to_datetime``.

    Args:
        time: The time column.
        as_dates: Whether the variable is declared a date.

    Returns:
        The time values as floats, and a description of the slope's unit.
    """
    if not as_dates and not pd.api.types.is_datetime64_any_dtype(time):
        # pd.to_datetime would read an integer as nanoseconds since 1970.
        numbers = pd.to_numeric(time, errors="coerce")
        if numbers.notna().all():
            return numbers.to_numpy(dtype=float), f"per unit of {time.name}"
    if pd.api.types.is_numeric_dtype(time):
        # A number in a date variable is a compact date such as 20240131, not
        # nanoseconds. read_csv makes it a float when the column has a blank,
        # so go through integers to drop the ".0".
        time = time.astype("Int64").astype(str)
    # utc=True puts offsets that differ, as across a daylight saving change,
    # on one clock.
    stamps = pd.to_datetime(time, utc=True)
    days = (stamps - stamps.min()) / pd.Timedelta(days=1)
    return days.to_numpy(dtype=float), "per day"


class TemporalAnalyzer:
    """Analyzer for temporal patterns and trends."""

    def __init__(
        self,
        significance_level: float = 0.05,
        min_periods: int = 3,
    ) -> None:
        """Initialize the temporal analyzer.

        Args:
            significance_level: Alpha level for statistical tests
            min_periods: Minimum number of time periods required
        """
        self.alpha = significance_level
        self.min_periods = min_periods

    def analyze_trend(
        self,
        data: pd.DataFrame,
        time_var: Variable,
        value_var: Variable,
    ) -> dict[str, Any]:
        """Analyze trend in a variable over time.

        Args:
            data: DataFrame with time and value columns
            time_var: Time variable metadata
            value_var: Value variable being analyzed over time

        Returns:
            Trend analysis results as dictionary
        """
        # Clean and prepare data
        subset = self._prepare_subset(data, time_var, value_var)

        # An infinite value has no place on a line; drop it like NaN, before
        # its row's time is read.
        values = pd.to_numeric(subset[value_var.name], errors="coerce")
        subset = subset[~np.isinf(values.to_numpy(dtype=float))]

        # Order, count and fit on the times as numbers, never on their text:
        # "10" sorts before "2", and "1" and "1.0" are one period.
        axis, slope_unit = _time_axis(
            subset[time_var.name], time_var.var_type == VariableType.DATETIME
        )
        finite = np.isfinite(axis)
        subset, axis = subset[finite], axis[finite]

        # A period is a distinct time, not a row: a survey wave has many rows.
        n_periods = len(np.unique(axis))
        if n_periods < self.min_periods:
            return {"error": "Insufficient time periods"}

        order = np.argsort(axis, kind="stable")
        subset, axis = subset.iloc[order], axis[order]

        result: dict[str, Any] = {
            "analysis_type": "temporal_trend",
            "time_variable": time_var.name,
            "value_variable": value_var.name,
            "n_periods": n_periods,
            "time_range": {
                "start": str(subset[time_var.name].iloc[0]),
                "end": str(subset[time_var.name].iloc[-1]),
            },
        }

        # Mann-Kendall trend test (non-parametric)
        mk_result = mann_kendall_trend(subset[value_var.name])
        result["mann_kendall"] = mk_result

        # Linear trend
        if value_var.is_numeric():
            linear_trend = self._linear_trend(axis, subset[value_var.name], slope_unit)
            result["linear_trend"] = linear_trend

        # Descriptive change metrics
        first_value = subset[value_var.name].iloc[0]
        last_value = subset[value_var.name].iloc[-1]
        absolute_change = last_value - first_value
        percent_change = (
            (absolute_change / first_value * 100) if first_value != 0 else np.nan
        )

        result["change_metrics"] = {
            "first_value": float(first_value),
            "last_value": float(last_value),
            "absolute_change": float(absolute_change),
            "percent_change": float(percent_change)
            if not np.isnan(percent_change)
            else None,
            "mean": float(subset[value_var.name].mean()),
            "std": float(subset[value_var.name].std()),
        }

        # Volatility (coefficient of variation)
        mean = subset[value_var.name].mean()
        std = subset[value_var.name].std()
        cv = (std / mean * 100) if mean != 0 else np.nan
        result["volatility"] = {
            "coefficient_of_variation": float(cv) if not np.isnan(cv) else None,
        }

        return result

    def analyze_grouped_trend(
        self,
        data: pd.DataFrame,
        time_var: Variable,
        value_var: Variable,
        group_var: Variable,
    ) -> dict[str, Any]:
        """Analyze trends separately for different groups.

        Args:
            data: DataFrame with time, value, and group columns
            time_var: Time variable
            value_var: Value variable
            group_var: Grouping variable

        Returns:
            Grouped trend analysis results as dictionary
        """
        subset = self._prepare_subset(data, time_var, value_var, group_var)

        if len(subset) < self.min_periods:
            return {"error": "Insufficient data"}

        result: dict[str, Any] = {
            "analysis_type": "grouped_temporal_trend",
            "time_variable": time_var.name,
            "value_variable": value_var.name,
            "group_variable": group_var.name,
            "groups": {},
        }

        # Analyze each group
        for group_name, group_data in subset.groupby(group_var.name):
            if len(group_data) >= self.min_periods:
                group_trend = self.analyze_trend(
                    group_data,
                    time_var,
                    value_var,
                )
                # Map group code to label
                label = (
                    group_var.valid_values.get(str(group_name), str(group_name))
                    if group_var.valid_values
                    else str(group_name)
                )
                result["groups"][label] = group_trend

        return result

    def detect_change_points(
        self,
        data: pd.DataFrame,
        time_var: Variable,
        value_var: Variable,
    ) -> dict[str, Any]:
        """Detect significant change points in time series.

        Uses simple segmentation approach comparing before/after means.

        Args:
            data: DataFrame with time and value columns
            time_var: Time variable
            value_var: Value variable

        Returns:
            Change point detection results as dictionary
        """
        subset = self._prepare_subset(data, time_var, value_var)

        # Sort by time
        subset = subset.sort_values(time_var.name)  # type: ignore[call-overload]

        if len(subset) < self.min_periods * 2:
            return {"error": "Insufficient data for change point detection"}

        # Simple approach: test each potential split point
        n = len(subset)
        best_t = None
        best_p = 1.0
        best_change = 0.0

        for i in range(self.min_periods, n - self.min_periods):
            before = subset[value_var.name].iloc[:i]
            after = subset[value_var.name].iloc[i:]

            # A variance-based test is undefined when both segments are
            # constant. Their means settle the comparison exactly and avoid
            # SciPy's precision-loss warning for the clearest possible shift.
            if before.nunique() == 1 and after.nunique() == 1:
                p_value = 0.0 if before.iloc[0] != after.iloc[0] else 1.0
            else:
                p_value = float(stats.ttest_ind(before, after).pvalue)

            if p_value < best_p:
                best_p = p_value
                best_t = subset[time_var.name].iloc[i]
                best_change = after.mean() - before.mean()
                if best_p == 0.0:
                    break

        result: dict[str, Any] = {
            "analysis_type": "change_point_detection",
            "time_variable": time_var.name,
            "value_variable": value_var.name,
        }

        if best_p < self.alpha:
            result["change_point"] = {
                "time": str(best_t),
                "p_value": float(best_p),
                "magnitude": float(best_change),
                "significant": True,
            }
        else:
            result["change_point"] = {
                "significant": False,
                "message": "No significant change point detected",
            }

        return result

    def _clean_data(self, data: pd.DataFrame, *variables: Variable) -> pd.DataFrame:
        """Replace each variable's missing codes with NaN."""
        return blank_missing_codes_frame(data, variables)

    def _prepare_subset(self, data: pd.DataFrame, *variables: Variable) -> pd.DataFrame:
        """Select columns, replace codebook missing codes with NaN, and drop NAs."""
        cols = [v.name for v in variables]
        int_dtypes = {
            col: data[col].dtype
            for col in cols
            if pd.api.types.is_integer_dtype(data[col].dtype)
        }
        subset = self._clean_data(data[cols], *variables).dropna()
        for col, dtype in int_dtypes.items():
            if not subset.empty:
                subset[col] = subset[col].astype(dtype)
        return subset

    def _linear_trend(
        self, time: np.ndarray, value: pd.Series, slope_unit: str
    ) -> dict[str, Any]:
        """Fit a line of the value against the time values themselves.

        Row position is not time: survey waves put many rows in one year, and
        periods can be unevenly spaced. The slope is per unit of a numeric time
        variable, or per day for dates.
        """
        fit = stats.linregress(time, value.to_numpy(dtype=float))
        slope = float(fit.slope)
        p_value = float(fit.pvalue)
        if slope > 0:
            direction = "increasing"
        elif slope < 0:
            direction = "decreasing"
        else:
            direction = "no trend"

        return {
            "slope": slope,
            "slope_unit": slope_unit,
            "intercept": float(fit.intercept),
            "r_squared": float(fit.rvalue) ** 2,
            "p_value": p_value,
            "std_error": float(fit.stderr),
            "significant": bool(p_value < self.alpha),
            "direction": direction,
        }

    def year_over_year_change(
        self,
        data: pd.DataFrame,
        year_var: Variable,
        value_var: Variable,
    ) -> dict[str, Any]:
        """Calculate year-over-year changes.

        Args:
            data: DataFrame with year and value columns
            year_var: Year variable
            value_var: Value variable

        Returns:
            Year-over-year analysis results as dictionary
        """
        subset = self._prepare_subset(data, year_var, value_var)

        # Group by year and calculate mean
        yearly = subset.groupby(year_var.name)[value_var.name].mean().sort_index()

        if len(yearly) < 2:
            return {"error": "Insufficient years"}

        # Calculate YoY changes. Materialise them as plain dicts keyed by year:
        # the first year has no predecessor, so both series carry a NaN that has
        # to read as null rather than as a value.
        yoy_absolute = yearly.diff()
        yoy_percent = yearly.pct_change() * 100
        yoy_absolute_by_year = {
            year: float(change)
            for year, change in yoy_absolute.items()
            if not pd.isna(change)
        }
        yoy_percent_by_year = {
            year: float(change)
            for year, change in yoy_percent.items()
            if not pd.isna(change)
        }

        result: dict[str, Any] = {
            "analysis_type": "year_over_year",
            "year_variable": year_var.name,
            "value_variable": value_var.name,
            "n_years": len(yearly),
            "years": {
                str(year): {
                    "value": float(value),
                    "yoy_absolute": yoy_absolute_by_year.get(year),
                    "yoy_percent": yoy_percent_by_year.get(year),
                }
                for year, value in yearly.items()
            },
            "summary": {
                "mean_yoy_absolute": float(yoy_absolute.mean()),
                "mean_yoy_percent": float(yoy_percent.mean()),
                "max_increase": {
                    "year": str(yoy_absolute.idxmax()),
                    "value": float(yoy_absolute.max()),
                },
                "max_decrease": {
                    "year": str(yoy_absolute.idxmin()),
                    "value": float(yoy_absolute.min()),
                },
            },
        }

        return result
