# Product Plan — WiseFolio

## 1. Positioning

An **educational analytics tool**: the user brings the list of assets, the tool shows what standard
optimisation methods would have produced on historical data. It never picks securities, profiles the user,
or tells anyone what to buy. That positioning is what keeps it outside investment-advice regulation
(see [COMPLIANCE.md](COMPLIANCE.md)) and it shapes every UX decision below.

## 2. How the user interacts (built)

Goal: **first result in one click, a real result in under a minute.** No sign-up.

**A hub of three tools, plus guide pages.** The header nav is Home / Results Guide / How it works / Fixed income /
Disclaimer; below the landing hero, three buttons launch the tools.
- **`/` — Landing.** What the tools do, a **three-tool launcher** (Try the demo · Optimize Portfolio · Optimize
  Bonds), a feature ticker, NSE data links, and a small-print compliance note at the foot.
- **`/demo` — Demo mini-tool.** A zero-setup tour of both engines on preloaded data — an equity portfolio demo
  (pick an objective) and a bond demo — each linking out to the full tool.
- **`/tool` — Optimizer.** Demo / Security-wise / Bhavcopy / CSV data (the live **Tickers** input was removed).
  Top-level views: **Analysis** and **Rebalance**. CSV **and PDF** export.
- **`/bonds` — Fixed income.** A separate bond calculator (duration/convexity/DV01 + yield-shift); bonds entered
  by hand or imported from a bond-terms CSV.
- **`/how` — How it works** and **`/results` — Results Guide.** Plain-English guide + a field guide to every
  metric, both restyled to the Figma design (aurora/grid, glassmorphism, floating hero cards).
- A first-access disclaimer **popup** shows once per disclaimer version; the acknowledgement is shared across pages.

```
 ┌──────── Inputs (sticky left panel) ────────┐   ┌──────────── Results ─────────────┐
 │ 1 Data [Demo][Security-wise][Bhavcopy][CSV]  │   │ KPI tiles (vs equal-weight)      │
 │ 2 Pick objective (4 plain-English cards)     │ → │ Allocation donut + table         │
 │   ▸ Advanced settings (collapsed)            │   │ Efficient frontier               │
 │ [ Run analysis  Ctrl+Enter ]                 │   │ Historical growth vs baseline    │
 └──────────────────────────────────────────────┘   │ Correlation heatmap · CSV export │
 │ Correlation in downturns (regime) │
                                                    └──────────────────────────────────┘
```

| Step | What the user does | Efficiency choices |
|---|---|---|
| 0. First visit | Ticks one acknowledgement box | Shown once per disclaimer version (stored in the browser) |
| 1. Data | Keep **Demo**, drop **NSE files**, or drop a **CSV** | Demo preselected so "Run" works immediately; NSE files auto-combined server-side; CSV template; drag-and-drop |
| 2. Objective | Pick one of four cards | Named by outcome ("Lowest volatility") with the technical name underneath |
| 3. Tweak (optional) | Lookback, risk-free rate, min/max weight, shrinkage | Collapsed by default; sensible defaults (40% cap to avoid concentration); remembered between visits |
| 4. Run | Button or **Ctrl+Enter** | Invalid limits are auto-relaxed with a warning instead of a hard error |
| 5. Read | KPIs, charts, tables | Every metric compared against the 1/N baseline so it has context |
| 6. Iterate | Switch objective → Run again | Inputs panel stays visible (sticky) so compare cycles are fast |
| 7. Export | Download CSV | Export carries the disclaimer header |

Mobile: panels stack, results scroll into view automatically after a run.

## 3. Architecture

```
Browser (static HTML/JS + Chart.js)  ──JSON──►  FastAPI  ──►  data.py (demo / CSV / optional yfinance)
                                                   └────────►  optimizer.py (NumPy/SciPy, pure functions)
```

- **Stateless**: no database, no accounts, nothing persisted server-side → trivial to scale and to comply with privacy law.
- `optimizer.py` has no I/O, so it can later back a CLI, notebook, or background job unchanged.
- One Docker image serves both API and UI; deploy to Render / Railway / Fly.io / Cloud Run / any VPS.
- API docs auto-generated at `/api/docs`.

## 4. Roadmap (suggested order)

