from datetime import UTC, date, datetime

import pytest

from review_health.signals.periods import Period

P = Period(date(2026, 11, 9), date(2026, 11, 16))  # the week of 9 November 2026


def test_a_period_is_half_open() -> None:
    assert P.contains(datetime(2026, 11, 9, 0, 0, tzinfo=UTC))
    assert P.contains(datetime(2026, 11, 15, 23, 59, 59, tzinfo=UTC))
    assert not P.contains(datetime(2026, 11, 16, 0, 0, tzinfo=UTC))
    assert not P.contains(None)


def test_the_baseline_is_eight_periods_that_end_where_the_period_starts() -> None:
    baseline = [str(period) for period in P.baseline()]
    assert len(baseline) == 8
    assert baseline[:2] == ["2026-09-14..2026-09-21", "2026-09-21..2026-09-28"]
    assert baseline[-1] == "2026-11-02..2026-11-09"


@pytest.mark.parametrize("end", [date(2026, 11, 15), date(2026, 12, 11)])  # 6 days, and 32 days
def test_a_period_is_7_to_31_days_long(end: date) -> None:
    with pytest.raises(ValueError):
        Period(date(2026, 11, 9), end)
