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
