import glob
import os

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import data, optimizer
from app.main import app

import base64

SAMPLE_DIR = os.path.join(os.path.dirname(__file__), "..", "sample_data")
SAMPLES = glob.glob(os.path.join(SAMPLE_DIR, "*.csv"))
BHAV_ZIPS = glob.glob(os.path.join(SAMPLE_DIR, "bhavcopy", "*.zip"))


def _b64(path):
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode()


@pytest.fixture(scope="module")
def inputs():
    return optimizer.estimate_inputs(data.demo_prices(years=3))


@pytest.mark.parametrize("objective", optimizer.OBJECTIVES)
def test_weights_valid(inputs, objective):
    w = optimizer.optimize(inputs, objective, 0.05, 0.0, 0.4)
    assert w.sum() == pytest.approx(1.0)
    assert (w >= -1e-9).all() and (w <= 0.4 + 1e-6).all()


def test_min_vol_beats_equal_weight(inputs):
    n = len(inputs.assets)
    w = optimizer.optimize(inputs, "min_volatility", 0.05, 0, 1)
    assert optimizer.port_vol(w, inputs.cov) <= optimizer.port_vol(np.full(n, 1 / n), inputs.cov) + 1e-9


def test_max_sharpe_beats_equal_weight(inputs):
    n = len(inputs.assets)
    rf = 0.05
    sharpe = lambda w: (optimizer.port_return(w, inputs.mu) - rf) / optimizer.port_vol(w, inputs.cov)
    w = optimizer.optimize(inputs, "max_sharpe", rf, 0, 1)
    assert sharpe(w) >= sharpe(np.full(n, 1 / n)) - 1e-9


def test_risk_parity_equalises_contributions(inputs):
    w = optimizer.optimize(inputs, "risk_parity", 0.05, 0, 1)
    rc = optimizer.risk_contributions(w, inputs.cov)
    assert np.allclose(rc, 1 / len(w), atol=0.01)


def test_infeasible_bounds_raise(inputs):
    with pytest.raises(optimizer.OptimizationError):
        optimizer.optimize(inputs, "min_volatility", 0.05, 0.0, 0.1)  # 6 x 10% < 100%


def test_frontier_is_monotonic(inputs):
    f = optimizer.efficient_frontier(inputs, 0, 1, points=10)
    rets = [p["return"] for p in f]
    assert len(f) >= 5 and rets == sorted(rets)


def test_parse_csv_roundtrip():
    prices = data.demo_prices(years=1).iloc[:, :3]
    df, warnings = data.parse_csv(prices.to_csv())
    assert list(df.columns) == list(prices.columns) and len(df) == len(prices)
    assert warnings == []


def test_parse_csv_rejects_garbage():
    with pytest.raises(data.DataError):
        data.parse_csv("a,b,c\nx,1,2\ny,3,4\n")


# ---- correlation-regime diagnostic ----

def test_correlation_regimes_structure(inputs):
    n = len(inputs.assets)
    w = np.full(n, 1 / n)
    cr = optimizer.correlation_regimes(inputs.returns, w, inputs.periods_per_year)
    assert cr["assets"] == inputs.assets
    assert cr["window"] > 0
    roll = cr["rolling"]
    assert len(roll["dates"]) == len(roll["avg_corr"]) == len(roll["drawdown"]) > 0
    assert cr["stress_days"] + cr["normal_days"] == len(inputs.returns)
    for v in (cr["avg_normal"], cr["avg_stress"]):
        assert v is None or -1.0 <= v <= 1.0
    for v in roll["avg_corr"]:
        assert v is None or -1.0 <= v <= 1.0


