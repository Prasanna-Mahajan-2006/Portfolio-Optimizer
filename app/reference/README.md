# Historical reference data (local only — not committed)

This folder holds the price history used by the **Named historical stress tests**
(2008 · March 2020 · 2022). The app loads it **once at startup** and reuses it on every
run, so you never re-upload. It is **gitignored** (everything here except this README):
NSE / niftyindices data is subject to their terms and is not redistributed in the repo.

The app works fine without this folder — the stress card just shows a "set up reference
data" hint until you populate it.

## Enabling the feature (deployment-safe default: OFF)

Because this data is licensed exchange data, the stress tests are **disabled by default** so a
plain deployment never serves it. Turn them on **only where you have the right to display the
data** (see `docs/COMPLIANCE.md` §4), in either of two ways:

- create an empty marker file `app/reference/.enabled` (gitignored — local only), **or**
- set the environment variable `ENABLE_STRESS_REFERENCE=1`.

On startup the server prints whether the feature is ENABLED or DISABLED. Before any public
deployment, leave it disabled unless data-display licensing is confirmed.

Files are keyed by the symbol/date **inside** each CSV, so folder names and any sub-folders
(e.g. one per window) don't matter — they're read recursively. Old NSE tickers are mapped to
current ones (e.g. `INFOSYSTCH` → `INFY`) so a renamed company's history stitches together.

## Layout

```
app/reference/
  nifty/    ← NIFTY 50 index history (the market benchmark)
  stocks/   ← optional: NSE Security-wise files, for your own portfolio's replay
```

### `nifty/` — NIFTY 50 index history

Download from **niftyindices.com → Historical Data → NIFTY 50** (or NSE "Historical
Index Data"). Drop the CSV(s) here. Any of these works:

- one long file covering ~2007 → today, **or**
- separate files per crash window: ~Dec 2007–Apr 2009, Jan–May 2020, Sep 2021–Jul 2022.

The parser needs a **Date** column and a **Close** (or "Closing Index Value") column;
dates like `01-Jan-2008` are expected. Files are keyed as `NIFTY 50`.

### `stocks/` — optional, enables your portfolio's own replay

Drop NSE **Security-wise Price Volume & Deliverable Position** CSVs (same files the
tool's *Security-wise* tab accepts), covering the same three windows, for the stocks you
optimize. Multiple files per stock are fine — they're stitched together by date. A named
episode shows your optimized mix vs equal weight only when **every** stock in the
portfolio has history covering that window; otherwise it names the missing ones.

Nothing here is uploaded anywhere; it stays on this machine / deployment.
