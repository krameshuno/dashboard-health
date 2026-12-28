"""What the monitor watches, and the rule that turns failures into a color.

To watch another dashboard, add an entry to APPS. Nothing else needs to change.
"""

WINDOW_DAYS = 5         # failures older than this no longer count
CRITICAL_ABOVE = 10     # more than this many failures in the window = Critical

HUB_URL = "https://sriramdashboards.web.app/"
OWNER = "krameshuno"

# Failures the monitor recorded by its own mistake. They stay in the database but never count.
FALSE_ALARMS = {
    # The enrollment page was renamed on Dec 27, 2026; it was up the whole time.
    "afise-site-20261228T0300", "afise-site-20261228T0330",
}

# Each source says how to judge whether its newest data is as new as it should be.
# Limits leave room for normal publication delays and moved release dates.
#   monthly          the previous month is expected from this day of the month
#   month_start      the current month is expected from this day of the month
#   quarterly        a quarter is expected this many days after it ends
#   federal_days     at most this many U.S. working days behind
#   nyse_days        at most this many missed New York trading days
#   weekdays         at most this many weekdays behind (exchanges with other holidays)
#   age_days         at most this many days old
#   on_publish       changes only when the publisher releases something; shown, never late
ECON_SOURCES = [
    ("bls", "Jobs and inflation (BLS)", "monthly", 20),
    ("claims", "Weekly jobless claims", "age_days", 14),
    ("rates", "Interest rates (FRED)", "federal_days", 5),
    ("treasury_curve", "Treasury yield curve", "federal_days", 3),
    ("debt", "Federal debt", "federal_days", 5),
    ("bea_gdp", "GDP (BEA)", "quarterly", 45),
    ("bea_industry", "GDP by industry (BEA)", "quarterly", 110),
    ("debt_gdp", "Debt as a share of GDP", "quarterly", 110),
    ("valuation", "Buffett Indicator inputs", "quarterly", 100),
]
BUFFETT_SOURCES = [
    ("prices", "Stock prices", "nyse_days", 0),
    ("market", "Market data (FRED)", "federal_days", 5),
    ("damodaran_erp", "Equity risk premium (Damodaran)", "month_start", 15),
    ("berkshire", "Berkshire holdings (13F)", "quarterly", 55),
    ("fundamentals", "Company 10-K filings (SEC)", "on_publish", None),
    ("damodaran_industries", "Industry averages (Damodaran)", "on_publish", None),
]

# "schedule" lists when each dashboard's updates start, as cron lines with their time zone. They
# mirror the jobs on cron-job.org (and the Cloudflare timer for live stock prices) and only
# feed the "next update" times on the pages. If you change a timer there, change it here too.
APPS = [
    {
        "id": "afise",
        "schedule": [("50 * * * *", "ET")],
        "name": "BSU Enrollment",
        "url": "https://afise-enrollment.web.app/",
        "repo": "bsu-enrollment-dashboard",
        # Part of the page's data, not its title, so renaming the page is not mistaken for an outage.
        "marker": '"generated":',
        # (workflow file, label, hours allowed since the last success, weekdays only)
        # None = failures count, but there is no fixed schedule to be late for.
        "workflows": [
            ("update_enrollment.yml", "Enrollment update", 6, False),
            ("university_enrollment.yml", "University-wide update", 30, False),
            ("final_enrollment.yml", "Final enrollment check", None, False),
            ("firebase_hosting.yml", "Page publishing", None, False),
        ],
        "data": "afise",
    },
    {
        "id": "econ",
        "schedule": [("15 * * * 1-5", "ET"), ("5 18 * * 1-5", "ET")],
        "name": "Econ",
        "url": "https://useconomy.web.app/",
        "repo": "econ-dashboard",
        "marker": "Jobs, Inflation",
        "workflows": [
            ("update_data.yml", "Data update", 26, True),
            ("build_site.yml", "Page publishing", None, False),
        ],
        "data": "econ",
    },
    {
        "id": "buffett",
        "schedule": [("50 * * * 1-5", "ET")],
        "name": "Buffett",
        "url": "https://buffett-value-check.web.app/",
        "repo": "buffett-dashboard",
        "marker": "Buffett Stock Dashboard",
        "workflows": [
            ("update_data.yml", "Data update", 26, True),
            ("build_site.yml", "Page publishing", None, False),
        ],
        "data": "buffett",
    },
    {
        "id": "stocks",
        "schedule": [("0 18,20 * * 1-5", "ET"), ("* 13-21 * * 1-5", "UTC"), ("*/5 0-12 * * 1-5", "UTC")],
        "name": "Stock Indices",
        "url": "https://world-stock-indices.web.app/",
        "repo": "stock-indices-dashboard",
        "marker": "Stock Indices Dashboard",
        "workflows": [("update_data.yml", "Data update", 26, True)],
        "data": "stocks",
    },
    {
        "id": "nrp",
        # The page's live list comes from the nrp-gpus-live Cloudflare relay; the workflow only publishes
        # the daily backup copy (data.json), at 7:23 AM ET.
        "schedule": [("23 7 * * *", "ET")],
        "name": "NRP GPU",
        "url": "https://checkavailgpus.web.app/",
        "repo": "nrp-gpu-dashboard",
        "marker": "NRP GPUs available now",
        # Its workflow lives in the repository that holds the Firebase secret.
        "workflow_repo": "krameshuno.github.io",
        "workflows": [("nrp_gpus.yml", "Daily GPU backup copy", 26, False)],
        "data": "nrp",
    },
]

