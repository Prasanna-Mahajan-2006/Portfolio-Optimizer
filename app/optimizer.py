"""Portfolio optimization core.

Pure functions over a price DataFrame (rows = dates, columns = assets).
No I/O here, so this module is easy to test and reuse.

All outputs are hypothetical and derived from historical data only.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

OBJECTIVES = ("max_sharpe", "min_volatility", "risk_parity", "equal_weight")


class OptimizationError(ValueError):
    """Raised when inputs make the optimization impossible."""


@dataclass
class MarketInputs:
    assets: list[str]
    returns: pd.DataFrame  # periodic simple returns
    mu: np.ndarray  # annualised expected returns
    cov: np.ndarray  # annualised covariance
    periods_per_year: int


# ---------------------------------------------------------------- estimation


def infer_periods_per_year(index: pd.DatetimeIndex) -> int:
    """Guess data frequency from the median gap between observations."""
    if len(index) < 2:
        return 252
    gap_days = pd.Series(index).diff().dt.days.median()
    if gap_days <= 4:
        return 252  # daily (trading days)
    if gap_days <= 10:
        return 52  # weekly
    if gap_days <= 45:
        return 12  # monthly
    return 1


def ledoit_wolf(returns: np.ndarray) -> np.ndarray:
    """Ledoit-Wolf shrinkage of the sample covariance toward a scaled identity."""
    x = returns - returns.mean(axis=0)
    t, n = x.shape
    sample = x.T @ x / t
    target_scale = np.trace(sample) / n
    target = target_scale * np.eye(n)

    d2 = np.sum((sample - target) ** 2) / n
    b2_bar = sum(np.sum((np.outer(row, row) - sample) ** 2) for row in x) / (t**2 * n)
    b2 = min(b2_bar, d2)
    shrink = 0.0 if d2 == 0 else b2 / d2
    return shrink * target + (1 - shrink) * sample


def estimate_inputs(prices: pd.DataFrame, shrinkage: bool = True) -> MarketInputs:
    returns = prices.sort_index().pct_change().dropna(how="any")
    if len(returns) < 20:
        raise OptimizationError("Need at least ~20 return observations after cleaning.")
    ppy = infer_periods_per_year(prices.index)
    mu = returns.mean().to_numpy() * ppy
    raw = returns.to_numpy()
    cov = (ledoit_wolf(raw) if shrinkage else np.cov(raw, rowvar=False)) * ppy
    return MarketInputs(list(prices.columns), returns, mu, cov, ppy)


# ---------------------------------------------------------------- portfolio math


def port_return(w: np.ndarray, mu: np.ndarray) -> float:
    return float(w @ mu)


def port_vol(w: np.ndarray, cov: np.ndarray) -> float:
    return float(np.sqrt(max(w @ cov @ w, 0.0)))


def risk_contributions(w: np.ndarray, cov: np.ndarray) -> np.ndarray:
    """Fraction of total portfolio variance contributed by each asset (sums to 1)."""
    var = w @ cov @ w
    if var <= 0:
        return np.full(len(w), 1 / len(w))
    return w * (cov @ w) / var


def _solve(fun, n, bounds, extra_constraints=(), x0=None) -> np.ndarray:
    constraints = [{"type": "eq", "fun": lambda w: np.sum(w) - 1.0}, *extra_constraints]
    if x0 is None:
        x0 = np.clip(np.full(n, 1 / n), [b[0] for b in bounds], [b[1] for b in bounds])
    res = minimize(
        fun, x0, method="SLSQP", bounds=bounds, constraints=constraints,
        options={"maxiter": 1000, "ftol": 1e-10},
    )
    feasible = abs(res.x.sum() - 1) < 1e-6 and all(c["fun"](res.x) >= -1e-6 for c in extra_constraints)
    # Status 8 ("positive directional derivative") usually means it stalled at the optimum.
    if not (res.success or (res.status == 8 and feasible)):
        raise OptimizationError(f"Optimizer did not converge: {res.message}")
    w = np.clip(res.x, [b[0] for b in bounds], [b[1] for b in bounds])
    return w / w.sum()


def _risk_parity(cov: np.ndarray, bounds: list[tuple[float, float]]) -> np.ndarray:
    """Equal risk contribution. Unconstrained long-only ERC is the (convex) solution of
    min 0.5 w'Σw - (1/n) Σ log(w_i), rescaled to sum to 1. If that breaks the user's
    weight limits, refine within the limits starting from it."""
    n = len(cov)
    res = minimize(
        lambda y: 0.5 * y @ cov @ y - np.log(y).sum() / n,
        np.full(n, 1 / n), jac=lambda y: cov @ y - 1 / (n * y),
        method="L-BFGS-B", bounds=[(1e-10, None)] * n,
    )
    w = res.x / res.x.sum()
    lo, hi = np.array(bounds).T
    if ((w >= lo - 1e-9) & (w <= hi + 1e-9)).all():
        return w
    target = np.full(n, 1 / n)
    return _solve(lambda v: np.sum((risk_contributions(v, cov) - target) ** 2), n, bounds,
                  x0=np.clip(w, lo, hi))


def check_bounds(n: int, min_w: float, max_w: float) -> list[tuple[float, float]]:
    if not (0 <= min_w <= max_w <= 1):
        raise OptimizationError("Weight limits must satisfy 0 <= min <= max <= 1.")
    if n * min_w > 1 + 1e-9:
        raise OptimizationError(f"Min weight {min_w:.0%} x {n} assets exceeds 100%.")
    if n * max_w < 1 - 1e-9:
        raise OptimizationError(f"Max weight {max_w:.0%} x {n} assets is below 100%; raise the cap.")
    return [(min_w, max_w)] * n


def optimize(
    inputs: MarketInputs, objective: str, risk_free: float, min_w: float, max_w: float
) -> np.ndarray:
    n = len(inputs.assets)
    bounds = check_bounds(n, min_w, max_w)
    mu, cov = inputs.mu, inputs.cov

    if objective == "equal_weight":
        return np.full(n, 1 / n)
    if objective == "min_volatility":
        return _solve(lambda w: w @ cov @ w, n, bounds)
    if objective == "max_sharpe":
        def neg_sharpe(w):
            vol = port_vol(w, cov)
            return -(w @ mu - risk_free) / vol if vol > 0 else 0.0
        return _solve(neg_sharpe, n, bounds)
    if objective == "risk_parity":
        return _risk_parity(cov, bounds)
    raise OptimizationError(f"Unknown objective '{objective}'. Choose from {OBJECTIVES}.")


def efficient_frontier(
    inputs: MarketInputs, min_w: float, max_w: float, points: int = 25
) -> list[dict]:
    """Minimum-volatility portfolio for a range of target returns."""
    n = len(inputs.assets)
    bounds = check_bounds(n, min_w, max_w)
    mu, cov = inputs.mu, inputs.cov

    w_min = _solve(lambda w: w @ cov @ w, n, bounds)
    w_max = _solve(lambda w: -(w @ mu), n, bounds)
    lo, hi = port_return(w_min, mu), port_return(w_max, mu)
    if hi - lo < 1e-8:
        return [{"return": lo, "volatility": port_vol(w_min, cov)}]

    frontier, x0 = [], w_min
    for target in np.linspace(lo, hi, points):
        cons = [{"type": "ineq", "fun": lambda w, t=target: w @ mu - t}]
        try:
            w = _solve(lambda w: w @ cov @ w, n, bounds, cons, x0=x0)
        except OptimizationError:
            continue
        x0 = w
        frontier.append({"return": port_return(w, mu), "volatility": port_vol(w, cov)})
    return frontier


# ---------------------------------------------------------------- reporting


def historical_stats(returns: pd.DataFrame, w: np.ndarray, ppy: int) -> dict:
    """Backward-looking stats for a constant-weight (periodically rebalanced) portfolio."""
    r = returns.to_numpy() @ w
    growth = np.cumprod(1 + r)
    peak = np.maximum.accumulate(growth)
    drawdown = growth / peak - 1
    years = len(r) / ppy
    var_95 = float(-np.percentile(r, 5))
    tail = r[r <= -var_95]
    return {
        "cagr": float(growth[-1] ** (1 / years) - 1) if years > 0 else 0.0,
        "max_drawdown": float(drawdown.min()),
        "var_95": var_95,
        "cvar_95": float(-tail.mean()) if len(tail) else var_95,
        "growth": growth,
    }


def _finite(x) -> float | None:
    """A JSON-safe float: non-finite values (NaN/inf) become None (JSON has no NaN)."""
    x = float(x)
    return x if np.isfinite(x) else None


def _avg_offdiag_corr(sub_returns: np.ndarray) -> float | None:
    """Mean of the pairwise (off-diagonal) correlations for a returns sub-matrix.

    Returns None when there aren't at least two assets or every pair is undefined
    (e.g. a constant/zero-variance column over the subset)."""
    if sub_returns.ndim != 2 or sub_returns.shape[1] < 2 or sub_returns.shape[0] < 2:
        return None
    c = np.corrcoef(sub_returns, rowvar=False)
    vals = c[np.triu_indices_from(c, k=1)]
    vals = vals[np.isfinite(vals)]
    return float(vals.mean()) if len(vals) else None


def _corr_matrix(sub_returns: np.ndarray) -> list | None:
    """JSON-safe correlation matrix (non-finite cells -> None) for a returns subset."""
    if sub_returns.shape[0] < 2 or sub_returns.shape[1] < 2:
        return None
    c = np.round(np.corrcoef(sub_returns, rowvar=False), 3)
    return [[(_finite(v)) for v in row] for row in np.atleast_2d(c)]


# Rolling-correlation window (observations) by data frequency; falls back to daily.
_ROLL_WINDOW = {252: 63, 52: 26, 12: 6}
STRESS_PCT = 0.20  # the deepest-underwater 20% of days count as "crisis"


def correlation_regimes(returns: pd.DataFrame, w: np.ndarray, ppy: int) -> dict:
    """Correlation-regime diagnostic for the selected portfolio.

    Two views of the same idea — diversification tends to fade in a crash:
      * a rolling average pairwise correlation through time, with the portfolio's
        drawdown alongside it, so correlation spikes line up with downturns;
      * average pairwise correlation (and a full matrix) in "normal" periods vs the
        worst drawdowns, where "crisis" = the deepest-underwater ~20% of days.

    Pure and backward-looking; all figures are hypothetical.
    """
    assets = list(returns.columns)
    r = returns.to_numpy()
    t, n = r.shape
    notes: list[str] = []

    # Selected portfolio's drawdown path (same recipe as historical_stats).
    port = r @ w
    growth = np.cumprod(1 + port)
    peak = np.maximum.accumulate(growth)
    dd = growth / peak - 1.0  # <= 0

    # ---- rolling average correlation (thinned to ~250 points) ----
    win = _ROLL_WINDOW.get(ppy, 63)
    win = max(10, min(win, t // 3))
    rolling = {"dates": [], "avg_corr": [], "drawdown": []}
    if n < 2:
        notes.append("Rolling correlation needs at least two assets.")
    elif t < win + 5:
        notes.append("Not enough history for a rolling correlation line.")
    else:
        stride = max(1, (t - win) // 250)
        idx = returns.index
        for end in range(win, t + 1, stride):
            rolling["dates"].append(idx[end - 1].strftime("%Y-%m-%d"))
            rolling["avg_corr"].append(_finite_round(_avg_offdiag_corr(r[end - win:end])))
            rolling["drawdown"].append(_finite_round(dd[end - 1]))

    # ---- normal vs crisis split by drawdown depth ----
    thr = float(np.quantile(dd, STRESS_PCT))
    stress = dd <= thr
    normal = ~stress
    stress_days, normal_days = int(stress.sum()), int(normal.sum())

    avg_normal = avg_stress = matrix_normal = matrix_stress = None
    min_pts = max(n, 8)
    if n < 2:
        pass  # note already added above
    elif dd.min() > -1e-6:
        notes.append("The portfolio never fell below its starting peak — no drawdown to analyse.")
    elif stress_days < min_pts or normal_days < min_pts:
        notes.append("Not enough drawdown history for a reliable crisis correlation.")
    else:
        avg_normal = _finite_round(_avg_offdiag_corr(r[normal]))
        avg_stress = _finite_round(_avg_offdiag_corr(r[stress]))
        matrix_normal = _corr_matrix(r[normal])
        matrix_stress = _corr_matrix(r[stress])

    return {
        "assets": assets,
        "window": win,
        "stress_pct": STRESS_PCT,
        "stress_days": stress_days,
        "normal_days": normal_days,
        "rolling": rolling,
        "avg_normal": avg_normal,
        "avg_stress": avg_stress,
        "matrix_normal": matrix_normal,
        "matrix_stress": matrix_stress,
        "notes": notes,
    }


def _finite_round(x, nd: int = 4) -> float | None:
    v = _finite(x) if x is not None else None
    return None if v is None else round(v, nd)


# ---------------------------------------------------------------- named stress tests

NIFTY_KEY = "NIFTY 50"
_STRESS_MIN_ROWS = 15  # a window needs at least this many trading days to be meaningful

# Peak → trough windows for each named crash (bounds; the trough is found inside).
STRESS_EPISODES = (
    {"key": "gfc_2008", "label": "2008 Global Financial Crisis", "start": "2008-01-01", "end": "2009-03-31"},
    {"key": "covid_2020", "label": "COVID-19 crash (March 2020)", "start": "2020-02-01", "end": "2020-04-30"},
    {"key": "bear_2022", "label": "2022 rate-hike drawdown", "start": "2021-10-01", "end": "2022-06-30"},
)


def _stress_panel(dates: list, values: np.ndarray) -> dict:
    """Drawdown depth, worst day, and a thinned path for one normalised value series."""
    values = np.asarray(values, dtype=float)
    peak = np.maximum.accumulate(values)
    dd = values / peak - 1.0
    rets = np.diff(values) / values[:-1]
    trough_i = int(dd.argmin())
    peak_i = int(values[: trough_i + 1].argmax())
    stride = max(1, len(values) // 120)
    panel = {
        "available": True,
        "max_drawdown": _finite_round(float(dd.min())),
        "total_return": _finite_round(float(values[-1] / values[0] - 1)),
        "peak_date": dates[peak_i].strftime("%Y-%m-%d"),
        "trough_date": dates[trough_i].strftime("%Y-%m-%d"),
        "worst_day": _finite_round(float(rets.min())) if len(rets) else None,
        "worst_day_date": dates[int(rets.argmin()) + 1].strftime("%Y-%m-%d") if len(rets) else None,
        "path": {
            "dates": [d.strftime("%Y-%m-%d") for d in dates[::stride]],
            "values": [_finite_round(v, 2) for v in values[::stride]],
        },
    }
    return panel


def _index_panel(series, start, end) -> dict:
    if series is None:
        return {"available": False, "reason": "Market data not loaded."}
    s = series.loc[start:end]
    if len(s) < _STRESS_MIN_ROWS:
        return {"available": False, "reason": "Not enough index history in this window."}
    v = s.to_numpy(dtype=float)
    panel = _stress_panel(list(s.index), v / v[0] * 100.0)
    panel["name"] = NIFTY_KEY
    return panel


def _portfolio_panel(reference: dict, assets: list, weights, start, end) -> dict:
    missing = [a for a in assets if a not in reference]
    if missing:
        return {"available": False, "missing": missing,
                "reason": "Add price history for: " + ", ".join(missing) + "."}
    frame = pd.DataFrame({a: reference[a] for a in assets}).loc[start:end].dropna()
    if len(frame) < _STRESS_MIN_ROWS:
        return {"available": False, "reason": "Not enough overlapping history in this window."}
    rets = frame.pct_change().dropna().to_numpy()
    n = len(assets)
    idx = list(frame.index)

    def build(rs):  # constant-weight (rebalanced) value path, normalised to 100
        values = 100.0 * np.concatenate([[1.0], np.cumprod(1.0 + rs)])
        return _stress_panel(idx, values)

    return {"available": True,
            "portfolio": build(rets @ np.asarray(weights, dtype=float)),
            "equal_weight": build(rets @ np.full(n, 1.0 / n))}


def stress_test(reference: dict, assets: list, weights, episodes=STRESS_EPISODES) -> dict:
    """Replay named historical crashes from the local reference library.

    For each episode returns a `market` panel (NIFTY 50, always shown when its data is
    loaded) and a `portfolio` panel (the optimized mix vs equal weight, shown when every
    asset's history is in the reference). Pure and entirely backward-looking.
    """
    nifty = reference.get(NIFTY_KEY) if reference else None
    out = []
    for ep in episodes:
        start, end = pd.Timestamp(ep["start"]), pd.Timestamp(ep["end"])
        out.append({
            "key": ep["key"], "label": ep["label"], "start": ep["start"], "end": ep["end"],
            "market": _index_panel(nifty, start, end),
            "portfolio": _portfolio_panel(reference, assets, weights, start, end),
        })
    return {"episodes": out, "has_reference": bool(reference),
            "reference_symbols": sorted(reference.keys()) if reference else []}


def summarize(inputs: MarketInputs, w: np.ndarray, risk_free: float) -> dict:
    ret, vol = port_return(w, inputs.mu), port_vol(w, inputs.cov)
    hist = historical_stats(inputs.returns, w, inputs.periods_per_year)
    return {
        "expected_return": ret,
        "volatility": vol,
        "sharpe": (ret - risk_free) / vol if vol > 0 else 0.0,
        "cagr": hist["cagr"],
        "max_drawdown": hist["max_drawdown"],
        "var_95": hist["var_95"],
        "cvar_95": hist["cvar_95"],
        "growth": hist["growth"],
    }
