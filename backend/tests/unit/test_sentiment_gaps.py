"""Gap detection used by the sentiment gap-filler and /sentiment/coverage."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.data.sentiment import find_gaps


def _days(start: str, n: int) -> list[datetime]:
    d0 = datetime.fromisoformat(start)
    return [d0 + timedelta(days=i) for i in range(n)]


TODAY = datetime(2026, 11, 6, 15, 30, tzinfo=timezone.utc)


def test_no_rows_means_no_gaps():
    # Nothing stored is `backfill`'s job (it starts from "now"), not a gap.
    assert find_gaps([], TODAY) == []


def test_contiguous_up_to_yesterday_has_no_gaps():
    days = _days("2026-10-01", 36)  # 2026-10-01 .. 2026-11-05
    assert days[-1] == datetime(2026, 11, 5)
    assert find_gaps(days, TODAY) == []


def test_stale_newest_day_opens_gap_to_today():
    # The backend-was-down case: stored through 08-20, nothing since.
    days = _days("2026-07-22", 30)  # .. 2026-08-20
    assert find_gaps(days, TODAY) == [(datetime(2026, 8, 20), datetime(2026, 11, 6))]


def test_interior_gaps_newest_first_and_single_missing_day_ignored():
    days = (
        _days("2026-01-01", 10)  # .. 01-10
        + _days("2026-01-14", 5)  # 01-11..01-13 missing (3 days) -> gap
        + _days("2026-01-20", 5)  # 01-19 missing (1 day) -> ignored
        + _days("2026-01-27", 20)  # 01-25..01-26 missing (2 days) -> gap; .. 02-15
    )
    gaps = find_gaps(days, datetime(2026, 2, 16, tzinfo=timezone.utc))
    assert gaps == [
        (datetime(2026, 1, 24), datetime(2026, 1, 27)),
        (datetime(2026, 1, 10), datetime(2026, 1, 14)),
    ]


def test_aware_and_duplicate_days_are_normalized():
    days = [datetime(2026, 11, 5, tzinfo=timezone.utc), datetime(2026, 11, 5), datetime(2026, 11, 4)]
    assert find_gaps(days, TODAY) == []