def test_correlation_regimes_detects_stress_spike():
    # Calm regime: two assets drift up on independent noise (near-zero correlation),
    # building a peak. Stress regime: a sustained sell-off driven by a shared factor
    # (correlations near 1) that keeps the portfolio underwater. The deepest-drawdown
    # days fall inside that regime, so crisis correlation should far exceed normal.
    rng = np.random.default_rng(0)
    calm, crash = 220, 100
    a = list(rng.normal(0.0006, 0.01, calm))
    b = list(rng.normal(0.0006, 0.01, calm))
    common = rng.normal(-0.008, 0.02, crash)  # shared down-market factor
    a += list(common + rng.normal(0, 0.001, crash))
    b += list(common + rng.normal(0, 0.001, crash))
    idx = pd.date_range("2022-01-03", periods=calm + crash, freq="B")
    returns = pd.DataFrame({"A": a, "B": b}, index=idx)
    cr = optimizer.correlation_regimes(returns, np.array([0.5, 0.5]), 252)
    assert cr["avg_normal"] is not None and cr["avg_stress"] is not None
    assert cr["avg_stress"] > cr["avg_normal"] + 0.3
    assert cr["matrix_stress"] is not None and cr["matrix_normal"] is not None


def test_correlation_regimes_short_history_no_crash():
    idx = pd.date_range("2024-01-01", periods=12, freq="B")
    returns = pd.DataFrame(
        {"A": np.linspace(0.001, 0.002, 12), "B": np.linspace(0.002, 0.001, 12)}, index=idx
    )
    cr = optimizer.correlation_regimes(returns, np.array([0.5, 0.5]), 252)
    assert cr["rolling"]["dates"] == []  # too short for a rolling line
    assert cr["notes"]  # explains why


# ---- named historical stress tests ----

def _archive_csv(symbol, rows):  # rows: list of ("01-Jan-2008", close)
    head = "Symbol,Series,Date,Close Price"
    body = [f"{symbol},EQ,{d},{c}" for d, c in rows]
    return "\n".join([head, *body]) + "\n"


def _nifty_csv(rows):  # rows: list of ("01-Jan-2008", close)
    head = "Index Name,Date,Open,High,Low,Close"
    body = [f"Nifty 50,{d},{c},{c},{c},{c}" for d, c in rows]
    return "\n".join([head, *body]) + "\n"


def test_stitch_archive_series_merges_same_symbol():
    f1 = ("a1.csv", _archive_csv("RELIANCE", [("01-Jan-2008", 100), ("02-Jan-2008", 101), ("03-Jan-2008", 102)]))
    f2 = ("a2.csv", _archive_csv("RELIANCE", [("03-Jan-2008", 999), ("04-Jan-2008", 103)]))  # overlap kept last
    out = data.stitch_archive_series([f1, f2])
    s = out["RELIANCE"]
    assert list(s.index.strftime("%Y-%m-%d")) == ["2008-01-01", "2008-01-02", "2008-01-03", "2008-01-04"]
    assert s.loc["2008-01-03"] == 999


def test_stitch_archive_series_applies_symbol_alias():
    # Infosys traded as INFOSYSTCH (2008) then INFY — history should merge under INFY.
    old = ("i08.csv", _archive_csv("INFOSYSTCH", [("02-Jan-2008", 1700), ("03-Jan-2008", 1680)]))
    new = ("i22.csv", _archive_csv("INFY", [("03-Jan-2022", 1850), ("04-Jan-2022", 1870)]))
    out = data.stitch_archive_series([old, new])
    assert "INFOSYSTCH" not in out and "INFY" in out
    assert len(out["INFY"]) == 4


def test_parse_index_series():
    name, s = data.parse_index_series([("nifty.csv", _nifty_csv([("01-Jan-2008", 6000), ("02-Jan-2008", 5900)]))])
    assert name == "Nifty 50"
    assert len(s) == 2 and s.iloc[0] == 6000


def test_load_reference(tmp_path):
    nd = tmp_path / "nifty"
    nd.mkdir()
    (nd / "nifty.csv").write_text(_nifty_csv([("01-Jan-2008", 6000), ("02-Jan-2008", 5900)]))
    ref = data.load_reference(str(tmp_path))
    assert "NIFTY 50" in ref and len(ref["NIFTY 50"]) == 2


