"""Price data sources: synthetic demo, user-uploaded CSV, and (optionally) Yahoo Finance.

Yahoo Finance access via `yfinance` is DISABLED by default. Yahoo's terms restrict
commercial use and redistribution, so enable it (ENABLE_YFINANCE=1) only for
personal/local use. A public deployment should use a licensed data vendor.
"""

from __future__ import annotations

import base64
import io
import os
import zipfile

import numpy as np
import pandas as pd

MAX_ASSETS = 30
MIN_ROWS = 30
MAX_UPLOAD_FILES = 300  # Bhavcopy needs one file per trading day, so allow ~1yr
MAX_UNZIPPED_BYTES = 80_000_000  # guard against zip bombs across a request

YFINANCE_ENABLED = os.getenv("ENABLE_YFINANCE", "0") == "1"

# India G-Sec benchmark yield feed — DISABLED by default. Public *display* of a vendor's yield
# curve is a data-licensing question (see COMPLIANCE.md §4): RBI's published series are the most
# openly-redistributable Indian reference, while FBIL (the official G-Sec benchmark administrator)
# and CCIL license their curves. So this feed is off by default and meant for a personal/local
# build; a bare public deployment never calls it. The source URL is an env var so the vendor can
# be swapped without code changes.
GSEC_FEED_ENABLED = os.getenv("ENABLE_GSEC_FEED", "0").strip().lower() in ("1", "true", "yes", "on")
GSEC_FEED_URL = os.getenv("GSEC_FEED_URL", "").strip()


class DataError(ValueError):
    pass


def clean_prices(df: pd.DataFrame, min_rows: int = MIN_ROWS) -> tuple[pd.DataFrame, list[str]]:
    """Validate and tidy a wide price table. Returns (prices, warnings).

    `min_rows` is relaxed by the "prepare" step, which may legitimately produce a
    short table (e.g. a handful of Bhavcopy days); the optimize step enforces its own
    minimum history separately.
    """
    warnings: list[str] = []
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.loc[:, ~df.columns.duplicated()]
    df = df[~df.index.duplicated(keep="last")].sort_index()

    sparse = [c for c in df.columns if df[c].notna().mean() < 0.8]
    if sparse:
        warnings.append(f"Dropped assets with >20% missing prices: {', '.join(map(str, sparse))}")
        df = df.drop(columns=sparse)

    nonpos = [c for c in df.columns if (df[c] <= 0).any()]
    if nonpos:
        warnings.append(f"Dropped assets with zero/negative prices: {', '.join(map(str, nonpos))}")
        df = df.drop(columns=nonpos)

    df = df.ffill(limit=5).dropna(how="any")

    if df.shape[1] < 2:
        raise DataError("Need at least 2 assets with usable price history.")
    if df.shape[1] > MAX_ASSETS:
        raise DataError(f"Maximum {MAX_ASSETS} assets per run.")
    if len(df) < min_rows:
        raise DataError(f"Need at least {min_rows} overlapping price rows (got {len(df)}).")
    df.columns = [str(c).strip() for c in df.columns]
    return df, warnings


def parse_csv(text: str) -> tuple[pd.DataFrame, list[str]]:
    """CSV layout: first column = date, remaining columns = one price series per asset."""
    try:
        raw = pd.read_csv(io.StringIO(text))
    except Exception as exc:  # pandas raises many types here
        raise DataError(f"Could not read CSV: {exc}") from exc
    if raw.shape[1] < 3:
        raise DataError("CSV needs a date column plus at least 2 asset price columns.")
    dates = pd.to_datetime(raw.iloc[:, 0], errors="coerce", format="mixed", dayfirst=False)
    if dates.isna().mean() > 0.1:
        raise DataError("First column must contain dates (e.g. 2024-01-31).")
    keep = dates.notna().to_numpy()
    raw = raw.iloc[keep, 1:]
    raw.index = pd.DatetimeIndex(dates[keep], name="date")
    return clean_prices(raw)


# ---------------------------------------------------------------- NSE files

