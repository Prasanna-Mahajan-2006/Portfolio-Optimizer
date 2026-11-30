# WiseFolio

> **In one sentence:** an educational web tool that takes a price history *you* provide and shows how
> the classic portfolio-maths techniques (the ones taught in finance courses and used by institutions)
> would have split money across those assets — with charts for risk, return and diversification.
>
> **It is *not* investment advice.** It never tells you what to buy, sell or hold, never suggests
> securities, and stores nothing. See [docs/COMPLIANCE.md](docs/COMPLIANCE.md) and the in-app disclaimer.

Built with a FastAPI + NumPy/SciPy backend and a plain HTML/JS frontend (Chart.js and jsPDF loaded from a CDN,
Space Grotesk / Space Mono from Google Fonts, with system-font fallbacks), packaged as a single Docker image.
No database, no accounts — every request is computed in memory and thrown away.

## The pages

| URL | What it is |
|-----|------------|
| `/` | **Landing** — what the tools do, with a three-tool launcher (Demo · Optimize Portfolio · Optimize Bonds). |
| `/demo` | **Demo mini-tool** — try both engines on preloaded data: an equity portfolio demo and a bond demo. |
| `/how` | **How it works** — a plain-English guide to the idea and how to use it. Start here if the finance terms are new to you. |
| `/results` | **Results Guide** — a field guide to every result tab and metric the tool produces. |
| `/tool` | **The optimizer** — pick your data, pick a goal, hit run. |
| `/bonds` | **Fixed income** — a separate bond calculator: duration, convexity, DV01 and a yield-shift scenario. |

## Where the price data comes from

You bring the data — the tool never fetches live prices. Four ways to feed it in, shown as tabs inside the tool:

- **Demo** — built-in synthetic data so you can try everything in one click, no download needed.
- **Security-wise** — NSE's per-stock price archive (one CSV per stock). The tool joins them on date for you.
- **Bhavcopy** — NSE's daily all-stocks files. Drop the daily files **or a whole monthly archive `.zip`**
  (the tool unzips it for you, even a zip-of-zips), type the symbols you want, and it stacks the days into a history.
  Handles both the current **UDiFF** format and the older **legacy** layout.
- **CSV** — your own file in the simple format below.

> **Note:** the "combine NSE files" step is pure data-shaping — it just reformats what you downloaded into the
> table the optimizer needs (`/api/prepare`). It makes no recommendations and picks no stocks.

## What you get back