**Phase 1 — Harden for public launch**
- **NSE-file → CSV formatter.** ✅ *Built.* The **NSE files** tab auto-detects the layout and combines uploads
  into the tool's `date, ASSET…` close-price table (`/api/prepare` → `data.combine_nse_files`), with a preview and
  a "Download combined CSV" button feeding straight into the optimizer:
    - *Security-wise archive* (one symbol per file) — joins on date; handles BOM, trailing-space headers,
      Indian-grouped numbers, `DD-Mon-YYYY` dates.
    - *CM Bhavcopy* (its own tab) — accepts daily files **or a monthly/date-range archive `.zip`**, unzipped
      server-side including **nested zips** (a monthly zip of daily zips) and single multi-date CSVs. Auto-detects
      the current **UDiFF** and **legacy** layouts, keeps cash-market **EQ** rows, and stacks the days for the
      symbols the user types. UDiFF validated against real sample zips; legacy coded to the documented schema.
  Purely data-shaping — no advice, no security suggestions. *Possible extension:* symbol picker from detected
  symbols (currently a typed list).
- Rate limiting (e.g. `slowapi`) and request timeouts
- Licensed market-data provider before any live-download feature returns (see compliance §4)
- **Automated NSE data fetch (replace manual upload).** Pull Security-wise archives, CM Bhavcopy and
  niftyindices history over an API instead of hand-downloading and dropping files — on demand or scheduled,
  with a local cache. Removes the manual "combine files" step and keeps data fresh. **Licensing-gated**
  (see §5 "Data & inputs" and COMPLIANCE §4): a public deployment needs a licensed/authorised feed; a
  personal/local build may fetch one's own downloads. Until then, upload/CSV stays the only path.
- Privacy-friendly analytics only if needed (self-hosted, cookieless)
- Lawyer review of `/legal`; fill operator/contact placeholders

**Phase 2 — Better analysis**
- **Correlation-regime diagnostic.** ✅ *Built.* Shows that diversification tends to fade in a crash: a rolling
  average pairwise correlation over time with the selected portfolio's drawdown overlaid, plus a normal-vs-crisis
  comparison — average correlation and side-by-side heatmaps for "normal periods" vs the worst drawdowns, where
  "crisis" = the deepest ~20% of days the portfolio spent below its prior peak. Purely descriptive/backward-looking.
- Per-asset min/max limits and group limits (e.g. "equity ≤ 70%")
- **Current holdings → minimum-trade / tax-aware rebalancing.** ✅ *Built.* A "Rebalance" results sub-tab takes
  the user's current holdings and computes the trades to reach the target the optimizer just produced, comparing
  strategies that trade off the number of transactions (a no-trade band) against realized capital gains (a
  `linprog` least-gain path, when cost basis is given) and against deploying new cash instead of selling
  (`optimizer.rebalance_plan` → `POST /api/rebalance`). Pure arithmetic toward a user-chosen target; no advice,
  realized gains shown as an illustrative average-cost figure only. (Still user-driven; supersedes the earlier
  "drift vs. model weights" idea.)
- **Fixed-income duration & convexity (standalone bond analyzer).** ✅ *Built.* A **separate tool** on its own
  page (`/bonds` → `bonds.html` / `bonds.js`; pure `app/bonds.py`; `POST /api/bonds`), kept apart from the equity
  optimizer, and reachable (with the optimizer and the demo) from the home-page launcher, where the user defines
  bonds by hand **or imports a bond-terms CSV** (`data.parse_bond_csv` → `POST /api/bonds/parse`; e.g. an NSE
  debt-segment export — same upload model as the price CSVs), with coupon, maturity,
  frequency, and a yield or price) and gets each bond's price, **Macaulay/modified duration**, **convexity** and
  **DV01**, market-value-weighted portfolio aggregates, and a hypothetical **parallel yield-shift** scenario
  (duration-only vs duration+convexity vs full reprice). Descriptive rate *sensitivities* on user-defined
  instruments — no security suggestion, no ranking, no rate call (COMPLIANCE §1, `/legal` §3). Public default is
  **user-entered yields**; an India **G-Sec yield feed** (`data.fetch_gsec_curve`, `ENABLE_GSEC_FEED`) is gated
  off by default (see §5 Data & inputs).
- Alternative return estimates: shrunk means, CAPM-implied, Black-Litterman with user views
- Hierarchical Risk Parity, CVaR optimisation
- Walk-forward backtest with rebalancing frequency and transaction costs
- INR/USD currency conversion for mixed-market portfolios