def test_stress_test_market_only():
    dates = pd.bdate_range("2020-02-03", "2020-04-30")  # inside the COVID window
    n = len(dates)
    half = n // 2
    nifty = pd.Series(np.concatenate([np.linspace(100, 110, half), np.linspace(110, 77, n - half)]), index=dates)
    out = optimizer.stress_test({"NIFTY 50": nifty}, ["RELIANCE", "TCS"], [0.5, 0.5])
    assert out["has_reference"] is True
    covid = next(e for e in out["episodes"] if e["key"] == "covid_2020")
    assert covid["market"]["available"] and covid["market"]["max_drawdown"] < -0.2
    assert covid["portfolio"]["available"] is False and "RELIANCE" in covid["portfolio"]["missing"]
    gfc = next(e for e in out["episodes"] if e["key"] == "gfc_2008")
    assert gfc["market"]["available"] is False  # no 2008 data in this reference


def test_stress_test_portfolio_available():
    dates = pd.bdate_range("2020-02-03", "2020-04-30")
    n = len(dates)
    ref = {
        "NIFTY 50": pd.Series(np.linspace(100, 70, n), index=dates),
        "AAA": pd.Series(np.linspace(100, 60, n), index=dates),
        "BBB": pd.Series(np.linspace(100, 80, n), index=dates),
    }
    out = optimizer.stress_test(ref, ["AAA", "BBB"], [0.5, 0.5])
    covid = next(e for e in out["episodes"] if e["key"] == "covid_2020")
    assert covid["portfolio"]["available"] is True
    assert covid["portfolio"]["portfolio"]["max_drawdown"] < -0.2
    assert covid["portfolio"]["equal_weight"]["available"] is True


def test_stress_test_no_reference():
    out = optimizer.stress_test({}, ["AAA", "BBB"], [0.5, 0.5])
    assert out["has_reference"] is False and len(out["episodes"]) == len(optimizer.STRESS_EPISODES)
    assert all(e["market"]["available"] is False for e in out["episodes"])


def test_stress_episodes_catalogue():
    # Crashes and rate shocks, in date order, each a valid window with a known kind.
    eps = optimizer.STRESS_EPISODES
    keys = [e["key"] for e in eps]
    assert len(keys) == len(set(keys)) >= 8
    starts = [pd.Timestamp(e["start"]) for e in eps]
    assert starts == sorted(starts)
    for e in eps:
        assert pd.Timestamp(e["start"]) < pd.Timestamp(e["end"])
        assert e["kind"] in optimizer.STRESS_KINDS and e["note"]
    rate = {e["key"] for e in eps if e["kind"] == "rate"}
    assert {"taper_2013", "yields_2018", "bear_2022"} <= rate
    assert {"gfc_2008", "covid_2020"} <= {e["key"] for e in eps if e["kind"] == "crash"}


def test_stress_test_rate_shock_replay():
    # A falling series inside the 2013 taper-tantrum window replays under the "rate" kind.
    dates = pd.bdate_range("2013-05-01", "2013-09-30")
    n = len(dates)
    ref = {"AAA": pd.Series(np.linspace(100, 85, n), index=dates),
           "BBB": pd.Series(np.linspace(100, 95, n), index=dates)}
    out = optimizer.stress_test(ref, ["AAA", "BBB"], [0.5, 0.5])
    assert out["kinds"] == {"crash": "Market crash", "rate": "Rate shock"}
    taper = next(e for e in out["episodes"] if e["key"] == "taper_2013")
    assert taper["kind"] == "rate" and taper["kind_label"] == "Rate shock"
    assert taper["portfolio"]["available"] is True
    assert taper["portfolio"]["portfolio"]["max_drawdown"] == pytest.approx(-0.10, abs=0.01)
    covid = next(e for e in out["episodes"] if e["key"] == "covid_2020")
    assert covid["kind"] == "crash" and covid["portfolio"]["available"] is False


# ---- minimum-trade / tax-aware rebalancing ----

