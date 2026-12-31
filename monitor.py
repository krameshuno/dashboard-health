"""Check every dashboard, record the result in Firebase, and write the health page's data.

    python monitor.py OUT_FILE

For each dashboard it asks four questions:
    site      does the page open and show what it should?
    update    did any update or publishing run fail, and is the schedule still running?
    data      is each source as new as its publisher allows?
    publish   does the public page show the data that was collected?
Daily jobs without a page (config.JOBS) get only the update question.
Every "no" is one failure. rules.status_for turns the last five days of failures into a color.

A check the monitor could not make (for example GitHub did not answer) is "unknown" and
never counts against a dashboard.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

import requests

import config
import rules
import store
from rules import ET, UTC, iso, parse_time

RAW = "https://raw.githubusercontent.com"
API = "https://api.github.com"
FAILED = {"failure", "timed_out", "startup_failure"}
# Run records that mean money moved: "submitted" from the local run, "success" from the GitHub run.
SUCCESS_RESULTS = {"submitted", "success"}
# Pause between tries, so a short network hiccup is not counted as an outage.
RETRY_SECONDS = float(os.environ.get("RETRY_SECONDS", "10"))

session = requests.Session()
session.headers["User-Agent"] = "dashboard-health-monitor"


def get(url: str, tries: int = 3, **kwargs) -> requests.Response:
    error: Exception | None = None
    for attempt in range(tries):
        if attempt:
            time.sleep(RETRY_SECONDS)
        try:
            response = session.get(url, timeout=30, **kwargs)
            response.raise_for_status()
            return response
        except requests.RequestException as err:
            error = err
    raise error


def github(path: str, token_name: str = "GITHUB_TOKEN", **params) -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get(token_name):
        headers["Authorization"] = f"Bearer {token}"
    return get(f"{API}/repos/{config.OWNER}/{path}", params=params, headers=headers).json()


def raw(repo: str, path: str) -> str:
    return get(f"{RAW}/{config.OWNER}/{repo}/main/{path}").text


def record_time(doc: dict) -> datetime | None:
    """When a run record was made: runAt (timestamp or text), else time."""
    for field in ("runAt", "time"):
        value = doc.get(field)
        if isinstance(value, str) and value.strip():
            try:
                value = parse_time(value)
            except ValueError:
                continue
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=UTC)
    return None


def keep_runs(runs: list, now: datetime) -> list:
    """Successful runs inside the window, newest first, each [time, id]."""
    start = iso(now - timedelta(days=config.WINDOW_DAYS))
    return sorted((r for r in runs if start < r[0] <= iso(now + timedelta(minutes=30))), key=lambda r: r[0], reverse=True)


class Check:
    """Collects one dashboard's results."""

    def __init__(self, app: dict, now: datetime, known: dict[str, dict],
                 previous: dict | None = None, previous_checked: datetime | None = None):
        self.app, self.now, self.known = app, now, known
        # The last published result for this dashboard, so successes are counted without
        # reading five days of runs from GitHub on every check.
        self.previous, self.previous_checked = previous or {}, previous_checked
        self.today = now.astimezone(ET).date()
        self.events: dict[str, dict] = {}
        self.runs_read = False
        # Only the private jobs are read with the private token.
        self.job = "url" not in app
        self.token = "PRIVATE_RUNS_TOKEN" if self.job else "GITHUB_TOKEN"
        self.result = {"id": app["id"], "name": app["name"], "url": app.get("url"),
                       "repo_url": f"https://github.com/{config.OWNER}/{app['repo']}",
                       "site": {}, "updates": [], "data": [], "publish": {}, "unknown": [],
                       "last_update": None, "next_updates": rules.next_times(app["schedule"], now)}

    def updated(self, when: datetime | None) -> None:
        """Remember the newest time this dashboard's data was updated."""
        if when and iso(when) > (self.result["last_update"] or ""):
            self.result["last_update"] = iso(when)

    def fail(self, key: str, kind: str, what: str, detail: str = "", when: str | None = None, url: str = "", reason: str = "") -> None:
        event_id = f"{self.app['id']}-{key}"
        why = (reason or detail or what).strip()
        self.events[event_id] = {"id": event_id, "app": self.app["id"], "kind": kind, "what": what,
                                 "detail": detail or why, "reason": why, "time": when or iso(self.now), "url": url}

    def fail_daily(self, key: str, kind: str, what: str, detail: str = "") -> None:
        """For something that stays wrong: one failure per day, not one per check."""
        event_id = f"{self.app['id']}-{key}-{self.today}"
        first = self.known.get(event_id, {}).get("time")
        self.fail(f"{key}-{self.today}", kind, what, detail, when=first)

    def fail_half_hourly(self, key: str, kind: str, what: str, detail: str = "") -> None:
        """For live things checked every 5 minutes: at most one failure per half hour, so the
        failure limits mean the same as when the check ran every 30 minutes."""
        key = f"{key}-{rules.half_hour(self.now)}"
        first = self.known.get(f"{self.app['id']}-{key}", {}).get("time")
        self.fail(key, kind, what, detail, when=first, url=self.app["url"])

    def attempt(self, label: str, step) -> None:
        try:
            step()
        except Exception as err:            # the monitor's own trouble is not the dashboard's
            print(f"  {self.app['id']}: could not check {label}: {type(err).__name__}: {err}")
            self.result["unknown"].append(label)

    # ------------------------------------------------------------------ site
    def site(self) -> str | None:
        """Open the page like a visitor. Reports HTTP 200 OK / status without counting failures."""
        problem, html, code, msg = "", None, None, ""
        try:
            response = get(self.app["url"], headers={"Cache-Control": "no-cache"})
            code = response.status_code
            ms = int(response.elapsed.total_seconds() * 1000)
            if code == 200 and self.app["marker"] in response.text:
                html = response.text
                msg = f"HTTP {code} OK"
            elif code == 200:
                problem = "The page opened without the dashboard in it"
                msg = f"HTTP {code} (missing dashboard marker)"
            else:
                problem = f"The server answered {code}"
                msg = f"HTTP {code}"
        except requests.HTTPError as err:
            code = err.response.status_code if err.response is not None else None
            problem = f"The server answered {code}" if code else "HTTP error"
            msg, ms = (f"HTTP {code}" if code else problem), None
        except requests.RequestException as err:
            problem, ms = f"No answer ({type(err).__name__})", None
            msg = problem
        self.result["site"] = {"up": not problem, "status_code": code, "message": msg, "ms": ms, "problem": problem}
        return html

    # --------------------------------------------------------------- updates
    def updates(self) -> None:
        since = self.now - timedelta(days=config.WINDOW_DAYS)
        repo = self.app.get("workflow_repo", self.app["repo"])
        for file, label, limit, weekdays in self.app["workflows"]:
            path = f"{repo}/actions/workflows/{file}/runs"
            failed: list[dict] = []
            for conclusion in sorted(FAILED):
                for page in range(1, 11):       # GitHub lists at most 1,000 runs, 100 at a time
                    found = github(path, self.token, status=conclusion, created=f">={since:%Y-%m-%dT%H:%M:%SZ}", per_page=100, page=page)["workflow_runs"]
                    failed += found
                    if len(found) < 100:
                        break
            if self.app.get("frequent"):
                for group in rules.busy_half_hours(failed, config.BLIP_RUNS):
                    self.failed_run(group[0], label, count=len(group))
            else:
                for run in failed:
                    self.failed_run(run, label)
            hours, last, listed = self.successes(path, label)
            if not last:
                good = github(path, self.token, status="success", per_page=1)["workflow_runs"]
                last = parse_time(good[0]["updated_at"]) if good else None
            newest_failed = max((parse_time(r["updated_at"]) for r in failed), default=None)
            attempt = max((t for t in (last, newest_failed) if t), default=None)
            late = False
            if limit:
                late = not last or rules.hours_since(last, self.now, weekdays) > limit
                if late:
                    detail = f"Last success {last.astimezone(ET):%b %-d, %-I:%M %p} ET" if last else "No successful run found"
                    self.fail_daily(f"late-{file}", "update", f"{label} has stopped", detail)
            self.result["updates"].append({"label": label, "last_success": iso(last) if last else None, "failed": len(failed),
                                           "last_attempt": {"time": iso(attempt), "ok": attempt == last} if attempt else None,
                                           "succeeded": sum(hours.values()), "success_hours": hours, "success_runs": listed,
                                           "late": late, "url": f"https://github.com/{config.OWNER}/{repo}/actions/workflows/{file}"})
        # The first workflow is the one that updates the data.
        first = self.result["updates"][0]["last_success"]
        self.updated(parse_time(first) if first else None)
        self.runs_read = True

    def successes(self, path: str, label: str) -> tuple[dict[str, int], datetime | None, list]:
        """Successful runs per hour over the window, the newest success, and each successful run
        in the window as [finished, run id], newest first.

        The last published check already holds the older hours, so only the last few hours are
        read again (runs that were still going then have finished since). Without it, the whole
        window is read once."""
        before = next((u for u in self.previous.get("updates", []) if u.get("label") == label), {})
        hours, listed = before.get("success_hours"), before.get("success_runs")
        recent = self.previous_checked and timedelta(0) <= self.now - self.previous_checked < timedelta(hours=6)
        if hours is not None and listed is not None and recent:
            start = (self.previous_checked - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
            hours = {k: n for k, n in hours.items() if k < rules.hour_key(start)}
        else:
            start, hours, listed = self.now - timedelta(days=config.WINDOW_DAYS), {}, []
        runs: list[dict] = []
        for page in range(1, 11):
            found = github(path, self.token, status="success", created=f">={start:%Y-%m-%dT%H:%M:%SZ}", per_page=100, page=page)["workflow_runs"]
            runs += found
            if len(found) < 100:
                break
        for run in runs:
            key = rules.hour_key(parse_time(run["created_at"]))
            hours[key] = hours.get(key, 0) + 1
        newest = max((parse_time(r["updated_at"]) for r in runs), default=None)
        if not newest and before.get("last_success"):
            newest = parse_time(before["last_success"])
        fresh = {r["id"] for r in runs}
        listed = [e for e in listed if e[1] not in fresh] + [[iso(parse_time(r["updated_at"])), r["id"]] for r in runs]
        return rules.keep_hours(hours, self.now), newest, keep_runs(listed, self.now)

    def failed_run(self, run: dict, label: str, count: int = 1) -> None:
        """One failed run, or `count` failed runs in the same half hour, starting with `run`."""
        # Frequently updated dashboards share one id per half hour, so failed runs and the late list
        # they cause are one failure, not two.
        key = f"half-{rules.half_hour(parse_time(run['created_at']))}" if self.app.get("frequent") else f"run-{run['id']}"
        repo = self.app.get("workflow_repo", self.app["repo"])
        before = self.known.get(f"{self.app['id']}-{key}", {})
        prev_detail = before.get("reason") or before.get("detail") if before.get("kind") == "update" else None
        # Re-query GitHub if we don't have a specific reason yet (avoid sticking on the generic placeholder).
        detail = prev_detail if prev_detail and prev_detail != "The run stopped before finishing" else None
        if not detail:
            conclusion = str(run.get("conclusion") or "").strip().lower()
            fallback = {"timed_out": "The run timed out before finishing",
                        "startup_failure": "The workflow failed to start"}.get(conclusion, "The run stopped before finishing")
            detail = fallback
            try:
                jobs = github(f"{repo}/actions/runs/{run['id']}/jobs", self.token)["jobs"]
                steps = [f"{s['name']} ({s.get('conclusion') or 'failed'})" for j in jobs for s in j.get("steps") or [] if s.get("conclusion") == "failure"]
                if steps:
                    generic = steps[0].startswith("Mark the run failed")
                    detail = "A data source could not be collected" if generic else f"Failed at: {steps[0]}"
                else:
                    bad_jobs = [j.get("name") for j in jobs if j.get("conclusion") in FAILED and j.get("name")]
                    if bad_jobs:
                        detail = f"Failed job: {bad_jobs[0]}" + (f" ({conclusion})" if conclusion else "")
            except requests.RequestException:
                pass
        what = f"{label} failed" + (f" {count} times in half an hour" if count > 1 else "")
        self.fail(key, "update", what, detail, when=run["created_at"], url=run["html_url"], reason=detail)

    # ------------------------------------------------------------------ data
    def source(self, label: str, period: str, current: bool | None, expected: str, key: str) -> None:
        self.result["data"].append({"label": label, "latest": period, "expected": expected, "current": current})
        if current is False:
            self.fail_daily(f"data-{key}", "data", f"{label}: data is late", f"Newest is {period}; expected {expected[0].lower() + expected[1:]}")

    def page_matches(self, matches: bool, shown: str, collected: str) -> None:
        self.result["publish"] = {"current": matches, "shown": shown, "collected": collected}
        if not matches:
            self.fail_daily("publish", "publish", "The page shows older data than was collected",
                            f"Page: {shown}; collected: {collected}")

    def data_metadata(self, sources: list, html: str | None) -> None:
        """Econ and Buffett record each source's newest period in data/metadata.json."""
        meta = json.loads(raw(self.app["repo"], "data/metadata.json"))
        for key, label, kind, limit in sources:
            period = meta.get(key, {}).get("latest_period")
            if not period:
                self.source(label, "none", False, "Some data", key)
                continue
            current, expected = rules.judge(kind, limit, period, self.today)
            self.source(label, period, current, expected, key)
        if html is None:
            return
        collected = max(parse_time(m["updated_at"]) for m in meta.values() if m.get("updated_at"))
        settled = self.now - collected > timedelta(hours=2)      # publishing takes a few minutes
        if self.app["id"] == "econ":
            shown = re.search(r"Data last updated (\d{4}-\d\d-\d\d \d\d:\d\d UTC)", html).group(1)
            matches = parse_time(shown) >= collected
        else:
            shown = re.search(r"Built (\d{4}-\d\d-\d\d) from", html).group(1)
            matches = shown >= f"{collected:%Y-%m-%d}"
        self.page_matches(matches or not settled, shown, f"{collected:%Y-%m-%d %H:%M} UTC")

    def data_econ(self, html: str | None) -> None:
        self.data_metadata(config.ECON_SOURCES, html)

    def data_buffett(self, html: str | None) -> None:
        self.data_metadata(config.BUFFETT_SOURCES, html)

    def data_afise(self, html: str | None) -> None:
        last = json.loads(raw(self.app["repo"], "data/last_run.json"))
        stamp = datetime.strptime(last["date"], "%Y-%m-%d %H:%M").replace(tzinfo=ET)
        hours = (self.now - stamp).total_seconds() / 3600
        self.source("AFISE classes and registrations", last["date"] + " ET", hours <= 14, "Within 14 hours", "afise")
        # A failed collection keeps the old data and does not fail its run, so read it here.
        if last.get("failed"):
            self.fail(f"collect-{stamp:%Y%m%dT%H%M}", "data", "Enrollment collection failed",
                      "Semesters: " + ", ".join(last["failed"]), when=iso(stamp))
        terms = json.loads(raw(self.app["repo"], "data/terms.json"))
        newest = max((t for t in terms.values() if t.get("available") and t.get("last_snapshot")),
                     key=lambda t: t["last_snapshot"], default=None)
        if newest:
            slug = next(k for k, v in terms.items() if v is newest).split()
            text = raw(self.app["repo"], f"data/university/{slug[1]}-{slug[0].lower()}.csv")
            day = max(row["date"] for row in csv.DictReader(io.StringIO(text)))
            age = (self.today - datetime.fromisoformat(day).date()).days
            self.source("University-wide registrations", day, age <= 2, "Within 2 days", "university")
        if html is None:
            return
        shown = re.search(r'"generated":\s*"([\d-]+ [\d:]+)"', html).group(1)
        built = datetime.strptime(shown, "%Y-%m-%d %H:%M").replace(tzinfo=ET)
        self.page_matches(built >= stamp - timedelta(hours=4), f"{shown} ET", f"{last['date']} ET")

    def data_stocks(self, html: str | None) -> None:
        def newest(text: str) -> dict[str, tuple[str, str]]:
            out: dict[str, tuple[str, str]] = {}
            for row in csv.DictReader(io.StringIO(text)):
                if row["date"] >= out.get(row["symbol"], ("", ""))[0]:
                    out[row["symbol"]] = (row["date"], row["name"])
            return out

        saved = newest(raw(self.app["repo"], "data/indices.csv"))
        for symbol, (day, name) in sorted(saved.items(), key=lambda kv: kv[1][1]):
            american = symbol in ("^GSPC", "^DJI", "^IXIC")
            current, expected = rules.judge("nyse_days" if american else "weekdays", 0 if american else 6, day, self.today)
            self.source(name, day, current, expected, symbol.strip("^").lower())
        if len(saved) < config.STOCK_INDEX_COUNT:
            self.source("Number of indices", str(len(saved)), False, f"All {config.STOCK_INDEX_COUNT}", "count")
        if html is not None:
            # The site says what it holds in one small file, which saves downloading all its data.
            page = get(self.app["url"] + "version.json").json()["data_through"]
            repo = max(d for d, _ in saved.values())
            days_behind = (datetime.fromisoformat(repo) - datetime.fromisoformat(page)).days
            # A new day can be committed just after this run published the page.
            self.page_matches(days_behind <= 0 or (days_behind == 1 and repo == str(self.today)), page, repo)
        self.attempt("live prices", self.live_prices)

    def live_prices(self) -> None:
        limit = rules.live_prices_limit(self.now)
        live = get(config.STOCK_LIVE_URL).json()
        checked = parse_time(live["checkedAt"])
        self.updated(checked)
        minutes = (datetime.now(UTC) - checked).total_seconds() / 60
        kept = [n.split(":")[0] for n in live.get("notes", []) if "keeping the last saved price" in n]
        current = None if limit is None else minutes <= limit and len(live["quotes"]) >= config.STOCK_INDEX_COUNT
        shown = f"{checked.astimezone(ET):%Y-%m-%d %H:%M} ET"
        self.source("Live prices", shown, current, f"Within {limit} minutes" if limit else "Paused until the next weekday session", "live")
        if kept and limit:
            self.fail_daily("live-kept", "data", "Live prices missing for some indices", ", ".join(kept))

    def data_nrp(self, html: str | None) -> None:
        """The page shows a live list from the nrp-gpus-live Cloudflare relay (10-second cache), so its age
        says whether NRP is answering. The site's own data.json is now a once-a-day backup copy."""
        try:
            live = get(config.NRP_LIVE_URL).json()
            checked = parse_time(live["checked_at"])
            minutes = (datetime.now(UTC) - checked).total_seconds() / 60
            fresh = minutes <= config.NRP_LIVE_LIMIT_MINUTES
            shown = f"{checked.astimezone(ET):%Y-%m-%d %H:%M:%S} ET"
        except Exception as error:   # the relay is down or NRP did not answer it
            live, fresh, shown = None, False, f"no answer ({type(error).__name__})"
        self.result["data"].append({"label": "Live GPU list (Cloudflare relay)", "latest": shown, "current": fresh,
                                    "expected": f"Within {config.NRP_LIVE_LIMIT_MINUTES} minutes"})
        if not fresh:
            self.fail_half_hourly("half", "data", "Live GPU list: not answering", f"Relay: {shown}. The page falls back to the daily copy.")
        backup = get(self.app["url"] + "data.json", headers={"Cache-Control": "no-cache"}).json()
        b_at = parse_time(backup["checked_at"])
        b_fresh = (datetime.now(UTC) - b_at).total_seconds() / 3600 <= config.NRP_BACKUP_LIMIT_HOURS
        b_shown = f"{b_at.astimezone(ET):%Y-%m-%d %H:%M} ET"
        self.result["data"].append({"label": "Daily backup copy (data.json)", "latest": b_shown, "current": b_fresh,
                                    "expected": f"Within {config.NRP_BACKUP_LIMIT_HOURS} hours"})
        if not b_fresh:
            self.fail_daily("nrp-backup", "data", "GPU backup copy is late", f"Newest is {b_shown}")
        doc = live or backup
        idle = doc["gpus_free"] + sum(doc["not_usable"].values())
        self.result["data"].append({"label": "Idle GPUs found on NRP", "latest": str(idle), "current": idle > 0, "expected": "More than 0"})
        if fresh and not idle:
            self.fail_half_hourly("half", "data", "The GPU list is empty", "NRP answered without any idle GPUs")
        # Visitors see the live list when the relay answers, and the backup copy otherwise.
        self.result["publish"] = {"current": fresh or b_fresh, "shown": shown if fresh else b_shown, "collected": shown if fresh else b_shown}

    # -------------------------------------------------------------- all of it
    def records(self) -> None:
        """A job that reports its runs to Firestore: one successful record is expected each day.

        Two writers share the collection: the local run's report (able-contribute firebase.yml)
        stores runAt as a timestamp, and the GitHub run stores it as text. A range query on
        runAt only matches one of the two types, so the whole (small) collection is read and
        filtered here.
        """
        cfg = self.app["records"]
        key = os.environ.get(cfg["secret"], "").strip()
        if not key:
            self.result["unknown"].append(f"records (add the {cfg['secret']} secret)")
            return
        import firebase_admin
        from firebase_admin import credentials, firestore
        name = f"records-{self.app['id']}"
        try:
            fb = firebase_admin.get_app(name)
        except ValueError:
            fb = firebase_admin.initialize_app(credentials.Certificate(json.loads(key)), name=name)
        window_start = self.today - timedelta(days=config.WINDOW_DAYS - 1)
        # Missed days count from `since`; stopped runs count from `records_since` (or `since`).
        start = max(datetime.fromisoformat(cfg["since"]).date(), window_start)
        runs_start = max(datetime.fromisoformat(cfg.get("records_since", cfg["since"])).date(), window_start)
        submitted: dict[str, str] = {}
        hours: dict[str, int] = {}
        listed: list = []
        attempt: tuple[str, bool] | None = None
        failed = 0
        for doc in firestore.client(fb).collection(cfg["collection"]).stream(timeout=60):
            d = doc.to_dict()
            when = record_time(d)
            if not when:
                continue
            day, at = when.astimezone(ET).date(), iso(when)
            if day < runs_start or when > self.now:
                continue
            result = str(d.get("result", "")).strip().lower()
            if result != "practice" and (not attempt or at > attempt[0]):
                attempt = (at, result in SUCCESS_RESULTS)
            if result in SUCCESS_RESULTS:
                submitted[day.isoformat()] = max(submitted.get(day.isoformat(), ""), at)
                hours[rules.hour_key(when)] = hours.get(rules.hour_key(when), 0) + 1
                listed.append([at, f"record-{doc.id}"])
            elif result != "practice":       # a practice run moves no money and proves nothing
                failed += 1
                what = {"stopped": "Contribution stopped, no money moved",
                        "unknown": "Contribution result unknown"}.get(result, f"Contribution run ended: {result or 'no result'}")
                doc_reason = next((str(d.get(k)).strip() for k in ("reason", "error", "message", "note", "detail", "step", "failure_reason")
                                   if d.get(k) is not None and str(d.get(k)).strip()), "")
                fallback = "Check the account's activity page" if result == "unknown" else "The run stopped before Confirm"
                why = doc_reason or fallback
                self.fail(f"rec-{doc.id}", "update", what, why, when=at, reason=why)
                if d.get("log"):
                    self.events[f"{self.app['id']}-rec-{doc.id}"]["log"] = str(d.get("log"))[:2000]
                if d.get("html_dump"):
                    self.events[f"{self.app['id']}-rec-{doc.id}"]["html_dump"] = str(d.get("html_dump"))[:25000]
        # A day contributed late (after the due hour) stops counting as missed.
        for d in submitted:
            self.known.pop(f"{self.app['id']}-missing-{d}", None)
        late = False
        day = start
        while day <= self.today:
            due = datetime(day.year, day.month, day.day, cfg["due_hour"], tzinfo=ET)
            if day.isoformat() not in submitted and self.now >= due:
                late = late or day == self.today
                self.fail(f"missing-{day}", "update", "No contribution recorded",
                          f"No submitted contribution for {day:%b %-d}", when=iso(due))
            day += timedelta(days=1)
        last = max(submitted.values(), default="")
        hours = rules.keep_hours(hours, self.now)
        self.result["updates"].append({"label": "Daily contribution record", "last_success": last or None,
                                       "failed": failed, "late": late,
                                       "last_attempt": {"time": attempt[0], "ok": attempt[1]} if attempt else None,
                                       "succeeded": sum(hours.values()), "success_hours": hours,
                                       "success_runs": keep_runs(listed, self.now),
                                       "url": f"https://github.com/{config.OWNER}/{self.app['repo']}/actions/workflows/{cfg['workflow']}"})
        self.updated(parse_time(last) if last else None)
        self.runs_read = True

    def run(self) -> None:
        if self.app.get("records"):
            self.attempt("records", self.records)
            return
        if self.job:
            if os.environ.get(self.token):
                self.attempt("runs", self.updates)
            else:
                self.result["unknown"].append("runs (the monitor needs a key to read this private repository)")
            return
        html = self.site()
        # The workflow lists dashboards it could not publish just before this check.
        if self.app["id"] in os.environ.get("NOT_PUBLISHED", "").split(","):
            self.fail_half_hourly("firebase", "publish", "Publishing to Firebase failed", "The page keeps its last version")
        self.attempt("update runs", self.updates)
        self.attempt("data", lambda: getattr(self, f"data_{self.app['data']}")(html))


def summarize(check: Check, now: datetime) -> dict:
    """Combine this check's failures with the ones already on record, and pick the color."""
    record = {k: e for k, e in check.known.items()
              # GitHub is the authority on runs: a run that passed on a retry stops counting.
              if not (check.runs_read and "-run-" in k)}
    record.update(check.events)
    failures = rules.in_window(list(record.values()), now)
    for e in failures:
        if not str(e.get("reason") or "").strip():
            e["reason"] = str(e.get("detail") or e.get("what") or "Unknown reason").strip()
    # A dashboard can still be judged by its page and data; a job that cannot be read cannot.
    status = "unknown" if check.job and not check.runs_read else rules.status_for(len(failures))
    hours: dict[str, int] = {}
    for update in check.result["updates"]:
        for key, n in update.get("success_hours", {}).items():
            hours[key] = hours.get(key, 0) + n
    successes = rules.per_day_hours(hours, now)
    first = check.result["updates"][0] if check.result["updates"] else {}
    return {**check.result, "status": status, "failures_5d": len(failures),
            "successes_5d": sum(successes), "successes_per_day": successes, "last_attempt": first.get("last_attempt"),
            "per_day": rules.per_day(failures, now), "improves_at": rules.improves_at(failures),
            "failures": failures}


def main(out_file: str) -> int:
    now = datetime.now(UTC)
    since = iso(now - timedelta(days=config.WINDOW_DAYS))
    known, source = store.load_failures(since)
    previous = store.load_previous()
    try:
        previous_checked = parse_time(previous["checked_at"])
    except (KeyError, TypeError, ValueError):
        previous_checked = None
    before = {a["id"]: a for a in previous.get("apps", []) + previous.get("jobs", []) if isinstance(a, dict) and "id" in a}
    known = {k: e for k, e in known.items() if k not in config.FALSE_ALARMS}
    checked = []
    for app in config.APPS + config.JOBS:
        check = Check(app, now, {k: e for k, e in known.items() if e["app"] == app["id"]},
                      before.get(app["id"]), previous_checked)
        check.run()
        checked.append(summarize(check, now))
        a = checked[-1]
        print(f"{a['name']}: {a['status']} ({a['failures_5d']} failures in {config.WINDOW_DAYS} days)"
              + ("" if check.job else f", site {'up' if a['site']['up'] else 'DOWN'} ({a['site'].get('message') or a['site'].get('problem') or 'checked'})") + (f", unknown: {', '.join(a['unknown'])}" if a["unknown"] else ""))
    try:
        hub_up = "dashboards" in get(config.HUB_URL).text.lower()
    except requests.RequestException:
        hub_up = False
    document = {"checked_at": iso(now), "window_days": config.WINDOW_DAYS, "critical_above": config.CRITICAL_ABOVE,
                "hub_up": hub_up, "apps": checked[:len(config.APPS)], "jobs": checked[len(config.APPS):]}
    saved = store.save(document, now)
    print(f"History read from {source}; health collection {'updated' if saved else 'NOT updated'}.")
    try:
        import milvus_sync
        milvus_sync.sync_document(document, now)
    except Exception as err:
        print(f"::warning::NRP Milvus sync skipped ({type(err).__name__}: {err})")
    with open(out_file, "w", encoding="utf-8") as handle:
        json.dump(document, handle, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
