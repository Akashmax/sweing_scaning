"""Walk-forward check of the scanner's rules on past data.

Every `bt_step_days` sessions the scanner ranks the universe exactly as the live
scan would on that day (features use only data up to that day; pivot highs are
used only once confirmed). Each pick is then traded with the same plan:

* entry  : buy-stop at the trigger within `entry_valid_days` sessions; fill at
           max(open, trigger). If price breaks the stop before triggering, the
           order is cancelled.
* exits  : stop-loss (a gap below the stop fills at the open). At T1 book
           `t1_book_pct`% and move the stop to entry; the rest exits at T2 (if
           set), on a daily close below EMA`trail_ema`, or after
           `time_stop_days` sessions. When the stop and a target fall in the
           same candle the stop is assumed first (conservative).
* costs  : `round_trip_cost_pct` of entry value, converted to R.
* sizing : the live-scan position size (risk % x regime multiplier, capped at
           `max_position_pct`); a pick is skipped when free capital or the
           `max_open_positions` limit does not allow it.

Results are in R (multiples of the risk per share) so they do not depend on
capital. Caveats: today's index members are used for the past (survivorship
bias), and earnings/fundamental/delivery checks are not applied historically.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config
from .engine import pick_top, rank_day
from .features import market_regime
from .plan import position_size


def simulate_trade(f: pd.DataFrame, i: int, plan, cfg: Config) -> dict:
    """Simulate one long trade planned on bar i of feature frame f (plan: dict or Series)."""
    op, hi, lo, cl = (f[c].to_numpy() for c in ("open", "high", "low", "close"))
    trail = f[f"ema{cfg.trail_ema}"].to_numpy()
    n = len(f)
    trig, stop, t1 = plan["trigger"], plan["stop"], plan["t1"]
    t2 = plan["t2"] if plan["t2"] is not None and not pd.isna(plan["t2"]) else None
    part = cfg.t1_book_pct / 100

    entry_j = None
    last_window = i + cfg.entry_valid_days
    for j in range(i + 1, min(last_window, n - 1) + 1):
        if hi[j] >= trig:
            entry_j, entry = j, max(op[j], trig)
            break
        if lo[j] <= stop:
            return {"status": "cancelled"}
    if entry_j is None:
        return {"status": "pending" if last_window > n - 1 else "not_triggered"}

    risk = entry - stop
    pos, realized, cur_stop, t1_hit = 1.0, 0.0, stop, False
    reason, j = None, entry_j
    while j < n:
        first = j == entry_j
        if lo[j] <= cur_stop:
            px = cur_stop if first else min(op[j], cur_stop)
            realized += pos * (px - entry)
            pos, reason = 0.0, ("breakeven stop" if t1_hit else "stop-loss")
            break
        if not t1_hit and hi[j] >= t1:
            px = t1 if first else max(op[j], t1)
            realized += part * (px - entry)
            pos, t1_hit, cur_stop = 1.0 - part, True, entry
        if t1_hit and t2 is not None and hi[j] >= t2:
            px = t2 if first else max(op[j], t2)
            realized += pos * (px - entry)
            pos, reason = 0.0, "target 2"
            break
        if t1_hit and not first and cl[j] < trail[j]:
            realized += pos * (cl[j] - entry)
            pos, reason = 0.0, f"EMA{cfg.trail_ema} trail"
            break
        if j - entry_j + 1 >= cfg.time_stop_days:
            realized += pos * (cl[j] - entry)
            pos, reason = 0.0, "time stop"
            break
        j += 1
    still_open = pos > 0
    if still_open:
        j = n - 1
        realized += pos * (cl[j] - entry)
        reason = "open (last close)"
    cost_r = cfg.round_trip_cost_pct / 100 * entry / risk
    return {
        "status": "open" if still_open else "closed",
        "entry_date": f.index[entry_j], "exit_date": f.index[j], "entry": entry,
        "stop": stop, "t1": t1, "t2": t2, "t1_hit": t1_hit, "exit_reason": reason,
        "bars_held": j - entry_j + 1, "gross_r": realized / risk, "net_r": realized / risk - cost_r,
        "ret_pct": realized / entry * 100,
    }


def _stats(tr: pd.DataFrame) -> dict:
    if tr.empty:
        return {"trades": 0}
    r = tr["net_r"]
    wins, losses = r[r > 0].sum(), -r[r <= 0].sum()
    return {
        "trades": int(len(tr)),
        "win_rate": float((r > 0).mean() * 100),
        "avg_r": float(r.mean()),
        "median_r": float(r.median()),
        "total_r": float(r.sum()),
        "profit_factor": float(wins / losses) if losses > 0 else None,
        "t1_rate": float(tr["t1_hit"].mean() * 100),
        "trail_rate": float(tr["exit_reason"].astype(str).str.contains("trail|target", regex=True).mean() * 100),
        "stop_rate": float((tr["exit_reason"] == "stop-loss").mean() * 100),
        "avg_hold": float(tr["bars_held"].mean()),
        "avg_ret_pct": float(tr["ret_pct"].mean()),
    }


def _max_drawdown(eq: pd.Series) -> float:
    """eq is cumulative P&L in % of starting capital; drawdown measured on the equity value."""
    val = 100 + eq
    return float(((val / val.cummax()) - 1).min() * 100) if len(val) else 0.0


def run_backtest(panel: pd.DataFrame, per_sym: dict[str, pd.DataFrame], res_map: dict,
                 bench: pd.DataFrame, vix: pd.DataFrame | None, cfg: Config, log=print) -> dict:
    dates = sorted(panel["date"].unique())
    last = pd.Timestamp(dates[-1])
    start = last - pd.DateOffset(months=cfg.bt_months)
    window = [pd.Timestamp(d) for d in dates if pd.Timestamp(d) >= start]
    sig_dates = window[:-1][::cfg.bt_step_days]
    sub = panel[panel["date"].isin(sig_dates)]
    groups = dict(tuple(sub.groupby("date")))

    picks_out, base_out, signals = [], [], 0
    active: list[dict] = []          # open or pending-exit positions: symbol, exit_date, capital
    for k, d in enumerate(sig_dates):
        day = groups.get(d)
        if day is None or day.empty:
            continue
        regime = market_regime(bench, vix, day, d)
        ranked, _ = rank_day(day, per_sym, res_map, cfg)
        if ranked.empty:
            continue
        active = [t for t in active if t["exit_date"] >= d]
        picks = pick_top(ranked, cfg, exclude={t["symbol"] for t in active})
        if cfg.bullish_only and regime["label"] != "Bullish":
            picks = []
        with_setup = ranked[ranked["setup"] != "none"] if cfg.require_setup else ranked
        recs = {}
        for idx, r in with_setup.iterrows():
            f = per_sym[r["symbol"]]
            res = simulate_trade(f, f.index.get_loc(d), r, cfg)
            recs[idx] = {"signal_date": d, "symbol": r["symbol"], "sector": r["sector"], "setup": r["setup"],
                         "score": float(r["score"]), "regime": regime["label"], "mult": regime["mult"], **res}
            base_out.append(recs[idx])
        # portfolio: take picks in rank order while capital and the position limit allow
        for idx in picks:
            signals += 1
            rec = dict(recs[idx])
            if rec["status"] in ("closed", "open"):
                size = position_size(ranked.loc[idx], cfg, regime["mult"])
                in_use = sum(t["capital"] for t in active)
                if (size["qty"] == 0 or len(active) >= cfg.max_open_positions
                        or in_use + size["qty"] * rec["entry"] > cfg.capital):
                    rec["status"] = "skipped (capital/limit)"
                else:
                    rec["qty"] = size["qty"]
                    rec["capital"] = size["qty"] * rec["entry"]
                    rec["pnl_pct"] = rec["net_r"] * size["qty"] * (rec["entry"] - rec["stop"]) / cfg.capital * 100
                    active.append({"symbol": rec["symbol"], "exit_date": rec["exit_date"], "capital": rec["capital"]})
            picks_out.append(rec)
        if (k + 1) % 10 == 0:
            log(f"  backtest: {k + 1}/{len(sig_dates)} rebalance dates done")

    picks_df = pd.DataFrame(picks_out)
    base_df = pd.DataFrame(base_out)
    entered = picks_df[picks_df["status"].isin(["closed", "open"])].copy() if len(picks_df) else picks_df
    base_entered = base_df[base_df["status"].isin(["closed", "open"])] if len(base_df) else base_df

    # equity: simple (non-compounded) P&L in % of starting capital, booked on the exit date
    equity, nifty = [], []
    dd = 0.0
    max_open = 0
    if len(entered):
        daily = entered.groupby("exit_date")["pnl_pct"].sum()
        cal = [d for d in window if d >= sig_dates[0]]
        eq = daily.reindex(cal, fill_value=0.0).cumsum()
        dd = _max_drawdown(eq)
        equity = [{"date": d.strftime("%Y-%m-%d"), "v": round(float(v), 3)} for d, v in eq.items()]
        bc = bench["close"].reindex(cal).ffill()
        nifty = [{"date": d.strftime("%Y-%m-%d"), "v": round(float((v / bc.iloc[0] - 1) * 100), 3)}
                 for d, v in bc.items()]
        for d in cal:
            n_open = int(((entered["entry_date"] <= d) & (entered["exit_date"] >= d)).sum())
            max_open = max(max_open, n_open)

    def group_stats(df: pd.DataFrame, col: str) -> list[dict]:
        if df.empty:
            return []
        return [{"group": g, **_stats(x)} for g, x in df.groupby(col)]

    status_counts = picks_df["status"].value_counts().to_dict() if len(picks_df) else {}
    summary = _stats(entered)
    summary.update({
        "signals": signals,
        "trigger_rate": float(len(entered) / signals * 100) if signals else None,
        "status_counts": status_counts,
        "total_return_pct": float(entered["pnl_pct"].sum()) if len(entered) else 0.0,
        "max_drawdown_pct": dd,
        "max_open_positions": max_open,
        "nifty_return_pct": float(nifty[-1]["v"]) if nifty else None,
    })
    return {
        "start": sig_dates[0].strftime("%Y-%m-%d") if sig_dates else None,
        "end": last.strftime("%Y-%m-%d"),
        "rebalances": len(sig_dates),
        "summary": summary,
        "baseline": _stats(base_entered),
        "by_setup": group_stats(entered, "setup"),
        "by_regime": group_stats(entered, "regime"),
        "by_exit": entered["exit_reason"].value_counts().to_dict() if len(entered) else {},
        "equity": equity,
        "nifty": nifty,
        "trades": entered,
    }
