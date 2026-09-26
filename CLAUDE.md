# Working instructions for Claude Code — Portfolio Optimizer

Project context already lives in this repo — read these before making changes:
- `docs/PLAN.md` — product plan, UX flow, architecture, phased feature roadmap (source of truth for *what* to build and in what order)
- `docs/COMPLIANCE.md` — legal/regulatory design rules (India + US/EU/UK). Read before touching data sourcing, UI copy, or anything that could read as a recommendation.
- `README.md` — how to run and deploy locally

## Current status

v0.1 (MVP) is already built: demo data / CSV upload / optional yfinance (disabled by default), four optimization objectives (max Sharpe, min volatility, risk parity, equal-weight baseline), KPI tiles, allocation table, efficient frontier, historical growth vs. baseline, correlation heatmap, CSV export. Stateless FastAPI backend (`app/optimizer.py` has no I/O — pure functions) + a dependency-free HTML/JS frontend, one Docker image. This is a **website now**; the stateless-backend split already means a future native/mobile app just needs a new frontend pointed at the same API — no engine rewrite.

## How to work on this project — read this every time

**Build exactly one feature at a time, and only start it when I explicitly tell you to.** Even if the next item in the roadmap looks like an obvious, small, or "obviously wanted" next step — do not build it, scaffold it, or bundle it into an unrelated change without me naming it first. When a feature is done and its tests pass, stop and tell me; don't roll on to the next item on your own. If a change you're asked for would naturally touch a later roadmap item, do the minimum for the current ask and flag the rest rather than building it preemptively.

## Build order

Follow `docs/PLAN.md` §4 (Roadmap: Phase 1 → Phase 2 → Phase 3) as the authoritative list and ordering. Two additions not currently in that file:

- **Correlation-regime diagnostic** (not yet listed in PLAN.md): rolling correlation over time, plus correlation specifically during past drawdown periods — correlations spike toward 1 in a crash, which is exactly when diversification is assumed to help most and often doesn't. Slot this into Phase 2, next to the walk-forward backtest, since both reuse the same historical-window code.
- **Data source, when Phase 1's "licensed market-data provider" item comes up:** checked the actual pricing pages — neither Twelve Data's free Basic tier nor Tiingo's free Starter tier permit public display (both say "internal use only" outright); a public deployment needs a paid tier (Tiingo Power ~$30/mo, Twelve Data Grow ~$79/mo — and even Grow's "internal display" wording is ambiguous enough to read the actual licence clause, not just the pricing page) or a different vendor. This is a lawyer-review item per `COMPLIANCE.md` §5, not something to lock in from code alone. OpenBB is fine to use as the connector layer regardless of which vendor is picked — it doesn't host or license any data itself, it just calls whichever provider's API you configure with your own key, so it never changes which provider's terms apply. Until this is decided, keep any public deployment on demo/CSV data (already built) and treat live-ticker lookup as a later, explicit ask.

Never phrase output as buy/sell/hold, never suggest securities, never place orders — `COMPLIANCE.md` §1 already encodes this; keep new features on that side of the line.
