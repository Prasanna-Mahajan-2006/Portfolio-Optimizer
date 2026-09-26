import glob
import os

import numpy as np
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


client = TestClient(app)


def test_api_demo():
    r = client.post("/api/optimize", json={"source": "demo", "max_weight": 0.4})
    assert r.status_code == 200
    body = r.json()
    assert sum(a["weight"] for a in body["allocation"]) == pytest.approx(1.0, abs=1e-4)
    assert body["frontier"] and body["growth"]["dates"]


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
    assert client.get("/how").status_code == 200  # how-it-works
    assert client.get("/legal").status_code == 200
    assert b"Launch the optimizer" in client.get("/").content
    assert b"How it works" in client.get("/how").content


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
