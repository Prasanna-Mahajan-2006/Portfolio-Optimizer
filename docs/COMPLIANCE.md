# Compliance Design Notes (India + Global)

> Engineering notes, **not legal advice**. Regulations change; have a qualified securities/privacy lawyer
> in India (and in any other market you target) review before a public or paid launch.

## 1. Core principle: tool, not adviser

Most jurisdictions regulate **personalised investment advice** and **research/recommendations on specific
securities**, not generic calculators. The tool stays on the "calculator" side by design:

| Design rule | Where enforced |
|---|---|
| User chooses the assets; the tool never suggests securities | No screener or "top picks"; demo uses fictional assets |
| No risk-profiling questionnaire that maps a person to an allocation | Objectives are method choices, not "your profile" |
| No buy/sell/hold language, targets or calls | UI copy uses "hypothetical", "historical", "allocation" |
| Rebalancing computes trades only toward a target the user already chose (from their own objective) — it suggests no securities or weights, and shows realized gains as an illustrative average-cost figure, **not tax advice** | `optimizer.rebalance_plan` is pure arithmetic on user-entered holdings; UI framing + `/legal` §3 carry the "not a recommendation / not tax advice" caveat |
| The forward projection is a **hypothetical, range-based simulation** (percentile fan) of the user's own history — never a point forecast, return claim or target, and never advice | `optimizer.project_portfolio` (block-bootstrap) returns only percentile bands; UI copy says "projection/simulation/range", never "predict/forecast/will"; prominent inline caveat + `/legal` §3 |
| Fixed-income **duration / convexity / yield-shift** are descriptive *sensitivities* on bonds the user defines — no security suggestion, no ranking of bonds, no rate-direction call, no "shorten/lengthen duration" advice | `bonds.py` is pure arithmetic on user-entered terms (no screener, no "best bond"); the yield-shift is a symmetric ±range the user scrubs, labelled hypothetical/parallel-shift; a `.assumptions` footnote + `/legal` §3 name the model limits (parallel move; ignores credit/liquidity/optionality); YTM is an input assumption, not an expected return |
| No order placement or broker integration | Not built |
| Every result framed as historical and hypothetical | Banner, results footnote, CSV header |
| Persistent disclaimer + first-visit acknowledgement | `index.html`, `/legal` |
| No fees tied to personalised output | Keep it free, or charge for generic features only (get advice first) |

### India
- **SEBI (Investment Advisers) Regulations, 2013** — advice for consideration (including via tools/apps) requires
  IA registration. Personalised recommendations or profiling-to-allocation would cross the line.
- **SEBI (Research Analysts) Regulations, 2014** — recommending or rating specific securities requires RA registration.
- **SEBI rules on unregistered entities / "finfluencers" (2024–25 circulars)** restrict regulated entities from
  associating with unregistered persons who give advice or make return claims, and limit the use of recent market price
  data by education-only persons. Relevant if you ever partner with a broker or display near-live prices —
  confirm the current position with counsel.
- **No performance claims.** Never advertise "X% returns"; SEBI prohibits unverified return claims.

### United States
- **Investment Advisers Act of 1940** — the "publisher's exclusion" (*Lowe v. SEC*) covers impersonal, general,
  regularly-available content. A self-serve tool with no individualised advice generally fits; personalised
  recommendations would not. Avoid marketing performance (SEC Marketing Rule applies to advisers).

### EU / UK
- **MiFID II** (EU) and **FCA PERG 8** (UK) define "investment advice" as a *personal recommendation* on a *specific
  instrument*. Generic tools where the user selects inputs are generally outside scope. Promoting investments to UK
  consumers can trigger the **financial promotions** regime — keep copy educational.

## 2. Privacy / data protection

| Law | Approach |
|---|---|
| India **DPDP Act, 2023** (and DPDP Rules 2025) | Collect no personal data. No accounts, no PAN/Aadhaar/bank details. |
| EU/UK **GDPR** | Data minimisation; only standard server logs (IP) with short retention; no tracking cookies → no cookie banner needed. |
| US state laws (CCPA etc.) | No sale/sharing of data; same minimal footprint. |

Implementation: API is stateless; uploads are parsed in memory and discarded; `--no-access-log` in the Docker
command; `localStorage` holds only settings and the acknowledgement flag, on the user's own device.
**Share links** put the run's settings (and, for uploaded data, asset names) in the URL fragment only, which browsers
do not send to the server, so they add no server-side storage or logging; they never carry price data or rebalancing
holdings, and `/legal` §5 tells users that whoever receives a link can read those settings.
If accounts are added later: explicit consent, purpose limitation, retention policy, deletion endpoint, breach
procedure, and a grievance officer contact (DPDP).