**Phase 3 — Product**
- **Shareable result links.** ✅ *Built.* A **Share link** button on the results header encodes the inputs of the
  last run (source, objective, lookback, risk-free rate, weight limits, shrinkage, open result tab, projection
  horizon) in the **URL fragment** (`#v=1&src=…&obj=…`), which browsers never send to the server, so nothing is
  stored or logged. A **Demo** link re-runs the same analysis on open (after the disclaimer is acknowledged); a link
  made from uploaded data restores the settings and names the assets (prefilling the Bhavcopy symbol list), because
  **price data and holdings never go in a link**. Every value is validated on decode; anything unknown or out of
  range falls back to the form's value. *Possible extension:* carry a small uploaded CSV in the fragment
  (compressed) so non-demo links reproduce fully.
- PDF report export. ✅ *Built* (v3.1).
- Optional accounts to save portfolios (triggers DPDP/GDPR obligations — consent, retention, deletion)
- Scenario / stress tests (2008, 2020 COVID crash, rate shocks). ✅ *Built.* **Named historical stress tests**
  replay **eight real episodes, 2008 to 2025**, each tagged by kind (`optimizer.STRESS_EPISODES`):
  *market crashes* (2008 GFC, 2011 Eurozone debt crisis, 2015–16 China slowdown, March 2020 COVID, 2024–25
  correction) and *rate shocks*, i.e. windows when bond yields jumped (2013 taper tantrum, 2018 yield spike &
  IL&FS, 2022 rate hikes). The Stress tab adds a crash / rate-shock filter, a one-table summary of every episode
  (your mix vs equal weight vs NIFTY 50 drawdown) and a chart card per covered window; the CSV export carries the
  type and window. Rate shocks are *historical replays*, not hypothetical rate moves on the equity mix (the bond
  tool's parallel yield-shift covers that for bonds). Originally three crashes, from a **local reference library** (gitignored
  `app/reference/`, loaded once) — real drawdown depth and worst day, not Monte Carlo. Ships Nifty-first
  (market context always shown); the engine is symbol-agnostic, so dropping per-stock history into the
  reference auto-enables the optimized-mix-vs-equal-weight replay with no code change. **Also user-driven now:**
  `POST /api/stress` replays the optimised mix through each crash from the price history the user *already
  uploaded* (reused, not re-entered), with an optional NIFTY 50 CSV upload to overlay the market — so real users
  see their portfolio vs the market with no server-side reference, only the windows their data covers lighting up.
  Rights to the uploaded data are the user's (same model as the CSV/NSE tabs).
- **Forward projection (hypothetical, range-based).** ✅ *Built.* A "Projection" results sub-tab shows a *range*
  of possible future outcomes (default 1 year, adjustable) via a **circular block bootstrap** of the portfolio's
  own return history (`optimizer.project_portfolio` → `POST /api/project`, computed lazily on tab open). Output is
  strictly a percentile fan (5–95% and 25–75% bands + median) with a stated prediction interval — **never a point
  forecast, return claim or "confidence score"**, per the compliance framing (COMPLIANCE §1, `/legal` §3). Distinct
  from the backward-looking named stress tests. *Possible extension:* fold in parameter/estimation uncertainty and
  after-cost drift (see §5).

**Only with regulatory registration or a registered partner** — risk-profiling questionnaires that map
to allocations, security recommendations, paid personalised plans, broker order placement.

## 5. Realism roadmap — current simplifications and how to close them

The tool is deliberately an *educational* model: it favours transparency and a frictionless, one-click result
over the messiness of real markets. That means several simplifications. This section is the running list of
what limits realism and the planned way to close each gap — **design notes only, nothing built here.** Build them
**one at a time, only when explicitly asked** (per `CLAUDE.md`), and respect the data-licensing and advice
boundaries in `COMPLIANCE.md`. Items already tracked in §4 are cross-referenced, not duplicated.

### Data & inputs
- **Manual upload only → automated fetch.** Today the user hand-downloads NSE Security-wise / CM Bhavcopy /
  niftyindices files and drops them in. *Planned:* fetch them over an API (on demand or scheduled) with a local
  cache, removing the manual combine step and keeping prices current. **Licensing-gated** — public display needs a
  licensed/authorised feed (COMPLIANCE §4); a personal/local build may fetch the user's own downloads. (Phase 1.)
- **No live/current prices.** Because there is no price feed, rebalancing holdings are entered as *value*, not
  *units*. *Planned:* with a feed, accept units × live price and produce unit-accurate (whole-share) trades.
