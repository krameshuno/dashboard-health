"""Success counts: read once for the whole window, then only the last few hours."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import config
import monitor
import rules

UTC = timezone.utc
NOW = datetime(2026, 12, 29, 9, 0, tzinfo=UTC)
JOB = next(j for j in config.JOBS if j["id"] == "md529")


def run(when, conclusion="success"):
    t = when.isoformat().replace("+00:00", "Z")
    return {"id": hash(t) % 10**8, "created_at": t, "updated_at": t, "conclusion": conclusion, "html_url": ""}


def fake_github(runs, calls):
    def github(path, token_name="GITHUB_TOKEN", **params):
        calls.append(params)
        if path.endswith("/jobs"):
            return {"jobs": []}
        status = params.get("status")
        since = rules.parse_time(params["created"][2:]) if "created" in params else None
        found = [r for r in runs if r["conclusion"] == status and (not since or rules.parse_time(r["created_at"]) >= since)]
        found.sort(key=lambda r: r["created_at"], reverse=True)
        page, size = params.get("page", 1), params.get("per_page", 30)
        return {"workflow_runs": found[(page - 1) * size: page * size]}
    return github


def test_first_check_reads_the_window(monkeypatch):
    runs = [run(NOW - timedelta(days=d, hours=1)) for d in range(5)] + [run(NOW - timedelta(hours=2), "failure")]
    monkeypatch.setenv("PRIVATE_RUNS_TOKEN", "x")
    monkeypatch.setattr(monitor, "github", fake_github(runs, []))
    c = monitor.Check(JOB, NOW, {})
    c.run()
    a = monitor.summarize(c, NOW)
    assert a["successes_5d"] == 5 and a["successes_per_day"] == [1, 1, 1, 1, 1]
    assert a["failures_5d"] == 1
    # the newest run is the 8:00 success, after the 7:00 failure
    assert a["last_attempt"] == {"time": "2026-12-29T08:00:00Z", "ok": True}
    listed = a["updates"][0]["success_runs"]
    assert len(listed) == 5 and listed[0][0] == "2026-12-29T08:00:00Z" and listed == sorted(listed, reverse=True)


def test_later_checks_keep_older_hours(monkeypatch):
    # The last check knew about 3 older successes; GitHub is only asked about the last hours.
    previous = {"updates": [{"label": "Daily contribution", "success_hours": {"20261226T10": 2, "20261227T10": 1},
                             "success_runs": [["2026-12-27T10:05:00Z", 3], ["2026-12-26T10:20:00Z", 2], ["2026-12-26T10:05:00Z", 1]],
                             "last_success": "2026-12-27T10:05:00Z"}]}
    runs = [run(NOW - timedelta(minutes=30)), run(NOW - timedelta(hours=2), "failure")]
    calls = []
    monkeypatch.setenv("PRIVATE_RUNS_TOKEN", "x")
    monkeypatch.setattr(monitor, "github", fake_github(runs, calls))
    c = monitor.Check(JOB, NOW, {}, previous, NOW - timedelta(minutes=5))
    c.run()
    a = monitor.summarize(c, NOW)
    assert a["successes_5d"] == 4
    success_reads = [p for p in calls if p.get("status") == "success"]
    assert success_reads[0]["created"] == ">=2026-12-29T06:00:00Z"
    assert a["updates"][0]["last_success"] == "2026-12-29T08:30:00Z"
    assert [r[0] for r in a["updates"][0]["success_runs"]] == ["2026-12-29T08:30:00Z", "2026-12-27T10:05:00Z", "2026-12-26T10:20:00Z", "2026-12-26T10:05:00Z"]


def test_failed_last_attempt(monkeypatch):
    runs = [run(NOW - timedelta(hours=30)), run(NOW - timedelta(hours=3), "failure")]
    monkeypatch.setenv("PRIVATE_RUNS_TOKEN", "x")
    monkeypatch.setattr(monitor, "github", fake_github(runs, []))
    c = monitor.Check(JOB, NOW, {})
    c.run()
    a = monitor.summarize(c, NOW)
    assert a["last_attempt"] == {"time": "2026-12-29T06:00:00Z", "ok": False}
    assert a["updates"][0]["last_success"] == "2026-12-28T03:00:00Z"


def test_hours_add_up_by_day():
    hours = {"20261229T08": 3, "20261228T07": 2, "20261224T07": 9}     # the last one is too old
    assert rules.per_day_hours(hours, NOW) == [0, 0, 0, 2, 3]
