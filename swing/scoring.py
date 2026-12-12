"""Hard filters, component scores, setup detection and plain-language explanations.

Works on any slice of the panel (one row per stock), so the live scan and the
backtest share exactly the same rules.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config

SETUP_LABELS = {
    "breakout": "Breakout",
    "squeeze": "Squeeze (VCP/NR7)",
    "pullback": "Pullback to EMA20",
    "trend": "Trend continuation",
    "none": "No clear setup",
}


# --------------------------------------------------------------------------- filters
def apply_filters(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """Returns a Series with '' for stocks that pass, else the first failing reason."""
    checks = [
        (df["bars"] < cfg.min_bars, "history < 1 saal"),
        (df["close"] < cfg.min_price, f"price < ₹{cfg.min_price:.0f}"),
        (df["adtv20"] < cfg.min_adtv_cr, f"ADTV < ₹{cfg.min_adtv_cr:.0f} cr"),
        (df["ema200"].isna() | df["atr"].isna() | df["rsi"].isna(), "indicator data missing"),
    ]
    if cfg.require_uptrend:
        checks.append((~((df["close"] > df["ema200"]) & (df["ema50"] > df["ema200"])), "uptrend nahi (EMA200)"))
    checks += [
        (df["rsi"] > cfg.max_rsi, f"RSI > {cfg.max_rsi:.0f}"),
        (df["atr_pct"] < cfg.min_atr_pct, f"ATR% < {cfg.min_atr_pct}"),
        (df["atr_pct"] > cfg.max_atr_pct, f"ATR% > {cfg.max_atr_pct}"),
        (df["ext_atr"] > cfg.max_ext_atr, f"EMA20 se > {cfg.max_ext_atr} ATR upar (stretched)"),
    ]
    if cfg.min_sector_pct > 0 and "sector_pct" in df.columns:
        checks.append((df["sector_pct"].fillna(0.0) < cfg.min_sector_pct,
                       f"sector < top {(1 - cfg.min_sector_pct) * 100:.0f}%"))
    if cfg.min_rs_pct > 0 and "rs60_pct" in df.columns:
        checks.append((df["rs60_pct"].fillna(0.0) < cfg.min_rs_pct,
                       f"RS 3M < top {(1 - cfg.min_rs_pct) * 100:.0f}%"))
    reason = pd.Series("", index=df.index, dtype=object)
    for cond, text in reversed(checks):  # reversed so the earliest check wins
        reason = reason.mask(cond.fillna(True), text)
    return reason


# --------------------------------------------------------------------------- components
SETUP_POINTS = {"breakout": 1.0, "pullback": 0.8, "squeeze": 0.7, "trend": 0.5, "none": 0.0}


def _setups(df: pd.DataFrame, cfg: Config) -> pd.Series:
    """Name of the setup on the signal day (priority: breakout > pullback > squeeze > trend)."""
    c, e20, e50, e200 = df["close"], df["ema20"], df["ema50"], df["ema200"]
    breakout = ((c > df["hh20"]) & (df["vol_ratio"] >= cfg.breakout_vol_mult)
                & (df["close_pos"] >= 0.6) & (c / df["hh20"] - 1 <= cfg.breakout_max_ext)
                & (df["ext_atr"] <= cfg.breakout_max_atr_ext)
                & (df["chg_pct"] <= cfg.breakout_max_chg_pct)
                & (df["gap_pct"] <= cfg.breakout_max_gap_pct)
                & (df["bbw_pct"].fillna(0.5) <= cfg.breakout_max_bbw_pct))
    if cfg.allow_pullback:
        pullback = ((e20 > e50) & (e50 > e200) & df["touch_ema20"] & (c > e20) & (c > df["open"])
                    & df["rsi"].between(cfg.pullback_rsi_low, cfg.pullback_rsi_high)
                    & (df["dist52"] >= -cfg.pullback_near_high))
    else:
        pullback = pd.Series(False, index=df.index)
    squeeze = ((df["bbw_pct"] <= cfg.squeeze_pctile) & (df["dist52"] >= -cfg.squeeze_near_high)
               & (c > e20) & (e20 > e50))
    trend = (c > e20) & (e20 > e50) & (c >= df["hh20"] * 0.98)
    label = np.select([breakout, pullback, squeeze, trend], ["breakout", "pullback", "squeeze", "trend"], "none")
    return pd.Series(label, index=df.index)


def score_technical(df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Adds component scores (points, scaled to the config weights) and `score_tech` to a copy of df.

    Weights reflect what held up in walk-forward tests (2023-2026): medium-term
    momentum, relative strength and sector leadership carry the core weight;
    short-term oscillators (RSI/MACD), ADX and distance to resistance are
    reported in the checklist.
    """
    out = df.copy()
    c, e20, e50, e200 = out["close"], out["ema20"], out["ema50"], out["ema200"]

    out["sc_mom"] = (out["mom126_pct"] + out["mom252_pct"]) / 2 * cfg.w_mom
    out["sc_rs"] = out["rs60_pct"].fillna(0.5) * cfg.w_rs
    aligned = ((c > e20) & (e20 > e50) & (e50 > e200)).astype(float)
    out["sc_trend"] = (0.5 * aligned + 0.5 * out["slope_pct"]) * cfg.w_trend
    out["setup"] = _setups(out, cfg)
    out["sc_setup"] = out["setup"].map(SETUP_POINTS).astype(float) * cfg.w_setup
    vol_pts = (out["ud_ratio"] >= 1.2).astype(float) + (out["obv"] > out["obv_ema20"]).astype(float)
    out["sc_vol"] = vol_pts / 2 * cfg.w_volume
    sec_pct = out["sector_pct"].fillna(0.5) if "sector_pct" in out.columns else pd.Series(0.5, index=out.index)
    out["sc_sec"] = sec_pct * cfg.w_sector
    out["score_tech"] = out[["sc_mom", "sc_rs", "sc_trend", "sc_setup", "sc_vol", "sc_sec"]].sum(axis=1).clip(0, 100)
    return out


