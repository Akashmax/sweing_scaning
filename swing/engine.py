"""Ranking one trading day: hard filters -> component scores -> trade plan -> R:R -> score.

Used unchanged by the live scan (last date) and by the backtest (every rebalance date).
"""
from __future__ import annotations

import pandas as pd

from .config import Config
from .plan import Resistance, make_plan
from .scoring import apply_filters, score_technical


def build_resistance(per_sym: dict[str, pd.DataFrame]) -> dict[str, Resistance]:
    return {s: Resistance(f["high"]) for s, f in per_sym.items()}


def rank_day(day: pd.DataFrame, per_sym: dict[str, pd.DataFrame], res_map: dict[str, Resistance],
             cfg: Config) -> tuple[pd.DataFrame, pd.Series]:
    """day: panel rows for one date (one row per stock).

    Returns (ranked candidates that passed the filters, filter reasons for all rows).
    `score` is the technical score (0..100); enrichment adjustments are added later in the live scan.
    """
    reasons = apply_filters(day, cfg)
    ok = day[reasons == ""]
    if ok.empty:
        return ok.assign(score=pd.Series(dtype=float), setup=pd.Series(dtype=object)), reasons
    sc = score_technical(ok, cfg)
    plans = []
    for _, r in sc.iterrows():
        f = per_sym[r["symbol"]]
        i = f.index.get_loc(r["date"])
        plans.append(make_plan(r, f, i, res_map[r["symbol"]], cfg))
    plans = pd.DataFrame(plans, index=sc.index)
    sc = pd.concat([sc, plans], axis=1)
    if cfg.min_room_r is not None:
        too_close = sc["room_r"].notna() & (sc["room_r"] < cfg.min_room_r)
        if too_close.any():
            reasons.loc[sc.index[too_close]] = f"resistance < {cfg.min_room_r:g}R door"
            sc = sc[~too_close]
    sc["score"] = sc["score_tech"]
    return sc.sort_values("score", ascending=False), reasons


def pick_top(ranked: pd.DataFrame, cfg: Config, n: int | None = None, score_col: str = "score",
             exclude: set[str] | None = None) -> list:
    """Index labels of the top-n picks, honouring min score, setup and per-sector cap."""
    n = n or cfg.top_n
    elig = ranked
    if cfg.require_setup:
        elig = elig[elig["setup"] != "none"]
    elig = elig[elig[score_col] >= cfg.min_score].sort_values(score_col, ascending=False)
    picks, per_sec = [], {}
    for idx, r in elig.iterrows():
        if exclude and r["symbol"] in exclude:
            continue
        if per_sec.get(r["sector"], 0) >= cfg.max_per_sector:
            continue
        picks.append(idx)
        per_sec[r["sector"]] = per_sec.get(r["sector"], 0) + 1
        if len(picks) == n:
            break
    return picks
