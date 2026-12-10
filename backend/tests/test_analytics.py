"""Unit tests for app.analytics (no database)."""
from datetime import date, datetime
from decimal import Decimal

import pytest

from app.analytics import (
    estimated_one_rep_max, has_successful_reps, is_unweighted_set, is_weighted_set, month_start, week_start,
)

D = Decimal


# --- Epley -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("weight", "reps", "expected"), [
    ("60", 10, "80.00"),          # 60 * (1 + 10/30)
    ("100", 1, "100.00"),         # a single is the lift itself, not 103.33
    ("100", 2, "106.67"),         # 100 * 32/30 = 106.666...
    ("100", 12, "140.00"),
    ("62.50", 5, "72.92"),        # 72.9166...
    ("0.05", 1, "0.05"),
    ("99999.99", 12, "139999.99"),  # 139999.986
])
def test_epley_values(weight: str, reps: int, expected: str) -> None:
    result = estimated_one_rep_max(D(weight), reps)
    assert result == D(expected)
    assert result is not None and result.as_tuple().exponent == -2  # always two decimals


def test_epley_rounds_half_up_not_half_even() -> None:
    # Exact ties at the third decimal. Half-even would give 0.16 for the second one.
    assert estimated_one_rep_max(D("0.05"), 3) == D("0.06")   # 0.055
    assert estimated_one_rep_max(D("0.15"), 3) == D("0.17")   # 0.165
    assert estimated_one_rep_max(D("2.50"), 3) == D("2.75")   # exact, no rounding


def test_epley_has_no_float_error() -> None:
    # 0.1 * 36/30 is exactly 0.12; a float pipeline would not be exact on every such value.
    assert estimated_one_rep_max(D("0.10"), 6) == D("0.12")
    assert isinstance(estimated_one_rep_max(D("80"), 5), Decimal)


@pytest.mark.parametrize("reps", [13, 20, 100, 0, -1, None])
def test_epley_excludes_reps_outside_1_to_12(reps) -> None:
    assert estimated_one_rep_max(D("100"), reps) is None


@pytest.mark.parametrize("weight", [None, D("0"), D("0.00"), D("-0.01"), D("-100")])
def test_epley_excludes_missing_zero_and_negative_weight(weight) -> None:
    assert estimated_one_rep_max(weight, 5) is None


@pytest.mark.parametrize("weight", [60, 60.0, "60", True, [60], D("NaN"), D("sNaN"), D("Infinity"), D("-Infinity")])
def test_epley_rejects_wrong_types_and_non_finite_weights(weight) -> None:
    assert estimated_one_rep_max(weight, 5) is None


@pytest.mark.parametrize("reps", [5.0, 5.5, "5", True, False, D("5")])
def test_epley_rejects_non_int_reps(reps) -> None:
    assert estimated_one_rep_max(D("60"), reps) is None


def test_epley_returns_none_for_a_weight_too_large_to_round() -> None:
    assert estimated_one_rep_max(D("1E+100"), 5) is None


# --- set qualification -----------------------------------------------------------------------------------------------

def test_has_successful_reps() -> None:
    assert has_successful_reps(1) and has_successful_reps(100)
    for reps in (0, -1, None, 1.0, "1", True):
        assert not has_successful_reps(reps), reps


@pytest.mark.parametrize(("reps", "weight", "weighted", "unweighted"), [
    (8, D("60.00"), True, False),       # normal weighted set
    (1, D("0.01"), True, False),        # smallest weighted set
    (8, None, False, True),             # weight not recorded or bodyweight: unweighted, not "confirmed bodyweight"
    (8, D("0"), False, True),           # zero weight is unweighted data
    (8, D("0.00"), False, True),
    (0, D("60.00"), False, False),      # failed attempt
    (0, None, False, False),
    (0, D("0"), False, False),
    (None, D("60.00"), False, False),   # reps unknown
    (None, None, False, False),
    (-1, D("60.00"), False, False),     # negative reps
    (8, D("-1"), False, False),         # negative weight is neither
    (8, D("-0.01"), False, False),
    (8, D("NaN"), False, False),
    (8, D("Infinity"), False, False),
    (8, 60.0, False, False),            # floats are not accepted
    (8, 0, False, False),               # a bare int 0 is not a Decimal weight
    (True, D("60"), False, False),
])
def test_set_classification(reps, weight, weighted, unweighted) -> None:
    assert is_weighted_set(reps, weight) is weighted
    assert is_unweighted_set(reps, weight) is unweighted


def test_failed_attempts_never_qualify_for_anything() -> None:
    for weight in (None, D("0"), D("100")):
        assert not is_weighted_set(0, weight)
        assert not is_unweighted_set(0, weight)
        assert estimated_one_rep_max(weight, 0) is None


def test_a_set_is_never_both_weighted_and_unweighted() -> None:
    for reps in (None, 0, 1, 12, 13):
        for weight in (None, D("0"), D("0.01"), D("100"), D("-1")):
            assert not (is_weighted_set(reps, weight) and is_unweighted_set(reps, weight))


def test_an_unweighted_set_gets_no_estimate() -> None:
    assert estimated_one_rep_max(None, 10) is None
    assert estimated_one_rep_max(D("0"), 10) is None


# --- date buckets ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("day", "monday"), [
    (date(2026, 12, 7), date(2026, 12, 7)),     # Monday maps to itself
    (date(2026, 12, 8), date(2026, 12, 7)),
    (date(2026, 12, 13), date(2026, 12, 7)),    # Sunday belongs to the week that began the Monday before
    (date(2026, 12, 14), date(2026, 12, 14)),   # next Monday starts a new week
    (date(2027, 1, 1), date(2026, 12, 28)),     # week spanning the year boundary
    (date(2024, 3, 1), date(2024, 2, 26)),      # week spanning leap-year February into March
    (date(2024, 2, 29), date(2024, 2, 26)),
])
def test_week_start(day: date, monday: date) -> None:
    assert week_start(day) == monday
    assert week_start(day).weekday() == 0


@pytest.mark.parametrize(("day", "first"), [
    (date(2026, 12, 1), date(2026, 12, 1)),
    (date(2026, 12, 31), date(2026, 12, 1)),    # last day of December
    (date(2027, 1, 1), date(2027, 1, 1)),       # December -> January
    (date(2024, 2, 29), date(2024, 2, 1)),      # leap day
    (date(2024, 3, 1), date(2024, 3, 1)),
    (date(2025, 2, 28), date(2025, 2, 1)),      # non-leap February
    (date(2026, 6, 15), date(2026, 6, 1)),
])
def test_month_start(day: date, first: date) -> None:
    assert month_start(day) == first


def test_date_helpers_refuse_datetimes_and_other_types() -> None:
    for helper in (week_start, month_start):
        with pytest.raises(TypeError):
            helper(datetime(2026, 12, 9, 23, 30))
        with pytest.raises(TypeError):
            helper("2026-12-09")
        with pytest.raises(TypeError):
            helper(None)
