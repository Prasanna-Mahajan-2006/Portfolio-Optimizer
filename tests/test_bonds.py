import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import bonds
from app.main import app

client = TestClient(app)


# ---------------------------------------------------------------- pricing & known values


def test_par_bond_prices_at_face():
    # A bond priced at its coupon yield trades at par.
    p = bonds.price_from_ytm(100, 0.07, 10, 2, 0.07)
    assert p == pytest.approx(100.0, abs=1e-6)


def test_zero_coupon_macaulay_equals_maturity():
    a = bonds.bond_analytics(100, 0.0, 5, 2, 0.06)
    assert a["macaulay"] == pytest.approx(5.0, abs=1e-3)
    # Modified = Macaulay / (1 + y/m)
    assert a["modified"] == pytest.approx(5.0 / (1 + 0.06 / 2), abs=1e-3)


def test_coupon_bond_duration_below_maturity_and_convexity_positive():
    a = bonds.bond_analytics(100, 0.08, 10, 2, 0.07)
    assert 0 < a["macaulay"] < 10
    assert a["modified"] < a["macaulay"]  # modified is always shorter
    assert a["convexity"] > 0


def test_longer_maturity_has_more_duration_and_convexity():
    short = bonds.bond_analytics(100, 0.06, 3, 2, 0.06)
    long = bonds.bond_analytics(100, 0.06, 20, 2, 0.06)
    assert long["macaulay"] > short["macaulay"]
    assert long["convexity"] > short["convexity"]


def test_higher_coupon_shortens_duration():
    lo = bonds.bond_analytics(100, 0.03, 15, 2, 0.06)
    hi = bonds.bond_analytics(100, 0.09, 15, 2, 0.06)
    assert hi["macaulay"] < lo["macaulay"]


def test_ytm_price_round_trip():
    y = 0.0725
    price = bonds.price_from_ytm(100, 0.05, 8, 2, y)
    solved = bonds.ytm_from_price(100, 0.05, 8, 2, price)
    assert solved == pytest.approx(y, abs=1e-8)


# ---------------------------------------------------------------- portfolio & scenario


def _demo_bonds():
    return [
        {"label": "GS 2y", "face": 100, "coupon_rate": 0.065, "maturity_years": 2, "freq": 2, "ytm": 0.068, "quantity": 100},
        {"label": "GS 5y", "face": 100, "coupon_rate": 0.070, "maturity_years": 5, "freq": 2, "ytm": 0.071, "quantity": 100},
        {"label": "GS 10y", "face": 100, "coupon_rate": 0.072, "maturity_years": 10, "freq": 2, "ytm": 0.073, "quantity": 100},
    ]


def test_portfolio_duration_is_market_value_weighted():
    out = bonds.portfolio_duration(_demo_bonds())
    per = out["bonds"]
    mv = np.array([b["market_value"] for b in per])
    w = mv / mv.sum()
    expect_mod = float(np.sum(w * np.array([b["modified"] for b in per])))
    assert out["portfolio"]["modified"] == pytest.approx(expect_mod, abs=1e-3)
    assert out["portfolio"]["count"] == 3


def test_scenario_convexity_beats_duration_only():
    agg = bonds.portfolio_duration(_demo_bonds())
    sc = bonds.yield_shift_scenario(agg["_resolved"], shift_max_bps=200)
    i_up = sc["shift_bps"].index(200)
    full = sc["full_reprice"][i_up]
    dur = sc["duration_only"][i_up]
    conv = sc["duration_convexity"][i_up]
    # The second-order estimate is closer to the exact reprice than the first-order one.
    assert abs(conv - full) < abs(dur - full)
    # Convexity is a positive correction: for a rate rise the loss is smaller than duration-only.
    assert conv > dur


def test_scenario_symmetry_and_zero_point():
    agg = bonds.portfolio_duration(_demo_bonds())
    sc = bonds.yield_shift_scenario(agg["_resolved"], shift_max_bps=100)
    zero = sc["shift_bps"].index(0)
    assert sc["full_reprice"][zero] == pytest.approx(0.0, abs=1e-9)
    assert sc["duration_only"][zero] == pytest.approx(0.0, abs=1e-9)


def test_price_input_resolves_to_yield():
    price = bonds.price_from_ytm(100, 0.06, 7, 2, 0.065)
    out = bonds.portfolio_duration([
        {"label": "A", "face": 100, "coupon_rate": 0.06, "maturity_years": 7, "freq": 2, "price": price, "quantity": 1},
        {"label": "B", "face": 100, "coupon_rate": 0.06, "maturity_years": 7, "freq": 2, "ytm": 0.065, "quantity": 1},
    ])
    a, b = out["bonds"]
    assert a["ytm"] == pytest.approx(b["ytm"], abs=1e-6)


# ---------------------------------------------------------------- guardrails


def test_bad_frequency_raises():
    with pytest.raises(bonds.BondError):
        bonds.bond_analytics(100, 0.06, 5, 3, 0.06)


def test_negative_maturity_raises():
    with pytest.raises(bonds.BondError):
        bonds.bond_analytics(100, 0.06, -1, 2, 0.06)


def test_both_price_and_ytm_raises():
    with pytest.raises(bonds.BondError):
        bonds.portfolio_duration([
            {"label": "A", "maturity_years": 5, "coupon_rate": 0.06, "ytm": 0.06, "price": 100},
        ])


def test_single_bond_works():
    out = bonds.analyze_bonds([
        {"label": "solo", "face": 100, "coupon_rate": 0.07, "maturity_years": 5, "freq": 2, "ytm": 0.07},
    ])
    assert out["portfolio"]["count"] == 1
    assert out["bonds"][0]["weight"] == pytest.approx(1.0)


# ---------------------------------------------------------------- API


def test_api_bonds_structure():
    r = client.post("/api/bonds", json={"bonds": _demo_bonds(), "shift_max_bps": 200})
    assert r.status_code == 200, r.text
    d = r.json()
    assert {"portfolio", "bonds", "scenario"} <= d.keys()
    assert d["portfolio"]["modified"] > 0
    assert len(d["bonds"]) == 3
    sc = d["scenario"]
    assert len(sc["shift_bps"]) == len(sc["duration_only"]) == len(sc["full_reprice"])
    # No internal terms leak into the response.
    assert "_terms" not in d["bonds"][0]
    assert "_resolved" not in d


def test_api_bonds_requires_one_price_input():
    r = client.post("/api/bonds", json={"bonds": [
        {"label": "x", "maturity_years": 5, "coupon_rate": 0.06},  # neither ytm nor price
    ]})
    assert r.status_code == 422


def test_api_gsec_curve_disabled_by_default():
    r = client.get("/api/gsec-curve")
    assert r.status_code == 200
    d = r.json()
    assert d["enabled"] is False
    assert "message" in d
