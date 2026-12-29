"""The Maryland ABLE records check, with Firestore replaced by a list of records."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import config
import monitor

ABLE = next(j for j in config.JOBS if j["id"] == "able")


class Doc:
    def __init__(self, doc_id, data):
        self.id, self._data = doc_id, data

    def to_dict(self):
        return self._data


def check(monkeypatch, records, now):
    import firebase_admin
    from firebase_admin import firestore

    class Collection:
        def stream(self, timeout=None):
            return [Doc(str(i), r) for i, r in enumerate(records)]

    class Client:
        def collection(self, name):
            assert name == "able-transaction"
            return Collection()

    monkeypatch.setenv("ABLE_FIREBASE_SERVICE_ACCOUNT", "{}")
    monkeypatch.setattr(firebase_admin, "get_app", lambda name: object())
    monkeypatch.setattr(firestore, "client", lambda app: Client())
    c = monitor.Check(ABLE, now, {})
    c.run()
    return monitor.summarize(c, now)


UTC = timezone.utc
NOW = datetime(2026, 12, 29, 4, 40, tzinfo=UTC)      # Dec 28, 11:40 PM in New York


def test_local_and_github_records_both_count(monkeypatch):
    records = [
        # the local run's report: runAt is a Firestore timestamp
        *({"result": "stopped", "runAt": datetime(2026, 12, 29, 0, m, tzinfo=UTC)} for m in (9, 18, 28, 35)),
        # the GitHub run: runAt is text
        {"result": "stopped", "runAt": "2026-12-28T21:52:30+00:00", "transactionDate": "2026-12-28"},
        # an older report with only `time`
        {"result": "stopped", "time": datetime(2026, 12, 28, 23, 41, tzinfo=UTC)},
        {"result": "practice", "runAt": datetime(2026, 12, 28, 22, 0, tzinfo=UTC)},
    ]
    a = check(monkeypatch, records, NOW)
    assert a["failures_5d"] == 6 and a["status"] == "warning"
    assert a["updates"][0]["failed"] == 6


def test_submitted_day_is_not_missed(monkeypatch):
    now = datetime(2026, 12, 31, 2, 0, tzinfo=UTC)    # Dec 30, 9 PM in New York
    records = [{"result": "submitted", "runAt": datetime(2026, 12, 29, 15, 0, tzinfo=UTC)},
               {"result": "success", "runAt": "2026-12-30T15:00:00+00:00"}]
    a = check(monkeypatch, records, now)
    assert a["status"] == "healthy" and a["last_update"] == "2026-12-30T15:00:00Z"
    assert [r[0] for r in a["updates"][0]["success_runs"]] == ["2026-12-30T15:00:00Z", "2026-12-29T15:00:00Z"]
    assert a["successes_5d"] == 2 and a["last_attempt"] == {"time": "2026-12-30T15:00:00Z", "ok": True}


def test_missed_day_counts_after_8_pm(monkeypatch):
    now = datetime(2026, 12, 30, 1, 30, tzinfo=UTC)   # Dec 29, 8:30 PM in New York
    a = check(monkeypatch, [], now)
    assert a["failures_5d"] == 1 and a["failures"][0]["id"] == "able-missing-2026-12-29"


@pytest.mark.parametrize("value", ["2026-12-28T21:52:30+00:00", "2026-12-28T21:52:30Z",
                                    datetime(2026, 12, 28, 21, 52, 30, tzinfo=UTC)])
def test_record_time(value):
    assert monitor.record_time({"runAt": value}) == datetime(2026, 12, 28, 21, 52, 30, tzinfo=UTC)
