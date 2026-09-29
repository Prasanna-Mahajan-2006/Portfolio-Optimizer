"""Fixed-income analytics: bond pricing, Macaulay/modified duration and convexity.

Pure functions over user-defined bond terms (coupon, face, maturity, frequency, yield).
No I/O here, so this module is easy to test and reuse — the same split as `optimizer.py`.

Everything is a *descriptive risk sensitivity* on instruments the user defines: how a bond's
price moves when its yield moves. Nothing here recommends a security, ranks bonds, or predicts
where rates will go. The yield-shift scenario is a hypothetical first/second-order estimate that
assumes a parallel curve move and ignores credit, liquidity and embedded options — see COMPLIANCE.md
§1 and /legal §3.
"""

from __future__ import annotations

import numpy as np

VALID_FREQS = (1, 2, 4, 12)  # annual, semi-annual, quarterly, monthly coupons


class BondError(ValueError):
    """Raised when bond terms make the analytics impossible or nonsensical."""


def _rnd(x, nd: int = 4) -> float | None:
    """A JSON-safe rounded float: non-finite values (NaN/inf) become None."""
    x = float(x)
    return round(x, nd) if np.isfinite(x) else None


def _validate(face: float, coupon_rate: float, maturity_years: float, freq: int) -> tuple[int, int]:
    if freq not in VALID_FREQS:
        raise BondError(f"Coupon frequency must be one of {VALID_FREQS} per year.")
    if not (face > 0):
        raise BondError("Face value must be positive.")
    if not (maturity_years > 0):
        raise BondError("Maturity (years) must be positive.")
    if coupon_rate < 0:
        raise BondError("Coupon rate cannot be negative.")
    m = int(freq)
    n = int(round(maturity_years * m))
    if n < 1:
        raise BondError("Maturity is too short for even one coupon period.")
    return m, n


def bond_cashflows(
    face: float, coupon_rate: float, maturity_years: float, freq: int
) -> tuple[np.ndarray, np.ndarray]:
    """Return (times_in_years, cashflows) for a plain fixed-coupon bullet bond.

    `coupon_rate` is annual and decimal (0.07 = 7%). A zero-coupon bond (coupon_rate == 0)
    has a single terminal cashflow of `face`.
    """
    m, n = _validate(face, coupon_rate, maturity_years, freq)
    periods = np.arange(1, n + 1)
    coupon = face * coupon_rate / m
    cfs = np.full(n, coupon, dtype=float)
    cfs[-1] += face  # principal returned with the final coupon
    return periods / m, cfs


def price_from_ytm(
    face: float, coupon_rate: float, maturity_years: float, freq: int, ytm: float
) -> float:
    """Present value of the bond's cashflows discounted at `ytm` (annual, decimal)."""
    m, n = _validate(face, coupon_rate, maturity_years, freq)
    if 1.0 + ytm / m <= 1e-12:  # discount factor would be non-positive
        raise BondError("Yield is too negative to price this bond.")
    periods = np.arange(1, n + 1)
    _, cfs = bond_cashflows(face, coupon_rate, maturity_years, freq)
    disc = (1.0 + ytm / m) ** periods
    return float(np.sum(cfs / disc))


def ytm_from_price(
    face: float, coupon_rate: float, maturity_years: float, freq: int, price: float
) -> float:
    """Solve for the yield to maturity implied by `price` (Brent's method).

    Brackets a wide yield range; raises BondError if the price is unreachable (e.g. a price
    above the sum of undiscounted cashflows, which would need a large negative yield).
    """
    if not (price > 0):
        raise BondError("Bond price must be positive.")
    from scipy.optimize import brentq

    lo, hi = -0.99, 5.0  # -99% to +500% annual yield — generous bracket
    f = lambda y: price_from_ytm(face, coupon_rate, maturity_years, freq, y) - price
    try:
        f_lo, f_hi = f(lo), f(hi)
    except BondError:
        raise BondError("Could not solve a yield for that price.")
    if f_lo * f_hi > 0:
        raise BondError("That price implies a yield outside a sensible range — check the inputs.")
    return float(brentq(f, lo, hi, xtol=1e-10, maxiter=200))


