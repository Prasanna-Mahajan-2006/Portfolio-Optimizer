"use strict";

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const pct = (x, d = 1) => `${(x * 100).toFixed(d)}%`;
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* storage blocked */ } },
};

const state = { source: "demo", csvText: null, csvName: null, config: null, last: null };

// The two NSE tabs. Each keeps its own selected files and prepared CSV so switching
// tabs never mixes data. Only the bhavcopy tab has a symbols field.
const NSE = {
  archive: {
    input: "#archiveFiles", drop: "#archiveDrop", text: "#archiveDropText", preview: "#archivePreview",
    symbols: null, files: [], csv: null,
    reset: 'Drop Security-wise CSVs here or <u>browse</u><br><small>one file per stock · 2 or more</small>',
    empty: "Add your Security-wise files first (2 or more).",
  },
  bhavcopy: {
    input: "#bhavFiles", drop: "#bhavDrop", text: "#bhavDropText", preview: "#bhavPreview",
    symbols: "#bhavSymbols", files: [], csv: null,
    reset: 'Drop Bhavcopy files or zips here or <u>browse</u><br><small>daily files, or a monthly archive · .csv or .zip</small>',
    empty: "Add Bhavcopy files and list the stocks you want first.",
  },
};
const charts = {};

// ------------------------------------------------------------------ setup

async function init() {
  state.config = await fetch("/api/config").then((r) => r.json()).catch(() => ({}));

  // First-visit acknowledgement, re-shown when the disclaimer version changes.
  if (store.get("ack") !== state.config.disclaimer_version) {
    const dlg = $("#consent");
    dlg.addEventListener("cancel", (e) => e.preventDefault());
    $("#consentBox").onchange = (e) => ($("#consentBtn").disabled = !e.target.checked);
    $("#consentBtn").onclick = () => { store.set("ack", state.config.disclaimer_version); dlg.close(); };
    dlg.showModal();
  }

  $$(".tabs button").forEach((b) => (b.onclick = () => selectSource(b.dataset.source)));
  $$(".rtabs button").forEach((b) => (b.onclick = () => selectResultTab(b.dataset.rtab)));
  $("#rtabSelect").onchange = (e) => selectResultTab(e.target.value);  // mobile dropdown
  $$(".view-tabs button").forEach((b) => (b.onclick = () => selectView(b.dataset.view)));
  $("#gotoRebal").onclick = () => selectView("rebalance");
  $("#rebalBack").onclick = () => selectView("analysis");
  $("#rebalToAnalysis").onclick = (e) => { e.preventDefault(); selectView("analysis"); };
  setupUpload();
  setupNseTab("archive");
  setupNseTab("bhavcopy");
  restoreSettings();
  $("#templateLink").onclick = (e) => { e.preventDefault(); downloadTemplate(); };
  $("#run").onclick = () => run();
  $("#shareLink").onclick = copyShareLink;
  $("#download").onclick = downloadResults;
  $("#downloadPdf").onclick = downloadPdf;
  $("#rebalForm").onsubmit = (e) => { e.preventDefault(); computeRebalance(); };
  $("#rebalUseBasis").onchange = () => { if (state.rebalAssets) renderRebalanceSetup(state.last.data.allocation, true); };
  $("#projHorizon").onchange = () => { if (state.last) loadProjection(); };
  $("#stressNiftyFile").onchange = (e) => readNifty(e.target.files[0]);
  const nd = $("#niftyDrop");
  nd.ondragover = (e) => { e.preventDefault(); nd.classList.add("over"); };
  nd.ondragleave = () => nd.classList.remove("over");
  nd.ondrop = (e) => { e.preventDefault(); nd.classList.remove("over"); readNifty(e.dataTransfer.files[0]); };
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !$("#consent").open) run();
  });
  openSharedLink();  // after restoreSettings, so a link's settings win over remembered ones
  // A link pasted into a tab already on /tool only changes the fragment (no reload).
  window.addEventListener("hashchange", openSharedLink);
}

function selectSource(src) {
  state.source = src;
  $$(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.source === src));
  $$(".tabpane").forEach((p) => (p.hidden = p.dataset.pane !== src));
}

// Results sub-tabs (Primary / Diversification / Stress). Remembered across runs.
function selectResultTab(name) {
  $$(".rtabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.rtab === name));
  $$(".result-pane").forEach((p) => (p.hidden = p.dataset.rpane !== name));
  const sel = $("#rtabSelect"); if (sel) sel.value = name;  // keep the mobile dropdown in sync
  // Stress & projection are computed lazily — only when their tab is first opened.
  if (name === "stress" && state.last && !state.last.stress) loadStress();
  if (name === "projection" && state.last && !state.last.projection) loadProjection();
  // Charts built while their pane was hidden come out zero-sized; resize once visible.
  requestAnimationFrame(() => Object.values(charts).forEach((c) => { try { c.resize(); } catch (e) { /* no-op */ } }));
}

// Top-level tool view: Analysis vs Rebalance. Rebalance is its own tab because it needs extra
// input (your holdings); it reads the target allocation from the last analysis (state.last).
function selectView(name) {
  $$(".view-tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.view === name));
  $$(".tool-view").forEach((v) => (v.hidden = v.dataset.view !== name));
  if (name === "rebalance") {
    const ready = !!state.last;         // need a prior analysis to know the target
    $("#rebalReady").hidden = !ready;
    $("#rebalNeedsRun").hidden = ready;
  }
  requestAnimationFrame(() => Object.values(charts).forEach((c) => { try { c.resize(); } catch (e) { /* no-op */ } }));
}

function setupUpload() {
  const drop = $("#drop");
  const read = (file) => {
    if (!file) return;
    if (file.size > 2_000_000) return showError("File is larger than 2 MB.");
    const reader = new FileReader();
    reader.onload = () => {
      state.csvText = reader.result;
      state.csvName = file.name;
      $("#dropText").textContent = `✓ ${file.name} loaded — click to replace`;
      showError(null);
    };
    reader.readAsText(file);
  };
  $("#csvFile").onchange = (e) => read(e.target.files[0]);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); read(e.dataTransfer.files[0]); };
}

// NSE files (Security-wise archive CSVs, or CM Bhavcopy CSVs/zips): the server
// combines them into the tool's price table (stored as csv_text for /api/optimize).
// Zip files are sent as base64; Bhavcopy also needs the list of symbols.
function readNseFile(f) {
  const isZip = /\.zip$/i.test(f.name) || f.type === "application/zip";
  return new Promise((res, rej) => {
    const r = new FileReader();
    r.onerror = rej;
    r.onload = () => (isZip
      ? res({ name: f.name, b64: String(r.result).split(",")[1] })
      : res({ name: f.name, text: r.result }));
    isZip ? r.readAsDataURL(f) : r.readAsText(f);
  });
}

