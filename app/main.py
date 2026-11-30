"""FastAPI app: JSON API + static single-page frontend.

Stateless by design: nothing the user sends is stored or logged beyond the request.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from . import bonds, data, optimizer

STATIC = Path(__file__).parent / "static"
DISCLAIMER_VERSION = "2026-11-30.1"
MAX_CSV_CHARS = 2_000_000
MAX_UPLOAD_B64 = 20_000_000  # ~15 MB binary per uploaded file (e.g. a Bhavcopy zip)

app = FastAPI(title="WiseFolio", version="0.1.0", docs_url="/api/docs")

# Named stress tests read a LOCAL historical reference (NSE/niftyindices data). Serving
# that data publicly is a licensing question (see COMPLIANCE.md §5), so the feature is
# OFF by default — a bare deployment never serves it. Enable it deliberately, only where
# you have the right to display the data, by setting ENABLE_STRESS_REFERENCE=1 or creating
# the local (gitignored) marker file app/reference/.enabled.
_REF_ENV = os.getenv("ENABLE_STRESS_REFERENCE", "").strip().lower() in ("1", "true", "yes", "on")
_REF_MARKER = (STATIC.parent / "reference" / ".enabled").exists()
STRESS_REFERENCE_ENABLED = _REF_ENV or _REF_MARKER
REFERENCE = data.load_reference() if STRESS_REFERENCE_ENABLED else {}

if STRESS_REFERENCE_ENABLED and REFERENCE:
    print(f"[WiseFolio] Historical stress reference ENABLED - serving {len(REFERENCE)} local series. "
          "Confirm you have the right to display this data before any PUBLIC deployment.")
elif data.reference_present() and not STRESS_REFERENCE_ENABLED:
    print("[WiseFolio] Reference data found but the named stress tests are DISABLED "
          "(deployment-safe default). To turn them on locally, create app/reference/.enabled "
          "or set ENABLE_STRESS_REFERENCE=1 - only where you may display this data.")

if data.GSEC_FEED_ENABLED:
    print("[WiseFolio] India G-Sec yield feed ENABLED (local/gated). Public display of a vendor's "
          "curve is a licensing question - confirm your rights before any PUBLIC deployment.")


class NseFile(BaseModel):
    name: str = Field(..., max_length=256)
    text: str | None = Field(None, max_length=MAX_CSV_CHARS)  # CSV uploads
    b64: str | None = Field(None, max_length=MAX_UPLOAD_B64)  # binary uploads (.zip)


class PrepareRequest(BaseModel):
    files: list[NseFile] = Field(..., min_length=1, max_length=data.MAX_UPLOAD_FILES)
    symbols: list[str] = Field(default_factory=list, max_length=data.MAX_ASSETS)


class OptimizeRequest(BaseModel):
    source: Literal["demo", "csv"] = "demo"
    csv_text: str | None = Field(None, max_length=MAX_CSV_CHARS)
    years: int = Field(5, ge=1, le=20)
    objective: Literal["max_sharpe", "min_volatility", "risk_parity", "equal_weight"] = "max_sharpe"
    risk_free: float = Field(0.065, ge=-0.05, le=0.5, description="Annual, decimal (0.065 = 6.5%)")
    min_weight: float = Field(0.0, ge=0, le=1)
    max_weight: float = Field(1.0, ge=0, le=1)
    shrinkage: bool = True


class ProjectRequest(OptimizeRequest):
    horizon_years: float = Field(1.0, ge=0.25, le=5)
    interval: float = Field(0.8, ge=0.5, le=0.99)


class StressRequest(OptimizeRequest):
    # Optional NIFTY 50 index history (a CSV the user uploads) to overlay the market line.
    nifty_csv: str | None = Field(None, max_length=MAX_CSV_CHARS)


class Bond(BaseModel):
    """One plain fixed-coupon bond. Give exactly one of `ytm` or `price`."""
    label: str = Field("Bond", max_length=60)
    face: float = Field(100.0, gt=0, le=1e12)
    coupon_rate: float = Field(0.0, ge=0, le=1, description="Annual, decimal (0.07 = 7%)")
    maturity_years: float = Field(..., gt=0, le=100)
    freq: Literal[1, 2, 4, 12] = 2
    ytm: float | None = Field(None, ge=-0.5, le=1.0, description="Annual, decimal")
    price: float | None = Field(None, gt=0, le=1e12)
    quantity: float = Field(1.0, gt=0, le=1e12)

    @model_validator(mode="after")
    def _one_price_input(self):
        if (self.ytm is None) == (self.price is None):
            raise ValueError("give exactly one of ytm or price for each bond")
        return self


class BondPortfolioRequest(BaseModel):
    bonds: list[Bond] = Field(..., min_length=1, max_length=data.MAX_ASSETS)
    shift_max_bps: int = Field(200, ge=25, le=500)


class BondCsvRequest(BaseModel):
    csv_text: str = Field(..., max_length=MAX_CSV_CHARS)


class RebalanceRequest(BaseModel):
    assets: list[str] = Field(..., min_length=2, max_length=data.MAX_ASSETS)
    target_weights: list[float] = Field(..., min_length=2, max_length=data.MAX_ASSETS)
    current_values: list[float] = Field(..., min_length=2, max_length=data.MAX_ASSETS)
    cost_basis: list[float] | None = Field(None, max_length=data.MAX_ASSETS)
    new_cash: float = Field(0.0, ge=0)
    band: float = Field(0.05, ge=0, le=0.5)


def _load(req: OptimizeRequest):
    if req.source == "demo":
        return data.demo_prices(years=min(req.years, 10)), ["Using synthetic demo data (fictional assets)."]
    if not req.csv_text:
        raise data.DataError("No CSV content received.")
    return data.parse_csv(req.csv_text)


def _fit_bounds(n: int, min_w: float, max_w: float, warnings: list[str]) -> tuple[float, float]:
    """Relax weight limits that can't sum to 100% for this many assets, instead of failing."""
    if min_w > max_w:
        raise optimizer.OptimizationError("Min weight cannot exceed max weight.")
    if n * max_w < 1:
        max_w = 1 / n
        warnings.append(f"Max weight raised to {max_w:.1%} so {n} assets can sum to 100%.")
    if n * min_w > 1:
        min_w = 1 / n
        warnings.append(f"Min weight lowered to {min_w:.1%} so {n} assets can sum to 100%.")
    return min_w, max_w