- **India G-Sec yield feed (gated, off by default).** The fixed-income view can pre-fill a suggested bond yield
  from a benchmark G-Sec curve via `data.fetch_gsec_curve` (`ENABLE_GSEC_FEED`, source URL `GSEC_FEED_URL`).
  **Licensing-gated** exactly like the price feeds: RBI's published series are the most openly-redistributable
  reference, while FBIL/CCIL license their curves (COMPLIANCE §4). It ships **disabled** — the public site uses
  user-entered yields; the feed is scaffolding for a personal/local build. This was the confirmed design when the
  bond analyzer was added (Phase 2, above).
- **Corporate actions.** Accuracy depends on the source already being adjusted; splits, bonuses and dividends are
  not reconstructed. *Planned:* a proper adjusted-close series (or a corporate-action feed) and an explicit
  total-return vs price-return choice.
- **Survivorship & symbol changes.** Delisted names are absent and tickers get renamed (only partly handled by
  `SYMBOL_ALIASES`, e.g. INFOSYSTCH→INFY). *Planned:* a maintained symbol master and delisted-history handling.

### Return & risk estimation
- **Expected returns = historical sample means** — the single biggest source of unstable, over-fit allocations.
  *Planned:* shrinkage means, CAPM-implied returns, Black-Litterman with user views (Phase 2).
- **Covariance is static, full-sample** (sample or Ledoit-Wolf). *Planned:* time-varying / EWMA covariance,
  factor-model risk, and fat-tailed (Student-t) assumptions.
- **VaR/CVaR is single-period historical percentile.** *Planned:* parametric and Monte-Carlo tail estimates and
  multi-horizon risk.

### Optimization & real-world frictions
- **No transaction costs, taxes or slippage in the optimizer/backtest** (STT, brokerage, stamp duty, exchange
  fees, bid/ask). *Planned:* cost-aware optimization and an after-cost backtest — for small portfolios these
  frictions often dominate the tax difference.
- **Frictionless constant-weight rebalancing** in the historical stats. *Planned:* model rebalancing frequency,
  no-trade bands and costs (ties to the walk-forward item, Phase 2).
- **In-sample optimization overstates performance.** *Planned:* walk-forward / out-of-sample validation (Phase 2).
- **Continuous weights, no lot reality.** No whole-share/lot-size or minimum-tradable constraints, and no
  cardinality cap (max number of holdings). *Planned:* integer/lot-aware trades and a holdings-count limit.

### Tax & rebalancing realism — the "personal variant" (local, not public)
The public tool stops at an **illustrative average-cost realised-gain figure with no tax rate** — which is fine for
comparing strategies, because a flat rate is only a scalar on that number (it changes the magnitude, not which
trades are chosen). A **separate, personal/local build** could compute real after-tax outcomes by adding, in
priority order:
1. **Per-lot holdings** (quantity, acquisition date, cost per lot) — the prerequisite; enables FIFO / specific-lot
   selection and, crucially, the short- vs long-term split.
2. **Holding-period-aware rates** (STCG/LTCG per asset class, e.g. India's post-Jul-2024 equity rates) with the
   LTCG exemption/threshold — *configurable, and clearly "verify current rules."*
3. **Loss set-off & carry-forward** (STCL vs STCG/LTCG ordering; multi-year carry-forward).
4. **Transaction costs** (STT, brokerage, stamp duty) so the full cost of rebalancing is captured.
5. **A true after-tax objective:** minimise `(tax + costs)` to reach the target within the band — the LP then
   works in real money and the band-vs-tax trade-off becomes meaningful (could even solve for the band).
6. **Wash-sale / bonus-stripping guards** (e.g. India §94(7)/(8)) flagging disallowed harvests.

**Compliance for this variant:** using real lots, dates and rates to produce a personalised tax number, plus
per-user lot storage, moves it from "generic educational calculator" toward personalised tax output and triggers
DPDP/GDPR duties if accounts are added. Keep it **local/self-hosted, framed "not tax advice — consult a CA/tax
professional,"** and out of any public service without a tax-professional/lawyer review. Treat it as a distinct
build track, not an extension of the public tool.

### Coverage of existing features
- **Named stress tests** cover eight episodes (crashes and rate shocks, 2008 to 2025), Nifty-first. *Planned:*
  more indices, a broader per-stock reference, automated reference refresh (ties to "Automated fetch" above), and
  possibly non-parallel curve shocks (steepener/flattener) in the bond tool.
