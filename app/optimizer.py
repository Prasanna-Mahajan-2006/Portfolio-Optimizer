"""Portfolio optimization core.

Pure functions over a price DataFrame (rows = dates, columns = assets).
No I/O here, so this module is easy to test and reuse.

All outputs are hypothetical and derived from historical data only.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import linprog, minimize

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

# Windows for each named episode (bounds; the peak and trough are found inside), in date order.
# `kind` groups them: "crash" = a broad equity sell-off; "rate" = a rate shock, i.e. a period when
# bond yields jumped (taper tantrum, 2018 yield spike, 2022 hikes). Every window is a real past
# period replayed from the user's own data — historical and descriptive, never a forecast.
STRESS_KINDS = {"crash": "Market crash", "rate": "Rate shock"}
STRESS_EPISODES = (
    {"key": "gfc_2008", "kind": "crash", "label": "2008 Global Financial Crisis",
     "start": "2008-01-01", "end": "2009-03-31",
     "note": "Lehman Brothers' collapse and a global credit freeze."},
    {"key": "euro_2011", "kind": "crash", "label": "2011 Eurozone debt crisis",
     "start": "2010-11-01", "end": "2011-12-31",
     "note": "European sovereign-debt stress and the US credit-rating downgrade, with high inflation at home."},
    {"key": "taper_2013", "kind": "rate", "label": "2013 taper tantrum",
     "start": "2013-05-01", "end": "2013-09-30",
     "note": "Signs the US Fed would slow its bond buying sent bond yields sharply higher and the rupee lower."},
    {"key": "china_2015", "kind": "crash", "label": "2015–16 China slowdown",
     "start": "2015-03-01", "end": "2016-02-29",
     "note": "China's growth scare and yuan devaluation weighed on emerging markets."},
    {"key": "yields_2018", "kind": "rate", "label": "2018 yield spike & IL&FS credit shock",
     "start": "2018-08-01", "end": "2018-10-31",
     "note": "Rising US and Indian bond yields, a weak rupee and the IL&FS default."},
    {"key": "covid_2020", "kind": "crash", "label": "COVID-19 crash (March 2020)",
     "start": "2020-02-01", "end": "2020-04-30",
     "note": "Pandemic lockdowns triggered a sharp, fast global sell-off."},
    {"key": "bear_2022", "kind": "rate", "label": "2022 rate-hike drawdown",
     "start": "2021-10-01", "end": "2022-06-30",
     "note": "Central banks, including the RBI and the US Fed, raised rates quickly to fight inflation."},
    {"key": "correction_2024", "kind": "crash", "label": "2024–25 market correction",
     "start": "2024-09-01", "end": "2025-04-30",
     "note": "Heavy foreign selling after record highs, then US tariff worries."},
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
    """Replay named historical episodes (market crashes and rate shocks) from a reference.

    For each episode returns a `market` panel (NIFTY 50, always shown when its data is
    loaded) and a `portfolio` panel (the optimized mix vs equal weight, shown when every
    asset's history is in the reference). Pure and entirely backward-looking.
    """
    nifty = reference.get(NIFTY_KEY) if reference else None
    out = []
    for ep in episodes:
        start, end = pd.Timestamp(ep["start"]), pd.Timestamp(ep["end"])
        kind = ep.get("kind", "crash")
        out.append({
            "key": ep["key"], "label": ep["label"], "start": ep["start"], "end": ep["end"],
            "kind": kind, "kind_label": STRESS_KINDS.get(kind, kind), "note": ep.get("note", ""),
            "market": _index_panel(nifty, start, end),
            "portfolio": _portfolio_panel(reference, assets, weights, start, end),
        })
    return {"episodes": out, "kinds": dict(STRESS_KINDS), "has_reference": bool(reference),
            "reference_symbols": sorted(reference.keys()) if reference else []}


# ---------------------------------------------------------------- rebalancing

_REBAL_EPS = 1e-6  # a change smaller than this (in the portfolio's currency) is "no trade"


def _trade_metrics(assets, current, final, cw, w, T, gain_rate) -> dict:
    """Per-asset trades and summary stats for moving `current` -> `final` (both in value).

    `gain_rate[i]` is the average-cost embedded-gain fraction per unit currently held
    (positive = a gain, negative = a loss), or None when no cost basis was supplied.
    Realized gain is netted over actual sells only; buys/holds realize nothing.
    """
    current = np.asarray(current, dtype=float)
    final = np.asarray(final, dtype=float)
    d = final - current
    trades, n_trades, sold, traded = [], 0, 0.0, 0.0
    realized = 0.0 if gain_rate is not None else None
    for i, a in enumerate(assets):
        amt = float(d[i])
        action = "hold" if abs(amt) < _REBAL_EPS else ("buy" if amt > 0 else "sell")
        if action != "hold":
            n_trades += 1
            traded += abs(amt)
            if action == "sell":
                sold += -amt
                if gain_rate is not None:
                    realized += (-amt) * float(gain_rate[i])
        trades.append({
            "asset": a,
            "action": action,
            "amount": _finite_round(abs(amt), 2),
            "from_weight": _finite_round(cw[i], 4),
            "to_weight": _finite_round(final[i] / T, 4) if T > 0 else None,
        })
    drift = float(np.max(np.abs(final / T - w))) if T > 0 else 0.0
    return {
        "trades": trades,
        "n_trades": n_trades,
        "sold_value": _finite_round(sold, 2),
        "traded_value": _finite_round(traded, 2),
        "turnover_pct": _finite_round(traded / T, 4) if T > 0 else None,
        "realized_gain": _finite_round(realized, 2) if realized is not None else None,
        "max_residual_drift": _finite_round(drift, 4),
    }


def rebalance_plan(assets, target_weights, current_values, cost_basis=None,
                   new_cash=0.0, band=0.05) -> dict:
    """Trades to move current holdings to a target allocation the user is already viewing.

    Pure arithmetic on the user's own numbers and a target they already chose from their
    stated objective — it suggests no securities and no weights; it is a rebalancing
    calculator, not advice. Compares strategies that trade off the number of transactions
    against realized capital gains and the use of new cash:

      * full      - rebalance to the exact target;
      * band      - leave assets already within a no-trade band untouched (fewest trades);
      * tax_aware - reach the target within the band while minimizing realized *gains*
                    (only when a cost basis is supplied);
      * cash_only - direct new money to underweight assets, never selling (only when
                    new cash > 0).

    All figures are hypothetical. Any realized-gain figure is an illustrative average-cost
    estimate that ignores tax lots, holding period and wash-sale rules — not tax advice.
    """
    assets = list(assets)
    n = len(assets)
    w = np.asarray(target_weights, dtype=float)
    v = np.asarray(current_values, dtype=float)
    if not (len(w) == len(v) == n) or n < 2:
        raise OptimizationError("assets, target_weights and current_values must have the same length (>= 2).")
    if np.any(v < -_REBAL_EPS):
        raise OptimizationError("Current holding values cannot be negative.")
    if abs(float(w.sum()) - 1.0) > 1e-3 or np.any(w < -1e-9):
        raise OptimizationError("Target weights must be non-negative and sum to 1.")
    band = float(band)
    if not (0.0 <= band <= 0.5):
        raise OptimizationError("The no-trade band must be between 0% and 50%.")
    new_cash = float(new_cash)
    if new_cash < 0:
        raise OptimizationError("New cash to add cannot be negative.")

    v = np.clip(v, 0.0, None)
    w = w / w.sum()  # defensive renormalisation
    V = float(v.sum())
    T = V + new_cash
    if T <= _REBAL_EPS:
        raise OptimizationError("Enter your current holdings (or some new cash) to rebalance.")
    t = w * T
    cw = v / V if V > 0 else np.full(n, np.nan)

    has_basis = cost_basis is not None
    gain_rate = None
    if has_basis:
        b = np.asarray(cost_basis, dtype=float)
        if len(b) != n:
            raise OptimizationError("cost_basis must match the number of assets.")
        with np.errstate(divide="ignore", invalid="ignore"):
            gain_rate = np.where(v > _REBAL_EPS, (v - b) / v, 0.0)

    notes: list[str] = []
    strategies = []

    # --- full: rebalance to the exact target
    strategies.append({"key": "full", "label": "Full rebalance",
                       **_trade_metrics(assets, v, t, cw, w, T, gain_rate)})

    # --- band: freeze assets already within the no-trade band; distribute the rest
    in_band = (np.abs(cw - w) <= band) if V > 0 else np.zeros(n, dtype=bool)
    out = ~in_band
    pool = T - float(v[in_band].sum())  # always >= new_cash >= 0
    w_out = float(w[out].sum())
    final_b = v.astype(float).copy()
    if out.any() and w_out > 1e-9:
        final_b[out] = np.clip(w[out] / w_out * pool, 0.0, None)
    elif pool > _REBAL_EPS:
        final_b = v + pool * w  # all within band but cash to deploy -> buy pro-rata
        notes.append("All holdings were within the no-trade band; new cash was added pro-rata to the target.")
    strategies.append({"key": "band", "label": "Fewest trades (no-trade band)",
                       **_trade_metrics(assets, v, final_b, cw, w, T, gain_rate)})

    # --- tax_aware: reach the target within the band, minimizing realized *gains*
    if has_basis:
        lo = np.clip((w - band) * T, 0.0, None)
        hi = (w + band) * T
        # vars: f (final value, n) then s (sold amount, n). minimise gains-weighted selling
        # (losses clamped to 0 so the LP stays convex and never over-harvests). A tiny
        # turnover term breaks ties toward trading less when there is no gain pressure.
        c = np.concatenate([np.zeros(n), np.maximum(gain_rate, 0.0) + 1e-4])
        A_ub = np.hstack([-np.eye(n), -np.eye(n)])  # -f - s <= -v  <=>  s >= v - f
        b_ub = -v
        A_eq = np.concatenate([np.ones(n), np.zeros(n)]).reshape(1, -1)
        bounds = [(lo[i], hi[i]) for i in range(n)] + [(0.0, None)] * n
        try:
            res = linprog(c, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=[T], bounds=bounds, method="highs")
        except Exception:  # pragma: no cover - solver edge cases
            res = None
        if res is not None and res.success:
            final_t = np.clip(res.x[:n], 0.0, None)
            final_t = final_t / final_t.sum() * T
            m = _trade_metrics(assets, v, final_t, cw, w, T, gain_rate)
            full_gain = strategies[0]["realized_gain"]
            if full_gain is not None and m["realized_gain"] is not None:
                m["realized_gain_saving"] = _finite_round(full_gain - m["realized_gain"], 2)
            strategies.append({"key": "tax_aware", "label": "Tax-aware (least realized gain)", **m})
        else:
            notes.append("Tax-aware optimization did not converge for these inputs; showing the other strategies.")

    # --- cash_only: buy toward the target with new cash, never selling
    if new_cash > _REBAL_EPS:
        short = np.clip(t - v, 0.0, None)
        total_short = float(short.sum())
        if total_short > _REBAL_EPS:
            add = short.copy() if new_cash >= total_short else new_cash * short / total_short
            final_c = v + add
            leftover = new_cash - float(add.sum())
            if leftover > _REBAL_EPS:
                final_c = final_c + leftover * w
        else:
            final_c = v + new_cash * w  # already at/above target everywhere -> spread pro-rata
        strategies.append({"key": "cash_only", "label": "Add cash only (no selling)",
                           **_trade_metrics(assets, v, final_c, cw, w, T, gain_rate)})

    return {
        "total_value": _finite_round(T, 2),
        "invested_value": _finite_round(V, 2),
        "new_cash": _finite_round(new_cash, 2),
        "band": _finite_round(band, 4),
        "has_cost_basis": has_basis,
        "target": [{"asset": a, "weight": _finite_round(w[i], 4)} for i, a in enumerate(assets)],
        "current": [{"asset": a, "value": _finite_round(v[i], 2), "weight": _finite_round(cw[i], 4)}
                    for i, a in enumerate(assets)],
        "strategies": strategies,
        "notes": notes,
    }


# ---------------------------------------------------------------- forward projection

_PROJ_PCTLS = (5, 25, 50, 75, 95)  # fan-chart bands


def project_portfolio(returns: pd.DataFrame, w: np.ndarray, ppy: int,
                      horizon_years: float = 1.0, interval: float = 0.8,
                      n_paths: int = 2000, seed: int = 12345) -> dict:
    """Hypothetical forward projection of a constant-weight portfolio, as a *range*.

    This is a simulation, not a forecast. It resamples the portfolio's OWN historical
    return-days (a circular block bootstrap that preserves autocorrelation and fat tails)
    to build many possible value paths, then reports percentile bands over time and a
    terminal prediction interval. It assumes the future resembles the past — which it may
    not — so the bands describe historical volatility only, never a promised outcome.

    Pure and reproducible (fixed seed). All figures hypothetical.
    """
    horizon_years = float(horizon_years)
    interval = float(min(max(interval, 0.5), 0.99))
    port = returns.to_numpy() @ np.asarray(w, dtype=float)  # periodic portfolio returns
    t = len(port)
    ppy = int(ppy) if ppy else 252
    H = max(1, round(horizon_years * ppy))
    L = max(5, round(ppy / 12)) if ppy >= 24 else 1  # ~monthly blocks; IID for coarse data
    notes: list[str] = []

    if t < max(60, L * 4):
        notes.append("Not enough history for a reliable projection — add more data.")
        return {"horizon_years": horizon_years, "interval": interval, "months": [],
                "bands": {}, "terminal": {}, "block": L, "n_paths": 0, "notes": notes}

    # --- circular block bootstrap: (n_paths, H) resampled returns ---
    rng = np.random.default_rng(seed)
    n_blocks = -(-H // L)  # ceil
    starts = rng.integers(0, t, size=(n_paths, n_blocks))
    # each block is L consecutive indices (mod t) from its start
    offsets = np.arange(L)
    idx = (starts[:, :, None] + offsets[None, None, :]) % t  # (n_paths, n_blocks, L)
    idx = idx.reshape(n_paths, n_blocks * L)[:, :H]
    sampled = port[idx]  # (n_paths, H)

    # value paths rebased to 100, with the starting point prepended
    growth = np.cumprod(1.0 + sampled, axis=1)
    values = np.concatenate([np.full((n_paths, 1), 1.0), growth], axis=1) * 100.0  # (n_paths, H+1)

    # --- checkpoints (~monthly) and percentile bands across paths ---
    n_ckpt = min(H, max(1, round(12 * horizon_years)))
    ckpt = np.unique(np.linspace(0, H, n_ckpt + 1).round().astype(int))
    months = [round(c / ppy * 12, 1) for c in ckpt]
    bands = {f"p{p}": [_finite_round(v, 2) for v in np.percentile(values[:, ckpt], p, axis=0)]
             for p in _PROJ_PCTLS}

    lo_p, hi_p = (1 - interval) / 2 * 100, (1 + interval) / 2 * 100
    term = values[:, -1]
    terminal = {f"p{p}": _finite_round(np.percentile(term, p), 2) for p in _PROJ_PCTLS}
    terminal["lo"] = _finite_round(np.percentile(term, lo_p), 2)
    terminal["hi"] = _finite_round(np.percentile(term, hi_p), 2)
    terminal["median"] = _finite_round(np.percentile(term, 50), 2)

    return {"horizon_years": horizon_years, "interval": interval, "months": months,
            "bands": bands, "terminal": terminal, "block": L, "n_paths": n_paths, "notes": notes}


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