async function combineNse(kind) {
  const cfg = NSE[kind];
  if (!cfg.files.length) return;
  const symbols = cfg.symbols ? $(cfg.symbols).value.split(/[\s,;]+/).filter(Boolean) : [];
  $(cfg.text).textContent = `Combining ${cfg.files.length} file${cfg.files.length > 1 ? "s" : ""}…`;
  showError(null);
  try {
    const payload = { files: await Promise.all(cfg.files.map(readNseFile)), symbols };
    const res = await fetch("/api/prepare", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    cfg.csv = data.csv;
    renderNsePreview(cfg, data);
  } catch (e) {
    cfg.csv = null;
    $(cfg.preview).hidden = true;
    $(cfg.text).innerHTML = `✓ ${cfg.files.length} file(s) selected — click to replace`;
    showError(e.message || "Could not combine those files.");
  }
}

function setupNseTab(kind) {
  const cfg = NSE[kind];
  const drop = $(cfg.drop);
  const take = (fileList) => {
    const files = [...fileList].filter((f) => f.size <= 15_000_000);
    if (!files.length) return showError("No usable files (each must be under 15 MB).");
    cfg.files = files;
    combineNse(kind);
  };
  $(cfg.input).onchange = (e) => take(e.target.files);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); take(e.dataTransfer.files); };

  if (cfg.symbols) {  // re-combine when the Bhavcopy symbol list changes (debounced)
    let t;
    $(cfg.symbols).oninput = () => { clearTimeout(t); t = setTimeout(() => combineNse(kind), 500); };
  }
}

function renderNsePreview(cfg, d) {
  $(cfg.text).innerHTML = `✓ ${d.assets.length} stocks combined — click to replace`;
  const warn = d.warnings.length ? `<p class="hint">${d.warnings.map(esc).join(" ")}</p>` : "";
  const el = $(cfg.preview);
  el.innerHTML = `
    <div class="nse-ok">✓ Ready: <b>${d.assets.map(esc).join(", ")}</b></div>
    <div class="nse-meta">${d.rows} trading days · ${d.start} → ${d.end}</div>
    ${warn}
    <button class="ghost" data-dl>Download combined CSV</button>`;
  el.hidden = false;
  el.querySelector("[data-dl]").onclick = () => downloadFile("nse-combined-prices.csv", cfg.csv);
}

// Settings (never data) are remembered locally for convenience.
const SETTING_IDS = ["years", "riskFree", "minW", "maxW"];
function restoreSettings() {
  const s = store.get("settings") || {};
  SETTING_IDS.forEach((id) => { if (s[id] != null) $("#" + id).value = s[id]; });
  if (s.shrinkage != null) $("#shrinkage").checked = s.shrinkage;
  if (s.objective) { const r = $(`input[name=objective][value=${s.objective}]`); if (r) r.checked = true; }
}
function saveSettings() {
  const s = Object.fromEntries(SETTING_IDS.map((id) => [id, $("#" + id).value]));
  s.shrinkage = $("#shrinkage").checked;
  s.objective = $("input[name=objective]:checked").value;
  store.set("settings", s);
}

// ------------------------------------------------------------------ share links
// A share link carries the *inputs* of an analysis in the URL fragment (#...). Browsers never
// send the fragment to the server, so nothing is stored or logged on our side. Price data and
// holdings are never put in a link: a Demo link re-runs the same analysis, and a link made from
// uploaded data restores the settings and names the assets, so the recipient loads their own copy.
const SHARE_VERSION = "1";
const SHARE_SOURCES = ["demo", "archive", "bhavcopy", "csv"];
const RESULT_TABS = ["primary", "diversification", "stress", "projection"];
const SHARE_OBJECTIVES = ["max_sharpe", "min_volatility", "risk_parity", "equal_weight"];
const SOURCE_LABEL = { demo: "Demo", archive: "Security-wise", bhavcopy: "Bhavcopy", csv: "CSV" };

// Build a share URL from the request that was actually run (not the form, which may have changed since).
function encodeShareLink({ source, request, assets, tab, horizon }) {
  const p = new URLSearchParams({
    v: SHARE_VERSION,
    src: source,
    obj: request.objective,
    yrs: String(request.years),
    rf: String(+(request.risk_free * 100).toFixed(4)),
    min: String(+(request.min_weight * 100).toFixed(4)),
    max: String(+(request.max_weight * 100).toFixed(4)),
    shr: request.shrinkage ? "1" : "0",
    tab: RESULT_TABS.includes(tab) ? tab : "primary",
    h: String(horizon || "1"),
  });
  if (source !== "demo" && assets && assets.length) p.set("assets", assets.join(","));
  return `${location.origin}${location.pathname}#${p}`;
}