- **Objectives:** max Sharpe · min volatility · risk parity · equal weight (a simple 1/N baseline to compare against)
- The optimizer has two top-level views: **Analysis** and **Rebalance** (rebalance needs your current holdings, so
  it's its own tab, reachable from the results header — it works from the target the analysis just produced).
- **Fixed income is a separate tool** at [`/bonds`](app/static/bonds.html) — a standalone bond analyzer (duration,
  convexity, DV01 and a hypothetical yield-shift), reachable from the header. It doesn't touch the equity engine.
- **Analysis results are grouped into sub-tabs** so you're not scrolling forever:
  - **Primary analysis** — optimised weights & each asset's risk contribution, expected return / volatility /
    Sharpe, historical CAGR, max drawdown, VaR/CVaR, the efficient frontier, and a growth chart vs equal weight.
  - **Diversification** — a correlation heatmap plus a *correlation-regime diagnostic* (rolling average
    correlation with drawdowns, and a normal-vs-crisis comparison — because correlations spike in a crash).
  - **Stress tests** — see below (replays your uploaded history through 8 past crashes and rate shocks).
  - **Projection** — a *range* of possible future outcomes (default 1 year, adjustable up to 3), drawn by resampling
    your own return history (a block-bootstrap simulation). Shown as a percentile fan (5–95% / 25–75% bands + median),
    **never a single number** — it's a hypothetical simulation, **not a prediction or performance claim**.
- **Rebalance** (its own tab) — enter what you currently hold and the tool computes the trades to reach the optimised
  target, comparing the *fewest-trades* path (a no-trade band), the *least-realised-gain* path (when you add cost
  basis), and an *add-cash-only* path (no selling). It's arithmetic toward the target you chose — not a recommendation,
  and any realised-gain figure is an illustrative average-cost estimate, **not tax advice**.
- **Fixed income** (its own tool at `/bonds`) — a standalone bond calculator. Enter bonds (coupon, maturity, frequency, and a
  yield or price) and it computes each bond's price, **Macaulay/modified duration**, **convexity** and **DV01**,
  the market-value-weighted portfolio aggregates, and a hypothetical **parallel yield-shift** scenario drawn three
  ways (duration-only, duration + convexity, and a full reprice). These are descriptive interest-rate
  *sensitivities* on instruments you define — **not** a security suggestion, a valuation, or a forecast of rates.
  Enter bonds by hand or **import a bond-terms CSV** (e.g. an NSE debt-segment export). Yields are **user-entered**
  by default; an India G-Sec feed exists but is gated off (see Deploy).
- One-click export to **CSV or PDF**, with the disclaimer attached.
- **Share link** — copies a link that re-opens the same analysis settings. The settings live in the URL fragment
  (after `#`), which never reaches the server. A Demo link re-runs the same analysis; a link made from your own data
  carries the settings and asset names only, never the prices or holdings.

New to any of these terms? The [`/how`](app/static/how.html) page explains each one in plain language.

## Named historical stress tests (crashes & rate shocks, 2008 to 2025)

The **Stress tests** tab replays your optimised mix through eight real episodes, showing the actual drawdown
depth, worst single day and price path, versus an equal-weight split and the **NIFTY 50** index:

- **Market crashes:** 2008 GFC · 2011 Eurozone debt crisis · 2015–16 China slowdown · March 2020 COVID crash ·
  2024–25 correction.
- **Rate shocks** (periods when bond yields jumped): 2013 taper tantrum · 2018 yield spike & IL&FS · 2022 rate hikes.

Filter by type, compare every episode in one summary table, and open a chart for each window your data covers.
These are historical replays, not forecasts of rates or markets.

**It runs on the data you provide.** The portfolio replay reuses the price history you already uploaded (no
re-entry), and you can drop in a **NIFTY 50** history CSV (from [niftyindices.com](https://www.niftyindices.com/reports/historical-data))
to overlay the market. Only the crash windows your history actually covers will show a line — a typical short
upload won't reach 2008, but NSE's Security-wise archive can. Rights to any data you upload are yours (see `/legal`).

**Optional local reference library (for a preloaded install).** Instead of uploading, you can preload real
NSE/Nifty history into a **gitignored** `app/reference/` folder (`nifty/` + `stocks/`, see
[app/reference/README.md](app/reference/README.md)) and enable it with `ENABLE_STRESS_REFERENCE=1` or the marker
file `app/reference/.enabled`. It is **off by default** (the server prints its state on startup) and the data is
never committed. Displaying exchange data publicly is a licensing question — keep the reference disabled on any
public site unless that's cleared (see [docs/COMPLIANCE.md](docs/COMPLIANCE.md) §4); user-uploaded data sidesteps
this because the rights are the user's.

## Run it locally (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
.\.venv\Scripts\python -m uvicorn app.main:app --reload
```

Then open **http://localhost:8000** — that's the landing page. The optimizer itself is at `/tool`,
and auto-generated API docs are at `/api/docs`.

Run the test suite with:

```powershell
.\.venv\Scripts\python -m pytest
```

> **Note on live prices:** the in-app "Tickers" (live download) option was deliberately removed — publicly
> redistributing live market data needs a licensed data provider (a lawyer-review item, see the compliance
> doc). The old `data.fetch_yahoo` helper still exists for *personal, local* experiments only and is no longer
> wired into the UI or API. To try it locally at your own responsibility:

```powershell
.\.venv\Scripts\pip install yfinance
$env:ENABLE_YFINANCE = "1"; .\.venv\Scripts\python -m uvicorn app.main:app --reload
```

## CSV format

If you're supplying your own file, this is all it needs — a `date` column, then one column of closing prices per asset:

```
date,ASSET_A,ASSET_B,ASSET_C
2024-01-01,100,50,20
2024-01-02,101.2,49.8,20.1
```

Use adjusted close prices. Any frequency works (daily / weekly / monthly is auto-detected). Limits: **2–30 assets, ≥30 rows.**

## Deploy

One Docker image serves both the API and the website:

```bash
docker build -t wisefolio .
docker run -p 8000:8000 wisefolio
```

Runs as-is on **Render, Railway, Fly.io, or Google Cloud Run** (they all inject `$PORT`). Health check: `/api/health`.

**Recommended: Render (free).** A [`render.yaml`](render.yaml) blueprint is included, so:

1. Push the repo to GitHub (done).
2. In Render: **New + → Blueprint**, pick this repo, and **Apply**. It reads `render.yaml`, builds the
   `Dockerfile`, and deploys a free web service with the health check wired up.
   (Or **New + → Web Service → Docker**, and set the health check to `/api/health` manually.)
3. Leave `ENABLE_STRESS_REFERENCE` / `ENABLE_YFINANCE` / `ENABLE_GSEC_FEED` **unset/`0`** (keeps the
   licensing-sensitive stress replay, yfinance and the G-Sec yield feed off). The fixed-income view works fully on
   user-entered yields; the G-Sec feed is a local/gated convenience only. No other env vars are needed.

> The **free** instance sleeps after ~15 min idle and cold-starts on the next request (a few seconds, because
> SciPy). A paid Starter instance removes the sleep. **Not a good fit for Vercel** — the NumPy/Pandas/SciPy stack
> is at Vercel's 250 MB serverless limit, and its 4.5 MB request-body cap would break large Bhavcopy-zip uploads.

**Before a public/paid launch** — fill the remaining `[bracketed]` fields in [`app/static/legal.html`](app/static/legal.html)
(contact email, city) and have a qualified lawyer review the disclaimer and copy (see
[docs/COMPLIANCE.md](docs/COMPLIANCE.md) §5).

## Project layout

```
app/optimizer.py   pure maths — estimation, the optimisers, frontier, risk stats (no file/network I/O)
app/bonds.py       pure fixed-income maths — bond pricing, Macaulay/modified duration, convexity, DV01, yield-shift
app/data.py        loads/validates data: demo, CSV, NSE parsers, optional yfinance, gated G-Sec yield feed
app/main.py        FastAPI routes; also serves the static frontend in app/static
app/static/        landing.html (/), how.html (/how), results.html (/results), index.html (/tool) + app.js,
                   bonds.html (/bonds) + bonds.js, demo.html (/demo) + demo.js, styles.css, legal.html
docs/              PLAN.md (roadmap), COMPLIANCE.md (legal design)
tests/             pytest suite
```

> **Why `optimizer.py` has zero I/O:** keeping the maths as pure functions means the same engine can later
> back a CLI, a notebook, or a mobile app without a rewrite — only a new frontend is needed.

## Changelog

Everything below stays on the "educational calculator" side of the line — no security suggestions, no
buy/sell/hold, no return promises (see [docs/COMPLIANCE.md](docs/COMPLIANCE.md)).

### v3.6 — more stress episodes & rate shocks
- **Eight named stress episodes** (was three), 2008 to 2025, each tagged **Market crash** or **Rate shock**: adds
  the 2011 Eurozone debt crisis, the 2013 taper tantrum, the 2015–16 China slowdown, the 2018 yield spike & IL&FS
  shock and the 2024–25 correction; the 2022 drawdown is now filed as a rate shock.
- **Stress tab:** a crash / rate-shock filter, a summary table of every episode (your mix vs equal weight vs NIFTY 50
  drawdown), a one-line note on what happened in each window, and chart cards only for windows your data covers.
- CSV export's stress section now carries each episode's type, window and equal-weight drawdown.

### v3.5 — shareable result links
- **Share link** button on the optimizer's results header. It encodes the last run's inputs (data source,
  objective, lookback, risk-free rate, weight limits, shrinkage, open result tab, projection horizon) in the URL
  fragment, so **nothing is stored server-side** and the fragment is never sent in a request.
- Opening a **Demo** link re-runs the same analysis (after the disclaimer is acknowledged) and opens the shared tab.
  A link made from **uploaded data** restores the settings and lists the assets used (prefilling the Bhavcopy
  symbols); the recipient loads their own copy of the prices. Price data and rebalancing holdings are never put in
  a link.
- Links are validated on open: unknown or out-of-range values fall back to the form's value. Links pasted into an
  already-open `/tool` tab work too.

### v3.4 — Figma-styled guide pages
- **How it works & Results Guide restyled** to the Finance-Portfolio Figma design: a shared aurora/grid backdrop,
  glassmorphism surfaces and mono eyebrows. *How it works* uses a four-step alternating flow with colour-tinted
  glass cards (lime/blue/violet/orange), stat cells, a caution callout and a dark footer; *Results Guide* uses a
  sticky sidebar index + accordion groups, lime mono math pills, and orange "commonly misread" callouts (VaR,
  drawdown, the bootstrap projection).
- **Floating preview cards** now hover around both guide-page heroes (the same "bento" cards as the home hero),
  shown from ≥1080px and hidden below so they never crowd the text.

### v3.3 — three tools + a demo hub
- **Home is now a launcher** for three separate tools, chosen below the hero: **Try the demo** (`/demo`),
  **Optimize Portfolio** (`/tool`) and **Optimize Bonds** (`/bonds`).
- **New Demo mini-tool** (`/demo`, `demo.html` / `demo.js`) — a zero-setup tour of both engines on preloaded data:
  an **equity portfolio demo** (pick an objective, see the optimised mix) and a **bond demo** (a G-Sec-style ladder
  with duration/convexity and a yield-shift). Links out to the full tools.
- **Bond tool: import bonds from a CSV** — the fixed-income tool now accepts an uploaded bond-terms file (e.g. an
  NSE debt-segment export) with a tolerant parser (`data.parse_bond_csv` → `POST /api/bonds/parse`; columns for
  coupon, a maturity date *or* years, frequency, a yield *or* price, and quantity), alongside manual entry. Same
  upload model as the price CSVs — the user owns the file's rights.

### v3.2 — fixed-income analytics (duration & convexity)
- **New *Fixed income* tool** — a **separate** page at `/bonds` (its own `bonds.html` / `bonds.js`), backed by a
  pure module (`app/bonds.py`; `POST /api/bonds`) — kept apart from the equity optimizer. Define bonds
  (coupon, maturity, frequency, and a yield *or* price) and get each one's price, **Macaulay** and **modified
  duration**, **convexity** and **DV01**, market-value-weighted portfolio aggregates, and a hypothetical
  **parallel yield-shift** chart (duration-only vs duration + convexity vs a full reprice). Descriptive rate
  *sensitivities* on instruments you define — no security suggestions, no ranking, no rate call.
- **Public default is user-entered yields.** An optional India **G-Sec yield feed** (`ENABLE_GSEC_FEED`,
  `GSEC_FEED_URL`) can pre-fill a suggested yield, but it is **off by default and local/gated** — public display
  of a vendor's curve is a data-licensing question (see [docs/COMPLIANCE.md](docs/COMPLIANCE.md) §4).

### v3.1 — WiseFolio rebrand & UI refresh
- **Renamed to WiseFolio** and restyled to a finance-forward *lime + ink + sage* look (Space Grotesk / Space Mono),
  with a landing hero whose preview cards (allocation, frontier, growth, correlation) hover around it on desktop
  and stack on mobile. All hero figures are illustrative examples — no return claims.
- **New Results Guide page** (`/results`) — a field guide to every result tab and metric; added to the nav.
- **Rebalance is now its own top-level tab** (it needs your holdings), reachable from the results header and fed by
  the last analysis — no longer a results sub-tab.
- **PDF export** alongside CSV — header, key metrics, allocation and the primary charts, with the disclaimer on
  every page.

### v3 — rebalancing & a look ahead
- **Minimum-trade / tax-aware rebalancing** (*Rebalance* tab). Enter your current holdings and get the trades to
  reach the optimised target, comparing the **fewest-trades** path (a no-trade band), the **least-realised-gain**
  path (a `linprog` solve, when you add cost basis) and an **add-cash-only** path. Pure arithmetic toward a target
  *you* chose; any realised-gain figure is an illustrative average-cost estimate, **not tax advice**.
- **Forward projection** (*Projection* tab). A **range** of hypothetical future outcomes (default 1 year,
  adjustable) from a **block-bootstrap** of your own return history — shown as a percentile fan (5–95% / 25–75%
  bands + median), **never a single number or a forecast**.
- **Stress replay from your own data** (*Stress tests* tab). Replays your optimised mix through the 2008 / March
  2020 / 2022 crashes using the price history you already uploaded (reused, not re-entered), with an optional
  **NIFTY 50** file to overlay the market — only the windows your data covers show a line. Historical and
  hypothetical; rights to uploaded data are yours (`POST /api/stress`).
- **Results split into tabs** (Primary · Diversification · Stress · Rebalance · Projection); on phones the tab
  strip becomes a dropdown. Compliance notes consolidated into one short footer + the full `/legal` page.

### v2 — WiseFolio
- Renamed to **WiseFolio**.
- **Correlation-regime diagnostic** — rolling average correlation vs. drawdowns, plus a normal-vs-crisis
  comparison (diversification tends to fade in a crash).
- **Named historical stress tests** — replay 2008 / March 2020 / 2022 from a **local, gitignored** reference
  library (off by default, licensing-gated); Nifty-first, per-stock replay when history is supplied.

### v1 — MVP
- Four objectives (max Sharpe · min volatility · risk parity · equal weight), KPIs vs a 1/N baseline, allocation,
  efficient frontier, historical growth, correlation heatmap, CSV export.
- NSE data tooling: Security-wise archive + CM Bhavcopy (incl. monthly/nested zips) → combined price table.
- Stateless FastAPI + dependency-free HTML/JS frontend, single Docker image.

## Read next

- **Product plan & roadmap:** [docs/PLAN.md](docs/PLAN.md)
- **Legal / regulatory design** (SEBI, SEC, MiFID, DPDP, GDPR): [docs/COMPLIANCE.md](docs/COMPLIANCE.md)
