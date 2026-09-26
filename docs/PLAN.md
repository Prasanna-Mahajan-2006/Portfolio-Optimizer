# Product Plan — WeightWise

## 1. Positioning

An **educational analytics tool**: the user brings the list of assets, the tool shows what standard
optimisation methods would have produced on historical data. It never picks securities, profiles the user,
or tells anyone what to buy. That positioning is what keeps it outside investment-advice regulation
(see [COMPLIANCE.md](COMPLIANCE.md)) and it shapes every UX decision below.

## 2. How the user interacts (v0.1 — built)

Goal: **first result in one click, a real result in under a minute.** No sign-up.

**Two pages:**
Three pages, with a segmented **Home / How it works** control in the header:
- **`/` — Landing.** What the tool does, how it operates, feature summary, and two entry points:
  (1) *Get your data (NSE)* — links to NSE's Security-wise price archive (best fit) and Daily Bhavcopy;
  (2) *Optimize* — launches the tool. Small-print compliance note at the foot.
- **`/how` — How it works.** Plain-English guide (the idea, the three steps, the goals, a glossary of every
  result, and honest limits). The tool is launched from Home's button, so it's not in the nav toggle.
- **`/tool` — Optimizer** (below). The **Tickers** input was removed; data is **Demo**, **Security-wise**,
  **Bhavcopy** or **CSV**.
- A first-access disclaimer **popup** (not a persistent top banner) shows once per disclaimer version; the
  acknowledgement is shared across pages.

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
- Privacy-friendly analytics only if needed (self-hosted, cookieless)
- Lawyer review of `/legal`; fill operator/contact placeholders

**Phase 2 — Better analysis**
- **Correlation-regime diagnostic.** ✅ *Built.* Shows that diversification tends to fade in a crash: a rolling
  average pairwise correlation over time with the selected portfolio's drawdown overlaid, plus a normal-vs-crisis
  comparison — average correlation and side-by-side heatmaps for "normal periods" vs the worst drawdowns, where
  "crisis" = the deepest ~20% of days the portfolio spent below its prior peak. Purely descriptive/backward-looking.
- Per-asset min/max limits and group limits (e.g. "equity ≤ 70%")
- Current holdings input → show drift vs. model weights (still user-driven, no advice)
- Alternative return estimates: shrunk means, CAPM-implied, Black-Litterman with user views
- Hierarchical Risk Parity, CVaR optimisation
- Walk-forward backtest with rebalancing frequency and transaction costs
- INR/USD currency conversion for mixed-market portfolios

**Phase 3 — Product**
- Shareable result links (encode inputs in URL fragment, not server storage)
- PDF report export
- Optional accounts to save portfolios (triggers DPDP/GDPR obligations — consent, retention, deletion)
- Scenario / stress tests (2008, 2020 COVID crash, rate shocks). *Started:* **named historical stress tests**
  replay three real crashes (2008 GFC, March 2020, 2022) from a **local reference library** (gitignored
  `app/reference/`, loaded once) — real drawdown depth and worst day, not Monte Carlo. Ships Nifty-first
  (market context always shown); the engine is symbol-agnostic, so dropping per-stock history into the
  reference auto-enables the optimized-mix-vs-equal-weight replay with no code change.

**Only with regulatory registration or a registered partner** — risk-profiling questionnaires that map
to allocations, security recommendations, paid personalised plans, broker order placement.