// Parse and validate a fragment. Anything unknown or out of range is dropped (falls back to the
// form's current value), so a hand-edited link can never push an invalid request to the API.
function decodeShareLink(hash) {
  const p = new URLSearchParams(String(hash || "").replace(/^#/, ""));
  if (p.get("v") !== SHARE_VERSION) return null;
  const num = (k, lo, hi, int = false) => {
    const raw = p.get(k);
    if (raw === null || raw.trim() === "") return null;
    const x = Number(raw);
    if (!Number.isFinite(x) || x < lo || x > hi) return null;
    return int ? Math.round(x) : x;
  };
  const pick = (k, list) => (list.includes(p.get(k)) ? p.get(k) : null);
  return {
    source: pick("src", SHARE_SOURCES) || "demo",
    objective: pick("obj", SHARE_OBJECTIVES),
    years: num("yrs", 1, 20, true),
    riskFree: num("rf", -5, 50),
    minW: num("min", 0, 100),
    maxW: num("max", 1, 100),
    shrinkage: p.has("shr") ? p.get("shr") === "1" : null,
    tab: pick("tab", RESULT_TABS) || "primary",
    horizon: pick("h", ["1", "2", "3"]),
    assets: (p.get("assets") || "").split(",").map((s) => s.trim().slice(0, 40)).filter(Boolean).slice(0, 30),
  };
}

function applySharedSettings(s) {
  if (s.objective) $(`input[name=objective][value=${s.objective}]`).checked = true;
  const put = (id, v) => { if (v != null) $("#" + id).value = v; };
  put("years", s.years); put("riskFree", s.riskFree); put("minW", s.minW); put("maxW", s.maxW);
  if (s.shrinkage != null) $("#shrinkage").checked = s.shrinkage;
  if (s.horizon) $("#projHorizon").value = s.horizon;
  $(".advanced").open = true;  // show the recipient which settings came with the link
  selectSource(s.source);
  if (s.source === "bhavcopy" && s.assets.length) $("#bhavSymbols").value = s.assets.join(", ");

  const note = $("#linkNote");
  if (s.source === "demo") {
    note.innerHTML = "Opened from a shared link. Re-running the same <b>Demo</b> analysis with its settings.";
  } else {
    const used = s.assets.length ? ` The original analysis used: <b>${s.assets.map(esc).join(", ")}</b>.` : "";
    note.innerHTML = `Opened from a shared link. Its settings are loaded, but links never carry price data.${used}
      Load that price history in the <b>${SOURCE_LABEL[s.source]}</b> tab, then run.`;
  }
  note.hidden = false;
}

// Called once on page load. Reads a share link (if any), then clears the fragment so a later
// reload falls back to the user's own remembered settings.
function openSharedLink() {
  const link = decodeShareLink(location.hash);
  if (!link) return;
  applySharedSettings(link);
  history.replaceState(null, "", location.pathname + location.search);
  if (link.source !== "demo") return;  // uploaded data can't travel in a link; wait for the user
  const go = async () => { await run({ fromLink: true }); if (state.last) selectResultTab(link.tab); };
  const dlg = $("#consent");
  if (dlg.open) dlg.addEventListener("close", go, { once: true }); else go();
}

async function copyShareLink() {
  if (!state.last) return;
  const tab = $(".rtabs button[aria-selected=true]")?.dataset.rtab || "primary";
  const url = encodeShareLink({
    source: state.last.source, request: state.last.request,
    assets: state.last.data.allocation.map((a) => a.asset), tab, horizon: $("#projHorizon").value,
  });
  let copied = false;
  try { await navigator.clipboard.writeText(url); copied = true; } catch { /* clipboard blocked */ }

  const scope = state.last.source === "demo"
    ? "Opening it re-runs this Demo analysis with the same settings."
    : "It carries your settings and asset names only, not your price data. Whoever opens it needs to load the same data to see the same result.";
  const note = $("#shareNote");
  note.innerHTML = `<b>${copied ? "Link copied." : "Copy this link:"}</b> ${scope}
    Nothing is stored on our server; the settings live in the link itself.
    <input type="text" readonly aria-label="Share link" />`;
  const input = note.querySelector("input");
  input.value = url;
  input.onfocus = () => input.select();
  note.hidden = false;
  if (!copied) input.focus();
}

// ------------------------------------------------------------------ run

function buildRequest() {
  const body = {
    source: state.source,
    years: Number($("#years").value) || 5,
    objective: $("input[name=objective]:checked").value,
    risk_free: Number($("#riskFree").value) / 100,
    min_weight: Number($("#minW").value) / 100,
    max_weight: Number($("#maxW").value) / 100,
    shrinkage: $("#shrinkage").checked,
  };
  if (state.source === "csv") {
    if (!state.csvText) throw new Error("Upload a CSV file first.");
    body.csv_text = state.csvText;
  }
  if (state.source === "archive" || state.source === "bhavcopy") {
    const cfg = NSE[state.source];
    if (!cfg.csv) throw new Error(cfg.empty);
    body.source = "csv"; // the combined table is just a CSV to the optimizer
    body.csv_text = cfg.csv;
  }
  return body;
}

async function run({ fromLink = false } = {}) {
  const btn = $("#run");
  if (btn.disabled) return;
  const source = state.source;
  let body;
  try { body = buildRequest(); } catch (e) { return showError(e.message); }

  if (!fromLink) $("#linkNote").hidden = true;
  saveSettings();
  showError(null);
  btn.disabled = true;
  btn.firstChild.textContent = "Running… ";
  try {
    const res = await fetch("/api/optimize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.last = { request: body, data, source };
    render(data, body);
  } catch (e) {
    showError(e.message || "Something went wrong.");
  } finally {
    btn.disabled = false;
    btn.firstChild.textContent = "Run analysis ";
  }
}

function formatError(detail) {
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ");
  return detail || "Request failed.";
}

function showError(msg) {
  const el = $("#error");
  el.hidden = !msg;
  el.textContent = msg || "";
}

// ------------------------------------------------------------------ render

const OBJ_LABEL = {
  max_sharpe: "Best risk-adjusted return", min_volatility: "Lowest volatility",
  risk_parity: "Balanced risk", equal_weight: "Equal weight",
};

function render(d, req) {
  $("#empty").hidden = true;
  $("#output").hidden = false;
  $("#period").textContent =
    `${OBJ_LABEL[req.objective]} · ${d.period.start} → ${d.period.end} · ${d.period.observations} return observations`;
  $("#warnings").innerHTML = d.warnings.map((w) => `<li>${esc(w)}</li>`).join("");
  $("#shareNote").hidden = true;  // a share link always describes the latest run

  renderKpis(d.metrics, d.baseline_metrics, req.objective === "equal_weight");
  renderAllocation(d.allocation);
  renderFrontier(d);
  renderGrowth(d.growth);
  renderCorrelation(d.correlation);
  renderCorrelationRegime(d.correlation_regime);
  renderRebalanceSetup(d.allocation);
  // Stress and Projection are recomputed lazily when their tab is opened.
  if (state.last) { state.last.projection = null; state.last.stress = null; }
  $("#projSummary").textContent = "";
  $("#stressEpisodes").innerHTML = "";
  selectView("analysis");      // a fresh run always lands on the Analysis view
  selectResultTab("primary");  // every new result opens on Primary analysis
  if (window.innerWidth < 900) $("#output").scrollIntoView({ behavior: "smooth" });
}

function renderKpis(m, b, isBaseline) {
  // higherIsBetter drives the colour of the comparison vs equal weight.
  const items = [
    ["Expected return (hist. avg)", "expected_return", true],
    ["Volatility (annual)", "volatility", false],
    ["Sharpe ratio", "sharpe", true, (x) => x.toFixed(2)],
    ["Historical CAGR", "cagr", true],
    ["Max drawdown", "max_drawdown", true],
    ["1-period VaR 95%", "var_95", false, (x) => pct(x, 2)],
  ];
  $("#kpis").innerHTML = items.map(([label, key, higher, fmt = pct]) => {
    const diff = m[key] - b[key];
    const better = higher ? diff > 1e-9 : diff < -1e-9;
    const worse = higher ? diff < -1e-9 : diff > 1e-9;
    const cls = better ? "up" : worse ? "down" : "";
    const word = diff > 1e-9 ? "higher" : diff < -1e-9 ? "lower" : "same";
    const delta = isBaseline ? "" :
      `<div class="delta"><span class="${cls}">${word}</span> than equal weight (${fmt(b[key])})</div>`;
    return `<div class="kpi"><div class="label">${label}</div><div class="value">${fmt(m[key])}</div>${delta}</div>`;
  }).join("");
}

function palette(n) {
  return Array.from({ length: n }, (_, i) => `hsl(${(220 + i * 137.5) % 360} 62% 55%)`);
}

function themeColors() {
  const cs = getComputedStyle(document.documentElement);
  return { text: cs.getPropertyValue("--muted").trim(), grid: cs.getPropertyValue("--border").trim(),
    accent: cs.getPropertyValue("--accent").trim() };
}

function makeChart(id, config) {
  charts[id]?.destroy();
  const t = themeColors();
  Chart.defaults.color = t.text;
  Chart.defaults.borderColor = t.grid;
  charts[id] = new Chart($("#" + id), config);
}

function renderAllocation(alloc) {
  const shown = alloc.filter((a) => a.weight > 0.0005);
  makeChart("allocChart", {
    type: "doughnut",
    data: { labels: shown.map((a) => a.asset),
      datasets: [{ data: shown.map((a) => a.weight * 100), backgroundColor: palette(shown.length), borderWidth: 0 }] },
    options: { maintainAspectRatio: false, cutout: "60%",
      plugins: { legend: { position: "right", labels: { boxWidth: 10 } },
        tooltip: { callbacks: { label: (c) => `${c.label}: ${c.raw.toFixed(1)}%` } } } },
  });
  $("#allocTable").innerHTML =
    `<tr><th>Asset</th><th>Weight</th><th title="Share of total portfolio variance">Risk share</th></tr>` +
    alloc.map((a) => `<tr><td>${esc(a.asset)}</td>
      <td><span class="bar" style="width:${Math.round(a.weight * 60)}px"></span>${pct(a.weight)}</td>
      <td>${pct(a.risk_contribution)}</td></tr>`).join("");
}

function renderFrontier(d) {
  const t = themeColors();
  const pt = (r, v) => ({ x: v * 100, y: r * 100 });
  makeChart("frontierChart", {
    type: "scatter",
    data: { datasets: [
      { label: "Efficient frontier", data: d.frontier.map((p) => pt(p.return, p.volatility)),
        showLine: true, borderColor: t.accent, backgroundColor: t.accent, pointRadius: 0, borderWidth: 2 },
      { label: "Individual assets", data: d.assets.map((a) => ({ ...pt(a.expected_return, a.volatility), name: a.asset })),
        backgroundColor: t.text, pointRadius: 4 },
      { label: "Equal weight", data: [pt(d.baseline_metrics.expected_return, d.baseline_metrics.volatility)],
        backgroundColor: "#e0a100", pointRadius: 6, pointStyle: "rectRot" },
      { label: "Your portfolio", data: [pt(d.metrics.expected_return, d.metrics.volatility)],
        backgroundColor: "#e5484d", pointRadius: 8, pointStyle: "star", borderColor: "#e5484d", borderWidth: 2 },
    ] },
    options: { maintainAspectRatio: false,
      scales: { x: { title: { display: true, text: "Volatility (%/yr)" } },
                y: { title: { display: true, text: "Expected return (%/yr)" } } },
      plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: {
        label: (c) => `${c.raw.name || c.dataset.label}: return ${c.raw.y.toFixed(1)}%, vol ${c.raw.x.toFixed(1)}%` } } } },
  });
}

function renderGrowth(g) {
  const t = themeColors();
  makeChart("growthChart", {
    type: "line",
    data: { labels: g.dates, datasets: [
      { label: "Selected portfolio", data: g.portfolio, borderColor: t.accent, pointRadius: 0, borderWidth: 2 },
      { label: "Equal weight", data: g.equal_weight, borderColor: "#e0a100", pointRadius: 0, borderWidth: 1.5 },
    ] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { x: { ticks: { maxTicksLimit: 8 } } }, plugins: { legend: { labels: { boxWidth: 10 } } } },
  });
}

// Render a correlation matrix into a <table class="heat">. Cells may be null
// (undefined correlation, e.g. a flat series in a subset) and render blank.
function heatTable(sel, assets, matrix) {
  const cell = (v) => {
    if (v == null || Number.isNaN(v)) return `<td class="na">·</td>`;
    const a = Math.abs(v) * 0.75;
    const bg = v >= 0 ? `rgb(229 72 77 / ${a})` : `rgb(36 86 214 / ${a})`;
    return `<td style="background:${bg}">${v.toFixed(2)}</td>`;
  };
  $(sel).innerHTML = `<tr><th></th>${assets.map((a) => `<th>${esc(a)}</th>`).join("")}</tr>` +
    matrix.map((row, i) => `<tr><th>${esc(assets[i])}</th>${row.map(cell).join("")}</tr>`).join("");
}

function renderCorrelation(c) {
  heatTable("#corr", c.assets, c.matrix);
}

// Correlation-regime diagnostic: rolling average correlation vs the portfolio's
// drawdown, plus normal-vs-crisis averages and side-by-side heatmaps. All backward
// -looking and hypothetical — descriptive only, never advice.
function renderCorrelationRegime(cr) {
  const card = $("#regimeCard");
  if (!cr) { card.hidden = true; return; }
  card.hidden = false;
  const t = themeColors();

  // Headline callout: how much higher correlation ran during the worst drawdowns.
  const stats = $("#regimeStats");
  if (cr.avg_normal != null && cr.avg_stress != null) {
    const delta = cr.avg_stress - cr.avg_normal;
    const pts = `${delta >= 0 ? "+" : ""}${Math.round(delta * 100)} pts`;
    stats.innerHTML =
      `Average pairwise correlation ran <b>${pct(cr.avg_normal, 0)}</b> in normal periods, but ` +
      `<b class="stress">${pct(cr.avg_stress, 0)}</b> during the worst drawdowns ` +
      `<span class="delta">(${esc(pts)})</span>. ` +
      (delta > 0.02
        ? "Holdings moved together more just when diversification was supposed to help — a known limit."
        : "Here it stayed broadly similar, but that isn't guaranteed in future stress.");
  } else {
    stats.innerHTML = `<span class="muted">${cr.notes.map(esc).join(" ") || "Not enough data for a crisis comparison."}</span>`;
  }

  // Rolling line: average correlation (left axis) with drawdown (right axis).
  const roll = cr.rolling;
  const canvasWrap = $("#regimeChart").parentElement;
  if (roll && roll.dates.length) {
    canvasWrap.hidden = false;
    makeChart("regimeChart", {
      type: "line",
      data: { labels: roll.dates, datasets: [
        { label: "Avg correlation", yAxisID: "y",
          data: roll.avg_corr.map((v) => (v == null ? null : v * 100)),
          borderColor: t.accent, pointRadius: 0, borderWidth: 2, spanGaps: true },
        { label: "Portfolio drawdown", yAxisID: "y1",
          data: roll.drawdown.map((v) => (v == null ? null : v * 100)),
          borderColor: "#e5484d", backgroundColor: "rgb(229 72 77 / 0.12)",
          pointRadius: 0, borderWidth: 1.5, fill: true, spanGaps: true },
      ] },
      options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: {
          x: { ticks: { maxTicksLimit: 8 } },
          y: { position: "left", title: { display: true, text: "Avg correlation (%)" }, suggestedMin: 0, suggestedMax: 100 },
          y1: { position: "right", title: { display: true, text: "Drawdown (%)" }, grid: { drawOnChartArea: false }, max: 0 },
        },
        plugins: { legend: { labels: { boxWidth: 10 } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw == null ? "—" : c.raw.toFixed(1) + "%"}` } } } },
    });
  } else {
    charts["regimeChart"]?.destroy();
    canvasWrap.hidden = true;
  }

  // Side-by-side normal vs crisis heatmaps (or a note if the sample was too thin).
  const heats = $(".regime-heats");
  if (cr.matrix_normal && cr.matrix_stress) {
    heats.hidden = false;
    heatTable("#corrNormal", cr.assets, cr.matrix_normal);
    heatTable("#corrStress", cr.assets, cr.matrix_stress);
  } else {
    heats.hidden = true;
  }

  const winNote = roll && roll.dates.length ? `Rolling window: ${cr.window} periods. ` : "";
  $("#regimeHint").textContent =
    `${winNote}"Worst drawdowns" = the deepest ${Math.round(cr.stress_pct * 100)}% of days the selected ` +
    `portfolio spent below its prior peak (${cr.stress_days} of ${cr.stress_days + cr.normal_days} periods).`;
}

// Named historical stress tests: replay the optimised portfolio through past market crashes and
// rate shocks (2008 → 2025) using the user's OWN uploaded price history, with an optional NIFTY 50
// file they drop in to overlay the market. Lazy (loaded on tab open). Descriptive, historical.
async function loadStress() {
  if (!state.last) return;
  $("#stressIntro").textContent = "Replaying your portfolio through past crashes and rate shocks…";
  try {
    const body = { ...state.last.request };
    if (state.niftyCsv) body.nifty_csv = state.niftyCsv;
    const res = await fetch("/api/stress", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.last.stress = data;
    renderStress(data);
  } catch (e) {
    $("#stressIntro").textContent = e.message || "Could not run the stress replay.";
    $("#stressEpisodes").innerHTML = "";
  }
}

function readNifty(file) {
  if (!file) return;
  if (file.size > 2_000_000) { $("#stressNiftyText").textContent = "That file is larger than 2 MB."; return; }
  const r = new FileReader();
  r.onload = () => {
    state.niftyCsv = r.result;
    $("#stressNiftyText").innerHTML = `✓ ${esc(file.name)} loaded — click to replace`;
    if (state.last) { state.last.stress = null; loadStress(); }  // re-run with the market overlay
  };
  r.readAsText(file);
}

// Episode filter for the stress tab. Remembered across runs (in memory only).
const STRESS_FILTERS = { all: "All episodes", crash: "Market crashes", rate: "Rate shocks" };

function renderStress(s) {
  const card = $("#stressCard");
  if (!s) { card.hidden = true; return; }
  card.hidden = false;
  // Clear any charts from a previous run before rebuilding.
  Object.keys(charts).filter((k) => k.startsWith("stress_")).forEach((k) => { charts[k].destroy(); delete charts[k]; });

  const covered = (e) => e.portfolio.available || e.market.available;
  if (!s.episodes.some(covered)) {
    $("#stressIntro").innerHTML = s.source === "demo"
      ? "The demo data doesn't reach these windows. Upload real price history (Security-wise, Bhavcopy or CSV) spanning any of the episodes below (2008 to 2025) to replay your portfolio here."
      : "Your uploaded history doesn't overlap any of these windows. Upload longer history covering one of the episodes below (2008 to 2025) to see the replay.";
  } else {
    $("#stressIntro").innerHTML =
      "How your optimised mix (and the market, when you add a NIFTY 50 file) would have moved through past " +
      "<b>market crashes</b> and <b>rate shocks</b> (periods when bond yields jumped), from your own price history.";
  }
  if (s.nifty_error) $("#stressIntro").innerHTML += ` <span class="muted">(${esc(s.nifty_error)})</span>`;

  const dd = (p) => (p && p.max_drawdown != null ? pct(p.max_drawdown, 1) : "—");
  const wd = (p) => (p && p.worst_day != null ? pct(p.worst_day, 1) : "—");
  const pill = (e) => `<span class="kind-pill${e.kind === "rate" ? " rate" : ""}">${esc(e.kind_label || "")}</span>`;

  const filter = STRESS_FILTERS[state.stressFilter] ? state.stressFilter : "all";
  const inFilter = (e) => filter === "all" || e.kind === filter;
  const shown = s.episodes.filter(inFilter);
  const count = (k) => s.episodes.filter((e) => k === "all" || e.kind === k).length;
  const filters = `<div class="stress-filter" role="group" aria-label="Show episodes">` +
    Object.entries(STRESS_FILTERS).map(([k, label]) =>
      `<button type="button" data-sfilter="${k}" aria-pressed="${k === filter}">${label} <span>${count(k)}</span></button>`).join("") +
    `</div>`;

  // Summary: one row per episode, so every window can be compared at a glance.
  const summary = `<div class="scroll"><table class="table stress-summary">
    <tr><th>Episode</th><th>Type</th><th>Your mix</th><th>Equal weight</th><th>NIFTY 50</th></tr>
    ${shown.map((e) => `<tr${covered(e) ? "" : ' class="uncovered"'}>
      <td>${esc(e.label)}<small>${e.start} → ${e.end}</small></td><td>${pill(e)}</td>
      <td class="stress">${e.portfolio.available ? dd(e.portfolio.portfolio) : "—"}</td>
      <td>${e.portfolio.available ? dd(e.portfolio.equal_weight) : "—"}</td>
      <td>${e.market.available ? dd(e.market) : "—"}</td></tr>`).join("")}
    </table></div>
    <p class="hint">Each figure is the deepest peak-to-trough drawdown inside that window. "—" means your data
      doesn't cover it (or, for NIFTY 50, no index file was added).</p>`;

  const missing = shown.filter((e) => !covered(e));
  const missingNote = missing.length && missing.length < shown.length
    ? `<p class="hint">Not covered by your data: ${missing.map((e) => esc(e.label)).join(" · ")}.</p>` : "";

  $("#stressEpisodes").innerHTML = filters + summary + shown.filter(covered).map((ep) => {
    const m = ep.market, pf = ep.portfolio;
    let stats = m.available
      ? `<span><b>NIFTY 50</b>: drawdown <b class="stress">${dd(m)}</b>, worst day ${wd(m)}</span>`
      : `<span class="muted">${esc(m.reason && !/not loaded/i.test(m.reason) ? m.reason : "Add a NIFTY 50 file to overlay the market.")}</span>`;
    if (pf.available) {
      stats += `<span><b>Your mix</b>: drawdown <b class="stress">${dd(pf.portfolio)}</b>, worst day ${wd(pf.portfolio)}`
        + ` · equal weight ${dd(pf.equal_weight)}</span>`;
    } else {
      stats += `<span class="muted">Your mix: ${esc(pf.reason || "your uploaded data doesn't cover this window.")}</span>`;
    }
    return `<div class="stress-episode">
      <h4>${esc(ep.label)} ${pill(ep)} <span class="win">${ep.start} → ${ep.end}</span></h4>
      ${ep.note ? `<p class="hint">${esc(ep.note)}</p>` : ""}
      <div class="stress-stats">${stats}</div>
      <div class="chartbox short"><canvas id="stress_${ep.key}"></canvas></div>
    </div>`;
  }).join("") + missingNote;
  $$("#stressEpisodes [data-sfilter]").forEach((b) => (b.onclick = () => {
    state.stressFilter = b.dataset.sfilter;
    renderStress(state.last && state.last.stress);
  }));

  // Build one line chart per covered episode (portfolio value rebased to 100 at the window start).
  const t = themeColors();
  shown.forEach((ep) => {
    const panels = [];
    if (ep.market.available) panels.push({ label: "NIFTY 50", color: t.text, p: ep.market });
    if (ep.portfolio.available) {
      panels.push({ label: "Optimized mix", color: t.accent, p: ep.portfolio.portfolio });
      panels.push({ label: "Equal weight", color: "#e0a100", p: ep.portfolio.equal_weight });
    }
    if (!panels.length) return;
    const allDates = [...new Set(panels.flatMap((x) => x.p.path.dates))].sort();
    const datasets = panels.map((x) => {
      const map = new Map(x.p.path.dates.map((d, i) => [d, x.p.path.values[i]]));
      return { label: x.label, data: allDates.map((d) => (map.has(d) ? map.get(d) : null)),
        borderColor: x.color, pointRadius: 0, borderWidth: 2, spanGaps: true };
    });
    makeChart("stress_" + ep.key, {
      type: "line",
      data: { labels: allDates, datasets },
      options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 6 } }, y: { title: { display: true, text: "Value (start = 100)" } } },
        plugins: { legend: { labels: { boxWidth: 10 } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw == null ? "—" : c.raw.toFixed(1)}` } } } },
    });
  });
}

// Minimum-trade / tax-aware rebalancing. Builds a small holdings form from the current
// target (the allocation just optimised), then asks /api/rebalance for the trades. Pure
// arithmetic on the user's own numbers toward a target they chose — never a recommendation.
// Holdings are kept in memory only (data, never localStorage).
const STRATEGY_INFO = {
  full: "Trade every asset to hit the target exactly.",
  band: "Leave assets already within the no-trade band untouched — the fewest trades.",
  tax_aware: "Reach the target within the band while realising the least capital gain.",
  cash_only: "Direct new cash to underweight assets only — no selling.",
};

function renderRebalanceSetup(alloc, keepValues = false) {
  const assets = alloc.map((a) => a.asset);
  // Preserve anything already typed (e.g. when toggling the cost-basis column).
  const prevV = keepValues ? assets.map((_, i) => $(`[data-reb-value="${i}"]`)?.value || "") : [];
  const prevB = keepValues ? assets.map((_, i) => $(`[data-reb-basis="${i}"]`)?.value || "") : [];
  state.rebalAssets = assets;
  const useBasis = $("#rebalUseBasis").checked;
  const val = (i) => (keepValues && prevV[i] ? ` value="${prevV[i]}"` : "");
  const bas = (i) => (keepValues && prevB[i] ? ` value="${prevB[i]}"` : "");
  $("#rebalHoldings").innerHTML =
    `<tr><th>Asset</th><th>Current value</th>${useBasis ? "<th>Cost basis (what you paid)</th>" : ""}</tr>` +
    assets.map((a, i) => `<tr><td>${esc(a)}</td>
      <td><input type="number" min="0" step="any" data-reb-value="${i}" placeholder="0"${val(i)} /></td>
      ${useBasis ? `<td><input type="number" min="0" step="any" data-reb-basis="${i}" placeholder="0"${bas(i)} /></td>` : ""}
    </tr>`).join("");
  if (!keepValues) $("#rebalOutput").hidden = true;   // a fresh target invalidates old trades
  showRebalError(null);
}

function showRebalError(msg) {
  const el = $("#rebalError");
  el.hidden = !msg;
  el.textContent = msg || "";
}

async function computeRebalance() {
  if (!state.last) return;
  const assets = state.rebalAssets || [];
  const values = assets.map((_, i) => Number($(`[data-reb-value="${i}"]`)?.value) || 0);
  if (values.every((v) => v <= 0) && (Number($("#rebalCash").value) || 0) <= 0) {
    return showRebalError("Enter your current holdings (or some new cash) to rebalance.");
  }
  // Target weights, in the same asset order as the holdings form.
  const wByAsset = Object.fromEntries(state.last.data.allocation.map((a) => [a.asset, a.weight]));
  const body = {
    assets,
    target_weights: assets.map((a) => wByAsset[a]),
    current_values: values,
    new_cash: Number($("#rebalCash").value) || 0,
    band: (Number($("#rebalBand").value) || 0) / 100,
  };
  if ($("#rebalUseBasis").checked) {
    body.cost_basis = assets.map((_, i) => Number($(`[data-reb-basis="${i}"]`)?.value) || 0);
  }
  showRebalError(null);
  try {
    const res = await fetch("/api/rebalance", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.last.rebalance = data;
    renderRebalanceResult(data);
  } catch (e) {
    showRebalError(e.message || "Could not compute the trades.");
  }
}

function renderRebalanceResult(d) {
  $("#rebalOutput").hidden = false;
  const money = (x) => (x == null ? "—" : Number(x).toLocaleString(undefined, { maximumFractionDigits: 0 }));
  $("#rebalSummary").textContent =
    `Total to allocate: ${money(d.total_value)} (${money(d.invested_value)} held` +
    (d.new_cash > 0 ? ` + ${money(d.new_cash)} new cash` : "") + `) · no-trade band ${pct(d.band, 1)}`;

  // Current vs target weights (context bar).
  const t = themeColors();
  makeChart("rebalChart", {
    type: "bar",
    data: { labels: d.current.map((c) => c.asset), datasets: [
      { label: "Current", data: d.current.map((c) => (c.weight == null ? 0 : c.weight * 100)), backgroundColor: t.text },
      { label: "Target", data: d.target.map((c) => c.weight * 100), backgroundColor: t.accent },
    ] },
    options: { maintainAspectRatio: false,
      scales: { y: { title: { display: true, text: "Weight (%)" }, suggestedMin: 0 } },
      plugins: { legend: { labels: { boxWidth: 10 } },
        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw.toFixed(1)}%` } } } },
  });

  // Comparison table across the available strategies. The "saves" figure is derived from
  // the same rounded numbers shown, so full − this always matches on screen.
  const fullGain = (d.strategies.find((x) => x.key === "full") || {}).realized_gain;
  const gain = (s) => (s.realized_gain == null ? "—" : money(s.realized_gain));
  const saves = (s) => {
    if (s.key === "full" || s.realized_gain == null || fullGain == null) return "";
    const save = Math.round(fullGain) - Math.round(s.realized_gain);
    return save > 0 ? ` <span class="up">(saves ${money(save)})</span>` : "";
  };
  $("#rebalCompare").innerHTML =
    `<tr><th>Strategy</th><th title="Number of assets traded">Trades</th>
      <th title="Value sold">Sold</th><th title="Total traded / total value">Turnover</th>
      <th title="Estimated realised capital gain (average cost)">Realised gain</th>
      <th title="Largest gap from target after the trades">Residual drift</th></tr>` +
    d.strategies.map((s) => `<tr><td><b>${esc(s.label)}</b></td>
      <td>${s.n_trades}</td><td>${money(s.sold_value)}</td>
      <td>${s.turnover_pct == null ? "—" : pct(s.turnover_pct, 1)}</td>
      <td>${gain(s)}${saves(s)}</td>
      <td>${pct(s.max_residual_drift, 1)}</td></tr>`).join("");

  // Strategy switcher → which strategy's trade list is shown.
  $("#rebalStrategyTabs").innerHTML = d.strategies.map((s, i) =>
    `<button data-strat="${s.key}" aria-selected="${i === 0}" title="${esc(STRATEGY_INFO[s.key] || "")}">${esc(s.label)}</button>`).join("");
  $$("#rebalStrategyTabs button").forEach((b) => (b.onclick = () => showRebalStrategy(d, b.dataset.strat)));
  showRebalStrategy(d, d.strategies[0].key);

  $("#rebalNotes").textContent = (d.notes || []).join(" ");
}

function showRebalStrategy(d, key) {
  const s = d.strategies.find((x) => x.key === key) || d.strategies[0];
  $$("#rebalStrategyTabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.strat === s.key));
  const money = (x) => Number(x).toLocaleString(undefined, { maximumFractionDigits: 0 });
  const cls = { buy: "trade-buy", sell: "trade-sell", hold: "trade-hold" };
  const verb = { buy: "Buy", sell: "Sell", hold: "Hold" };
  const rows = s.trades.map((tr) => `<tr class="${cls[tr.action]}">
    <td>${esc(tr.asset)}</td>
    <td>${verb[tr.action]}</td>
    <td>${tr.action === "hold" ? "—" : money(tr.amount)}</td>
    <td>${tr.from_weight == null ? "—" : pct(tr.from_weight, 1)} → ${tr.to_weight == null ? "—" : pct(tr.to_weight, 1)}</td>
  </tr>`).join("");
  $("#rebalTrades").innerHTML =
    `<tr><th>Asset</th><th>Action</th><th>Amount</th><th>Weight (from → to)</th></tr>` + rows;
}

// Forward projection: a hypothetical block-bootstrap simulation of the optimised portfolio,
// shown strictly as a RANGE (percentile fan) — never a point forecast. Lazy: fetched only
// when the Projection tab is opened, and recomputed when the horizon changes. Not advice.
async function loadProjection() {
  if (!state.last) return;
  const horizon = Number($("#projHorizon").value) || 1;
  $("#projSummary").textContent = "Simulating…";
  $("#projNotes").textContent = "";
  try {
    const body = { ...state.last.request, horizon_years: horizon, interval: 0.8 };
    const res = await fetch("/api/project", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.last.projection = data;
    renderProjection(data);
  } catch (e) {
    $("#projSummary").textContent = "";
    $("#projNotes").textContent = e.message || "Could not run the projection.";
  }
}

function renderProjection(d) {
  if (!d.bands || !d.bands.p50) {
    $("#projSummary").textContent = "";
    $("#projNotes").textContent = (d.notes || []).join(" ") || "Not enough history to project.";
    charts["projChart"]?.destroy();
    return;
  }
  const t = themeColors();
  const labels = d.months.map((m) => (m === 0 ? "Now" : `${m}m`));
  // Nested bands via Chart.js fill-to-target: p95→p5 (outer, light), p75→p25 (inner), median on top.
  makeChart("projChart", {
    type: "line",
    data: { labels, datasets: [
      { label: "", data: d.bands.p5, borderColor: "transparent", pointRadius: 0, fill: false },
      { label: "90% range (5–95%)", data: d.bands.p95, borderColor: "transparent",
        backgroundColor: "rgb(36 86 214 / 0.14)", pointRadius: 0, fill: { target: 0 } },
      { label: "", data: d.bands.p25, borderColor: "transparent", pointRadius: 0, fill: false },
      { label: "Middle 50% (25–75%)", data: d.bands.p75, borderColor: "transparent",
        backgroundColor: "rgb(36 86 214 / 0.28)", pointRadius: 0, fill: { target: 2 } },
      { label: "Median path", data: d.bands.p50, borderColor: t.accent, borderWidth: 2, pointRadius: 0, fill: false },
    ] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { x: { ticks: { maxTicksLimit: 8 } },
        y: { title: { display: true, text: "Hypothetical value (start = 100)" } } },
      plugins: { legend: { labels: { boxWidth: 10, filter: (i) => i.text } },
        tooltip: { callbacks: { label: (c) => (c.dataset.label ? `${c.dataset.label}: ${c.raw == null ? "—" : c.raw.toFixed(1)}` : null) } } } },
  });

  const term = d.terminal, hz = d.horizon_years === 1 ? "1-year" : `${d.horizon_years}-year`;
  $("#projSummary").innerHTML =
    `Starting from <b>100</b> today, the middle <b>${Math.round(d.interval * 100)}%</b> of simulated ${hz} ` +
    `outcomes ranged from <b>${term.lo}</b> to <b>${term.hi}</b> (median <b>${term.median}</b>).`;
  $("#projNotes").textContent = (d.notes || []).join(" ");
}

// ------------------------------------------------------------------ downloads

function downloadFile(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

function downloadResults() {
  if (!state.last) return;
  const { data: d, request: r } = state.last;
  const lines = [
    "# WiseFolio - hypothetical output for educational use only. Not investment advice.",
    `# Objective: ${OBJ_LABEL[r.objective]}; period ${d.period.start} to ${d.period.end}; risk-free ${pct(r.risk_free, 2)}`,
    "asset,weight,risk_contribution",
    ...d.allocation.map((a) => `${csvCell(a.asset)},${a.weight},${a.risk_contribution}`),
    "",
    "metric,portfolio,equal_weight",
    ...Object.keys(d.metrics).map((k) => `${k},${d.metrics[k]},${d.baseline_metrics[k]}`),
  ];
  const cr = d.correlation_regime;
  if (cr && cr.avg_normal != null && cr.avg_stress != null) {
    lines.push(
      "",
      "correlation_regime,value",
      `avg_correlation_normal,${cr.avg_normal}`,
      `avg_correlation_worst_drawdowns,${cr.avg_stress}`,
    );
  }
  const st = state.last.stress;
  if (st && st.episodes && st.episodes.some((e) => e.market.available || e.portfolio.available)) {
    lines.push("", "stress_test,type,window,market_drawdown,portfolio_drawdown,equal_weight_drawdown");
    st.episodes.forEach((e) => {
      const md = e.market.available ? e.market.max_drawdown : "";
      const pd = e.portfolio.available ? e.portfolio.portfolio.max_drawdown : "";
      const ew = e.portfolio.available ? e.portfolio.equal_weight.max_drawdown : "";
      lines.push(`${csvCell(e.label)},${csvCell(e.kind_label || "")},${e.start} to ${e.end},${md},${pd},${ew}`);
    });
  }
  const rb = state.last.rebalance;
  if (rb && rb.strategies) {
    lines.push("", "rebalance_strategy,trades,sold_value,turnover_pct,realized_gain,max_residual_drift");
    rb.strategies.forEach((s) => lines.push(
      `${csvCell(s.label)},${s.n_trades},${s.sold_value},${s.turnover_pct},${s.realized_gain ?? ""},${s.max_residual_drift}`));
  }
  const pj = state.last.projection;
  if (pj && pj.terminal && pj.terminal.median != null) {
    const iv = Math.round(pj.interval * 100);
    lines.push("", `projection_${pj.horizon_years}yr (hypothetical simulation; start=100),value`,
      `median,${pj.terminal.median}`,
      `interval_${iv}pct_low,${pj.terminal.lo}`,
      `interval_${iv}pct_high,${pj.terminal.hi}`);
  }
  downloadFile("portfolio-analysis.csv", lines.join("\n"));
}

// Export the analysis as a PDF (header, key metrics, allocation, and the primary charts).
// Uses jsPDF (loaded from CDN). The rebalance/stress/projection detail stays in the CSV.
async function downloadPdf() {
  if (!state.last) return;
  const lib = window.jspdf;
  if (!lib || !lib.jsPDF) return showError("The PDF library didn't load — check your connection and try again.");
  // The primary-analysis charts can be sized 0×0 while their tab is hidden; show them and give
  // Chart.js a couple of frames to lay them out, so we snapshot real pixels rather than blanks.
  selectView("analysis"); selectResultTab("primary");
  await new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
  const { data: d, request: r } = state.last;
  const doc = new lib.jsPDF({ unit: "pt", format: "a4" });
  const W = doc.internal.pageSize.getWidth(), H = doc.internal.pageSize.getHeight();
  const M = 42, colR = W - M;
  const INK = [20, 24, 15], MUT = [92, 99, 83], LIME = [195, 240, 75], RULE = [222, 228, 209];
  let y = M;

  const space = (need) => { if (y + need > H - 46) { doc.addPage(); y = M; } };
  const h2 = (t) => { space(34); doc.setFont("helvetica", "bold"); doc.setFontSize(13); doc.setTextColor(...INK);
    doc.text(t, M, y); y += 6; doc.setDrawColor(...LIME); doc.setLineWidth(2); doc.line(M, y, M + 40, y); y += 16; };

  // header
  doc.setFont("helvetica", "bold"); doc.setFontSize(21); doc.setTextColor(...INK); doc.text("WiseFolio", M, y);
  doc.setFontSize(12); doc.setTextColor(...MUT); doc.text("portfolio analysis", M + 98, y);
  y += 8; doc.setDrawColor(...LIME); doc.setLineWidth(3); doc.line(M, y, M + 86, y); y += 20;
  doc.setFont("helvetica", "normal"); doc.setFontSize(9.5); doc.setTextColor(...MUT);
  doc.text(`${OBJ_LABEL[r.objective]}  ·  ${d.period.start} to ${d.period.end}  ·  ${d.period.observations} observations  ·  generated ${new Date().toISOString().slice(0, 10)}`, M, y);
  y += 14; doc.setFontSize(8.5);
  doc.text("Hypothetical, for education only - not investment, tax or legal advice, and not a recommendation.", M, y);
  y += 22;

  // key metrics
  h2("Key metrics");
  const metrics = [
    ["Expected return (hist. avg)", "expected_return", pct],
    ["Volatility (annual)", "volatility", pct],
    ["Sharpe ratio", "sharpe", (x) => x.toFixed(2)],
    ["Historical CAGR", "cagr", pct],
    ["Max drawdown", "max_drawdown", pct],
    ["1-period VaR 95%", "var_95", (x) => pct(x, 2)],
  ];
  const isBase = r.objective === "equal_weight";
  doc.setFontSize(10); doc.setFont("helvetica", "bold"); doc.setTextColor(...MUT);
  doc.text("Metric", M, y); doc.text("Portfolio", colR - 120, y, { align: "right" });
  if (!isBase) doc.text("Equal weight", colR, y, { align: "right" });
  y += 5; doc.setDrawColor(...RULE); doc.setLineWidth(0.5); doc.line(M, y, colR, y); y += 15;
  doc.setFont("helvetica", "normal");
  metrics.forEach(([label, key, fmt]) => {
    space(18);
    doc.setTextColor(...INK); doc.text(label, M, y); doc.text(String(fmt(d.metrics[key])), colR - 120, y, { align: "right" });
    if (!isBase) { doc.setTextColor(...MUT); doc.text(String(fmt(d.baseline_metrics[key])), colR, y, { align: "right" }); }
    y += 16;
  });
  y += 10;

  // allocation
  h2("Allocation");
  doc.setFontSize(10); doc.setFont("helvetica", "bold"); doc.setTextColor(...MUT);
  doc.text("Asset", M, y); doc.text("Weight", colR - 120, y, { align: "right" }); doc.text("Risk share", colR, y, { align: "right" });
  y += 5; doc.setDrawColor(...RULE); doc.line(M, y, colR, y); y += 15; doc.setFont("helvetica", "normal");
  d.allocation.forEach((a) => {
    space(18);
    doc.setTextColor(...INK); doc.text(String(a.asset), M, y); doc.text(pct(a.weight), colR - 120, y, { align: "right" });
    doc.setTextColor(...MUT); doc.text(pct(a.risk_contribution), colR, y, { align: "right" });
    y += 16;
  });
  y += 12;

  // Primary charts, snapshotted to images. We composite each (transparent) chart canvas onto a
  // solid white canvas first — otherwise transparency and theme colours print unreliably — and
  // keep the true aspect ratio so nothing is stretched.
  const addChart = (id, title) => {
    const chart = charts[id];
    const cnv = chart && chart.canvas;
    if (!cnv || !cnv.width || !cnv.height) return;   // skip a chart that isn't laid out
    const aspect = cnv.width / cnv.height;           // width / height
    const maxW = W - 2 * M, maxH = 250;
    let w = maxW, h = w / aspect;
    if (h > maxH) { h = maxH; w = h * aspect; }
    const x = M + (maxW - w) / 2;                     // centre it
    space(h + 32);
    doc.setFont("helvetica", "bold"); doc.setFontSize(11); doc.setTextColor(...INK); doc.text(title, M, y); y += 12;
    try {
      const off = document.createElement("canvas");
      off.width = cnv.width; off.height = cnv.height;
      const ctx = off.getContext("2d");
      ctx.fillStyle = "#ffffff"; ctx.fillRect(0, 0, off.width, off.height);
      ctx.drawImage(cnv, 0, 0);
      doc.addImage(off.toDataURL("image/png"), "PNG", x, y, w, h);
    } catch (e) { /* skip an un-serialisable chart */ }
    y += h + 22;
  };
  addChart("allocChart", "Allocation");
  addChart("frontierChart", "Efficient frontier");
  addChart("growthChart", "Historical growth of 1 (hypothetical)");

  // footer on every page
  const pages = doc.getNumberOfPages();
  for (let i = 1; i <= pages; i++) {
    doc.setPage(i); doc.setFontSize(8); doc.setTextColor(...MUT);
    doc.text("WiseFolio · hypothetical & educational · not advice · past performance does not indicate future results", M, H - 24);
    doc.text(`${i} / ${pages}`, colR, H - 24, { align: "right" });
  }
  doc.save("wisefolio-analysis.pdf");
}

function downloadTemplate() {
  downloadFile("price-template.csv",
    "date,ASSET_A,ASSET_B,ASSET_C\n2024-01-01,100,50,20\n2024-01-02,101.2,49.8,20.1\n2024-01-03,100.7,50.3,20.4\n");
}

// Quote CSV cells and neutralise spreadsheet formula injection (=, +, -, @).
const csvCell = (s) => {
  s = /^[=+\-@]/.test(s) ? "'" + s : s;
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

init();
