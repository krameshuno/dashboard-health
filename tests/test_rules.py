import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import rules
from rules import iso, judge

NOW = datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc)


def events(*hours_ago):
    return [{"id": str(i), "time": iso(NOW - timedelta(hours=h))} for i, h in enumerate(hours_ago)]


def test_color_rule():
    assert [rules.status_for(n) for n in (0, 1, 10, 11)] == ["healthy", "warning", "warning", "critical"]


def test_window_drops_old_failures():
    kept = rules.in_window(events(1, 119, 121), NOW)
    assert len(kept) == 2 and rules.per_day(kept, NOW) == [1, 0, 0, 0, 1]


def test_improvement_times():
    assert rules.improves_at([]) is None
    ten = rules.in_window(events(*range(1, 11)), NOW)
    assert rules.improves_at(ten) == iso(NOW - timedelta(hours=1) + timedelta(days=5))
    twelve = rules.in_window(events(*range(1, 13)), NOW)      # two must leave before ten are left
    assert rules.improves_at(twelve) == iso(NOW - timedelta(hours=11) + timedelta(days=5))


def test_monthly():
    assert judge("monthly", 20, "2026-11-01", date(2026, 12, 24))[0]
    assert not judge("monthly", 20, "2026-10-01", date(2026, 12, 24))[0]
    assert judge("monthly", 20, "2026-11-01", date(2027, 1, 19))[0]
    assert not judge("monthly", 20, "2026-11-01", date(2027, 1, 20))[0]
    assert judge("month_start", 15, "2026-12-01", date(2027, 1, 14))[0]


def test_quarterly():
    assert judge("quarterly", 45, "2026Q3", date(2026, 12, 24))[0]
    assert judge("quarterly", 45, "2026Q3", date(2027, 2, 14))[0]
    assert not judge("quarterly", 45, "2026Q3", date(2027, 2, 15))[0]
    assert judge("quarterly", 55, "2026-09-30", date(2026, 12, 24)) == (True, "Q3 2026 or newer")


def test_trading_days_skip_holidays_and_weekends():
    assert judge("nyse_days", 0, "2026-12-24", date(2026, 12, 28))[0]       # Christmas, then a weekend
    assert not judge("nyse_days", 0, "2026-12-24", date(2026, 12, 29))[0]   # Monday was missed


def test_weekend_hours_do_not_count():
    friday, monday = datetime(2026, 12, 19, 1, tzinfo=timezone.utc), datetime(2026, 12, 21, 6, tzinfo=timezone.utc)
    assert rules.hours_since(friday, monday, True) == 5       # 8 p.m. to midnight Friday, one hour Monday
    assert rules.hours_since(friday, monday, False) == 53


def test_live_prices_only_judged_on_schedule():
    at = lambda *a: rules.live_prices_limit(datetime(*a, tzinfo=timezone.utc))
    assert at(2026, 12, 24, 15, 0) == 20
    assert at(2026, 12, 24, 23, 0) is None and at(2026, 12, 26, 15, 0) is None and at(2026, 12, 28, 0, 5) is None


def test_every_minute_failures_count_by_half_hour():
    run = lambda minute: {"id": minute, "created_at": f"2026-12-25T06:{minute:02d}:04Z"}
    groups = rules.busy_half_hours([run(m) for m in (59, 2, 31, 32, 33, 40)], 3)     # one alone at :02
    assert [[r["id"] for r in g] for g in groups] == [[31, 32, 33, 40, 59]]
    assert rules.half_hour(datetime(2026, 12, 25, 6, 29, tzinfo=timezone.utc)) == "20261225T0600"