def _strat(plan, key):
    return next((s for s in plan["strategies"] if s["key"] == key), None)


def test_rebalance_full_hits_target_exactly():
    plan = optimizer.rebalance_plan(["A", "B", "C"], [0.5, 0.3, 0.2], [700, 200, 100])
    full = _strat(plan, "full")
    assert plan["total_value"] == pytest.approx(1000)
    assert full["max_residual_drift"] == pytest.approx(0.0, abs=1e-6)
    # to reach 50/30/20 from 70/20/10: sell 200 of A, buy 100 each of B and C
    by = {t["asset"]: t for t in full["trades"]}
    assert by["A"]["action"] == "sell" and by["A"]["amount"] == pytest.approx(200)
    assert by["B"]["action"] == "buy" and by["C"]["action"] == "buy"
    assert full["n_trades"] == 3 and full["sold_value"] == pytest.approx(200)


def test_rebalance_band_freezes_near_target_asset():
    # C sits at 19% vs a 20% target: inside a 5% band (band holds it) but not exactly on
    # target (the full rebalance still trades it), so the band cuts one transaction.
    plan = optimizer.rebalance_plan(["A", "B", "C"], [0.5, 0.3, 0.2], [650, 160, 190], band=0.05)
    band, full = _strat(plan, "band"), _strat(plan, "full")
    assert {t["asset"]: t for t in band["trades"]}["C"]["action"] == "hold"
    assert {t["asset"]: t for t in full["trades"]}["C"]["action"] != "hold"
    assert band["n_trades"] < full["n_trades"]


def test_rebalance_band_zero_matches_full():
    a = ["A", "B", "C"]
    w, v = [0.5, 0.3, 0.2], [650, 150, 200]
    full = _strat(optimizer.rebalance_plan(a, w, v, band=0.0), "full")
    band = _strat(optimizer.rebalance_plan(a, w, v, band=0.0), "band")
    assert band["traded_value"] == pytest.approx(full["traded_value"])
    assert band["n_trades"] == full["n_trades"]


def test_rebalance_cash_only_never_sells():
    plan = optimizer.rebalance_plan(["A", "B"], [0.5, 0.5], [800, 200], new_cash=400)
    cash = _strat(plan, "cash_only")
    assert cash is not None
    assert cash["sold_value"] == pytest.approx(0.0)
    assert all(t["action"] in ("buy", "hold") for t in cash["trades"])


def test_rebalance_tax_aware_reduces_realized_gain():
    # A is a big winner (bought at 100, now 900), B a modest one. Both overweight; the
    # target trims both. Full rebalance must sell A (realising a large gain); tax-aware
    # can lean on the band to sell less of the winner, so its realized gain is lower.
    a = ["A", "B", "C"]
    w = [0.2, 0.3, 0.5]
    v = [500, 300, 200]        # current 50/30/20 -> overweight A and B, underweight C
    basis = [100, 250, 200]    # A hugely appreciated, B slightly, C flat
    plan = optimizer.rebalance_plan(a, w, v, cost_basis=basis, band=0.1)
    full, tax = _strat(plan, "full"), _strat(plan, "tax_aware")
    assert plan["has_cost_basis"] is True and tax is not None
    assert full["realized_gain"] is not None and tax["realized_gain"] is not None
    assert tax["realized_gain"] <= full["realized_gain"] + 1e-6
    assert tax["max_residual_drift"] <= 0.1 + 1e-6
    assert "realized_gain_saving" in tax


def test_rebalance_no_basis_has_no_gain_and_no_tax_strategy():
    plan = optimizer.rebalance_plan(["A", "B"], [0.5, 0.5], [700, 300])
    assert plan["has_cost_basis"] is False
    assert _strat(plan, "tax_aware") is None
    assert _strat(plan, "full")["realized_gain"] is None


def test_rebalance_validation_errors():
    with pytest.raises(optimizer.OptimizationError):
        optimizer.rebalance_plan(["A", "B"], [0.5, 0.3], [100, 100])  # weights don't sum to 1
    with pytest.raises(optimizer.OptimizationError):
        optimizer.rebalance_plan(["A", "B"], [0.5, 0.5], [0, 0])  # nothing to rebalance