def grade(score: float) -> str:
    return "A" if score >= 75 else "B" if score >= 65 else "C"


# --------------------------------------------------------------------------- explanations
def _inr(x: float) -> str:
    return f"₹{x:,.2f}" if x < 1000 else f"₹{x:,.0f}"


def explain(row: pd.Series, plan: dict, regime: dict, extras: dict, cfg: Config) -> tuple[list[str], list[str]]:
    """Plain-language reasons and risks (Hinglish) for one candidate."""
    why: list[str] = []
    risks: list[str] = []
    s = row["setup"]
    if s == "breakout":
        t = f"Breakout: {cfg.breakout_lookback}-din ka high {_inr(row['hh20'])} paar, volume {row['vol_ratio']:.1f}x avg"
        if row["close"] > row["hh55"]:
            t += " (55-din high bhi toota)"
        why.append(t)
    elif s == "squeeze":
        t = (f"Volatility squeeze: Bollinger width 6-mahine ke sabse tight {row['bbw_pct']*100:.0f}% zone me; "
             f"52W high se sirf {abs(row['dist52'])*100:.1f}% neeche")
        if row["nr7"]:
            t += "; NR7 candle"
        why.append(t)
    elif s == "pullback":
        why.append(f"Pullback: uptrend me EMA20 ({_inr(row['ema20'])}) tak aaya aur green candle se bounce; RSI {row['rsi']:.0f}")
    elif s == "trend":
        why.append("Trend continuation: 20-din high ke paas, EMA20 ke upar")

    mom_pct = (row["mom126_pct"] + row["mom252_pct"]) / 2
    if mom_pct >= 0.7 and pd.notna(row["mom126"]):
        t = f"Price momentum: 6 mahine me {row['mom126']*100:+.0f}%"
        if pd.notna(row["mom252"]):
            t += f", 12 mahine (last month chhodkar) {row['mom252']*100:+.0f}%"
        why.append(t + f" — universe ka top {max(1, round((1 - mom_pct) * 100))}%")
    if row["rs60_pct"] >= 0.7:
        why.append(f"Relative strength: 3 mahine me Nifty se {row['rs60']*100:+.1f}% "
                   f"(universe ka top {max(1, round((1 - row['rs60_pct']) * 100))}%)")
    aligned = row["close"] > row["ema20"] > row["ema50"] > row["ema200"]
    if aligned:
        why.append(f"Uptrend: Close > EMA20 > EMA50 > EMA200; EMA50 10 din me {row['ema50_slope']*100:+.1f}%")
    if row["ud_ratio"] >= 1.2 or row["obv_hi20"]:
        t = f"Accumulation: up/down volume {row['ud_ratio']:.1f}x"
        if row["obv_hi20"]:
            t += "; OBV 20-din high par"
        why.append(t)
    dp = extras.get("deliv_per")
    if dp is not None and extras.get("deliv_avg") is not None and dp >= max(35, extras["deliv_avg"] * 1.2):
        why.append(f"Delivery {dp:.0f}% (20-din avg {extras['deliv_avg']:.0f}%) — genuine buying ka sanket")
    if plan.get("resistance") is None:
        why.append("Upar koi pichhla resistance nahi (52W high zone — 'blue sky')")
    elif plan["room_r"] >= 3:
        why.append(f"Next resistance {_inr(plan['resistance'])} — {plan['room_r']:.1f}R door (jagah kaafi)")

    if row["rsi"] > 70:
        risks.append(f"RSI {row['rsi']:.0f} — overbought ke kareeb; pullback aa sakta hai")
    if row["ext_atr"] > 2:
        risks.append(f"EMA20 se {row['ext_atr']:.1f} ATR upar — thoda stretched")
    if row["atr_pct"] > 4:
        risks.append(f"ATR {row['atr_pct']:.1f}% — volatile; quantity chhoti rakhein")
    if plan.get("resistance") is not None and plan["room_r"] < 1:
        risks.append(f"Pichhla swing high {_inr(plan['resistance'])} sirf {plan['room_r']:.1f}R door — wahan selling aa sakti hai")
    if row["gap_pct"] > 0.03:
        risks.append(f"Aaj {row['gap_pct']*100:.1f}% gap-up — chase risk")
    if row["chg_pct"] > 0.08:
        risks.append(f"Aaj {row['chg_pct']*100:.1f}% ka bada move — agle din profit-booking ho sakti hai")
    if row["risk_pct"] > 8:
        risks.append(f"Stop {row['risk_pct']:.1f}% door — quantity apne aap chhoti hogi; gap risk zyada")
    if row["sector_pct"] <= 0.33:
        risks.append(f"Sector {row['sector']} kamzor (bottom third)")
    if row["adx"] < 20:
        risks.append(f"ADX {row['adx']:.0f} — trend abhi kamzor/sideways")
    if s in ("breakout", "squeeze") and row["vol_ratio"] < 1.0:
        risks.append("Volume average se kam — breakout confirmation kamzor")
    ed = extras.get("earnings_date")
    if ed is not None and extras.get("earnings_days") is not None and extras["earnings_days"] <= cfg.earnings_window_days:
        risks.append(f"Results {ed} ko ({extras['earnings_days']} din me) — event risk, SL gap ho sakta hai")
    for flag in extras.get("fund_flags", []):
        risks.append(flag)
    if dp is not None and dp < 25:
        risks.append(f"Delivery sirf {dp:.0f}% — zyada intraday/speculative volume")
    if regime["label"] != "Bullish":
        risks.append(f"Market regime {regime['label']} — position size {regime['mult']*100:.0f}% rakha")
    if not risks:
        risks.append("Koi khaas red flag nahi — normal market/gap risk; SL zaroor follow karein")
    return why[:6], risks[:6]
