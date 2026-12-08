"""Trade plan: trigger, stop-loss, targets, overhead resistance and position size."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import Config
from .indicators import pivot_high_mask

PIVOT_LEFT = 5
PIVOT_RIGHT = 5


class Resistance:
    """Pre-computed pivot highs for one stock; answers 'nearest resistance above X at bar i'
    using only pivots already confirmed by bar i (no look-ahead)."""

    def __init__(self, high: pd.Series):
        mask = pivot_high_mask(high, PIVOT_LEFT, PIVOT_RIGHT).to_numpy()
        self.idx = np.flatnonzero(mask)
        self.px = high.to_numpy()[self.idx]
        self.high = high.to_numpy()

    def nearest_above(self, i: int, level: float, lookback: int) -> float | None:
        lo = i - lookback
        ok = (self.idx >= lo) & (self.idx <= i - PIVOT_RIGHT) & (self.px > level)
        cands = list(self.px[ok])
        # recent bars (not yet confirmable as pivots) above the level also act as supply
        recent = self.high[max(0, i - PIVOT_RIGHT):i]
        cands += [x for x in recent if x > level]
        return float(min(cands)) if cands else None


def make_plan(row: pd.Series, feats: pd.DataFrame, i: int, res: Resistance, cfg: Config) -> dict:
    """Plan for a long swing entered on a buy-stop above the signal candle.

    Exits: stop-loss; book `t1_book_pct`% at T1 and move the stop to entry; the
    rest exits at T2 (if configured) or on a close below EMA`trail_ema`, or after
    `time_stop_days` sessions.

    row   : the stock's feature row at bar i (signal day)
    feats : the stock's full feature frame (only bars <= i are used)
    """
    a = float(row["atr"])
    trigger = float(row["high"]) + cfg.trigger_atr_buffer * a
    look = 3 if row["setup"] == "pullback" else 5
    swing_low = float(feats["low"].iloc[max(0, i - look + 1):i + 1].min())
    raw_risk = trigger - (swing_low - 0.1 * a)
    risk = float(np.clip(raw_risk, cfg.stop_min_atr * a, cfg.stop_max_atr * a))
    stop = trigger - risk
    t1 = trigger + cfg.t1_r * risk
    t2 = trigger + cfg.t2_r * risk if cfg.t2_r else None
    ref = trigger + cfg.ref_r * risk
    resistance = res.nearest_above(i, trigger * 1.005, cfg.resistance_lookback)
    room_r = None if resistance is None else (resistance - trigger) / risk
    return {
        "trigger": trigger, "stop": stop, "t1": t1, "t2": t2, "ref": ref, "risk": risk,
        "risk_pct": risk / trigger * 100, "swing_low": swing_low,
        "stop_basis": ("swing low" if cfg.stop_min_atr * a <= raw_risk <= cfg.stop_max_atr * a
                       else f"{cfg.stop_max_atr:g} ATR cap" if raw_risk > cfg.stop_max_atr * a
                       else f"{cfg.stop_min_atr:g} ATR minimum"),
        "resistance": resistance, "room_r": room_r,
    }


def position_size(plan: dict, cfg: Config, regime_mult: float = 1.0) -> dict:
    risk_amt = cfg.capital * cfg.risk_pct / 100 * regime_mult
    qty_risk = math.floor(risk_amt / plan["risk"]) if plan["risk"] > 0 else 0
    qty_cap = math.floor(cfg.capital * cfg.max_position_pct / 100 / plan["trigger"])
    qty = max(0, min(qty_risk, qty_cap))
    return {
        "qty": qty,
        "capital_used": qty * plan["trigger"],
        "risk_amount": qty * plan["risk"],
        "capped": qty_cap < qty_risk,
        "risk_budget": risk_amt,
    }