def _r(x, nd=6):
    return round(float(x), nd)


@app.get("/api/config")
def config():
    return {
        "max_assets": data.MAX_ASSETS,
        "disclaimer_version": DISCLAIMER_VERSION,
    }


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/prepare")
def prepare(req: PrepareRequest):
    """Reshape uploaded NSE files (Security-wise archive or CM Bhavcopy) into a combined price CSV."""
    try:
        prices, warnings = data.combine_nse_files(
            [(f.name, f.text, f.b64) for f in req.files], req.symbols, min_rows=2
        )
    except data.DataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if len(prices) < data.MIN_ROWS:
        warnings.append(
            f"Only {len(prices)} trading days combined — add more daily files "
            f"(about {data.MIN_ROWS}+) before optimising."
        )
    return {
        "csv": prices.to_csv(),
        "assets": list(prices.columns),
        "rows": len(prices),
        "start": prices.index[0].strftime("%Y-%m-%d"),
        "end": prices.index[-1].strftime("%Y-%m-%d"),
        "warnings": warnings,
    }


@app.post("/api/optimize")
def optimize(req: OptimizeRequest):
    try:
        prices, warnings = _load(req)
        min_w, max_w = _fit_bounds(prices.shape[1], req.min_weight, req.max_weight, warnings)
        inputs = optimizer.estimate_inputs(prices, shrinkage=req.shrinkage)
        w = optimizer.optimize(inputs, req.objective, req.risk_free, min_w, max_w)
        frontier = optimizer.efficient_frontier(inputs, min_w, max_w)
    except (data.DataError, optimizer.OptimizationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    n = len(inputs.assets)
    stats = optimizer.summarize(inputs, w, req.risk_free)
    baseline = optimizer.summarize(inputs, np.full(n, 1 / n), req.risk_free)
    rc = optimizer.risk_contributions(w, inputs.cov)
    vols = np.sqrt(np.diag(inputs.cov))
    regime = optimizer.correlation_regimes(inputs.returns, w, inputs.periods_per_year)
    stress = optimizer.stress_test(REFERENCE, inputs.assets, w)

    # Thin the growth series so the payload stays small (~300 points).
    step = max(1, len(stats["growth"]) // 300)
    dates = [d.strftime("%Y-%m-%d") for d in inputs.returns.index[::step]]

    def metrics(s):
        return {k: _r(v) for k, v in s.items() if k != "growth"}

    return {
        "period": {
            "start": prices.index[0].strftime("%Y-%m-%d"),
            "end": prices.index[-1].strftime("%Y-%m-%d"),
            "observations": len(inputs.returns),
            "periods_per_year": inputs.periods_per_year,
        },
        "allocation": [
            {"asset": a, "weight": _r(w[i]), "risk_contribution": _r(rc[i])}
            for i, a in sorted(enumerate(inputs.assets), key=lambda t: -w[t[0]])
        ],
        "metrics": metrics(stats),
        "baseline_metrics": metrics(baseline),
        "assets": [
            {"asset": a, "expected_return": _r(inputs.mu[i]), "volatility": _r(vols[i])}
            for i, a in enumerate(inputs.assets)
        ],
        "correlation": {
            "assets": inputs.assets,
            "matrix": np.round(inputs.returns.corr().to_numpy(), 3).tolist(),
        },
        "correlation_regime": regime,
        "stress": stress,
        "frontier": [{k: _r(v) for k, v in p.items()} for p in frontier],
        "growth": {
            "dates": dates,
            "portfolio": [_r(v, 4) for v in stats["growth"][::step]],
            "equal_weight": [_r(v, 4) for v in baseline["growth"][::step]],
        },
        "warnings": warnings,
    }


@app.post("/api/rebalance")
def rebalance(req: RebalanceRequest):
    """Compute the trades to move current holdings to a target the user is already viewing.

    Pure arithmetic on the user's own numbers and a target derived from their chosen
    objective — it suggests no securities or weights and stores nothing.
    """
    n = len(req.assets)
    if not (len(req.target_weights) == len(req.current_values) == n):
        raise HTTPException(status_code=422, detail="assets, target_weights and current_values must be the same length.")
    if req.cost_basis is not None and len(req.cost_basis) != n:
        raise HTTPException(status_code=422, detail="cost_basis must have one value per asset.")
    try:
        return optimizer.rebalance_plan(
            req.assets, req.target_weights, req.current_values,
            cost_basis=req.cost_basis, new_cash=req.new_cash, band=req.band,
        )
    except optimizer.OptimizationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/stress")
def stress(req: StressRequest):
    """Replay the optimised portfolio through the named crashes using the user's OWN data.

    The portfolio path is built from the price history the user already uploaded (reused, not
    re-entered); an optional NIFTY 50 CSV they upload overlays the market. Any local server
    reference is used only as a fallback. Descriptive, historical and hypothetical — no advice.
    """
    try:
        prices, warnings = _load(req)
        min_w, max_w = _fit_bounds(prices.shape[1], req.min_weight, req.max_weight, warnings)
        inputs = optimizer.estimate_inputs(prices, shrinkage=req.shrinkage)
        w = optimizer.optimize(inputs, req.objective, req.risk_free, min_w, max_w)
    except (data.DataError, optimizer.OptimizationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Build the replay reference from the user's uploaded history (each column is a price
    # series), keeping the server reference only where it covers more history. A user-supplied
    # NIFTY 50 series overrides any server one for the market overlay.
    reference = dict(REFERENCE)
    for asset in prices.columns:
        series = prices[asset].dropna()
        if asset not in reference or len(series) >= len(reference[asset]):
            reference[asset] = series
    nifty_error = None
    if req.nifty_csv:
        try:
            _, series = data.parse_index_series([("nifty.csv", req.nifty_csv)])
            reference[optimizer.NIFTY_KEY] = series
        except data.DataError as exc:
            nifty_error = f"Could not read that NIFTY 50 file: {exc}"

    out = optimizer.stress_test(reference, inputs.assets, w)
    out["source"] = req.source
    out["nifty_error"] = nifty_error
    return out


@app.post("/api/project")
def project(req: ProjectRequest):
    """Hypothetical forward projection of the optimised portfolio, as a range of outcomes.

    A simulation of the user's own history (block bootstrap) — not a forecast, not a
    performance claim, not advice. Computed on demand (only when the Projection tab is used).
    """
    try:
        prices, warnings = _load(req)
        min_w, max_w = _fit_bounds(prices.shape[1], req.min_weight, req.max_weight, warnings)
        inputs = optimizer.estimate_inputs(prices, shrinkage=req.shrinkage)
        w = optimizer.optimize(inputs, req.objective, req.risk_free, min_w, max_w)
    except (data.DataError, optimizer.OptimizationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return optimizer.project_portfolio(
        inputs.returns, w, inputs.periods_per_year,
        horizon_years=req.horizon_years, interval=req.interval,
    )


@app.post("/api/bonds")
def bonds_analyze(req: BondPortfolioRequest):
    """Fixed-income analytics for a user-defined set of bonds: price, Macaulay/modified duration,
    convexity, DV01, portfolio aggregates and a hypothetical parallel yield-shift scenario.

    Descriptive risk sensitivities on instruments the user defines — it suggests no securities,
    ranks nothing and predicts no rate move. Stateless; independent of the equity data source.
    """
    try:
        return bonds.analyze_bonds(
            [b.model_dump() for b in req.bonds], shift_max_bps=req.shift_max_bps
        )
    except bonds.BondError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/bonds/parse")
def bonds_parse(req: BondCsvRequest):
    """Reshape an uploaded bond-terms CSV (e.g. an NSE debt-segment export) into entry-table rows.

    Pure data-shaping — it reads the coupon, maturity, frequency, yield/price and quantity columns
    and returns rows for the tool's table. The user owns the rights to any file they upload (same
    model as the price CSVs). No advice, no security picks.
    """
    try:
        rows, mode, warnings = data.parse_bond_csv(req.csv_text)
    except data.DataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"bonds": rows, "mode": mode, "warnings": warnings}


@app.get("/api/gsec-curve")
def gsec_curve():
    """India G-Sec benchmark yield curve — a LOCAL/GATED convenience for pre-filling a suggested
    yield. Off by default (ENABLE_GSEC_FEED); a public deployment returns `enabled: false`.
    """
    if not data.GSEC_FEED_ENABLED:
        return {"enabled": False,
                "message": "The G-Sec yield feed is a local/gated feature and is off on this server."}
    try:
        return {"enabled": True, **data.fetch_gsec_curve()}
    except data.DataError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/")
def landing():
    return FileResponse(STATIC / "landing.html")


@app.get("/tool")
def tool():
    return FileResponse(STATIC / "index.html")


@app.get("/bonds")
def bonds_tool():
    """The fixed-income calculator — a separate tool from the equity optimizer."""
    return FileResponse(STATIC / "bonds.html")


@app.get("/demo")
def demo_tool():
    """The demo mini-tool — try both the equity optimizer and the bond tool on preloaded data."""
    return FileResponse(STATIC / "demo.html")


@app.get("/results")
def results_guide():
    return FileResponse(STATIC / "results.html")


@app.get("/how")
def how():
    return FileResponse(STATIC / "how.html")


@app.get("/legal")
def legal():
    return FileResponse(STATIC / "legal.html")


# Serves remaining static assets (styles.css, app.js). Explicit routes above
# take precedence, so "/" resolves to the landing page, not index.html.
app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