# ---- forward projection (hypothetical block-bootstrap Monte-Carlo) ----

def _proj_returns(mean, sd, n=400, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-01-04", periods=n, freq="B")
    return pd.DataFrame({"A": rng.normal(mean, sd, n), "B": rng.normal(mean, sd, n)}, index=idx)


def test_project_bands_monotone_and_shaped():
    r = _proj_returns(0.0004, 0.01)
    p = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252, horizon_years=1.0)
    b = p["bands"]
    assert set(b) == {"p5", "p25", "p50", "p75", "p95"}
    n = len(p["months"])
    assert all(len(b[k]) == n for k in b) and n > 1
    assert b["p5"][0] == b["p50"][0] == b["p95"][0] == 100  # everyone starts at 100
    for i in range(n):  # monotone across percentiles at each checkpoint
        assert b["p5"][i] <= b["p25"][i] <= b["p50"][i] <= b["p75"][i] <= b["p95"][i]
    t = p["terminal"]
    assert t["lo"] <= t["median"] <= t["hi"]


def test_project_deterministic_with_seed():
    r = _proj_returns(0.0003, 0.012)
    a = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252, seed=7)
    b = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252, seed=7)
    assert a["terminal"] == b["terminal"] and a["bands"] == b["bands"]


def test_project_bands_widen_with_horizon():
    r = _proj_returns(0.0003, 0.012)
    one = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252, horizon_years=1.0)
    two = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252, horizon_years=2.0)
    width = lambda t: t["p95"] - t["p5"]
    assert width(two["terminal"]) > width(one["terminal"])


def test_project_drift_moves_median():
    # Higher historical drift should lift the projected median (the median honestly tracks
    # the sample's *geometric* return, so vol drag can pull a zero-mean series below 100 —
    # that's expected, hence only the relative check).
    flat = optimizer.project_portfolio(_proj_returns(0.0, 0.008), np.array([0.5, 0.5]), 252)
    up = optimizer.project_portfolio(_proj_returns(0.003, 0.008), np.array([0.5, 0.5]), 252)
    assert up["terminal"]["median"] > flat["terminal"]["median"] + 10
    assert 60 < flat["terminal"]["median"] < 120  # sane range, no gross bug


def test_project_short_history_notes():
    r = _proj_returns(0.0004, 0.01, n=30)
    p = optimizer.project_portfolio(r, np.array([0.5, 0.5]), 252)
    assert p["bands"] == {} and p["notes"]


client = TestClient(app)


def test_api_demo():
    r = client.post("/api/optimize", json={"source": "demo", "max_weight": 0.4})
    assert r.status_code == 200
    body = r.json()
    assert sum(a["weight"] for a in body["allocation"]) == pytest.approx(1.0, abs=1e-4)
    assert body["frontier"] and body["growth"]["dates"]


def test_api_optimize_has_regime():
    r = client.post("/api/optimize", json={"source": "demo", "max_weight": 0.4})
    assert r.status_code == 200
    cr = r.json()["correlation_regime"]
    assert set(cr["assets"]) and "rolling" in cr and "avg_stress" in cr
    assert "matrix_stress" in cr and cr["window"] > 0
    assert len(cr["rolling"]["dates"]) == len(cr["rolling"]["avg_corr"])


def test_api_optimize_has_stress():
    r = client.post("/api/optimize", json={"source": "demo", "max_weight": 0.4})
    assert r.status_code == 200
    st = r.json()["stress"]
    assert {e["key"] for e in st["episodes"]} == {e["key"] for e in optimizer.STRESS_EPISODES}
    assert "has_reference" in st
    for e in st["episodes"]:
        assert "market" in e and "portfolio" in e


