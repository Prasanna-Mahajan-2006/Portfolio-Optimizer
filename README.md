# Portfolio Optimizer

> **In one sentence:** an educational web tool that takes a price history *you* provide and shows how
> the classic portfolio-maths techniques (the ones taught in finance courses and used by institutions)
> would have split money across those assets — with charts for risk, return and diversification.
>
> **It is *not* investment advice.** It never tells you what to buy, sell or hold, never suggests
> securities, and stores nothing. See [docs/COMPLIANCE.md](docs/COMPLIANCE.md) and the in-app disclaimer.

Built with a FastAPI + NumPy/SciPy backend and a plain HTML/JS frontend (Chart.js loaded from a CDN),
packaged as a single Docker image. No database, no accounts — every request is computed in memory and thrown away.

## The three pages

| URL | What it is |
|-----|------------|
| `/` | **Landing** — what the tool does, plus links to download NSE data yourself. |
| `/how` | **How it works** — a plain-English guide with a glossary of every result. Start here if the finance terms are new to you. |
| `/tool` | **The optimizer** — pick your data, pick a goal, hit run. |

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
- **Outputs:** optimised weights & each asset's risk contribution, expected return / volatility / Sharpe,
  historical CAGR, max drawdown, VaR/CVaR, the efficient frontier, a growth chart vs the equal-weight baseline,
  a correlation heatmap, and a one-click CSV export (with the disclaimer attached).

New to any of these terms? The [`/how`](app/static/how.html) page explains each one in plain language.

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
docker build -t portfolio-optimizer .
docker run -p 8000:8000 portfolio-optimizer
```

Runs as-is on Render, Railway, Fly.io, or Google Cloud Run (they all inject `$PORT`). Health check: `/api/health`.

## Project layout

```
app/optimizer.py   pure maths — estimation, the optimisers, frontier, risk stats (no file/network I/O)
app/data.py        loads/validates data: demo, CSV, NSE parsers, optional yfinance
app/main.py        FastAPI routes; also serves the static frontend in app/static
app/static/        landing.html (/), how.html (/how), index.html (/tool), app.js, styles.css, legal.html
docs/              PLAN.md (roadmap), COMPLIANCE.md (legal design)
tests/             pytest suite
```

> **Why `optimizer.py` has zero I/O:** keeping the maths as pure functions means the same engine can later
> back a CLI, a notebook, or a mobile app without a rewrite — only a new frontend is needed.

## Read next

- **Product plan & roadmap:** [docs/PLAN.md](docs/PLAN.md)
- **Legal / regulatory design** (SEBI, SEC, MiFID, DPDP, GDPR): [docs/COMPLIANCE.md](docs/COMPLIANCE.md)
</content>
</invoke>
