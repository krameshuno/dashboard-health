"""Optional NRP-managed Milvus vector database sync for dashboard-health records.

Mirrors the exact same records written to Cloud Firestore by store.py:
  - health          current status of each dashboard and daily job
  - health_failure  every recorded failure (including reason, detail, log, html_dump snippet)
  - health_check    the day's summary check snapshot

Environment variables (GitHub Secrets or local .env):
    MILVUS_URI         optional, default: https://milvus.nrp-nautilus.io:50051
    MILVUS_USER        NRP Milvus username (required to sync)
    MILVUS_PASSWORD    NRP Milvus password (required to sync; generate in NRP portal)
    MILVUS_DB          optional, Milvus database name (group dashes -> underscores)
    MILVUS_COLLECTION  optional, default: dashboard_health
    NRP_API_KEY        NRP LLM API key for /embeddings (required to sync)
    NRP_BASE_URL       optional, default: https://ellm.nrp-nautilus.io/v1
    NRP_EMBED_MODEL    optional; auto-discovers an embedding model from /models if unset

Without MILVUS_USER, MILVUS_PASSWORD, and NRP_API_KEY, this is a safe no-op.
"""

from __future__ import annotations

import hashlib
import os
import time
from datetime import datetime
from typing import Any

import requests

DEFAULT_MILVUS_URI = "https://milvus.nrp-nautilus.io:50051"
DEFAULT_COLLECTION = "dashboard_health"
DEFAULT_NRP_BASE = "https://ellm.nrp-nautilus.io/v1"
BATCH_SIZE = 32
MAX_TEXT_LEN = 7500


def _doc_id(prefix: str, *parts: str) -> str:
    raw = "|".join([prefix, *parts])
    return f"{prefix}_{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]}"


def _truncate(text: str, limit: int = MAX_TEXT_LEN) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def build_records(document: dict, now: datetime) -> list[dict[str, Any]]:
    checked_at = str(document.get("checked_at") or now.isoformat())
    records: list[dict[str, Any]] = []
    everything = list(document.get("apps", [])) + list(document.get("jobs", []))
    check_lines = [f"Dashboard health check ({checked_at}), hub_up={document.get('hub_up')}:"]

    for app in everything:
        app_id = str(app.get("id", ""))
        name = str(app.get("name", app_id))
        status = str(app.get("status", "unknown"))
        fails_5d = app.get("failures_5d", 0)
        site = app.get("site") or {}
        site_txt = (
            f"site_up={site.get('up')}, http={site.get('message') or site.get('problem') or 'n/a'}, ms={site.get('ms')}"
            if site
            else "daily job (no website)"
        )
        text = (
            f"Health status for {name} ({app_id}) as of {checked_at}: "
            f"status={status}, failures_5d={fails_5d}, successes_5d={app.get('successes_5d', 0)}, "
            f"{site_txt}, last_update={app.get('last_update') or 'n/a'}."
        )
        records.append({
            "id": _doc_id("health", app_id),
            "kind": "health",
            "app": app_id[:64],
            "status": status[:32],
            "checked_at": checked_at[:40],
            "text": _truncate(text),
        })
        check_lines.append(f"- {app_id}: {status} (failures_5d={fails_5d}, {site_txt})")

        for event in app.get("failures", []):
            ev_id = str(event.get("id", ""))
            why = str(event.get("reason") or event.get("detail") or event.get("what") or "Unknown reason").strip()
            log_snip = str(event.get("log") or "").strip()[:2000]
            html_snip = str(event.get("html_dump") or "").strip()[:1500]
            parts = [
                f"Failure on {name} ({app_id}) id={ev_id} at {event.get('time') or checked_at}:",
                f"kind={event.get('kind')}, what={event.get('what')}, reason={why}",
            ]
            if event.get("detail") and event.get("detail") != why:
                parts.append(f"detail={event['detail']}")
            if log_snip:
                parts.append(f"log:\n{log_snip}")
            if html_snip:
                parts.append(f"html_dump_excerpt:\n{html_snip}")
            records.append({
                "id": _doc_id("failure", ev_id),
                "kind": "health_failure",
                "app": app_id[:64],
                "status": "failure",
                "checked_at": str(event.get("time") or checked_at)[:40],
                "text": _truncate("\n".join(parts)),
            })

    records.append({
        "id": _doc_id("check", f"{now:%Y-%m-%d}"),
        "kind": "health_check",
        "app": "all",
        "status": "ok" if document.get("hub_up") else "degraded",
        "checked_at": checked_at[:40],
        "text": _truncate("\n".join(check_lines)),
    })
    return records