def test_api_stress_replays_uploaded_data():
    # A CSV whose history spans the COVID window: the portfolio panel replays from the user's
    # own data, and an uploaded NIFTY 50 file overlays the market — no server reference needed.
    dates = pd.bdate_range("2020-02-03", "2020-04-30")
    n = len(dates)
    a = np.linspace(100, 70, n) + np.sin(np.arange(n))   # ~30% fall with daily wiggle
    b = np.linspace(100, 82, n) + np.cos(np.arange(n))
    df = pd.DataFrame({"AAA": a, "BBB": b}, index=dates)
    df.index.name = "date"
    nifty = _nifty_csv([(d.strftime("%d-%b-%Y"), v) for d, v in zip(dates, np.linspace(100, 65, n))])

    r = client.post("/api/stress", json={"source": "csv", "csv_text": df.to_csv(),
                                         "nifty_csv": nifty, "max_weight": 0.7})
    assert r.status_code == 200, r.text
    body = r.json()
    covid = next(e for e in body["episodes"] if e["key"] == "covid_2020")
    assert covid["portfolio"]["available"] is True
    assert covid["portfolio"]["portfolio"]["max_drawdown"] < -0.1
    assert covid["market"]["available"] is True and covid["market"]["max_drawdown"] < -0.2
    # a window the uploaded data doesn't reach
    gfc = next(e for e in body["episodes"] if e["key"] == "gfc_2008")
    assert gfc["portfolio"]["available"] is False
    assert body["nifty_error"] is None


def test_api_stress_demo_out_of_range():
    r = client.post("/api/stress", json={"source": "demo", "max_weight": 0.4})
    assert r.status_code == 200
    body = r.json()
    assert {e["key"] for e in body["episodes"]} == {e["key"] for e in optimizer.STRESS_EPISODES}
    # demo data is recent/synthetic, so the 2008 replay can't be built from it
    gfc = next(e for e in body["episodes"] if e["key"] == "gfc_2008")
    assert gfc["portfolio"]["available"] is False


def test_api_stress_bad_nifty_reports_error():
    dates = pd.bdate_range("2020-02-03", "2020-04-30")
    df = pd.DataFrame({"AAA": np.linspace(100, 70, len(dates)),
                       "BBB": np.linspace(100, 90, len(dates))}, index=dates)
    df.index.name = "date"
    r = client.post("/api/stress", json={"source": "csv", "csv_text": df.to_csv(),
                                         "nifty_csv": "not,a,valid\nindex,file,here"})
    assert r.status_code == 200
    assert r.json()["nifty_error"]  # a friendly message, not a crash


def test_api_rebalance_structure():
    r = client.post("/api/rebalance", json={
        "assets": ["A", "B", "C"], "target_weights": [0.5, 0.3, 0.2],
        "current_values": [700, 200, 100], "cost_basis": [400, 150, 120],
        "new_cash": 200, "band": 0.05,
    })
    assert r.status_code == 200, r.text
    body = r.json()
    keys = {s["key"] for s in body["strategies"]}
    assert {"full", "band", "tax_aware", "cash_only"} <= keys
    assert body["total_value"] == pytest.approx(1200)
    assert body["has_cost_basis"] is True