## 3. Consumer protection & terms
- India **Consumer Protection Act, 2019** / E-Commerce Rules and the **IT Act, 2000** (intermediary/grievance rules):
  publish operator identity, contact, and a grievance mechanism — placeholders are in `/legal`.
- Liability limits are only enforceable to the extent local law allows — the template says so.

## 4. Market data licensing
- **Yahoo Finance / `yfinance`**: unofficial, and Yahoo's terms restrict commercial use and redistribution. It is
  **disabled by default** (`ENABLE_YFINANCE=0`); enable only for personal/local use.
- For a public site, license data: NSE/BSE data via an authorised vendor (NSE's data arm or licensed redistributors),
  a broker API used within its terms, or global vendors (e.g. Polygon, Twelve Data, EOD Historical Data, Tiingo).
  Check that the licence permits **display to the public** and derived calculations.
- User-uploaded CSVs: users are responsible for their rights to the data (stated in `/legal`). This now includes
  the fixed-income tool's **bond-terms CSV import** (`data.parse_bond_csv`, e.g. an NSE debt-segment export) — the
  same model as the price uploads: pure data-shaping the user brings, no operator-side display licence, no advice.
- **India G-Sec yield feed (`data.fetch_gsec_curve`, `ENABLE_GSEC_FEED`).** A gated, off-by-default connector for
  pulling a benchmark G-Sec yield curve to pre-fill a suggested bond yield. Same licensing question as any market
  data: **RBI**'s published series are the most openly-redistributable Indian reference, whereas **FBIL** (the
  official G-Sec benchmark administrator) and **CCIL** (ZCYC/par curves) license their data — public *display* of
  their curves needs a licence/lawyer review. So the feed ships **disabled**; the public site uses **user-entered**
  yields only. It is meant for a personal/local build (source URL configurable via `GSEC_FEED_URL`), and the server
  prints a startup notice when it is on. **Before any public deployment: keep it off unless the source's
  redistribution terms are confirmed.**
- **Named historical stress tests (reference library).** The named-episode replays (8 market crashes and rate
  shocks, 2008 to 2025) read local NSE Security-wise prices and NIFTY 50 index history from a **gitignored** `app/reference/` folder — this data
  is **never committed and never redistributed in the repo**. Displaying it to the public is the same licensing
  question as any market data (this section): personal/local use of NSE/niftyindices downloads is generally fine,
  but public display likely needs a licence. Because of this the feature is **OFF by default** — a bare deployment
  serves nothing. It is enabled only by an explicit, local opt-in (`ENABLE_STRESS_REFERENCE=1`, or the gitignored
  marker file `app/reference/.enabled`), and the server prints a startup notice stating whether it is enabled.
  **Before any public deployment: leave it disabled unless data-display licensing is confirmed.**
  - **Rate shocks are historical windows, not rate calls.** The "rate shock" episodes (2013 taper tantrum, 2018
    yield spike, 2022 hikes) replay what the user's own assets did while yields rose in the past. They make no
    forecast of rates and no "reduce duration / move to cash" suggestion; each episode's one-line note states only
    what happened.
  - **User-supplied replay (`/api/stress`).** The stress tab also replays the portfolio through the crash windows
    from the price history the *user* uploaded, plus an optional NIFTY 50 CSV they upload. This uses the same
    upload model as the CSV/NSE tabs: the user is responsible for their rights to that data (stated in `/legal`),
    so it does not add an operator-side display-licensing burden the way shipping a bundled reference would. The
    output stays descriptive/historical/hypothetical — no advice, no return claim.

## 5. Pre-launch checklist
- [ ] Lawyer review of `/legal` and product copy (India + each target market)
- [ ] Fill operator name, contact, grievance officer, governing law in `app/static/legal.html`
- [ ] Licensed data source in place before enabling the Tickers tab publicly
- [ ] **G-Sec yield feed: keep `ENABLE_GSEC_FEED` off** unless the configured source's public-display/redistribution
      terms are cleared (RBI vs FBIL/CCIL). The public default is user-entered yields.
- [ ] **Named stress tests: decide per deployment.** Off by default; only enable (`ENABLE_STRESS_REFERENCE=1`
      or `app/reference/.enabled`) where you have the right to display NSE/Nifty data publicly. Confirm the
      startup log shows the intended state.
- [ ] Hosting region/log retention configured; privacy notice matches reality
- [ ] No marketing that claims returns or "best portfolio"
- [ ] Bump `DISCLAIMER_VERSION` in `app/main.py` whenever terms change (forces re-acknowledgement)
