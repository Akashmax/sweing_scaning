"""Per-stock feature engineering and the cross-sectional panel.

Every feature at date t uses only data up to and including t (rolling windows,
shifts), so the same panel drives both the live scan (last date) and the
backtest (historical dates) without look-ahead.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ind


def stock_features(df: pd.DataFrame, bench_close: pd.Series) -> pd.DataFrame:
    o, h, l, c, v = df["open"], df["high"], df["low"], df["close"], df["volume"]
    f = pd.DataFrame(index=df.index)
    f["open"], f["high"], f["low"], f["close"], f["volume"] = o, h, l, c, v
    f["bars"] = np.arange(1, len(df) + 1)

    # liquidity
    f["value_cr"] = c * v / 1e7
    f["adtv20"] = f["value_cr"].rolling(20, min_periods=20).mean()

    # trend
    f["ema20"], f["ema50"], f["ema200"] = ind.ema(c, 20), ind.ema(c, 50), ind.ema(c, 200)
    f["ema50_slope"] = f["ema50"] / f["ema50"].shift(10) - 1
    f["adx"], f["pdi"], f["mdi"] = ind.adx(h, l, c, 14)
    _, st_dir = ind.supertrend(h, l, c, 10, 3.0)
    f["st_up"] = st_dir > 0

    # momentum
    f["rsi"] = ind.rsi(c, 14)
    f["rsi_prev"] = f["rsi"].shift(1)
    f["macd"], f["macd_sig"], f["macd_hist"] = ind.macd(c)
    f["hist_prev"] = f["macd_hist"].shift(1)
    f["roc20"] = c / c.shift(20) - 1
    # medium-term price momentum (the factor that held up best in testing):
    # 6-month return, and 12-month return skipping the latest month
    f["mom126"] = c / c.shift(126) - 1
    f["mom252"] = c.shift(21) / c.shift(252) - 1

    # volatility
    f["atr"] = ind.atr(h, l, c, 14)
    f["atr_pct"] = f["atr"] / c * 100
    _, _, _, bbw = ind.bollinger(c, 20, 2.0)
    f["bbw"] = bbw
    f["bbw_pct"] = bbw.rolling(126, min_periods=100).rank(pct=True)
    rng = h - l
    f["nr7"] = rng <= rng.rolling(7, min_periods=7).min()

    # volume / accumulation
    vol20 = v.rolling(20, min_periods=20).mean().shift(1)
    f["vol_ratio"] = v / vol20.replace(0, np.nan)
    chg = c.diff()
    up_vol = v.where(chg > 0, 0.0).rolling(20, min_periods=20).sum()
    dn_vol = v.where(chg < 0, 0.0).rolling(20, min_periods=20).sum()
    f["ud_ratio"] = up_vol / dn_vol.replace(0, np.nan)
    f["obv"] = ind.obv(c, v)
    f["obv_ema20"] = ind.ema(f["obv"], 20)
    f["obv_hi20"] = f["obv"] >= f["obv"].rolling(20, min_periods=20).max()

    # relative strength vs benchmark
    b = bench_close.reindex(df.index).ffill()
    f["rs20"] = f["roc20"] - (b / b.shift(20) - 1)
    f["rs60"] = (c / c.shift(60) - 1) - (b / b.shift(60) - 1)
    rs_line = c / b
    f["rs_line_hi"] = rs_line >= rs_line.rolling(60, min_periods=60).max() * 0.98

    # structure / levels
    f["hh20"] = h.rolling(20, min_periods=20).max().shift(1)
    f["hh55"] = h.rolling(55, min_periods=55).max().shift(1)
    f["hi52"] = h.rolling(250, min_periods=120).max()
    f["dist52"] = c / f["hi52"] - 1
    f["prev_close"] = c.shift(1)
    f["prev_high"] = h.shift(1)
    f["gap_pct"] = o / f["prev_close"] - 1
    f["chg_pct"] = c / f["prev_close"] - 1
    f["close_pos"] = ((c - l) / rng.replace(0, np.nan)).fillna(0.5)
    f["touch_ema20"] = (l <= f["ema20"] + 0.5 * f["atr"]).astype(float).rolling(3, min_periods=1).max() > 0
    f["ext_atr"] = (c - f["ema20"]) / f["atr"]
    return f


def build_panel(prices: dict[str, pd.DataFrame], bench_close: pd.Series,
                sectors: dict[str, str]) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    """Returns (panel, per_symbol_features).

    panel: long DataFrame with one row per (date, symbol), plus cross-sectional
    ranks computed within each date: rs20_pct, rs60_pct, roc20_pct, mom126_pct,
    mom252_pct, slope_pct, sector_pct. Stocks without enough history for a
    momentum window get a neutral 0.5 for that rank.
    """
    per_sym: dict[str, pd.DataFrame] = {}
    frames = []
    for sym, df in prices.items():
        if len(df) < 60:
            continue
        f = stock_features(df, bench_close)
        per_sym[sym] = f
        g = f.copy()
        g["symbol"] = sym
        g["sector"] = sectors.get(sym, "Unknown")
        frames.append(g)
    panel = pd.concat(frames)
    panel.index.name = "date"
    panel = panel.reset_index()

    by_date = panel.groupby("date")
    panel["rs20_pct"] = by_date["rs20"].rank(pct=True)
    panel["rs60_pct"] = by_date["rs60"].rank(pct=True)
    panel["roc20_pct"] = by_date["roc20"].rank(pct=True)
    for col, out in (("mom126", "mom126_pct"), ("mom252", "mom252_pct"), ("ema50_slope", "slope_pct")):
        panel[out] = by_date[col].rank(pct=True).fillna(0.5)

    sec = panel.groupby(["date", "sector"])["rs20_pct"].median().rename("sec_med").reset_index()
    sec["sector_pct"] = sec.groupby("date")["sec_med"].rank(pct=True)
    panel = panel.merge(sec[["date", "sector", "sector_pct"]], on=["date", "sector"], how="left")
    return panel, per_sym


def market_regime(bench: pd.DataFrame, vix: pd.DataFrame | None, panel: pd.DataFrame,
                  asof: pd.Timestamp) -> dict:
    """Classify the market on `asof` and return a position-size multiplier."""
    c = bench["close"].loc[:asof]
    e20, e50, e200 = ind.ema(c, 20).iloc[-1], ind.ema(c, 50).iloc[-1], ind.ema(c, 200).iloc[-1]
    last = c.iloc[-1]
    if last > e50 and e20 > e50:
        label, mult = "Bullish", 1.0
    elif last > e200:
        label, mult = "Neutral", 0.75
    else:
        label, mult = "Bearish", 0.5

    vix_last = None
    if vix is not None and not vix.empty:
        vv = vix["close"].loc[:asof]
        if len(vv):
            vix_last = float(vv.iloc[-1])
            if vix_last > 28:
                mult *= 0.5
            elif vix_last > 22:
                mult *= 0.75

    day = panel[panel["date"] == asof]
    valid = day.dropna(subset=["ema50"])
    breadth = float((valid["close"] > valid["ema50"]).mean() * 100) if len(valid) else None
    breadth200 = float((valid["close"] > valid["ema200"]).mean() * 100) if valid["ema200"].notna().any() else None
    notes = []
    if breadth is not None and breadth < 40:
        notes.append("Breadth kamzor (EMA50 ke upar <40% stocks) — selective rahein")
    if vix_last is not None and vix_last > 22:
        notes.append(f"India VIX {vix_last:.1f} — volatility high, size kam")
    return {
        "date": asof, "label": label, "mult": round(mult, 3), "nifty": float(last),
        "ema20": float(e20), "ema50": float(e50), "ema200": float(e200),
        "nifty_1m": float(last / c.iloc[-21] - 1) if len(c) > 21 else None,
        "vix": vix_last, "breadth50": breadth, "breadth200": breadth200, "notes": notes,
    }
