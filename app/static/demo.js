"use strict";

// WiseFolio — Demo mini-tool. A zero-setup tour of both engines on preloaded data: an equity
// portfolio demo (the optimizer on synthetic assets) and a bond demo (duration/convexity on a
// government-bond ladder). All hypothetical and for education only — no advice, no security picks.

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const pct = (x, d = 1) => `${(x * 100).toFixed(d)}%`;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const charts = {};
const state = { tab: "portfolio", objective: "max_sharpe", equity: null, bond: null };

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

function formatError(detail) {
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`).join("; ");
  return detail || "Request failed.";
}

function palette(n) {
  return Array.from({ length: n }, (_, i) => `hsl(${(220 + i * 137.5) % 360} 62% 55%)`);
}

async function initConsent() {
  const KEY = "ack";
  let version = "1";
  try { version = (await fetch("/api/config").then((r) => r.json())).disclaimer_version; } catch { /* offline */ }
  let ack = null;
  try { ack = JSON.parse(localStorage.getItem(KEY)); } catch { /* storage blocked */ }
  if (ack === version) return;
  const dlg = $("#welcome");
  if (!dlg) return;
  dlg.addEventListener("cancel", (e) => e.preventDefault());
  $("#welcomeBtn").onclick = () => { try { localStorage.setItem(KEY, JSON.stringify(version)); } catch { /* */ } dlg.close(); };
  dlg.showModal();
}

// ------------------------------------------------------------------ equity demo

const OBJ_LABEL = {
  max_sharpe: "Best risk-adjusted return", min_volatility: "Lowest volatility",
  risk_parity: "Balanced risk", equal_weight: "Equal weight",
};

async function loadEquityDemo() {
  $("#eqStatus").textContent = "Optimising the demo portfolio…";
  try {
    const res = await fetch("/api/optimize", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: "demo", objective: state.objective, max_weight: 0.4 }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(formatError(d.detail));
    state.equity = d;
    renderEquityDemo(d);
  } catch (e) {
    $("#eqStatus").textContent = e.message || "Could not run the demo.";
  }
}

function renderEquityDemo(d) {
  $("#eqStatus").textContent =
    `${OBJ_LABEL[state.objective]} · demo data · ${d.period.start} → ${d.period.end}`;
  $("#eqOut").hidden = false;

  const isBase = state.objective === "equal_weight";
  const items = [
    ["Expected return (hist. avg)", "expected_return", true],
    ["Volatility (annual)", "volatility", false],
    ["Sharpe ratio", "sharpe", true, (x) => x.toFixed(2)],
    ["Historical CAGR", "cagr", true],
    ["Max drawdown", "max_drawdown", true],
    ["1-period VaR 95%", "var_95", false, (x) => pct(x, 2)],
  ];
  const m = d.metrics, b = d.baseline_metrics;
  $("#eqKpis").innerHTML = items.map(([label, key, higher, fmt = pct]) => {
    const diff = m[key] - b[key];
    const better = higher ? diff > 1e-9 : diff < -1e-9;
    const worse = higher ? diff < -1e-9 : diff > 1e-9;
    const cls = better ? "up" : worse ? "down" : "";
    const word = diff > 1e-9 ? "higher" : diff < -1e-9 ? "lower" : "same";
    const delta = isBase ? "" :
      `<div class="delta"><span class="${cls}">${word}</span> than equal weight (${fmt(b[key])})</div>`;
    return `<div class="kpi"><div class="label">${label}</div><div class="value">${fmt(m[key])}</div>${delta}</div>`;
  }).join("");

  const shown = d.allocation.filter((a) => a.weight > 0.0005);
  makeChart("eqAllocChart", {
    type: "doughnut",
    data: { labels: shown.map((a) => a.asset),
      datasets: [{ data: shown.map((a) => a.weight * 100), backgroundColor: palette(shown.length), borderWidth: 0 }] },
    options: { maintainAspectRatio: false, cutout: "60%",
      plugins: { legend: { position: "right", labels: { boxWidth: 10 } },
        tooltip: { callbacks: { label: (c) => `${c.label}: ${c.raw.toFixed(1)}%` } } } },
  });
  $("#eqAllocTable").innerHTML =
    `<tr><th>Asset</th><th>Weight</th><th title="Share of total portfolio variance">Risk share</th></tr>` +
    d.allocation.map((a) => `<tr><td>${esc(a.asset)}</td><td>${pct(a.weight)}</td><td>${pct(a.risk_contribution)}</td></tr>`).join("");

  const t = themeColors();
  makeChart("eqGrowthChart", {
    type: "line",
    data: { labels: d.growth.dates, datasets: [
      { label: "Selected portfolio", data: d.growth.portfolio, borderColor: t.accent, pointRadius: 0, borderWidth: 2 },
      { label: "Equal weight", data: d.growth.equal_weight, borderColor: "#e0a100", pointRadius: 0, borderWidth: 1.5 },
    ] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { x: { ticks: { maxTicksLimit: 8 } } }, plugins: { legend: { labels: { boxWidth: 10 } } } },
  });
}

// ------------------------------------------------------------------ bond demo

const DEMO_BONDS = [
  { label: "GS 2y", coupon_rate: 0.065, maturity_years: 2, freq: 2, ytm: 0.068, quantity: 100, face: 100 },
  { label: "GS 5y", coupon_rate: 0.070, maturity_years: 5, freq: 2, ytm: 0.071, quantity: 100, face: 100 },
  { label: "GS 10y", coupon_rate: 0.072, maturity_years: 10, freq: 2, ytm: 0.073, quantity: 100, face: 100 },
  { label: "GS 15y", coupon_rate: 0.073, maturity_years: 15, freq: 2, ytm: 0.0735, quantity: 60, face: 100 },
];

async function loadBondDemo() {
  if (state.bond) return;  // computed once
  $("#bondStatus").textContent = "Pricing the demo bonds…";
  try {
    const res = await fetch("/api/bonds", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ bonds: DEMO_BONDS, shift_max_bps: 200 }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(formatError(d.detail));
    state.bond = d;
    renderBondDemo(d);
  } catch (e) {
    $("#bondStatus").textContent = e.message || "Could not run the bond demo.";
  }
}

function renderBondDemo(d) {
  $("#bondStatus").textContent = "A short government-bond ladder (illustrative yields).";
  $("#bdOut").hidden = false;
  const p = d.portfolio;
  const yrs = (x) => (x == null ? "—" : Number(x).toFixed(2));
  const money = (x) => (x == null ? "—" : Number(x).toLocaleString(undefined, { maximumFractionDigits: 0 }));
  const kpis = [
    ["Market value", money(p.market_value)],
    ["Macaulay duration", `${yrs(p.macaulay)} yr`],
    ["Modified duration", `${yrs(p.modified)} yr`],
    ["Convexity", yrs(p.convexity)],
    ["DV01 (per 1bp)", p.dv01 == null ? "—" : Number(p.dv01).toFixed(2)],
  ];
  $("#bdKpis").innerHTML = kpis.map(([l, v]) =>
    `<div class="kpi"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");

  $("#bdTable").innerHTML =
    `<tr><th>Bond</th><th>YTM</th><th>Price</th><th>Macaulay (yr)</th><th>Modified (yr)</th><th title="Years²">Convexity</th><th>Weight</th></tr>` +
    d.bonds.map((b) => `<tr>
      <td>${esc(b.label)}</td><td>${pct(b.ytm, 2)}</td><td>${Number(b.price).toFixed(2)}</td>
      <td>${yrs(b.macaulay)}</td><td>${yrs(b.modified)}</td><td>${yrs(b.convexity)}</td>
      <td>${b.weight == null ? "—" : pct(b.weight, 1)}</td></tr>`).join("");

  const t = themeColors();
  const sc = d.scenario;
  const labels = sc.shift_bps.map((b) => (b > 0 ? `+${b}` : `${b}`));
  const toPct = (arr) => arr.map((v) => (v == null ? null : v * 100));
  makeChart("bdShiftChart", {
    type: "line",
    data: { labels, datasets: [
      { label: "Full reprice", data: toPct(sc.full_reprice), borderColor: t.accent, borderWidth: 2, pointRadius: 0 },
      { label: "Duration + convexity", data: toPct(sc.duration_convexity), borderColor: "#2456d6",
        borderWidth: 1.5, borderDash: [6, 3], pointRadius: 0 },
      { label: "Duration only", data: toPct(sc.duration_only), borderColor: "#e0a100",
        borderWidth: 1.5, borderDash: [2, 3], pointRadius: 0 },
    ] },
    options: { maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
      scales: { x: { title: { display: true, text: "Parallel yield shift (bp)" }, ticks: { maxTicksLimit: 9 } },
                y: { title: { display: true, text: "Hypothetical value change (%)" } } },
      plugins: { legend: { labels: { boxWidth: 10 } },
        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.raw == null ? "—" : c.raw.toFixed(2) + "%"}` } } } },
  });
}

// ------------------------------------------------------------------ tabs + setup

function selectDemoTab(name) {
  state.tab = name;
  $$("[data-demotab]").forEach((b) => b.classList.toggle("active", b.dataset.demotab === name));
  $("#demoPortfolio").hidden = name !== "portfolio";
  $("#demoBond").hidden = name !== "bond";
  if (name === "bond") loadBondDemo();
  requestAnimationFrame(() => Object.values(charts).forEach((c) => { try { c.resize(); } catch { /* no-op */ } }));
}

function setObjective(obj) {
  state.objective = obj;
  $$("[data-obj]").forEach((b) => b.classList.toggle("active", b.dataset.obj === obj));
  loadEquityDemo();
}

function init() {
  initConsent();
  $$("[data-demotab]").forEach((b) => (b.onclick = () => selectDemoTab(b.dataset.demotab)));
  $$("[data-obj]").forEach((b) => (b.onclick = () => setObjective(b.dataset.obj)));
  loadEquityDemo();  // open on the portfolio demo
}

init();
