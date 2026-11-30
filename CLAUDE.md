# Working instructions for Claude Code — WiseFolio

Project context already lives in this repo — read these before making changes:
- `docs/PLAN.md` — product plan, UX flow, architecture, phased feature roadmap (source of truth for *what* to build and in what order)
- `docs/COMPLIANCE.md` — legal/regulatory design rules (India + US/EU/UK). Read before touching data sourcing, UI copy, or anything that could read as a recommendation.
- `README.md` — how to run and deploy locally

## Current status

Well past the MVP (see `README.md` changelog for the full history). The site is now a **hub of three tools**, launched from the home page:

- **Optimize Portfolio** (`/tool`) — the equity optimizer: demo / NSE Security-wise / Bhavcopy / CSV data → four objectives (max Sharpe, min volatility, risk parity, equal weight), KPI tiles vs a 1/N baseline, allocation, efficient frontier, historical growth, correlation heatmap **and** the correlation-regime diagnostic, named stress replays of 8 historical episodes, 2008 to 2025, tagged market crash or rate shock (from the user's own upload), a block-bootstrap **forward projection** (range/fan), minimum-trade / tax-aware **rebalancing** (its own top-level view), **CSV + PDF export**, and **shareable result links** (settings in the URL fragment; no server storage).
- **Optimize Bonds** (`/bonds`) — a separate fixed-income calculator (`app/bonds.py`, pure): per-bond and portfolio Macaulay/modified duration, convexity, DV01, and a hypothetical parallel yield-shift; bonds entered by hand **or imported from a bond-terms CSV** (`data.parse_bond_csv`). A gated, off-by-default India G-Sec yield feed exists for a future private build.
- **Demo** (`/demo`) — a zero-setup mini-tool that runs both engines on preloaded data.
- Guide pages **`/how`** and **`/results`** (Figma-styled: aurora/grid + glassmorphism, floating hero cards, a 4-step flow and a sidebar/accordion glossary), plus **`/legal`**.

Architecture is unchanged and still the point: **stateless FastAPI**, pure I/O-free maths in `app/optimizer.py` and `app/bonds.py`, a dependency-free HTML/JS frontend (Chart.js + jsPDF from CDN, Google Fonts), one Docker image. Nothing is stored. A future native/mobile app just needs a new frontend on the same API — no engine rewrite.

## How to work on this project — read this every time

**Build exactly one feature at a time, and only start it when I explicitly tell you to.** Even if the next item in the roadmap looks like an obvious, small, or "obviously wanted" next step — do not build it, scaffold it, or bundle it into an unrelated change without me naming it first. When a feature is done and its tests pass, stop and tell me; don't roll on to the next item on your own. If a change you're asked for would naturally touch a later roadmap item, do the minimum for the current ask and flag the rest rather than building it preemptively.

## Build order

Follow `docs/PLAN.md` §4 (Roadmap: Phase 1 → Phase 2 → Phase 3) as the authoritative list and ordering. Two additions not currently in that file:

- **Correlation-regime diagnostic** — ✅ *built* (now listed in PLAN.md Phase 2): rolling correlation over time, plus correlation specifically during past drawdown periods — correlations spike toward 1 in a crash, which is exactly when diversification is assumed to help most and often doesn't. Kept here as a reminder that it shares the historical-window code with the (still-unbuilt) walk-forward backtest.
- **Data source, when Phase 1's "licensed market-data provider" item comes up:** checked the actual pricing pages — neither Twelve Data's free Basic tier nor Tiingo's free Starter tier permit public display (both say "internal use only" outright); a public deployment needs a paid tier (Tiingo Power ~$30/mo, Twelve Data Grow ~$79/mo — and even Grow's "internal display" wording is ambiguous enough to read the actual licence clause, not just the pricing page) or a different vendor. This is a lawyer-review item per `COMPLIANCE.md` §5, not something to lock in from code alone. OpenBB is fine to use as the connector layer regardless of which vendor is picked — it doesn't host or license any data itself, it just calls whichever provider's API you configure with your own key, so it never changes which provider's terms apply. Until this is decided, keep any public deployment on demo/CSV data (already built) and treat live-ticker lookup as a later, explicit ask.

Never phrase output as buy/sell/hold, never suggest securities, never place orders — `COMPLIANCE.md` §1 already encodes this; keep new features on that side of the line.
