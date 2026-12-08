"""Data loading: index constituents, daily prices (Yahoo via yfinance) and NSE delivery data.

Everything is cached under the cache directory so repeated runs on the same day
are fast and do not hammer the data sources.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import pickle
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

log = logging.getLogger("swing")

IST = timezone(timedelta(hours=5, minutes=30))
MARKET_CLOSE_SETTLED = (15, 45)  # after 15:45 IST the day's candle is treated as final
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120 Safari/537.36"}

INDEX_URLS = {
    "nifty50": "https://niftyindices.com/IndexConstituent/ind_nifty50list.csv",
    "nifty100": "https://niftyindices.com/IndexConstituent/ind_nifty100list.csv",
    "nifty200": "https://niftyindices.com/IndexConstituent/ind_nifty200list.csv",
    "nifty500": "https://niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    "midcap150": "https://niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv",
    "smallcap250": "https://niftyindices.com/IndexConstituent/ind_niftysmallcap250list.csv",
}
SEED_DIR = Path(__file__).with_name("seed")   # bundled constituent lists (fallback when offline)
BENCHMARK = "^NSEI"
VIX = "^INDIAVIX"


def now_ist() -> datetime:
    return datetime.now(IST)


def _session_settled(ts: datetime) -> bool:
    return (ts.hour, ts.minute) >= MARKET_CLOSE_SETTLED


# --------------------------------------------------------------------------- universe
def load_universe(spec: str, cache_dir: Path, refresh: bool = False) -> pd.DataFrame:
    """Return DataFrame[Symbol, Company, Industry] for a spec like 'nifty200+smallcap250'
    or 'file:my_list.csv' (needs a Symbol column; Industry optional)."""
    if spec.startswith("file:"):
        df = pd.read_csv(spec[5:])
        if "Symbol" not in df.columns:
            raise ValueError("Custom universe CSV needs a 'Symbol' column")
        df["Company"] = df.get("Company Name", df.get("Company", df["Symbol"]))
        df["Industry"] = df.get("Industry", "Unknown")
        return df[["Symbol", "Company", "Industry"]].drop_duplicates("Symbol")

    frames = []
    for name in [p.strip().lower() for p in spec.split("+") if p.strip()]:
        if name not in INDEX_URLS:
            raise ValueError(f"Unknown index '{name}'. Choose from: {', '.join(INDEX_URLS)}")
        path = cache_dir / f"universe_{name}.csv"
        fresh = path.exists() and (time.time() - path.stat().st_mtime) < 7 * 86400
        if refresh or not fresh:
            try:
                r = requests.get(INDEX_URLS[name], headers=HEADERS, timeout=30)
                r.raise_for_status()
                pd.read_csv(io.BytesIO(r.content))  # validate before overwriting the cache
                path.write_bytes(r.content)
            except Exception as exc:  # network trouble -> cache, then the bundled list
                if not path.exists():
                    seed = SEED_DIR / path.name
                    if not seed.exists():
                        raise RuntimeError(f"Could not download {name} constituents and no cache: {exc}")
                    log.warning("Using bundled %s list (may be slightly outdated): %s", name, exc)
                    path = seed
                else:
                    log.warning("Using cached %s constituents (%s)", name, exc)
        df = pd.read_csv(path)
        df = df.rename(columns={"Company Name": "Company"})
        frames.append(df[["Symbol", "Company", "Industry"]])
    return pd.concat(frames).drop_duplicates("Symbol").reset_index(drop=True)


# --------------------------------------------------------------------------- prices
def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.columns = ["open", "high", "low", "close", "volume"]
    df = df.dropna(subset=["close", "high", "low"])
    df["open"] = df["open"].fillna(df["close"])
    df["volume"] = df["volume"].fillna(0.0)
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def _drop_partial_bar(df: pd.DataFrame, ts: datetime, include_today: bool) -> pd.DataFrame:
    if include_today or df.empty:
        return df
    today = pd.Timestamp(ts.date())
    if df.index[-1] == today and not _session_settled(ts):
        return df.iloc[:-1]
    return df


def download_prices(tickers: list[str], period: str, cache_dir: Path, refresh: bool = False,
                    include_today: bool = False, batch: int = 100) -> dict[str, pd.DataFrame]:
    """Download daily OHLCV for Yahoo tickers. Returns {ticker: DataFrame}.

    Cache rule: reuse a same-day cache if it was written after the close settled,
    or is less than 30 minutes old.
    """
    import yfinance as yf  # imported lazily so unit tests don't need it
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)  # per-symbol noise; we report a summary

    ts = now_ist()
    key = hashlib.md5(",".join(sorted(tickers)).encode()).hexdigest()[:10]
    path = cache_dir / f"prices_{period}_{ts.date().isoformat()}_{key}.pkl"
    meta = path.with_suffix(".json")
    if path.exists() and meta.exists() and not refresh:
        info = json.loads(meta.read_text())
        written = datetime.fromisoformat(info["written"])
        if _session_settled(written) or (ts - written) < timedelta(minutes=30):
            with path.open("rb") as fh:
                data = pickle.load(fh)
            return {t: _drop_partial_bar(d, ts, include_today) for t, d in data.items()}

    out: dict[str, pd.DataFrame] = {}
    pending = list(dict.fromkeys(tickers))
    for attempt in range(3):
        missing = []
        for i in range(0, len(pending), batch):
            chunk = pending[i:i + batch]
            try:
                raw = yf.download(chunk, period=period, interval="1d", auto_adjust=True,
                                  group_by="ticker", threads=True, progress=False)
            except Exception as exc:
                log.warning("Batch download failed (%s); will retry", exc)
                missing.extend(chunk)
                continue
            for t in chunk:
                try:
                    sub = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                    df = _clean(sub)
                    if len(df) >= 30:
                        out[t] = df
                    else:
                        missing.append(t)
                except Exception:
                    missing.append(t)
        # a handful of missing symbols = delisted/renamed (retrying won't help);
        # many missing = rate limit or network trouble -> back off and retry
        if len(missing) <= 5 and not any(t.startswith("^") for t in missing):
            break
        pending = missing
        if attempt < 2:
            time.sleep(5 if attempt == 0 else 20)  # Yahoo sometimes rate-limits; back off
    if missing:
        shown = ", ".join(t.replace(".NS", "") for t in missing[:8]) + (" ..." if len(missing) > 8 else "")
        print(f"      note: {len(missing)} symbol(s) ka data nahi mila (delisted/renamed?): {shown}", flush=True)
    if len(missing) <= max(5, 0.05 * len(set(tickers))):  # don't cache a broken download
        with path.open("wb") as fh:
            pickle.dump(out, fh)
        meta.write_text(json.dumps({"written": ts.isoformat()}))
    return {t: _drop_partial_bar(d, ts, include_today) for t, d in out.items()}


# --------------------------------------------------------------------------- delivery
def load_delivery(trading_days: list[date], cache_dir: Path) -> pd.DataFrame:
    """NSE full bhavcopy (sec_bhavdata_full) for the given days, EQ series only.

    Returns long DataFrame[date, symbol, deliv_per, deliv_qty, traded_qty].
    Days that cannot be fetched (holiday, not yet published) are skipped.
    """
    bdir = cache_dir / "bhavcopy"
    bdir.mkdir(parents=True, exist_ok=True)
    frames = []
    for d in trading_days:
        fn = bdir / f"sec_bhavdata_full_{d.strftime('%d%m%Y')}.csv"
        if not fn.exists():
            url = f"https://nsearchives.nseindia.com/products/content/{fn.name}"
            try:
                r = requests.get(url, headers=HEADERS, timeout=30)
                if r.status_code != 200 or b"SYMBOL" not in r.content[:200]:
                    continue
                fn.write_bytes(r.content)
                time.sleep(0.4)  # be polite to the archive
            except Exception:
                continue
        try:
            df = pd.read_csv(fn, skipinitialspace=True)
        except Exception:
            continue
        df.columns = [c.strip() for c in df.columns]
        df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
        frames.append(pd.DataFrame({
            "date": pd.Timestamp(d),
            "symbol": df["SYMBOL"].astype(str).str.strip(),
            "deliv_per": pd.to_numeric(df["DELIV_PER"], errors="coerce"),
            "deliv_qty": pd.to_numeric(df["DELIV_QTY"], errors="coerce"),
            "traded_qty": pd.to_numeric(df["TTL_TRD_QNTY"], errors="coerce"),
        }))
    if not frames:
        return pd.DataFrame(columns=["date", "symbol", "deliv_per", "deliv_qty", "traded_qty"])
    return pd.concat(frames, ignore_index=True)