def bond_analytics(
    face: float, coupon_rate: float, maturity_years: float, freq: int, ytm: float
) -> dict:
    """Price and interest-rate sensitivities for one bond at a given yield.

    Returns price, Macaulay duration (years), modified duration (years), convexity (years^2)
    and DV01 (price change per 1bp move in yield, in the bond's own currency/face units).
    All descriptive — how the price responds to a yield change, not a forecast or advice.
    """
    m, n = _validate(face, coupon_rate, maturity_years, freq)
    if 1.0 + ytm / m <= 1e-12:
        raise BondError("Yield is too negative to price this bond.")
    periods = np.arange(1, n + 1)
    times = periods / m
    _, cfs = bond_cashflows(face, coupon_rate, maturity_years, freq)
    y_per = ytm / m
    pv = cfs / (1.0 + y_per) ** periods
    price = float(pv.sum())
    if price <= 0:
        raise BondError("These terms produce a non-positive price.")

    macaulay = float(np.sum(times * pv) / price)          # years
    modified = macaulay / (1.0 + y_per)                    # years
    # Convexity in years^2: sum of t_period(t_period+1)*PV / (1+y/m)^2, scaled by price and m^2.
    convexity = float(np.sum(periods * (periods + 1) * pv) / (1.0 + y_per) ** 2 / price / m**2)
    dv01 = modified * price * 1e-4                          # price change per 1bp

    return {
        "price": _rnd(price, 4),
        "ytm": _rnd(ytm, 6),
        "macaulay": _rnd(macaulay, 4),
        "modified": _rnd(modified, 4),
        "convexity": _rnd(convexity, 4),
        "dv01": _rnd(dv01, 6),
        "periods": n,
    }


def _resolve_bond(b: dict) -> dict:
    """Normalise one input bond: resolve YTM (from price if needed) and market value.

    Input keys: label, face, coupon_rate (decimal), maturity_years, freq, quantity, and
    exactly one of `ytm` (decimal) or `price`. Returns the analytics plus label, quantity
    and market_value (price * quantity).
    """
    face = float(b.get("face", 100.0))
    coupon_rate = float(b.get("coupon_rate", 0.0))
    maturity_years = float(b.get("maturity_years", 0.0))
    freq = int(b.get("freq", 2))
    quantity = float(b.get("quantity", 1.0))
    if quantity <= 0:
        raise BondError("Quantity must be positive.")

    has_ytm = b.get("ytm") is not None
    has_price = b.get("price") is not None
    if has_ytm == has_price:
        raise BondError("Give exactly one of yield (YTM) or price for each bond.")
    if has_ytm:
        ytm = float(b["ytm"])
    else:
        ytm = ytm_from_price(face, coupon_rate, maturity_years, freq, float(b["price"]))

    a = bond_analytics(face, coupon_rate, maturity_years, freq, ytm)
    a["label"] = str(b.get("label") or "Bond")
    a["face"] = _rnd(face, 4)
    a["coupon_rate"] = _rnd(coupon_rate, 6)
    a["maturity_years"] = _rnd(maturity_years, 4)
    a["freq"] = freq
    a["quantity"] = _rnd(quantity, 4)
    a["market_value"] = _rnd(a["price"] * quantity, 4)
    # Keep the raw terms so the scenario can fully reprice each bond.
    a["_terms"] = (face, coupon_rate, maturity_years, freq, ytm, quantity)
    return a


