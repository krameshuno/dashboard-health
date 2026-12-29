"""The rules, kept free of network calls so they can be tested."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import holidays

from config import CRITICAL_ABOVE, WINDOW_DAYS

ET = ZoneInfo("America/New_York")
UTC = timezone.utc


def parse_time(text: str) -> datetime:
    """GitHub times (…Z), ISO times, and the dashboards' 'YYYY-MM-DD HH:MM UTC'."""
    text = text.strip()
    if text.endswith(" UTC"):
        return datetime.strptime(text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=UTC)
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def iso(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --------------------------------------------------------------- the color rule
def status_for(failures: int) -> str:
    """No failures = healthy (green), 1 to 10 = warning (yellow), more = critical (red)."""
    if failures > CRITICAL_ABOVE:
        return "critical"
    return "warning" if failures else "healthy"


def in_window(events: list[dict], now: datetime) -> list[dict]:
    start = now - timedelta(days=WINDOW_DAYS)
    return sorted((e for e in events if start < parse_time(e["time"]) <= now), key=lambda e: e["time"], reverse=True)


# --------------------------------------------------------------- when is the next update?
def _cron_values(field: str, low: int, high: int) -> set[int]:
    """The numbers one cron field stands for: '*', '*/5', '8-18', '1-5', '0,30'."""
    values: set[int] = set()
    for part in field.split(","):
        span, _, step = part.partition("/")
        first, _, last = span.partition("-")
        start, end = (low, high) if span == "*" else (int(first), int(last or first))
        values.update(range(start, end + 1, int(step or 1)))
    return values


def next_times(schedule: list[tuple[str, str]], now: datetime, at_least: int = 3, minutes: int = 20) -> list[str]:
    """The next update times: at least `at_least`, and all in the next `minutes`, so the list
    lasts until the next health check. Schedules use minute, hour, and weekday only."""
    zones = {"ET": ET, "UTC": UTC}
    rules = []
    for line, zone in schedule:
        minute, hour, day, month, weekday = line.split()
        if (day, month) != ("*", "*"):
            raise ValueError(f"Only minute, hour and weekday are supported: {line}")
        rules.append((_cron_values(minute, 0, 59), _cron_values(hour, 0, 23),
                      {d % 7 for d in _cron_values(weekday, 0, 7)}, zones[zone]))
    found: list[str] = []
    t = now.astimezone(UTC).replace(second=0, microsecond=0)
    for _ in range(8 * 24 * 60):
        t += timedelta(minutes=1)
        if len(found) >= at_least and t > now + timedelta(minutes=minutes):
            break
        for minutes_ok, hours_ok, days_ok, zone in rules:
            local = t.astimezone(zone)
            if local.minute in minutes_ok and local.hour in hours_ok and local.isoweekday() % 7 in days_ok:
                found.append(iso(t))
                break
    return found


def half_hour(when: datetime) -> str:
    """The half hour a time falls in, as an id: 20261225T0630."""
    when = when.astimezone(UTC)
    return f"{when:%Y%m%dT%H}{'00' if when.minute < 30 else '30'}"


def busy_half_hours(runs: list[dict], at_least: int) -> list[list[dict]]:
    """Failed runs grouped by half hour (oldest run first), leaving out groups that are too small."""
    groups: dict[str, list[dict]] = {}
    for run in sorted(runs, key=lambda r: r["created_at"]):
        groups.setdefault(half_hour(parse_time(run["created_at"])), []).append(run)
    return [group for group in groups.values() if len(group) >= at_least]


def improves_at(events: list[dict]) -> str | None:
    """When the color gets better by itself if nothing else fails (events newest first)."""
    if not events:
        return None
    # Critical ends once only CRITICAL_ABOVE are left; a warning ends with its newest failure.
    last_to_leave = events[CRITICAL_ABOVE] if len(events) > CRITICAL_ABOVE else events[0]
    return iso(parse_time(last_to_leave["time"]) + timedelta(days=WINDOW_DAYS))


def per_day(events: list[dict], now: datetime) -> list[int]:
    """Failures in each 24-hour stretch of the window, oldest first. They add up to the count."""
    counts = [0] * WINDOW_DAYS
    for e in events:
        age = int((now - parse_time(e["time"])).total_seconds() // 86400)
        counts[WINDOW_DAYS - 1 - min(max(age, 0), WINDOW_DAYS - 1)] += 1
    return counts


def hour_key(when: datetime) -> str:
    """The UTC hour a time falls in, as an id: 20261229T08."""
    return f"{when.astimezone(UTC):%Y%m%dT%H}"


def hour_middle(key: str) -> datetime:
    return datetime.strptime(key, "%Y%m%dT%H").replace(tzinfo=UTC) + timedelta(minutes=30)


def keep_hours(hours: dict[str, int], now: datetime) -> dict[str, int]:
    """Hourly counts still inside the window (an hour counts by its middle)."""
    start = now - timedelta(days=WINDOW_DAYS)
    return {k: n for k, n in sorted(hours.items()) if n and start < hour_middle(k) <= now + timedelta(minutes=30)}


def per_day_hours(hours: dict[str, int], now: datetime) -> list[int]:
    """Hourly counts added up into the same 24-hour stretches as per_day, oldest first."""
    counts = [0] * WINDOW_DAYS
    for key, n in keep_hours(hours, now).items():
        age = int((now - hour_middle(key)).total_seconds() // 86400)
        counts[WINDOW_DAYS - 1 - min(max(age, 0), WINDOW_DAYS - 1)] += n
    return counts


# --------------------------------------------------------------- is data as new as it should be?
@lru_cache
def _federal(year: int):
    return holidays.US(years=year)


@lru_cache
def _nyse(year: int):
    return holidays.NYSE(years=year)


def days_missed(latest: date, today: date, closed=None) -> int:
    """Open days after `latest` and before `today` (today itself may not be published yet)."""
    n, d = 0, latest + timedelta(days=1)
    while d < today:
        if d.weekday() < 5 and not (closed and d in closed(d.year)):
            n += 1
        d += timedelta(days=1)
    return n


def parse_period(text: str) -> date:
    """'2026Q3' and '2026-07-01' both become a date (a quarter becomes its first day)."""
    if "Q" in text:
        year, quarter = text.split("Q")
        return date(int(year), 3 * int(quarter) - 2, 1)
    return date.fromisoformat(text[:10])


def _shift_month(first: date, months: int) -> date:
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def judge(kind: str, limit: int | None, period: str, today: date) -> tuple[bool | None, str]:
    """(current?, what is expected). None means it is shown but never late."""
    if kind == "on_publish":
        return None, "Changes when published"
    latest = parse_period(period)
    this_month = today.replace(day=1)
    if kind in ("monthly", "month_start"):
        ahead = 0 if kind == "month_start" else -1
        expected = _shift_month(this_month, ahead if today.day >= limit else ahead - 1)
        return latest >= expected, f"{expected:%b %Y} or newer"
    if kind == "quarterly":
        q = _shift_month(this_month, -((this_month.month - 1) % 3))      # this quarter
        while _shift_month(q, 3) + timedelta(days=limit) > today:
            q = _shift_month(q, -3)
        return latest >= q, f"Q{(q.month + 2) // 3} {q.year} or newer"
    if kind == "age_days":
        return (today - latest).days <= limit, f"Within {limit} days"
    if kind == "nyse_days":
        return days_missed(latest, today, _nyse) <= limit, "Last trading day" if not limit else f"Within {limit} trading days"
    closed = _federal if kind == "federal_days" else None
    word = "working days" if kind == "federal_days" else "weekdays"
    return days_missed(latest, today, closed) <= limit, f"Within {limit} {word}"


def hours_since(when: datetime, now: datetime, weekdays_only: bool) -> float:
    """Hours since `when`. With weekdays_only, New York Saturdays and Sundays do not count."""
    if not weekdays_only:
        return (now - when).total_seconds() / 3600
    total, t = 0.0, when
    while t < now:
        local = t.astimezone(ET)
        midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), ET).astimezone(UTC)
        end = min(midnight, now)
        if local.weekday() < 5:
            total += (end - t).total_seconds() / 3600
        t = end
    return total


def live_prices_limit(now: datetime) -> int | None:
    """Minutes allowed since the last live price check, or None when none is scheduled.

    The Cloudflare timer runs Monday to Friday (UTC): every 5 minutes from 00:00 to 12:59
    and every minute from 13:00 to 21:59.
    """
    now = now.astimezone(UTC)
    if now.weekday() > 4 or now.hour > 21 or (now.hour == 0 and now.minute < 20):
        return None
    return 20