def _discover_embed_model(base_url: str, api_key: str) -> str:
    configured = os.environ.get("NRP_EMBED_MODEL", "").strip()
    if configured:
        return configured
    resp = requests.get(f"{base_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {api_key}"}, timeout=20)
    resp.raise_for_status()
    ids = [m.get("id", "") for m in resp.json().get("data", []) if m.get("id")]
    cands = [m for m in ids if any(k in m.lower() for k in ("embed", "bge", "nomic"))]
    if not cands:
        raise RuntimeError("No embedding model found on NRP /models; set NRP_EMBED_MODEL.")
    cands.sort(key=lambda m: (0 if "qwen" in m.lower() else 1, len(m)))
    return cands[0]


def _embed_batch(base_url: str, api_key: str, model: str, texts: list[str]) -> list[list[float]]:
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            resp = requests.post(
                f"{base_url.rstrip('/')}/embeddings",
                headers=headers,
                json={"model": model, "input": texts},
                timeout=45,
            )
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            return [d["embedding"] for d in data]
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(attempt * 2)
    raise RuntimeError(f"NRP embedding failed after 3 attempts: {last_err}") from last_err


def _ensure_collection(client: Any, collection: str, dim: int) -> None:
    if client.has_collection(collection):
        return
    from pymilvus import DataType

    schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
    schema.add_field(field_name="id", datatype=DataType.VARCHAR, is_primary=True, max_length=128)
    schema.add_field(field_name="vector", datatype=DataType.FLOAT_VECTOR, dim=dim)
    schema.add_field(field_name="kind", datatype=DataType.VARCHAR, max_length=48)
    schema.add_field(field_name="app", datatype=DataType.VARCHAR, max_length=64)
    schema.add_field(field_name="status", datatype=DataType.VARCHAR, max_length=32)
    schema.add_field(field_name="checked_at", datatype=DataType.VARCHAR, max_length=40)
    schema.add_field(field_name="text", datatype=DataType.VARCHAR, max_length=8192)
    idx = client.prepare_index_params()
    idx.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
    client.create_collection(collection_name=collection, schema=schema, index_params=idx)


def sync_document(document: dict, now: datetime) -> bool:
    """Best-effort dual-write of the exact same health records sent to Firestore."""
    user = os.environ.get("MILVUS_USER", "").strip()
    password = os.environ.get("MILVUS_PASSWORD", "").strip()
    api_key = os.environ.get("NRP_API_KEY", "").strip()
    if not (user and password and api_key):
        return False
    try:
        records = build_records(document, now)
        if not records:
            return False
        uri = os.environ.get("MILVUS_URI", "").strip() or DEFAULT_MILVUS_URI
        db_name = os.environ.get("MILVUS_DB", "").strip()
        collection = os.environ.get("MILVUS_COLLECTION", "").strip() or DEFAULT_COLLECTION
        base_url = os.environ.get("NRP_BASE_URL", "").strip() or DEFAULT_NRP_BASE
        model = _discover_embed_model(base_url, api_key)

        from pymilvus import MilvusClient

        kwargs: dict[str, Any] = {"uri": uri, "token": f"{user}:{password}"}
        if db_name:
            kwargs["db_name"] = db_name
        client = MilvusClient(**kwargs)

        ensured = False
        for start in range(0, len(records), BATCH_SIZE):
            batch = records[start : start + BATCH_SIZE]
            vecs = _embed_batch(base_url, api_key, model, [r["text"] for r in batch])
            if not ensured:
                _ensure_collection(client, collection, len(vecs[0]))
                ensured = True
            client.upsert(collection_name=collection, data=[{**rec, "vector": vec} for rec, vec in zip(batch, vecs)])
        print(f"NRP Milvus: synced {len(records)} health records to '{collection}'.")
        return True
    except Exception as err:
        print(f"::warning::NRP Milvus sync skipped ({type(err).__name__}: {err})")
        return False
