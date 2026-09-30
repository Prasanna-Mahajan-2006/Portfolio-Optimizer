"use strict";

// WiseFolio — Fixed income (bond duration & convexity). A standalone tool: define bonds and see each
// one's price, Macaulay/modified duration, convexity and DV01, the portfolio totals, and a hypothetical
// parallel yield-shift scenario. Descriptive interest-rate sensitivities on instruments the user defines —
// no security suggestions, no ranking, no rate call. Stateless; rows live in memory only.

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];
const pct = (x, d = 1) => `${(x * 100).toFixed(d)}%`;
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const csvCell = (s) => {
  s = /^[=+\-@]/.test(s) ? "'" + s : s;
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

const charts = {};
const state = { bondRows: [], bondMode: "yield", bondData: null, gsec: null };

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

// First-visit acknowledgement, shared with the other pages via the "ack" key + disclaimer version.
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

// ------------------------------------------------------------------ bond entry

const DEMO_BONDS = [
  { label: "GS 2y", coupon: 6.5, maturity: 2, freq: 2, yield: 6.8, price: "", quantity: 100 },
  { label: "GS 5y", coupon: 7.0, maturity: 5, freq: 2, yield: 7.1, price: "", quantity: 100 },
  { label: "GS 10y", coupon: 7.2, maturity: 10, freq: 2, yield: 7.3, price: "", quantity: 100 },
  { label: "GS 15y", coupon: 7.3, maturity: 15, freq: 2, yield: 7.35, price: "", quantity: 60 },
];
const FREQ_OPTS = [[2, "Semi-annual"], [1, "Annual"], [4, "Quarterly"], [12, "Monthly"]];

function renderBondTable() {
  const mode = state.bondMode;
  const priceHead = mode === "price" ? "Price" : "Yield % (YTM)";
  const head = `<tr><th>Bond</th><th>Coupon %</th><th>Maturity (yrs)</th><th>Freq</th>
    <th>${priceHead}</th><th>Quantity</th><th></th></tr>`;
  const rows = state.bondRows.map((b, i) => {
    const freqSel = `<select data-bond="${i}" data-field="freq">` +
      FREQ_OPTS.map(([v, l]) => `<option value="${v}"${Number(b.freq) === v ? " selected" : ""}>${l}</option>`).join("") +
      `</select>`;
    const priceCell = mode === "price"
      ? `<input type="number" min="0" step="any" data-bond="${i}" data-field="price" value="${b.price ?? ""}" placeholder="100" />`
      : `<input type="number" step="any" data-bond="${i}" data-field="yield" value="${b.yield ?? ""}" placeholder="7.0" />`;
    return `<tr>
      <td><input type="text" data-bond="${i}" data-field="label" value="${esc(b.label ?? "")}" placeholder="Bond ${i + 1}" /></td>
      <td><input type="number" min="0" step="any" data-bond="${i}" data-field="coupon" value="${b.coupon ?? ""}" placeholder="7.0" /></td>
      <td><input type="number" min="0" step="any" data-bond="${i}" data-field="maturity" value="${b.maturity ?? ""}" placeholder="10" /></td>
      <td>${freqSel}</td>
      <td>${priceCell}</td>
      <td><input type="number" min="0" step="any" data-bond="${i}" data-field="quantity" value="${b.quantity ?? ""}" placeholder="100" /></td>
      <td><button type="button" class="bond-del" data-del="${i}" title="Remove bond" aria-label="Remove bond">×</button></td>
    </tr>`;
  }).join("");
  $("#bondTable").innerHTML = head + rows;
  $$("#bondTable .bond-del").forEach((btn) => (btn.onclick = () => removeBond(Number(btn.dataset.del))));
}

function readBondRows() {
  state.bondRows.forEach((b, i) => {
    const get = (f) => $(`[data-bond="${i}"][data-field="${f}"]`);
    ["label", "coupon", "maturity", "freq", "quantity"].forEach((f) => { const el = get(f); if (el) b[f] = el.value; });
    const price = get("price"); if (price) b.price = price.value;
    const yld = get("yield"); if (yld) b.yield = yld.value;
  });
}

function addBond() {
  readBondRows();
  state.bondRows.push({ label: "", coupon: "", maturity: "", freq: 2, yield: "", price: "", quantity: "" });
  renderBondTable();
}

function removeBond(i) {
  readBondRows();
  if (state.bondRows.length > 1) state.bondRows.splice(i, 1);
  renderBondTable();
}

function updateBondModeButtons() {
  $$("[data-bondmode]").forEach((b) => b.classList.toggle("active", b.dataset.bondmode === state.bondMode));
}

function setBondMode(mode) {
  readBondRows();
  state.bondMode = mode;
  updateBondModeButtons();
  renderBondTable();
}

function loadDemoBonds() {
  state.bondRows = DEMO_BONDS.map((b) => ({ ...b }));
  state.bondMode = "yield";
  updateBondModeButtons();
  renderBondTable();
  runBonds();
}

function showBondError(msg) {
  const el = $("#bondError");
  el.hidden = !msg;
  el.textContent = msg || "";
}

// ------------------------------------------------------------------ analysis

async function runBonds() {
  readBondRows();
  const mode = state.bondMode;
  const bonds = [];
  for (const b of state.bondRows) {
    const maturity = Number(b.maturity);
    if (!maturity) continue;  // skip incomplete rows quietly
    const row = {
      label: b.label || "Bond",
      face: 100,
      coupon_rate: (Number(b.coupon) || 0) / 100,
      maturity_years: maturity,
      freq: Number(b.freq) || 2,
      quantity: Number(b.quantity) || 1,
    };
    if (mode === "price") {
      if (b.price === "" || b.price == null) return showBondError("Enter a price for every bond (or switch to Yield).");
      row.price = Number(b.price);
    } else {
      if (b.yield === "" || b.yield == null) return showBondError("Enter a yield for every bond (or switch to Price).");
      row.ytm = Number(b.yield) / 100;
    }
    bonds.push(row);
  }
  if (!bonds.length) return showBondError("Add at least one bond with a maturity.");
  showBondError(null);
  try {
    const body = { bonds, shift_max_bps: Number($("#bondShiftMax").value) || 200 };
    const res = await fetch("/api/bonds", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.bondData = data;
    renderBonds(data);
  } catch (e) {
    showBondError(e.message || "Could not analyze those bonds.");
  }
}

function renderBonds(d) {
  $("#bondOutput").hidden = false;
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
  $("#bondKpis").innerHTML = kpis.map(([l, v]) =>
    `<div class="kpi"><div class="label">${l}</div><div class="value">${v}</div></div>`).join("");

  $("#bondPerTable").innerHTML =
    `<tr><th>Bond</th><th>YTM</th><th>Price</th><th>Macaulay (yr)</th><th>Modified (yr)</th><th title="Years²">Convexity</th><th>Weight</th></tr>` +
    d.bonds.map((b) => `<tr>
      <td>${esc(b.label)}</td><td>${pct(b.ytm, 2)}</td><td>${Number(b.price).toFixed(2)}</td>
      <td>${yrs(b.macaulay)}</td><td>${yrs(b.modified)}</td><td>${yrs(b.convexity)}</td>
      <td>${b.weight == null ? "—" : pct(b.weight, 1)}</td></tr>`).join("");

  renderBondShiftChart(d.scenario);
}

function renderBondShiftChart(sc) {
  const t = themeColors();
  const labels = sc.shift_bps.map((b) => (b > 0 ? `+${b}` : `${b}`));
  const toPct = (arr) => arr.map((v) => (v == null ? null : v * 100));
  makeChart("bondShiftChart", {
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

// ------------------------------------------------------------------ G-Sec feed (gated) + export

// The India G-Sec yield feed is a LOCAL/GATED convenience (off by default). When the server has it
// enabled, expose a "Use G-Sec curve" button that pre-fills each bond's yield from the nearest tenor.
async function initGsec() {
  try {
    const d = await fetch("/api/gsec-curve").then((r) => r.json());
    if (d && d.enabled && d.tenors) { state.gsec = d; $("#bondGsec").hidden = false; }
  } catch { /* feed off or unreachable — leave the button hidden */ }
}

function applyGsec() {
  if (!state.gsec) return;
  readBondRows();
  const tenors = Object.entries(state.gsec.tenors).map(([k, v]) => [Number(k), Number(v)]);
  state.bondRows.forEach((b) => {
    const mat = Number(b.maturity);
    if (!mat || !tenors.length) return;
    let best = null, bd = Infinity;
    for (const [ty, y] of tenors) { const dd = Math.abs(ty - mat); if (dd < bd) { bd = dd; best = y; } }
    if (best != null) b.yield = (best * 100).toFixed(3);
  });
  state.bondMode = "yield";
  updateBondModeButtons();
  renderBondTable();
  runBonds();
}

function downloadFile(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

// Import bond terms from a CSV (e.g. an NSE debt-segment export the user downloads). The server
// reshapes it into table rows — pure data-shaping, the user owns the file's rights (same model as
// the portfolio tool's uploads). No advice, no security picks.
function readBondFile(file) {
  if (!file) return;
  if (file.size > 2_000_000) return showBondError("That file is larger than 2 MB.");
  const r = new FileReader();
  r.onload = () => importBondCsv(r.result, file.name);
  r.readAsText(file);
}

async function importBondCsv(text, name) {
  showBondError(null);
  try {
    const res = await fetch("/api/bonds/parse", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ csv_text: text }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(formatError(data.detail));
    state.bondRows = data.bonds.map((b) => ({ ...b }));
    state.bondMode = data.mode || "yield";
    updateBondModeButtons();
    renderBondTable();
    $("#bondDropText").innerHTML = `✓ ${esc(name)} — ${data.bonds.length} bond(s) loaded. Click to replace.`;
    if (data.warnings && data.warnings.length) showBondError(data.warnings.join(" "));
    runBonds();
  } catch (e) {
    showBondError(e.message || "Could not read that bond file.");
  }
}

function setupBondUpload() {
  const drop = $("#bondDrop");
  if (!drop) return;
  $("#bondFile").onchange = (e) => readBondFile(e.target.files[0]);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); readBondFile(e.dataTransfer.files[0]); };
  $("#bondTemplate").onclick = (e) => {
    e.preventDefault();
    downloadFile("bond-template.csv",
      "name,coupon,maturity_date,freq,ytm,quantity\n" +
      "GS 7.10 2034,7.10,15-Aug-2034,2,7.25,100\n" +
      "GS 6.79 2029,6.79,07-Oct-2029,2,6.95,100\n" +
      "GS 7.30 2053,7.30,19-Jun-2053,2,7.40,50\n");
  };
}

function downloadBondsCsv() {
  const d = state.bondData;
  if (!d || !d.portfolio) return;
  const p = d.portfolio;
  const lines = [
    "# WiseFolio fixed income - hypothetical sensitivities for education only. Not investment advice.",
    "# Duration/convexity assume a single parallel yield move; they ignore credit, liquidity and options.",
    "bond,ytm,price,macaulay_years,modified_years,convexity_years2,weight",
    ...d.bonds.map((b) => `${csvCell(b.label)},${b.ytm},${b.price},${b.macaulay},${b.modified},${b.convexity},${b.weight}`),
    "",
    "portfolio,value",
    `market_value,${p.market_value}`,
    `macaulay_years,${p.macaulay}`,
    `modified_years,${p.modified}`,
    `convexity_years2,${p.convexity}`,
    `dv01_per_1bp,${p.dv01}`,
  ];
  downloadFile("wisefolio-fixed-income.csv", lines.join("\n"));
}

// ------------------------------------------------------------------ setup

function init() {
  initConsent();
  state.bondRows = DEMO_BONDS.map((b) => ({ ...b }));
  state.bondMode = "yield";
  updateBondModeButtons();
  renderBondTable();
  $("#bondAdd").onclick = addBond;
  $("#bondRun").onclick = runBonds;
  $("#bondDemo").onclick = loadDemoBonds;
  $("#bondGsec").onclick = applyGsec;
  $("#bondDownload").onclick = downloadBondsCsv;
  $("#bondShiftMax").onchange = () => { if (state.bondData) runBonds(); };
  $$("[data-bondmode]").forEach((b) => (b.onclick = () => setBondMode(b.dataset.bondmode)));
  setupBondUpload();
  initGsec();
  runBonds();  // analyze the demo bonds so the page opens with a live example
}

init();
