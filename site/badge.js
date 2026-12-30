/* Health badge for Sriram's dashboards.
 *
 *   <script src="https://sriramdashboards.web.app/health/badge.js" data-app="afise" defer></script>
 *
 * Shows a small status pill in the top-right corner, read from the health monitor
 * (/health/data.json). Clicking it shows the same facts as the dashboard's health tile.
 *   no failures in 5 days      -> green  "Operational"
 *   1 to 10 failures           -> yellow "Operational, failures reported in last 5 days"
 *   more than 10 failures      -> red    "Degraded, many failures in last 5 days"
 * Optional: data-into="#selector" puts the pill inside that element instead of floating it.
 */
(function () {
  const me = document.currentScript;
  const appId = me && me.dataset.app;
  if (!appId) return;
  const BASE = new URL(".", me.src).href;                   // .../health/
  const DATA = BASE + "data.json", PAGE = BASE.replace(/\/$/, "");
  const COLOR = { healthy: "#0aac23", warning: "#fbb315", critical: "#dc3c3d", unknown: "#6e7681" };
  const TITLE = {
    healthy: "Operational",
    warning: "Operational, failures reported in last 5 days",
    critical: "Degraded, many failures in last 5 days",
    unknown: "Health not checked yet",
  };
  const SHORT = { healthy: "Operational", warning: "Operational · failures in 5 days", critical: "Degraded", unknown: "Status unknown" };

  const css = `
  .hb-wrap{position:fixed;top:10px;right:12px;z-index:2147483000;font:13px/1.35 system-ui,-apple-system,"Segoe UI",sans-serif}
  .hb-wrap.hb-in{position:relative;top:auto;right:auto;display:inline-block}
  .hb-pill{display:inline-flex;align-items:center;gap:7px;padding:5px 11px;border-radius:999px;border:1px solid rgba(127,127,127,.35);
    background:rgba(22,27,34,.92);color:#e6edf3;cursor:pointer;font:inherit;box-shadow:0 2px 8px rgba(0,0,0,.25)}
  .hb-pill:hover{border-color:rgba(127,127,127,.7)}
  .hb-dot{width:9px;height:9px;border-radius:50%;flex:none}
  .hb-card{position:absolute;right:0;top:calc(100% + 6px);width:290px;padding:12px 14px;border-radius:10px;background:#161b22;color:#e6edf3;
    border:1px solid #30363d;box-shadow:0 8px 24px rgba(0,0,0,.4)}
  .hb-card[hidden]{display:none}
  .hb-card h3{margin:0 0 6px;font-size:14px}
  .hb-card .hb-state{display:flex;align-items:center;gap:7px;font-weight:600;margin-bottom:8px}
  .hb-card dl{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;margin:0 0 10px}
  .hb-card dt{color:#8b949e}.hb-card dd{margin:0}
  .hb-bars{display:flex;gap:4px;align-items:flex-end;height:30px;margin:2px 0 10px}
  .hb-bars span{flex:1;border-radius:2px;background:#30363d;min-height:3px}
  .hb-card a{color:#58a6ff;text-decoration:none}.hb-card a:hover{text-decoration:underline}
  .hb-muted{color:#8b949e;font-size:12px}`;

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v);
    for (const k of kids) if (k != null) n.append(k);
    return n;
  }
  function ago(iso) {
    if (!iso) return "unknown";
    const m = Math.round((Date.now() - new Date(iso)) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    return h < 48 ? `${h} h ago` : `${Math.round(h / 24)} days ago`;
  }
  const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

  const style = el("style"); style.textContent = css; document.head.append(style);
  const dot = el("span", { class: "hb-dot" });
  const label = el("span", {}, "Checking health…");
  const pill = el("button", { class: "hb-pill", type: "button", "aria-expanded": "false", "aria-haspopup": "dialog" }, dot, label);
  const card = el("div", { class: "hb-card", role: "dialog", "aria-label": "Dashboard health" }); card.hidden = true;
  const wrap = el("div", { class: "hb-wrap" }, pill, card);
  dot.style.background = COLOR.unknown;

  pill.addEventListener("click", e => { e.stopPropagation(); card.hidden = !card.hidden; pill.setAttribute("aria-expanded", !card.hidden); });
  document.addEventListener("click", e => { if (!wrap.contains(e.target)) { card.hidden = true; pill.setAttribute("aria-expanded", "false"); } });
  document.addEventListener("keydown", e => { if (e.key === "Escape") card.hidden = true; });

  function place() {
    const into = me.dataset.into && document.querySelector(me.dataset.into);
    if (into) { wrap.classList.add("hb-in"); into.append(wrap); } else document.body.append(wrap);
  }
  document.readyState === "loading" ? document.addEventListener("DOMContentLoaded", place) : place();

  function render(data) {
    const app = [...(data.apps || []), ...(data.jobs || [])].find(a => a.id === appId);
    const status = app ? app.status || "unknown" : "unknown";
    dot.style.background = COLOR[status] || COLOR.unknown;
    label.textContent = SHORT[status] || SHORT.unknown;
    pill.title = TITLE[status] || TITLE.unknown;
    if (!app) { card.replaceChildren(el("h3", {}, "Health"), el("p", { class: "hb-muted" }, "This dashboard is not in the health check yet.")); return; }
    const last = app.last_update || (app.updates && app.updates[0] && app.updates[0].last_success);
    const failText = status === "unknown" ? "Not checked" : app.url && app.site && app.site.up === false ? "Website down"
      : app.failures_5d ? plural(app.failures_5d, "failure") + " in 5 days" : "No failures in 5 days";
    const row = (k, v) => [el("dt", {}, k), el("dd", {}, v)];
    const tallest = Math.max(1, ...(app.per_day || [0]));
    const bars = el("div", { class: "hb-bars", role: "img", "aria-label": "Failures per day over the last 5 days" },
      ...(app.per_day || []).map(n => { const b = el("span", { title: plural(n, "failure") }); b.style.height = `${Math.max(10, (n / tallest) * 100)}%`;
        if (n) b.style.background = n > (data.critical_above || 10) ? COLOR.critical : COLOR.warning; return b; }));
    const dot2 = el("span", { class: "hb-dot" }); dot2.style.background = COLOR[status] || COLOR.unknown;
    card.replaceChildren(
      el("h3", {}, app.name),
      el("div", { class: "hb-state" }, dot2, TITLE[status] || TITLE.unknown),
      el("dl", {},
        ...row("Failures", failText),
        ...(app.url && app.site ? row("Website", app.site.up
          ? (app.site.message || (app.site.status_code ? `HTTP ${app.site.status_code} OK` : "HTTP 200 OK"))
          : `Down (${app.site.message || app.site.problem || "no answer"})`) : []),
        ...row(app.url ? "Data updated" : "Last run", ago(last)),
        ...row("Health checked", ago(data.checked_at))),
      app.per_day && app.per_day.length ? el("div", {}, el("div", { class: "hb-muted" }, "Failures per day, last 5 days"), bars) : null,
      el("a", { href: `${PAGE}#${appId}`, target: "_blank", rel: "noopener" }, "Open the health page →"));
  }

  async function load() {
    try {
      const r = await fetch(DATA, { cache: "no-cache" });
      if (!r.ok) throw new Error(r.status);
      render(await r.json());
    } catch (e) {
      dot.style.background = COLOR.unknown; label.textContent = "Status unavailable";
      card.replaceChildren(el("p", { class: "hb-muted" }, "The health check could not be reached right now."),
        el("a", { href: PAGE, target: "_blank", rel: "noopener" }, "Open the health page →"));
    }
  }
  load();
  setInterval(() => { if (!document.hidden) load(); }, 5 * 60 * 1000);   // the monitor runs every few minutes
})();