# Daily jobs without a web page: only their runs are checked, with the same color rule. Their
# repositories are private, so reading the runs needs the PRIVATE_RUNS_TOKEN secret (a GitHub
# token that can only read Actions there). The health page is public: names, run times and the
# failed step are shown, never amounts or account details.
JOBS = [
    {
        "id": "md529",
        "name": "Maryland 529",
        "repo": "md529-contribute",
        "schedule": [("0 10 * * *", "ET")],
        "workflows": [("daily.yml", "Daily contribution", 26, False)],
    },
    {
        "id": "md529-sriram",
        "name": "Maryland 529 (Sriram)",
        "repo": "md529-contribute",
        "schedule": [("30 10 * * *", "ET")],
        "workflows": [("daily-sriram.yml", "Daily contribution", 26, False)],
    },
    {
        "id": "nest529",
        "name": "NEST 529",
        "repo": "nest529-contribute",
        "schedule": [("0 11 * * *", "ET")],
        "workflows": [("daily.yml", "Daily contribution", 26, False)],
    },
    {
        # Runs on Sriram's own computer (Vestwell blocks GitHub's servers). Each run tells GitHub
        # how it ended and a workflow saves that in Firestore; the monitor checks for a
        # "submitted" record every day instead of reading workflow runs.
        "id": "able",
        "name": "Maryland ABLE",
        "repo": "able-contribute",
        "schedule": [],
        "workflows": [],
        "records": {
            "collection": "runs",      # written by able-contribute's "Record the run in Firebase"
            "time_field": "time",      # a timestamp; the New York day is worked out from it
            "secret": "ABLE_FIREBASE_SERVICE_ACCOUNT",   # service account for able's Firebase project
            "due_hour": 20,            # a day with no contribution counts as a failure from 8 PM ET
            "since": "2026-12-29",     # first day checked
            "workflow": "firebase.yml",
        },
    },
    {
        "id": "public-buy",
        "name": "Public.com daily buy",
        "repo": "daily-ira-buy",
        "schedule": [("52 10 * * *", "ET")],
        "workflows": [("daily_buy.yml", "Daily buy", 26, False)],
    },
]

STOCK_LIVE_URL = "https://stock-indices-live.sriram882004.workers.dev/quotes"
STOCK_INDEX_COUNT = 8

# An update that fails once is replaced a few minutes later, so for frequently updated dashboards a
# half hour counts as one failure when at least this many of its runs failed.
BLIP_RUNS = 3
NRP_LIVE_URL = "https://nrp-gpus-live.sriram882004.workers.dev/gpus"   # the page's live list (10-second cache)
NRP_LIVE_LIMIT_MINUTES = 2      # the relay answers with at most 10-second-old data
NRP_BACKUP_LIMIT_HOURS = 26     # data.json is now published once a day as a backup
