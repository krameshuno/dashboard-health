// Ask AI: the round chat button in the bottom-right corner (chat_widget.js, the same chat as the dashboards).
// It answers from the health data this page shows (data.json, reloaded every minute).
const CHAT = {
  url: "https://afise-chat.sriram882004.workers.dev",
  app: "https://sriramdashboards.web.app/health",
  title: "Ask AI about dashboard health",
  label: "Ask AI about the health of the dashboards",
  sub: "Dashboard health only · answers from this page's data",
  placeholder: "Ask about dashboard health…",
  nudge: "<b>👋 Questions about the dashboards' health?</b><br>Ask me in plain words, like \"Why is a dashboard yellow?\"",
  greeting: "Hi! Ask me about **the health of the dashboards and daily jobs** on this page: which are healthy, what failed and when, whether data sources are current, and when the next updates run.",
  hints: ["Is anything not healthy right now?", "What failed in the last 5 days?", "Are all data sources current?", "When does the econ dashboard update next?"],
  foot: "Answers can be wrong; select a tile to see the details.",
  system: `You are the assistant for the Dashboard Health page (sriramdashboards.web.app/health), which watches Sriram's dashboards (AFISE enrollment, U.S. economy, Buffett stock dashboard, stock indices, NRP GPUs) and his daily contribution and buy jobs.
The rule: each dashboard's failures over the last few days are counted (window in DATA). Healthy (green) means no failures, Warning (yellow) 1 up to the critical limit, Critical (red) more than the critical limit. "Not checked" means the monitor could not check it, which is not a failure.
What counts as a failure: the website does not open or opens without the dashboard (once per half hour at most); a GitHub Actions update or publishing run fails (every failed run); updates stop succeeding for longer than the limit (once a day); a data source is older than its publisher's normal release allows (once a day per source); the public page shows older data than was collected (once a day). For daily jobs: a failed run counts once, and more than 26 hours without a successful run counts once a day. Release dates, weekends, federal and stock-market holidays are taken into account.
Answer only from the DATA below. Use plain words, give times in Eastern Time as the DATA does, name what failed and when, and say when a status will improve if nothing else fails. Keep answers short.`,
  context: async () => {
    if (typeof latest === "undefined" || !latest) return "The health data has not loaded yet.";
    const t = x => x ? new Date(x).toLocaleString("en-US", {timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"}) + " ET" : "unknown";
    const out = [`Checked ${t(latest.checked_at)}. Window: ${latest.window_days} days. Critical above ${latest.critical_above} failures.`, ""];
    for (const a of [...latest.apps, ...(latest.jobs || [])]) {
      const last = a.last_update || a.updates?.[0]?.last_success;
      out.push(`=== ${a.name} (${a.url ? "dashboard " + a.url : "daily job"})`,
        `Status: ${LABEL[a.status] || a.status}; ${a.failures_5d} failures in ${latest.window_days} days; by day, oldest first: ${(a.per_day || []).join(", ")}.`,
        `Last ${a.url ? "good update" : "good run"}: ${t(last)}; next: ${(a.next_updates || []).filter(x => new Date(x) > Date.now()).slice(0, 2).map(t).join(", ") || "unknown"}.` +
          (a.improves_at ? ` Improves ${t(a.improves_at)} if nothing else fails.` : ""));
      if (a.url) out.push(`Website: ${a.site?.up ? "up" + (a.site.ms ? ` (${(a.site.ms / 1000).toFixed(1)} s)` : "") : "down: " + (a.site?.problem || "")}. Page shows newest data: ${a.publish?.current === undefined ? "could not check" : a.publish.current ? "yes" : "no, it shows " + a.publish.shown}.`);
      for (const d of a.data || []) out.push(`Source ${d.label}: newest ${d.latest}; expected ${d.expected}; ${d.current === null ? "not judged" : d.current ? "current" : "late"}.`);
      for (const f of a.failures || []) out.push(`Failure ${t(f.time)}: ${f.what}${f.detail ? " (" + f.detail + ")" : ""}.`);
      if ((a.unknown || []).length) out.push(`Could not check: ${a.unknown.join(", ")}.`);
      out.push("");
    }
    return out.join("\n").slice(0, 100000);
  },
};
initChat();
