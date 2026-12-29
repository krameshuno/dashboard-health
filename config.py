"""What the monitor watches, and the rule that turns failures into a color."""

WINDOW_DAYS = 5
CRITICAL_ABOVE = 10
HUB_URL = "https://sriramdashboards.web.app/"
OWNER = "krameshuno"

FALSE_ALARMS = {"afise-site-20261228T0300", "afise-site-20261228T0330"}

ECON_SOURCES = [("bls", "Jobs and inflation (BLS)", "monthly", 20), ("claims", "Weekly jobless claims", "age_days", 14), ("rates", "Interest rates (FRED)", "federal_days", 5), ("treasury_curve", "Treasury yield curve", "federal_days", 3), ("debt", "Federal debt", "federal_days", 5), ("bea_gdp", "GDP (BEA)", "quarterly", 45), ("bea_industry", "GDP by industry (BEA)", "quarterly", 110), ("debt_gdp", "Debt as a share of GDP", "quarterly", 110), ("valuation", "Buffett Indicator inputs", "quarterly", 100)]
BUFFETT_SOURCES = [("prices", "Stock prices", "nyse_days", 0), ("market", "Market data (FRED)", "federal_days", 5), ("damodaran_erp", "Equity risk premium (Damodaran)", "month_start", 15), ("berkshire", "Berkshire holdings (13F)", "quarterly", 55), ("fundamentals", "Company 10-K filings (SEC)", "on_publish", None), ("damodaran_industries", "Industry averages (Damodaran)", "on_publish", None)]

APPS = [
     {"id": "afise", "schedule": [("50 * * * *", "ET")], "name": "BSU Enrollment", "url": "https://afise-enrollment.web.app/", "repo": "bsu-enrollment-dashboard", "marker": '"generated":', "workflows": [("update_enrollment.yml", "Enrollment update", 6, False), ("university_enrollment.yml", "University-wide update", 30, False), ("final_enrollment.yml", "Final enrollment check", None, False), ("firebase_hosting.yml", "Page publishing", None, False)], "data": "afise"},
     {"id": "econ", "schedule": [("15 * * * 1-5", "ET"), ("5 18 * * 1-5", "ET")], "name": "Econ", "url": "https://useconomy.web.app/", "repo": "econ-dashboard", "marker": "Jobs, Inflation", "workflows": [("update_data.yml", "Data update", 26, True), ("build_site.yml", "Page publishing", None, False)], "data": "econ"},
     {"id": "buffett", "schedule": [("50 * * * 1-5", "ET")], "name": "Buffett", "url": "https://buffett-value-check.web.app/", "repo": "buffett-dashboard", "marker": "Buffett Stock Dashboard", "workflows": [("update_data.yml", "Data update", 26, True), ("build_site.yml", "Page publishing", None, False)], "data": "buffett"},
     {"id": "stocks", "schedule": [("0 18,20 * * 1-5", "ET"), ("* 13-21 * * 1-5", "UTC"), ("*/5 0-12 * * 1-5", "UTC")], "name": "Stock Indices", "url": "https://world-stock-indices.web.app/", "repo": "stock-indices-dashboard", "marker": "Stock Indices Dashboard", "workflows": [("update_data.yml", "Data update", 26, True)], "data": "stocks"},
     {"id": "nrp", "schedule": [("23 7 * * *", "ET")], "name": "NRP GPU", "url": "https://checkavailgpus.web.app/", "repo": "nrp-gpu-dashboard", "marker": "NRP GPUs available now", "workflow_repo": "krameshuno.github.io", "workflows": [("nrp_gpus.yml", "Daily GPU backup copy", 26, False)], "data": "nrp"},
]

JOBS = [
     {"id": "md529", "name": "Maryland 529", "repo": "md529-contribute", "schedule": [("0 10 * * *", "ET")], "workflows": [("daily.yml", "Daily contribution", 26, False)]},
     {"id": "md529-sriram", "name": "Maryland 529 (Sriram)", "repo": "md529-contribute", "schedule": [("30 10 * * *", "ET")], "workflows": [("daily-sriram.yml", "Daily contribution", 26, False)]},
     {"id": "nest529", "name": "NEST 529", "repo": "nest529-contribute", "schedule": [("0 11 * * *", "ET")], "workflows": [("daily.yml", "Daily contribution", 26, False)]},
     {"id": "able", "name": "Maryland ABLE", "repo": "able-contribute", "schedule": [], "workflows": [], "records": {"collection": "able-transaction", "time_field": "runAt", "secret": "ABLE_FIREBASE_SERVICE_ACCOUNT", "due_hour": 20, "since": "2026-12-29", "records_since": "2026-12-28", "workflow": "firebase.yml"}},
     {"id": "public-buy", "name": "Public.com daily buy", "repo": "daily-ira-buy", "schedule": [("52 10 * * *", "ET")], "workflows": [("daily_buy.yml", "Daily buy", 26, False)]},
]

STOCK_LIVE_URL = "https://stock-indices-live.sriram882004.workers.dev/quotes"
STOCK_INDEX_COUNT = 8
BLIP_RUNS = 3
NRP_LIVE_URL = "https://nrp-gpus-live.sriram882004.workers.dev/gpus"
NRP_LIVE_LIMIT_MINUTES = 2
NRP_BACKUP_LIMIT_HOURS = 26