def test_api_project_structure():
    r = client.post("/api/project", json={"source": "demo", "max_weight": 0.4, "horizon_years": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["bands"]) == {"p5", "p25", "p50", "p75", "p95"}
    assert body["terminal"]["lo"] <= body["terminal"]["median"] <= body["terminal"]["hi"]
    assert body["months"] and body["bands"]["p50"][0] == 100
    # a longer horizon widens the terminal band
    r2 = client.post("/api/project", json={"source": "demo", "max_weight": 0.4, "horizon_years": 2})
    w1 = body["terminal"]["p95"] - body["terminal"]["p5"]
    w2 = r2.json()["terminal"]["p95"] - r2.json()["terminal"]["p5"]
    assert w2 > w1


def test_api_rebalance_length_mismatch_is_422():
    r = client.post("/api/rebalance", json={
        "assets": ["A", "B"], "target_weights": [0.5, 0.5], "current_values": [100, 100, 100],
    })
    assert r.status_code == 422


def test_api_relaxes_tight_cap():
    r = client.post("/api/optimize", json={"source": "demo", "max_weight": 0.05})
    assert r.status_code == 200
    assert any("Max weight raised" in w for w in r.json()["warnings"])


def test_api_bad_csv_is_422():
    r = client.post("/api/optimize", json={"source": "csv", "csv_text": "nope"})
    assert r.status_code == 422


def test_tickers_source_removed():
    # The "tickers" source was removed from the tool; the API must reject it.
    r = client.post("/api/optimize", json={"source": "tickers", "tickers": ["TCS.NS"]})
    assert r.status_code == 422


def test_pages_served():
    assert client.get("/").status_code == 200  # landing
    assert client.get("/tool").status_code == 200  # optimizer
    assert client.get("/results").status_code == 200  # results guide
    assert client.get("/how").status_code == 200  # how-it-works
    assert client.get("/legal").status_code == 200
    assert client.get("/bonds").status_code == 200  # fixed-income tool (separate page)
    assert client.get("/demo").status_code == 200  # demo mini-tool
    assert b"WiseFolio" in client.get("/").content
    assert b"Try the demo" in client.get("/").content
    assert b"Results guide" in client.get("/results").content
    assert b"How it works" in client.get("/how").content
    assert b"convexity" in client.get("/bonds").content


def test_share_link_wiring():
    # Share links live entirely in the URL fragment (client-side). This guards the wiring: the
    # button and both notes exist on /tool, and the served script encodes/decodes the fragment.
    page = client.get("/tool").content
    for el in (b'id="shareLink"', b'id="shareNote"', b'id="linkNote"'):
        assert el in page
    js = client.get("/app.js").text
    for fn in ("function encodeShareLink", "function decodeShareLink", "function openSharedLink",
               '"hashchange"'):
        assert fn in js


# ---- NSE Security-wise archive parsing ----

def test_inr_number_parsing():
    import pandas as pd
    out = data._inr_to_number(pd.Series(["1,020.50", "68,91,893", "  12.3 "]))
    assert list(out) == [1020.50, 6891893.0, 12.3]


@pytest.mark.skipif(len(SAMPLES) < 2, reason="needs sample_data NSE files")
def test_parse_nse_archive_samples():
    files = [(os.path.basename(p), open(p, encoding="utf-8").read()) for p in SAMPLES]
    prices, warnings = data.parse_nse_archive(files)
    assert prices.shape[1] == len(files)  # one column per symbol
    assert (prices > 0).all().all()
    assert prices.index.is_monotonic_increasing


@pytest.mark.skipif(len(SAMPLES) < 2, reason="needs sample_data NSE files")
def test_api_prepare_then_optimize():
    files = [{"name": os.path.basename(p), "text": open(p, encoding="utf-8").read()} for p in SAMPLES]
    r = client.post("/api/prepare", json={"files": files})
    assert r.status_code == 200, r.text
    prepared = r.json()
    assert prepared["rows"] > 30 and len(prepared["assets"]) == len(files)
    # The combined CSV must flow straight into the optimizer.
    r2 = client.post("/api/optimize", json={"source": "csv", "csv_text": prepared["csv"]})
    assert r2.status_code == 200, r2.text


def test_api_prepare_rejects_single_file():
    r = client.post("/api/prepare", json={"files": [{"name": "a.csv", "text": "x"}]})
    assert r.status_code == 422  # min 2 files


def test_api_prepare_rejects_non_nse_csv():
    two = [{"name": f"f{i}.csv", "text": "date,price\n2024-01-01,100\n"} for i in range(2)]
    r = client.post("/api/prepare", json={"files": two})
    assert r.status_code == 422 and "Security-wise" in r.json()["detail"]


# ---- CM Bhavcopy (UDiFF zips) ----

@pytest.mark.skipif(len(BHAV_ZIPS) < 2, reason="needs sample bhavcopy zips")
def test_parse_bhavcopy_zips():
    items = [(os.path.basename(p), None, _b64(p)) for p in BHAV_ZIPS]
    prices, warnings = data.combine_nse_files(items, ["RELIANCE", "TCS", "INFY", "NOSUCH"], min_rows=2)
    assert set(prices.columns) == {"RELIANCE", "TCS", "INFY"}
    assert len(prices) == len(BHAV_ZIPS)  # one row per day
    assert any("NOSUCH" in w for w in warnings)
    assert (prices > 0).all().all()


def _udiff_day(date, closes):
    head = "TradDt,FinInstrmTp,TckrSymb,SctySrs,ClsPric"
    rows = [f"{date},STK,{sym},EQ,{px}" for sym, px in closes.items()]
    rows.append(f"{date},IDX,NIFTY,,25000")  # non-equity row that must be filtered out
    return "\n".join([head, *rows]) + "\n"


def _month_dates():
    return [f"2026-09-{d:02d}" for d in range(1, 23)]  # 22 trading days


def test_bhavcopy_monthly_zip_of_csvs():
    import io as _io, zipfile as _zip
    buf = _io.BytesIO()
    with _zip.ZipFile(buf, "w") as z:
        for d in _month_dates():
            z.writestr(f"BhavCopy_{d}.csv", _udiff_day(d, {"RELIANCE": 1200, "TCS": 2100, "ZZZ": 50}))
    b64 = base64.b64encode(buf.getvalue()).decode()
    prices, _ = data.combine_nse_files([("MONTH.zip", None, b64)], ["RELIANCE", "TCS"], min_rows=2)
    assert set(prices.columns) == {"RELIANCE", "TCS"} and len(prices) == 22


def test_bhavcopy_nested_zip_of_zips():
    import io as _io, zipfile as _zip
    outer = _io.BytesIO()
    with _zip.ZipFile(outer, "w") as z:
        for d in _month_dates():
            inner = _io.BytesIO()
            with _zip.ZipFile(inner, "w") as iz:
                iz.writestr(f"BhavCopy_{d}.csv", _udiff_day(d, {"RELIANCE": 1200, "TCS": 2100}))
            z.writestr(f"BhavCopy_{d}.csv.zip", inner.getvalue())
    b64 = base64.b64encode(outer.getvalue()).decode()
    prices, _ = data.combine_nse_files([("MONTH_NESTED.zip", None, b64)], ["RELIANCE", "TCS"], min_rows=2)
    assert set(prices.columns) == {"RELIANCE", "TCS"} and len(prices) == 22


def test_bhavcopy_single_multidate_csv():
    dates = _month_dates()
    head = "TradDt,FinInstrmTp,TckrSymb,SctySrs,ClsPric"
    rows = [f"{d},STK,{s},EQ,{100 + i}" for i, d in enumerate(dates) for s in ("RELIANCE", "TCS")]
    text = "\n".join([head, *rows]) + "\n"
    prices, _ = data.combine_nse_files([("month.csv", text, None)], ["RELIANCE", "TCS"], min_rows=2)
    assert len(prices) == 22


@pytest.mark.skipif(len(BHAV_ZIPS) < 2, reason="needs sample bhavcopy zips")
def test_api_prepare_bhavcopy_needs_symbols():
    files = [{"name": os.path.basename(p), "b64": _b64(p)} for p in BHAV_ZIPS]
    # No symbols → clear 422 telling the user to enter them.
    r = client.post("/api/prepare", json={"files": files, "symbols": []})
    assert r.status_code == 422 and "symbol" in r.json()["detail"].lower()
    # With symbols → combines, and warns that the history is short (few days).
    r2 = client.post("/api/prepare", json={"files": files, "symbols": ["RELIANCE", "TCS"]})
    assert r2.status_code == 200, r2.text
    body = r2.json()
    assert set(body["assets"]) == {"RELIANCE", "TCS"}
    assert any("trading days" in w for w in body["warnings"])
