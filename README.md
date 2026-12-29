# dashboard-health

Watches the five dashboards linked from [sriramdashboards.web.app](https://sriramdashboards.web.app) and shows their status at [sriramdashboards.web.app/health](https://sriramdashboards.web.app/health). The status also appears on each card of the links page.

## The rule

The monitor counts each dashboard's failures over the last 5 days.

| Status | Failures in 5 days |
|---|---|
| Healthy (green) | 0 |
| Warning (yellow) | 1 to 10 |
| Critical (red) | more than 10 |

Change the limits in `config.py` (`WINDOW_DAYS`, `CRITICAL_ABOVE`).

## Successes and the last attempt

Each tile also shows when the job last succeeded and whether its last attempt succeeded or failed. The details show successes by day beside failures by day (successes in green, failures in red, each row on its own scale), and a Runs tab with every workflow's last success, last attempt and 5-day counts. Successes are successful GitHub Actions runs (or submitted contribution records for Maryland ABLE). To stay well inside GitHub's request limit, each check re-reads only the last few hours of successful runs and keeps the older hourly counts from the last published `data.json`; with no recent copy it reads the whole window once.

The page refreshes itself every minute (pausing in hidden tabs), which shows each 5-minute check within a minute of it being published. The Auto-refresh box can change that to 15 or 30 seconds, 5 minutes, or off; the choice is kept in that browser. The check runs every 5 minutes, so faster refreshes only pick up a new check sooner.

## What counts as a failure

| Check | Counts when | How often |
|---|---|---|
| Website | The page does not open, or opens without the dashboard in it, after three tries | Once per half hour |
| Updates | A GitHub Actions update or publishing run fails | Every failed run |
| Schedule | Updates stop succeeding for longer than the limit in `config.py` | Once a day |
| Data | A source is older than its publisher's normal release date allows | Once a day per source |
| Page | The public page shows older data than was collected | Once a day |

Release dates, weekends, federal holidays, and New York Stock Exchange holidays are taken into account, so a monthly or quarterly source is not late before its data exists. A check the monitor cannot make is listed as "Could not check" and does not count.

The NRP GPU dashboard shows a live list from the `nrp-gpus-live` Cloudflare relay, which refreshes every 10 seconds; its workflow only publishes a backup copy (`data.json`) once a day. A half hour is one failure when the relay did not answer or its list was more than 2 minutes old, or when the list was empty. A late backup copy (more than 26 hours old) or a failed daily run counts once a day. Change this with `NRP_LIVE_LIMIT_MINUTES` and `NRP_BACKUP_LIMIT_HOURS` in `config.py`.

## Daily contributions and buys

The monitor also watches daily jobs that have no web page: the two Maryland 529 contributions, the NEST 529 contribution, and the Public.com buy (`JOBS` in `config.py`). The same color rule applies. A failed run counts once, and more than 26 hours without a successful run counts once a day. A successful run means the job finished without an error; a buy that skips an account for lack of cash is still a success. The health page is public, so it shows only names, run times, and the step that failed.

Those repositories are private. The monitor reads their runs with the `PRIVATE_RUNS_TOKEN` secret in `krameshuno.github.io`: a fine-grained GitHub token limited to `md529-contribute`, `nest529-contribute`, and `daily-ira-buy`, with only Actions read access. Without it, or after it expires, the jobs show "Not checked".

## How it runs

The workflow [`firebase_hosting.yml` in krameshuno.github.io](https://github.com/krameshuno/krameshuno.github.io/blob/master/.github/workflows/firebase_hosting.yml) runs every 5 minutes, started by cron-job.org, with GitHub's own schedule every 30 minutes as a backup. It checks out this repository, runs `monitor.py`, and deploys the links page and the health page together to Firebase Hosting. It lives there because a Firebase deploy replaces the whole site and because that repository already holds the `FIREBASE_SERVICE_ACCOUNT` secret. GitHub can start scheduled runs late, so cron-job.org starts the workflow on time. A website outage counts at most once per half hour, so the failure limits mean the same at any check frequency.

## Last and next update

Each dashboard's `last_update` and `next_updates` in `data.json` feed the times on the links page and the health page. The next times come from the `schedule` lines in `config.py`, which mirror the jobs on cron-job.org. If you change a job there, change its line here too.

## Health collection

History is kept in Cloud Firestore, project `krameshuno-dashboards`, closed to the public.

| Collection | Contents |
|---|---|
| `health` | Current status of each dashboard |
| `health_failures` | One document per failure |
| `health_checks` | One document per day with every check: status, website up, response time |

## Files

- `config.py`: the dashboards, their sources, and the limits
- `rules.py`: the color rule and the "is this data late?" rules
- `monitor.py`: the checks
- `store.py`: Firestore
- `site/index.html`: the health page
- `tests/`: run `python -m pytest tests`

## Maryland ABLE (records in Firestore)

The ABLE contribution runs on Sriram's own computer, so there are no GitHub runs to read. Each run reports its outcome to GitHub, and able-contribute's "Record the run in Firebase" workflow saves it in the `able-transaction` collection, the same collection the GitHub-hosted test run writes to. The monitor reads the whole collection (local records store `runAt` as a timestamp and GitHub records store it as text, so a range query would miss one kind) and dates each record by its New York day. It expects one `submitted` (or `success`) record per day from `since`: a day without one counts as a failure from 8 PM ET. Every `stopped`, `unknown` or other non-practice record from `records_since` counts as one failure; practice runs count for nothing. The usual 5-day color rule applies. The monitor reads the collection with the `ABLE_FIREBASE_SERVICE_ACCOUNT` secret in krameshuno.github.io (or that repository's own `FIREBASE_SERVICE_ACCOUNT` if both live in the same Firebase project).

## Health badge on each dashboard

`site/badge.js` (served at https://sriramdashboards.web.app/health/badge.js) puts a small status pill in the top-right corner of a dashboard, read from `/health/data.json`. Each dashboard loads it with `<script src="https://sriramdashboards.web.app/health/badge.js" data-app="ID" defer></script>`, where ID is the dashboard's id in `config.py`. Green "Operational" means no failures in 5 days; yellow "Operational, failures reported in last 5 days" means 1 to 10; red "Degraded" means more than 10. Clicking the pill shows the same facts as the dashboard's tile, with a link to its details on the health page.