def portfolio_duration(bonds: list[dict]) -> dict:
    """Aggregate a set of bonds into market-value-weighted duration and convexity.

    For a parallel yield shift the portfolio's modified duration and convexity are the
    market-value-weighted averages of the components — this is exact, not an approximation.
    Returns each bond's analytics (with its weight) plus the portfolio totals.
    """
    if not bonds:
        raise BondError("Add at least one bond.")
    resolved = [_resolve_bond(b) for b in bonds]
    mv = np.array([r["market_value"] for r in resolved], dtype=float)
    total_mv = float(mv.sum())
    if total_mv <= 0:
        raise BondError("Total market value must be positive.")
    weights = mv / total_mv

    def wavg(key: str) -> float:
        return float(np.sum(weights * np.array([r[key] for r in resolved], dtype=float)))

    port = {
        "market_value": _rnd(total_mv, 4),
        "macaulay": _rnd(wavg("macaulay"), 4),
        "modified": _rnd(wavg("modified"), 4),
        "convexity": _rnd(wavg("convexity"), 4),
        # Portfolio DV01 is the plain sum of the components' DV01s.
        "dv01": _rnd(float(np.sum([r["dv01"] for r in resolved])), 6),
        "count": len(resolved),
    }
    per_bond = []
    for r, w in zip(resolved, weights):
        row = {k: v for k, v in r.items() if k != "_terms"}
        row["weight"] = _rnd(float(w), 4)
        per_bond.append(row)
    return {"portfolio": port, "bonds": per_bond, "_resolved": resolved}


def yield_shift_scenario(resolved: list[dict], shift_max_bps: int = 200, step_bps: int = 25) -> dict:
    """Hypothetical parallel-yield-shift sensitivity for the whole portfolio.

    For each shift Δy this returns three views of the portfolio value change ΔP/P:
      * duration_only  : first-order,  -ModDur * Δy
      * duration_convexity : second-order,  -ModDur * Δy + 0.5 * Convexity * Δy^2
      * full_reprice   : exact — every bond re-priced at its own yield + Δy

    The gap between the estimates and the full reprice is exactly what convexity captures.
    Entirely hypothetical: a parallel shift, ignoring credit, liquidity and embedded options.
    """
    shift_max_bps = int(shift_max_bps)
    step_bps = int(step_bps)
    if not (25 <= shift_max_bps <= 500):
        raise BondError("Shift range must be between 25 and 500 basis points.")
    step_bps = max(5, min(step_bps, shift_max_bps))

    mv = np.array([r["market_value"] for r in resolved], dtype=float)
    total_mv = float(mv.sum())
    mod = float(np.sum(mv / total_mv * np.array([r["modified"] for r in resolved])))
    conv = float(np.sum(mv / total_mv * np.array([r["convexity"] for r in resolved])))

    bps = list(range(-shift_max_bps, shift_max_bps + 1, step_bps))
    if bps[-1] != shift_max_bps:
        bps.append(shift_max_bps)

    dur_only, dur_conv, full = [], [], []
    for b in bps:
        dy = b / 10000.0
        dur_only.append(_rnd(-mod * dy, 6))
        dur_conv.append(_rnd(-mod * dy + 0.5 * conv * dy**2, 6))
        new_mv = 0.0
        for r in resolved:
            face, coupon_rate, maturity_years, freq, ytm, quantity = r["_terms"]
            try:
                new_price = price_from_ytm(face, coupon_rate, maturity_years, freq, ytm + dy)
            except BondError:
                new_price = 0.0
            new_mv += new_price * quantity
        full.append(_rnd(new_mv / total_mv - 1.0, 6))

    return {
        "shift_bps": bps,
        "modified": _rnd(mod, 4),
        "convexity": _rnd(conv, 4),
        "duration_only": dur_only,
        "duration_convexity": dur_conv,
        "full_reprice": full,
    }


def analyze_bonds(bonds: list[dict], shift_max_bps: int = 200) -> dict:
    """End-to-end: per-bond analytics, portfolio aggregates, and the yield-shift scenario."""
    agg = portfolio_duration(bonds)
    scenario = yield_shift_scenario(agg["_resolved"], shift_max_bps=shift_max_bps)
    return {"portfolio": agg["portfolio"], "bonds": agg["bonds"], "scenario": scenario}
