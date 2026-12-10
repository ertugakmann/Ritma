"""Pure calculation helpers for progress analytics (no database, no HTTP, no clock).

What counts, applied to a logged set's `reps` and `weight` (a logged set is a recorded
performance entry; `WorkoutSet.completed_at` is not a completion signal and is never used):

- successful repetitions: reps >= 1. reps 0 is a failed attempt and NULL reps is unknown;
  neither contributes to anything.
- weighted set: successful and weight > 0. Used for heaviest-weight and best-reps-at-weight
  records and for weighted volume.
- unweighted set: successful and weight is NULL or 0. Used for best-reps tracking of
  unweighted work. NULL weight means "bodyweight" or "weight not recorded" and the database
  cannot tell them apart, so this is NOT proof of a bodyweight exercise. No load is ever
  invented for it.
- estimated 1RM: a weighted set with 1 to 12 reps (Epley). It is an estimate, never an actual lift.

A negative weight (impossible in the database) is neither weighted nor unweighted.
Invalid input is never an error here: it simply does not qualify.
"""
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext

MAX_ESTIMATE_REPS = 12  # Epley is unreliable beyond roughly this many reps
_CENT = Decimal("0.01")


def _is_valid_reps(reps: object) -> bool:
    return isinstance(reps, int) and not isinstance(reps, bool)


def _is_valid_weight(weight: object) -> bool:
    return isinstance(weight, Decimal) and weight.is_finite() and weight >= 0


def has_successful_reps(reps: int | None) -> bool:
    """True for reps >= 1. False for 0 (failed attempt), NULL and anything that is not an int."""
    return _is_valid_reps(reps) and reps >= 1  # type: ignore[operator]


def is_weighted_set(reps: int | None, weight: Decimal | None) -> bool:
    """Successful reps with a recorded weight > 0."""
    return has_successful_reps(reps) and _is_valid_weight(weight) and weight > 0  # type: ignore[operator]


def is_unweighted_set(reps: int | None, weight: Decimal | None) -> bool:
    """Successful reps with weight NULL or 0. Not proof of a bodyweight exercise (see module docstring)."""
    return has_successful_reps(reps) and (weight is None or (_is_valid_weight(weight) and weight == 0))


def estimated_one_rep_max(weight: Decimal | None, reps: int | None) -> Decimal | None:
    """Epley estimate: weight * (1 + reps / 30), rounded half-up to two decimals.

    Returns None unless the set is weighted with 1 <= reps <= 12. Computed with Decimal only;
    a float weight or reps is ineligible rather than converted.

    One rep is the exception to the formula: a single is the lift itself, so the result is the
    weight (plain Epley would say 103.33 for 100 kg x 1). Callers must still label the value
    an estimate and keep it apart from the actual heaviest weight.
    """
    if weight is None or reps is None or not is_weighted_set(reps, weight) or reps > MAX_ESTIMATE_REPS:
        return None
    try:
        with localcontext() as context:
            context.prec = 60  # far beyond any stored weight, so only the final rounding rounds
            estimate = weight if reps == 1 else weight * (30 + reps) / 30
            return estimate.quantize(_CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:  # a Decimal too large to represent at two decimals
        return None


def week_start(day: date) -> date:
    """The Monday of the ISO week containing `day`."""
    _require_date(day)
    return day - timedelta(days=day.weekday())


def month_start(day: date) -> date:
    """The first day of the calendar month containing `day`."""
    _require_date(day)
    return day.replace(day=1)


def _require_date(day: object) -> None:
    # A datetime is a date subclass, but its time and timezone must not be dropped silently.
    if not isinstance(day, date) or isinstance(day, datetime):
        raise TypeError("expected a datetime.date, not a datetime")


@dataclass(frozen=True)
class StreakResult:
    current: int
    longest: int
    current_start: date | None  # first counted day of the current streak (None when it is 0)
    last_counted: date | None  # the most recent planned day that was done


def planned_streaks(
    schedule: Sequence[tuple[date, Collection[int]]], done: Collection[date], today: date
) -> StreakResult:
    """Streaks of planned days that were done, from the first schedule change up to `today`.

    `schedule`: (effective_from, planned weekdays 0=Monday..6) in the order the changes were made;
    each stays in force until the next, and a date may have several (all of them applied that day).
    `done`: local dates with a completed planned session (several on a date are one date).

    Each date is judged by two sets, so a change made later the same day cannot rewrite it:
    - credit: the weekday was planned by the schedule in force when the date began or by any
      change made on it. A done date with credit counts, even if the plan was archived or edited
      afterwards;
    - obligation: the weekday is in the last schedule of that date. A date with an obligation and
      nothing done ends the streak, except today, which is still open. Removing a day before doing
      it therefore misses nothing, while a planned day left in place and skipped is missed.
    Rest days (no credit, no obligation) are neutral, and a planned session done on one does not
    count. Dates before the first entry are unknown and ignored.
    """
    current = longest = 0
    start = last = None
    if not schedule:
        return StreakResult(0, 0, None, None)
    changes: dict[date, list[Collection[int]]] = {}
    for effective_from, weekdays in schedule:
        changes.setdefault(effective_from, []).append(weekdays)
    in_force: Collection[int] = ()  # the last schedule of the previous date
    day = min(changes)
    while day <= today:
        made_today = changes.get(day, [])
        credited = set(in_force).union(*made_today)
        final = made_today[-1] if made_today else in_force
        if day.weekday() in credited and day in done:
            if current == 0:
                start = day
            current += 1
            longest = max(longest, current)
            last = day
        elif day.weekday() in final and day != today:
            current, start = 0, None
        in_force = final
        day += timedelta(days=1)
    return StreakResult(current, longest, start if current else None, last)