# NSE's "Security-wise Price Volume & Deliverable Position Data" export. Column
# headers carry trailing spaces and a BOM; numbers use Indian digit grouping
# ("1,20,345.60"); dates look like "24-Sep-2026". One file = one symbol's history.
NSE_ARCHIVE_COLS = {"symbol", "date", "close price"}


def _norm_cols(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [str(c).replace("﻿", "").strip().lower() for c in df.columns]
    return df


def _inr_to_number(s: pd.Series) -> pd.Series:
    """Parse Indian-grouped numeric strings ('1,20,345.60') to float."""
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False).str.strip(), errors="coerce")


def _read_archive_series(name: str, text: str) -> tuple[str, pd.Series]:
    """Parse one NSE Security-wise archive CSV into (symbol, date-indexed close Series)."""
    try:
        raw = _norm_cols(pd.read_csv(io.StringIO(text)))
    except Exception as exc:
        raise DataError(f"Could not read {name}: {exc}") from exc
    if not NSE_ARCHIVE_COLS.issubset(raw.columns):
        raise DataError(
            f"'{name}' isn't an NSE Security-wise archive file "
            "(it needs Symbol, Date and Close Price columns)."
        )
    if "series" in raw.columns:  # keep cash-market equity rows only
        raw = raw[raw["series"].astype(str).str.strip().str.upper() == "EQ"]
    symbol = str(raw["symbol"].iloc[0]).strip().upper() if len(raw) else name
    dates = pd.to_datetime(raw["date"].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce")
    close = _inr_to_number(raw["close price"])
    s = pd.Series(close.to_numpy(), index=dates).dropna()
    s = s[~s.index.isna()]
    if s.empty:
        raise DataError(f"No usable price rows found in '{name}'.")
    return symbol, s


def parse_nse_archive(
    files: list[tuple[str, str]], min_rows: int = MIN_ROWS
) -> tuple[pd.DataFrame, list[str]]:
    """Combine NSE Security-wise archive CSVs (one symbol each) into a wide close-price table.

    `files` is a list of (filename, text). Returns (prices, warnings) in the same
    shape as `parse_csv` — a date-indexed frame with one close-price column per symbol.
    """
    if len(files) < 2:
        raise DataError("Upload at least 2 files (one per stock) to build a portfolio.")

    series: dict[str, pd.Series] = {}
    warnings: list[str] = []
    for name, text in files:
        symbol, s = _read_archive_series(name, text)
        if symbol in series:
            warnings.append(f"'{symbol}' appears in more than one file; keeping the first.")
            continue
        series[symbol] = s

    if len(series) < 2:
        raise DataError("Need at least 2 different symbols across the files.")

    prices = pd.DataFrame(series)
    prices.index.name = "date"
    clean, w = clean_prices(prices, min_rows=min_rows)
    return clean, warnings + w


# NSE symbols that changed over time — map the old ticker to the current one so a
# company's history stitches together across the rename. Stress tests only ever measure
# *within* a single window, so joining the segments never crosses the gap. Extend as needed.
SYMBOL_ALIASES = {"INFOSYSTCH": "INFY"}  # Infosys Technologies -> Infosys


def stitch_archive_series(files: list[tuple[str, str]]) -> dict[str, pd.Series]:
    """Merge many Security-wise files into one date-sorted Series **per symbol**.

    Unlike `parse_nse_archive`, this stacks multiple files of the *same* symbol across
    date ranges (dropping duplicate dates, keeping the last) and does no cross-symbol
    alignment — used to build the reusable historical reference, where each symbol's
    coverage differs and gaps between episode windows are expected.
    """
    out: dict[str, list[pd.Series]] = {}
    for name, text in files:
        symbol, s = _read_archive_series(name, text)
        symbol = SYMBOL_ALIASES.get(symbol, symbol)
        out.setdefault(symbol, []).append(s)
    merged: dict[str, pd.Series] = {}
    for symbol, parts in out.items():
        s = pd.concat(parts)
        s = s[~s.index.isna()]
        s = s[~s.index.duplicated(keep="last")].sort_index()
        merged[symbol] = s
    return merged


# ---------------------------------------------------------------- index history (benchmark)

NIFTY_KEY = "NIFTY 50"


def parse_index_series(files: list[tuple[str, str]]) -> tuple[str, pd.Series]:
    """Parse NSE / niftyindices index history CSVs into (index name, close Series).

    Tolerant of column naming across sources: needs a date-like column and a close-like
    column ('Close' or 'Closing Index Value'). Dates are usually 'DD-Mon-YYYY'.
    """
    parts: list[pd.Series] = []
    name_out = NIFTY_KEY
    for name, text in files:
        try:
            raw = _norm_cols(pd.read_csv(io.StringIO(text)))
        except Exception as exc:
            raise DataError(f"Could not read {name}: {exc}") from exc
        cols = list(raw.columns)
        date_col = next((c for c in cols if c == "date" or "date" in c), None)
        close_col = next(
            (c for c in cols if c in ("close", "closing index value", "close price") or c.startswith("close")),
            None,
        )
        if not date_col or not close_col:
            raise DataError(
                f"'{name}' isn't a recognised index-history file (needs Date and Close columns)."
            )
        if "index name" in cols and len(raw):
            nm = str(raw["index name"].iloc[0]).strip()
            if nm:
                name_out = nm
        raw_dates = raw[date_col].astype(str).str.strip()
        dates = None
        for fmt in ("%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%d-%m-%Y"):  # niftyindices uses "28 Nov 2008"
            d = pd.to_datetime(raw_dates, format=fmt, errors="coerce")
            if d.isna().mean() < 0.5:
                dates = d
                break
        if dates is None:  # last resort: let pandas infer
            dates = pd.to_datetime(raw_dates, errors="coerce", dayfirst=True)
        s = pd.Series(_inr_to_number(raw[close_col]).to_numpy(), index=dates).dropna()
        s = s[~s.index.isna()]
        if not s.empty:
            parts.append(s)
    if not parts:
        raise DataError("No usable index rows found.")
    s = pd.concat(parts)
    s = s[~s.index.duplicated(keep="last")].sort_index()
    return name_out, s


def _read_dir_csvs(directory: str) -> list[tuple[str, str]]:
    """Read every .csv under a directory (recursively) as (filename, text)."""
    if not os.path.isdir(directory):
        return []
    out = []
    for root, _dirs, files in os.walk(directory):
        for fn in sorted(files):
            if fn.lower().endswith(".csv"):
                with open(os.path.join(root, fn), encoding="utf-8-sig", errors="replace") as fh:
                    out.append((fn, fh.read()))
    return out


def _reference_root(root: str | None) -> str:
    return root or os.path.join(os.path.dirname(__file__), "reference")


def reference_present(root: str | None = None) -> bool:
    """True if any reference CSV exists on disk (used to prompt about the deploy gate)."""
    base = _reference_root(root)
    for sub in ("nifty", "stocks"):
        d = os.path.join(base, sub)
        if os.path.isdir(d):
            for _r, _ds, files in os.walk(d):
                if any(f.lower().endswith(".csv") for f in files):
                    return True
    return False


def load_reference(root: str | None = None) -> dict[str, pd.Series]:
    """Load the local historical reference used for named stress tests.

    Reads `<root>/nifty/*.csv` (as the NIFTY 50 benchmark) and `<root>/stocks/*.csv`
    (Security-wise archives, stitched per symbol). Returns {symbol: close Series}, or an
    empty dict when the folder is absent — the tool works fine without it. This data is
    kept out of the repo (gitignored); populate it once. See app/reference/README.md.
    """
    root = _reference_root(root)
    ref: dict[str, pd.Series] = {}
    nifty_files = _read_dir_csvs(os.path.join(root, "nifty"))
    if nifty_files:
        try:
            _, s = parse_index_series(nifty_files)
            if len(s):
                ref[NIFTY_KEY] = s
        except DataError:
            pass
    stock_files = _read_dir_csvs(os.path.join(root, "stocks"))
    if stock_files:
        try:
            for sym, s in stitch_archive_series(stock_files).items():
                if len(s):
                    ref[sym] = s
        except DataError:
            pass
    return ref


# ---------------------------------------------------------------- CM Bhavcopy

# NSE "CM-UDiFF Common Bhavcopy" (current) and the legacy CM bhavcopy are single-day,
# all-stocks files. We keep cash-market EQ stocks, pull the close for the symbols the
# user asked for, and stack the days into a history. Numbers are plain (no grouping).
def _bhavcopy_extract(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """Long [date, symbol, close] of EQ stocks from one bhavcopy file (UDiFF or legacy)."""
    cols = set(df.columns)
    if {"tckrsymb", "clspric", "traddt"} <= cols:  # UDiFF
        sub = df
        if "fininstrmtp" in cols:  # STK = cash-market stock (drop indices/derivatives)
            sub = sub[sub["fininstrmtp"].astype(str).str.strip().str.upper() == "STK"]
        if "sctysrs" in cols:
            sub = sub[sub["sctysrs"].astype(str).str.strip().str.upper() == "EQ"]
        dates = pd.to_datetime(sub["traddt"].astype(str).str.strip(), format="%Y-%m-%d", errors="coerce")
        symbol, close = sub["tckrsymb"], sub["clspric"]
    elif {"symbol", "close", "timestamp"} <= cols:  # legacy (pre-UDiFF)
        sub = df
        if "series" in cols:
            sub = sub[sub["series"].astype(str).str.strip().str.upper() == "EQ"]
        # legacy dates look like "24-SEP-2026"; title-case so %b matches
        dates = pd.to_datetime(
            sub["timestamp"].astype(str).str.strip().str.title(), format="%d-%b-%Y", errors="coerce"
        )
        symbol, close = sub["symbol"], sub["close"]
    else:
        raise DataError(f"'{name}' isn't a recognised CM Bhavcopy layout (UDiFF or legacy).")
    return pd.DataFrame({
        "date": dates,
        "symbol": symbol.astype(str).str.strip().str.upper(),
        "close": _inr_to_number(close),
    }).dropna()


def parse_bhavcopy_files(
    files: list[tuple[str, str]], symbols: list[str], min_rows: int = MIN_ROWS
) -> tuple[pd.DataFrame, list[str]]:
    """Stack daily CM Bhavcopy files into a wide close-price table for the chosen symbols."""
    wanted = {s.strip().upper() for s in symbols if s and s.strip()}
    if len(wanted) < 2:
        raise DataError("Enter at least 2 stock symbols to include (e.g. RELIANCE, TCS, INFY).")

    records = []
    for name, text in files:
        try:
            df = _norm_cols(pd.read_csv(io.StringIO(text)))
        except Exception as exc:
            raise DataError(f"Could not read {name}: {exc}") from exc
        long = _bhavcopy_extract(name, df)
        hit = long[long["symbol"].isin(wanted)]
        if not hit.empty:
            records.append(hit)

    if not records:
        raise DataError("None of those symbols were found in the uploaded Bhavcopy files (equity series).")

    long = pd.concat(records, ignore_index=True).drop_duplicates(["date", "symbol"], keep="last")
    wide = long.pivot(index="date", columns="symbol", values="close").sort_index()
    wide.index.name = "date"

    warnings: list[str] = []
    missing = wanted - set(wide.columns)
    if missing:
        warnings.append(f"Not found in the files: {', '.join(sorted(missing))}.")
    if wide.shape[1] < 2:
        raise DataError("Need at least 2 of the requested symbols present in the files.")

    clean, w = clean_prices(wide, min_rows=min_rows)
    return clean, warnings + w


def _add_csv(name: str, text: str, out: list, budget: list[int]) -> None:
    budget[0] -= len(text)
    if budget[0] < 0:
        raise DataError("Uploaded files are too large in total.")
    out.append((name, text))


def _expand_zip(name: str, raw: bytes, out: list, budget: list[int], depth: int) -> None:
    """Recursively pull CSVs out of a .zip, descending into nested zips (monthly archives)."""
    if depth > 3:
        raise DataError(f"'{name}' has too many levels of nested zips.")
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception as exc:
        raise DataError(f"'{name}' is not a valid .zip file.") from exc
    members = [m for m in zf.infolist() if not m.is_dir()]
    csvs = [m for m in members if m.filename.lower().endswith(".csv")]
    zips = [m for m in members if m.filename.lower().endswith(".zip")]
    if not csvs and not zips:
        raise DataError(f"'{name}' contains no CSV files.")
    for m in csvs:
        if m.file_size > budget[0]:
            raise DataError("Uploaded files are too large in total.")
        _add_csv(m.filename, zf.read(m).decode("utf-8-sig", errors="replace"), out, budget)
    for m in zips:  # a monthly archive can be a zip of daily zips
        _expand_zip(m.filename, zf.read(m), out, budget, depth + 1)


def _expand_uploads(items: list[tuple[str, str | None, str | None]]) -> list[tuple[str, str]]:
    """Turn uploaded (name, text, b64) tuples into (name, csv_text).

    `b64` carries binary uploads (zips), which are unzipped — including nested zips and
    monthly archives that hold many days. A single CSV holding several dates is fine too:
    the Bhavcopy parser keys every row by its own date, so multi-day files just work.
    """
    out: list[tuple[str, str]] = []
    budget = [MAX_UNZIPPED_BYTES]
    for name, text, b64 in items:
        if b64:
            try:
                raw = base64.b64decode(b64)
            except Exception as exc:
                raise DataError(f"Could not decode '{name}': {exc}") from exc
            if name.lower().endswith(".zip"):
                _expand_zip(name, raw, out, budget, depth=0)
            else:
                _add_csv(name, raw.decode("utf-8-sig", errors="replace"), out, budget)
        elif text is not None:
            _add_csv(name, text, out, budget)
    if not out:
        raise DataError("No readable CSV files were found in the upload.")
    return out


def _looks_like_bhavcopy(columns: set[str]) -> bool:
    return {"tckrsymb", "clspric"} <= columns or {"symbol", "close", "timestamp"} <= columns


def combine_nse_files(
    items: list[tuple[str, str | None, str | None]], symbols: list[str], min_rows: int = MIN_ROWS
) -> tuple[pd.DataFrame, list[str]]:
    """Dispatch uploaded NSE files to the right combiner based on their layout.

    Security-wise archive → per-symbol join; CM Bhavcopy (UDiFF/legacy) → stack days
    for the requested `symbols`. `items` are (name, text, b64) tuples.
    """
    files = _expand_uploads(items)
    try:
        header = _norm_cols(pd.read_csv(io.StringIO(files[0][1]), nrows=0))
    except Exception as exc:
        raise DataError(f"Could not read '{files[0][0]}': {exc}") from exc
    if _looks_like_bhavcopy(set(header.columns)):
        return parse_bhavcopy_files(files, symbols, min_rows=min_rows)
    return parse_nse_archive(files, min_rows=min_rows)


# ---------------------------------------------------------------- bond term files (fixed income)

# Column-name aliases for a bond-terms CSV (e.g. an NSE debt-segment export the user downloads).
# Matched case-insensitively after stripping BOM/spaces. The user owns the rights to any file they
# upload (same model as the price CSVs) — this is pure reshaping, no advice and no security picks.
_BOND_ALIASES = {
    "label": ("label", "name", "security", "securityname", "description", "descriptor", "symbol", "isin", "scrip"),
    "coupon": ("coupon", "couponrate", "coupon rate", "coupon%", "coupon (%)", "couponpct", "coupon_rate"),
    "maturity_years": ("maturityyears", "maturity years", "maturity (yrs)", "maturityyrs", "tenor", "tenoryears", "tenor (yrs)", "years", "termyears"),
    "maturity_date": ("maturitydate", "maturity date", "maturity", "maturitydt", "redemptiondate", "redemption date", "redemption"),
    "freq": ("freq", "frequency", "couponfrequency", "coupon frequency", "couponsperyear", "payfrequency", "payment frequency"),
    "ytm": ("ytm", "yield", "yield%", "yield (%)", "yieldtomaturity", "ytm%", "yieldpct"),
    "price": ("price", "cleanprice", "clean price", "dirtyprice", "lastprice", "ltp", "tradedprice"),
    "quantity": ("quantity", "qty", "units", "facevalue", "face value", "amount", "nominal", "holding"),
}
_FREQ_WORDS = {"annual": 1, "annually": 1, "yearly": 1, "semiannual": 2, "semi-annual": 2, "semi annual": 2,
               "halfyearly": 2, "half-yearly": 2, "quarterly": 4, "monthly": 12}
MAX_BONDS = 30


def _bond_col(cols: list[str], key: str) -> str | None:
    """Find the column for a bond field: exact alias first, then a loose 'contains' fallback."""
    names = _BOND_ALIASES[key]
    for n in names:
        if n in cols:
            return n
    for c in cols:
        collapsed = c.replace(" ", "").replace("_", "")
        if any(n.replace(" ", "").replace("_", "") in collapsed for n in names):
            return c
    return None


def _to_pct(v: float) -> float:
    """Normalise a rate to a percent number for the entry table (0.071 -> 7.1; 7.1 -> 7.1)."""
    return v * 100.0 if abs(v) <= 1.0 else v


def parse_bond_csv(text: str) -> tuple[list[dict], str, list[str]]:
    """Parse a bond-terms CSV into entry-table rows. Returns (rows, mode, warnings).

    Recognised columns (case-insensitive, tolerant of NSE-style headers): a name/ISIN, coupon
    rate, a maturity in years *or* a maturity date, coupon frequency, a yield *or* price, and a
    quantity/face value. Rows are shaped for the bond tool's table: coupon and yield as percents,
    maturity in years, freq in {1,2,4,12}. `mode` is "yield" unless only prices are present.
    """
    try:
        raw = _norm_cols(pd.read_csv(io.StringIO(text)))
    except Exception as exc:
        raise DataError(f"Could not read the bond file: {exc}") from exc
    if raw.empty:
        raise DataError("The bond file has no rows.")
    cols = list(raw.columns)

    c_label = _bond_col(cols, "label")
    c_coupon = _bond_col(cols, "coupon")
    c_myears = _bond_col(cols, "maturity_years")
    c_mdate = _bond_col(cols, "maturity_date")
    c_freq = _bond_col(cols, "freq")
    c_ytm = _bond_col(cols, "ytm")
    c_price = _bond_col(cols, "price")
    c_qty = _bond_col(cols, "quantity")

    if c_coupon is None or (c_myears is None and c_mdate is None):
        raise DataError("The file needs at least a coupon column and a maturity (years or date) column.")
    if c_ytm is None and c_price is None:
        raise DataError("The file needs a yield (YTM) or a price column for each bond.")

    warnings: list[str] = []
    today = pd.Timestamp.today().normalize()
    mode = "yield" if c_ytm is not None else "price"
    rows: list[dict] = []
    for _, r in raw.iterrows():
        # maturity in years
        maturity = None
        if c_myears is not None:
            m = _inr_to_number(pd.Series([r[c_myears]])).iloc[0]
            if pd.notna(m):
                maturity = float(m)
        if maturity is None and c_mdate is not None:
            s = str(r[c_mdate]).strip()
            d = pd.NaT
            for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y"):
                d = pd.to_datetime(s, format=fmt, errors="coerce")
                if pd.notna(d):
                    break
            if pd.isna(d):
                d = pd.to_datetime(s, errors="coerce", dayfirst=True)
            if pd.notna(d):
                maturity = round(max((d - today).days, 0) / 365.25, 4)
        if not maturity or maturity <= 0:
            continue  # skip rows without a usable maturity (headers, matured/blank lines)

        coupon = _inr_to_number(pd.Series([r[c_coupon]])).iloc[0]
        if pd.isna(coupon):
            continue
        row = {"label": str(r[c_label]).strip() if c_label else f"Bond {len(rows) + 1}",
               "coupon": round(_to_pct(float(coupon)), 4),
               "maturity": maturity, "freq": 2, "yield": "", "price": "", "quantity": 100}
        if c_freq is not None:
            fv = str(r[c_freq]).strip().lower()
            if fv in _FREQ_WORDS:
                row["freq"] = _FREQ_WORDS[fv]
            else:
                fnum = _inr_to_number(pd.Series([r[c_freq]])).iloc[0]
                if pd.notna(fnum) and int(fnum) in (1, 2, 4, 12):
                    row["freq"] = int(fnum)
        if c_ytm is not None:
            y = _inr_to_number(pd.Series([r[c_ytm]])).iloc[0]
            if pd.notna(y):
                row["yield"] = round(_to_pct(float(y)), 4)
        if c_price is not None:
            p = _inr_to_number(pd.Series([r[c_price]])).iloc[0]
            if pd.notna(p):
                row["price"] = round(float(p), 4)
        if c_qty is not None:
            q = _inr_to_number(pd.Series([r[c_qty]])).iloc[0]
            if pd.notna(q) and q > 0:
                row["quantity"] = round(float(q), 4)
        rows.append(row)
        if len(rows) >= MAX_BONDS:
            warnings.append(f"Only the first {MAX_BONDS} bonds were imported.")
            break

    if not rows:
        raise DataError("No usable bond rows found (need a coupon, a maturity and a yield or price).")
    # If we picked yield mode but some rows lack a yield, note it (the user can fill them in).
    if mode == "yield" and any(rw["yield"] == "" for rw in rows):
        warnings.append("Some rows had no yield — enter it, or switch to Price.")
    return rows, mode, warnings


def demo_prices(years: int = 5, seed: int = 7) -> pd.DataFrame:
    """Synthetic, clearly-fictional asset prices so the tool works with zero setup."""
    specs = {  # name: (annual drift, annual vol)
        "DEMO_LARGECAP": (0.11, 0.17),
        "DEMO_MIDCAP": (0.14, 0.23),
        "DEMO_SMALLCAP": (0.16, 0.30),
        "DEMO_INTL_EQ": (0.09, 0.16),
        "DEMO_GOVT_BOND": (0.065, 0.04),
        "DEMO_GOLD": (0.08, 0.14),
    }
    n_days = 252 * years
    rng = np.random.default_rng(seed)
    base = np.array([
        [1.0, 0.8, 0.7, 0.5, -0.1, 0.0],
        [0.8, 1.0, 0.8, 0.5, -0.1, 0.0],
        [0.7, 0.8, 1.0, 0.4, -0.1, 0.0],
        [0.5, 0.5, 0.4, 1.0, 0.0, 0.1],
        [-0.1, -0.1, -0.1, 0.0, 1.0, 0.2],
        [0.0, 0.0, 0.0, 0.1, 0.2, 1.0],
    ])
    drift = np.array([s[0] for s in specs.values()]) / 252
    vol = np.array([s[1] for s in specs.values()]) / np.sqrt(252)
    shocks = rng.standard_normal((n_days, len(specs))) @ np.linalg.cholesky(base).T
    rets = drift - 0.5 * vol**2 + shocks * vol
    prices = 100 * np.exp(np.cumsum(rets, axis=0))
    index = pd.bdate_range(end="2025-12-31", periods=n_days)
    return pd.DataFrame(prices, index=index, columns=list(specs))


def fetch_yahoo(tickers: list[str], years: int) -> tuple[pd.DataFrame, list[str]]:
    if not YFINANCE_ENABLED:
        raise DataError("Live ticker download is disabled on this server. Upload a CSV instead.")
    try:
        import yfinance as yf
    except ImportError as exc:
        raise DataError("yfinance is not installed on this server.") from exc

    tickers = [t.strip().upper() for t in tickers if t.strip()]
    if not 2 <= len(tickers) <= MAX_ASSETS:
        raise DataError(f"Enter between 2 and {MAX_ASSETS} tickers.")
    data = yf.download(tickers, period=f"{years}y", auto_adjust=True, progress=False)
    if data.empty:
        raise DataError("No data returned. Check tickers (NSE: RELIANCE.NS, BSE: 500325.BO).")
    prices = data["Close"] if isinstance(data.columns, pd.MultiIndex) else data[["Close"]]
    missing = [t for t in tickers if t not in prices.columns or prices[t].isna().all()]
    prices, warnings = clean_prices(prices.drop(columns=missing, errors="ignore"))
    if missing:
        warnings.insert(0, f"No data for: {', '.join(missing)}")
    return prices, warnings


# ---------------------------------------------------------------- India G-Sec yield feed (gated)


def _parse_curve_body(body: str) -> dict[float, float]:
    """Parse a curve payload into {tenor_years: yield_decimal}.

    Accepts JSON (``{"tenors": {"5": 7.1, ...}}`` or ``{"5": 7.1}``, or a list of
    ``{"tenor": 5, "yield": 7.1}``) and plain CSV/TSV ``tenor,yield`` rows. Yields given as
    percents (``7.1``) are converted to decimals (``0.071``); a header row is skipped.
    """
    import json

    body = (body or "").strip()
    pairs: list[tuple[float, float]] = []
    if body[:1] in "{[":
        try:
            obj = json.loads(body)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            src = obj.get("tenors", obj)
            if isinstance(src, dict):
                for k, v in src.items():
                    try:
                        pairs.append((float(k), float(v)))
                    except (TypeError, ValueError):
                        continue
        elif isinstance(obj, list):
            for row in obj:
                if isinstance(row, dict):
                    try:
                        pairs.append((float(row["tenor"]), float(row.get("yield", row.get("rate")))))
                    except (TypeError, ValueError, KeyError):
                        continue
    else:
        for line in body.splitlines():
            parts = [p.strip() for p in line.replace("\t", ",").split(",") if p.strip()]
            if len(parts) >= 2:
                try:
                    pairs.append((float(parts[0]), float(parts[1])))
                except ValueError:
                    continue  # header / non-numeric row
    out: dict[float, float] = {}
    for tenor, y in pairs:
        if tenor > 0:
            out[round(tenor, 4)] = y / 100.0 if abs(y) > 1.0 else y
    return dict(sorted(out.items()))


def fetch_gsec_curve() -> dict:
    """Fetch the India G-Sec benchmark yield curve from a public source. LOCAL / GATED.

    Returns ``{"as_of": "YYYY-MM-DD", "tenors": {years: yield_decimal}, "source": url}``.
    Disabled by default (``ENABLE_GSEC_FEED``); intended for a personal/local build. Public
    display of a vendor's curve is a data-licensing question (COMPLIANCE.md §4) — keep this off
    on any public deployment until that is cleared. The source is swappable via ``GSEC_FEED_URL``.
    """
    if not GSEC_FEED_ENABLED:
        raise DataError("The G-Sec yield feed is disabled on this server (a local/gated feature).")
    if not GSEC_FEED_URL:
        raise DataError(
            "No G-Sec feed source configured. Set GSEC_FEED_URL to a public curve endpoint "
            "(CSV or JSON of tenor-years to yield) you have the right to use."
        )
    import urllib.request

    try:
        with urllib.request.urlopen(GSEC_FEED_URL, timeout=15) as resp:  # noqa: S310 (operator-configured)
            body = resp.read().decode("utf-8-sig", errors="replace")
    except Exception as exc:
        raise DataError(f"Could not reach the G-Sec feed: {exc}") from exc
    tenors = _parse_curve_body(body)
    if not tenors:
        raise DataError("The G-Sec feed returned no usable tenor/yield rows.")
    return {
        "as_of": pd.Timestamp.today().strftime("%Y-%m-%d"),
        "tenors": tenors,
        "source": GSEC_FEED_URL,
    }
