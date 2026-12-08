"""Extra checks for the top candidates of a live scan: earnings date, basic
fundamentals and NSE delivery %. These need per-stock network calls, so they run
only on a shortlist and are not part of the backtest."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pandas as pd

from .config import Config
from .data import load_delivery

log = logging.getLogger("swing")


def earnings_info(ticker, asof: date) -> dict:
    try:
        cal = ticker.calendar or {}
        dates = [d for d in cal.get("Earnings Date", []) if d is not None]
        future = sorted(d for d in dates if d >= asof)
        if future:
            return {"earnings_date": future[0].isoformat(), "earnings_days": (future[0] - asof).days}
        return {"earnings_date": None, "earnings_days": None, "earnings_note": "date unavailable"}
    except Exception as exc:
        return {"earnings_date": None, "earnings_days": None, "earnings_note": f"error: {exc}"[:80]}


def fundamentals_info(ticker, is_financial: bool) -> dict:
    flags: list[str] = []
    out: dict = {}
    try:
        info = ticker.info or {}
    except Exception as exc:
        return {"fund_flags": [], "fund_note": f"unavailable ({str(exc)[:60]})"}
    eps = info.get("trailingEps")
    de = info.get("debtToEquity")  # Yahoo reports this in percent (150 = 1.5x)
    roe = info.get("returnOnEquity")
    out.update({"pe": info.get("trailingPE"), "eps": eps, "de": (de / 100 if de is not None else None),
                "roe": roe, "rev_growth": info.get("revenueGrowth"), "mcap_cr": (info.get("marketCap") or 0) / 1e7 or None})
    if eps is not None and eps < 0:
        flags.append("Loss-making (trailing EPS negative) — fundamental support kamzor")
    if not is_financial and de is not None and de > 150:
        flags.append(f"Debt/Equity {de/100:.1f}x — high leverage")
    out["fund_flags"] = flags
    return out


def delivery_stats(symbols: list[str], trading_days: list[date], cache_dir: Path) -> dict[str, dict]:
    d = load_delivery(trading_days, cache_dir)
    if d.empty:
        return {}
    d = d[d["symbol"].isin(symbols)].sort_values("date")
    out = {}
    for sym, g in d.groupby("symbol"):
        if g.empty:
            continue
        last = g.iloc[-1]
        prev = g.iloc[:-1]
        out[sym] = {
            "deliv_per": float(last["deliv_per"]) if pd.notna(last["deliv_per"]) else None,
            "deliv_avg": float(prev["deliv_per"].mean()) if len(prev) and prev["deliv_per"].notna().any() else None,
            "deliv_date": last["date"].date().isoformat(),
        }
    return out


def adjustments(extras: dict, cfg: Config) -> float:
    """Score adjustment (points) from enrichment data."""
    adj = 0.0
    days = extras.get("earnings_days")
    if days is not None and days <= cfg.earnings_window_days:
        adj -= 10
    for f in extras.get("fund_flags", []):
        adj -= 5 if f.startswith("Loss") else 3
    dp, avg = extras.get("deliv_per"), extras.get("deliv_avg")
    if dp is not None and avg is not None:
        if dp >= max(35, avg * 1.2):
            adj += 3
        if avg >= 50:
            adj += 2
        if dp < 25:
            adj -= 2
    return adj


def enrich(cands: pd.DataFrame, asof: date, trading_days: list[date], cfg: Config, cache_dir: Path) -> dict[str, dict]:
    """Returns {symbol: extras dict} for the given candidate rows."""
    import yfinance as yf

    syms = list(cands["symbol"])
    extras: dict[str, dict] = {s: {} for s in syms}
    if cfg.use_delivery:
        try:
            dl = delivery_stats(syms, trading_days[-(cfg.delivery_days + 1):], cache_dir)
            for s, v in dl.items():
                extras[s].update(v)
        except Exception as exc:
            log.warning("Delivery data unavailable: %s", exc)
    if cfg.use_earnings or cfg.use_fundamentals:
        def one(sym: str, sector: str) -> tuple[str, dict]:
            t = yf.Ticker(sym + ".NS")
            got: dict = {}
            if cfg.use_earnings:
                got.update(earnings_info(t, asof))
            if cfg.use_fundamentals:
                got.update(fundamentals_info(t, sector == "Financial Services"))
            time.sleep(0.2)
            return sym, got

        with ThreadPoolExecutor(max_workers=4) as pool:
            for sym, got in pool.map(lambda r: one(*r), zip(cands["symbol"], cands["sector"])):
                extras[sym].update(got)
    for s in syms:
        extras[s].setdefault("fund_flags", [])
        extras[s]["adj"] = adjustments(extras[s], cfg)
    return extras
