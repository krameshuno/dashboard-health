"""History in Cloud Firestore (free plan), project krameshuno-dashboards.

    health/{app}                    current status of each dashboard
    health_failures/{id}            one document per failure
    health_checks/{YYYY-MM-DD}      every check that day: status, site up, response time

The database is closed to the public; only the service account in the
FIREBASE_SERVICE_ACCOUNT secret can read or write it. If Firestore cannot be reached, the
last published data.json supplies the history, so the page keeps working.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

import requests

import config

_client = None


def client():
    global _client
    if _client is None:
        import firebase_admin
        from firebase_admin import credentials, firestore
        key = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])
        _client = firestore.client(firebase_admin.initialize_app(credentials.Certificate(key)))
    return _client


def configured() -> bool:
    return bool(os.environ.get("FIREBASE_SERVICE_ACCOUNT", "").strip())


def load_failures(since: str) -> tuple[dict[str, dict], str]:
    """Failures since a time, by id, and where they came from."""
    if configured():
        try:
            from google.cloud.firestore_v1.base_query import FieldFilter
            found = client().collection("health_failures").where(filter=FieldFilter("time", ">=", since)).stream(timeout=60)
            out = {}
            for d in found:
                item = d.to_dict() or {}
                why = str(item.get("reason") or item.get("detail") or item.get("what") or "Unknown reason").strip()
                item["reason"] = why
                item.setdefault("detail", why)
                out[d.id] = item
            return out, "Firestore"
        except Exception as err:
            print(f"::warning::Firestore could not be read ({type(err).__name__}: {err})")
    try:
        response = requests.get(config.HUB_URL + "health/data.json", timeout=30)
        response.raise_for_status()
        out = {}
        for a in response.json()["apps"] + response.json().get("jobs", []):
            for e in a["failures"]:
                why = str(e.get("reason") or e.get("detail") or e.get("what") or "Unknown reason").strip()
                out[e["id"]] = {**e, "reason": why, "detail": e.get("detail") or why}
        return out, "the published page"
    except (requests.RequestException, ValueError, KeyError):
        return {}, "nowhere (first run)"


def load_previous() -> dict:
    """The last published check, which holds the success counts so far ({} if it can't be read)."""
    try:
        response = requests.get(config.HUB_URL + "health/data.json", timeout=30, headers={"Cache-Control": "no-cache"})
        response.raise_for_status()
        document = response.json()
        return document if isinstance(document, dict) else {}
    except (requests.RequestException, ValueError):
        return {}


def save(document: dict, now: datetime) -> bool:
    if not configured():
        return False
    try:
        db = client()
        batch = db.batch()
        everything = document["apps"] + document.get("jobs", [])
        for app in everything:
            current = {k: v for k, v in app.items() if k != "failures"}
            batch.set(db.collection("health").document(app["id"]), {**current, "checked_at": document["checked_at"]})
            for event in app["failures"]:
                why = str(event.get("reason") or event.get("detail") or event.get("what") or "Unknown reason").strip()
                batch.set(db.collection("health_failures").document(event["id"]), {**event, "reason": why, "detail": event.get("detail") or why})
        day = db.collection("health_checks").document(f"{now:%Y-%m-%d}")
        batch.set(day, {"checks": {f"{now:%H%M}": {
            a["id"]: {"status": a["status"], "failures_5d": a["failures_5d"], "up": a["site"].get("up"), "ms": a["site"].get("ms")}
            for a in everything}}}, merge=True)
        batch.commit(timeout=60)
        return True
    except Exception as err:
        print(f"::error::The health collection was not updated ({type(err).__name__}: {err})")
        return False
