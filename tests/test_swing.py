"""Unit tests for the swing scanner (stdlib unittest; no network).

Run:  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import math
import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from swing import indicators as ind  # noqa: E402
from swing.backtest import simulate_trade  # noqa: E402
from swing.config import Config  # noqa: E402
from swing.engine import pick_top  # noqa: E402
from swing.features import stock_features  # noqa: E402
from swing.plan import Resistance, make_plan, position_size  # noqa: E402
from swing.scoring import apply_filters  # noqa: E402


def ohlc(closes, spread=1.0, start="2024-01-01"):
    c = pd.Series(closes, dtype=float, index=pd.bdate_range(start, periods=len(closes)))
    return pd.DataFrame({"open": c, "high": c + spread, "low": c - spread, "close": c, "volume": 1e6})


def random_walk(n=400, seed=1):
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(0.0008, 0.015, n)))
    o = c * (1 + rng.normal(0, 0.003, n))
    h = np.maximum(o, c) * (1 + rng.uniform(0, 0.01, n))
    l = np.minimum(o, c) * (1 - rng.uniform(0, 0.01, n))
    idx = pd.bdate_range("2022-01-03", periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": rng.uniform(5e5, 2e6, n)}, index=idx)


class TestIndicators(unittest.TestCase):
    def test_ema_constant(self):
        s = pd.Series([50.0] * 30)
        self.assertTrue(np.allclose(ind.ema(s, 10).dropna(), 50.0))

    def test_rsi_extremes(self):
        up = pd.Series(np.arange(1, 60, dtype=float))
        self.assertGreater(ind.rsi(up, 14).iloc[-1], 99)
        alt = pd.Series([10.0, 11.0] * 40)
        self.assertAlmostEqual(ind.rsi(alt, 14).iloc[-1], 50, delta=5)

    def test_atr_constant_range(self):
        df = ohlc([100.0] * 40, spread=2.0)
        self.assertAlmostEqual(ind.atr(df.high, df.low, df.close, 14).iloc[-1], 4.0, places=6)

    def test_pivot_high(self):
        high = pd.Series([1, 2, 3, 4, 5, 9, 5, 4, 3, 2, 1, 1], dtype=float)
        mask = ind.pivot_high_mask(high, 5, 5)
        self.assertEqual(list(np.flatnonzero(mask.to_numpy())), [5])


class TestNoLookAhead(unittest.TestCase):
    def test_features_do_not_change_with_future_data(self):
        df = random_walk(400)
        bench = df["close"] * 0.5 + 1000
        full = stock_features(df, bench)
        cut = stock_features(df.iloc[:300], bench.iloc[:300])
        cols = [c for c in cut.columns if c not in ("bars",)]
        a, b = full.iloc[:300][cols].astype(float), cut[cols].astype(float)
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9, atol=1e-9)

    def test_resistance_uses_only_confirmed_pivots(self):
        high = pd.Series([10.0] * 20 + [15.0] + [10.0] * 20)
        res = Resistance(high)
        # pivot at bar 20 is confirmed 5 bars later (bar 25)
        self.assertIsNone(res.nearest_above(19, 12.0, 250))
        self.assertEqual(res.nearest_above(26, 12.0, 250), 15.0)


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.cfg = Config()
        self.feats = ohlc([100.0] * 30, spread=1.0)
        self.feats.loc[self.feats.index[-3], "low"] = 90.0   # a deep recent swing low
        self.row = pd.Series({"atr": 2.0, "high": 101.0, "setup": "breakout"})
        self.res = Resistance(self.feats["high"])

    def test_stop_clipped_and_targets(self):
        p = make_plan(self.row, self.feats, len(self.feats) - 1, self.res, self.cfg)
        self.assertAlmostEqual(p["trigger"], 101.2)
        # raw risk = 101.2 - (90 - 0.2) = 11.4 > 2.5 ATR (5.0) -> capped
        self.assertAlmostEqual(p["risk"], 5.0)
        self.assertAlmostEqual(p["stop"], 96.2)
        self.assertAlmostEqual(p["t1"], 101.2 + 2.0 * 5.0)
        self.assertIsNone(p["t2"])
        self.assertAlmostEqual(p["ref"], 101.2 + 3.0 * 5.0)
        self.assertIn("cap", p["stop_basis"])

    def test_position_size(self):
        cfg = replace(self.cfg, capital=100000, risk_pct=1.0, max_position_pct=25)
        plan = {"risk": 5.0, "trigger": 100.0}
        s = position_size(plan, cfg, 1.0)
        self.assertEqual(s["qty"], 200)                        # 1000 / 5
        s = position_size(plan, cfg, 0.5)
        self.assertEqual(s["qty"], 100)                        # regime multiplier
        s = position_size({"risk": 0.5, "trigger": 100.0}, cfg, 1.0)
        self.assertEqual(s["qty"], 250)                        # 25% capital cap
        self.assertTrue(s["capped"])


class TestSimulation(unittest.TestCase):
    """Bar 0 is the signal day; plan: trigger 100, stop 90 (R = 10), T1 120."""

    def setUp(self):
        self.cfg = replace(Config(), round_trip_cost_pct=0.0, entry_valid_days=2, time_stop_days=5,
                           t1_book_pct=50.0, trail_ema=20)
        self.plan = {"trigger": 100.0, "stop": 90.0, "t1": 120.0, "t2": None}

    def frame(self, bars, ema=50.0):
        idx = pd.bdate_range("2024-01-01", periods=len(bars))
        df = pd.DataFrame(bars, columns=["open", "high", "low", "close"], index=idx, dtype=float)
        df["ema20"] = ema
        return df

    def test_not_triggered(self):
        f = self.frame([(95, 97, 94, 96), (96, 98, 95, 97), (97, 99, 96, 98), (98, 99, 97, 98)])
        self.assertEqual(simulate_trade(f, 0, self.plan, self.cfg)["status"], "not_triggered")

    def test_cancelled_when_stop_breaks_first(self):
        f = self.frame([(95, 97, 94, 96), (95, 96, 89, 90), (90, 101, 89, 100), (100, 101, 99, 100)])
        self.assertEqual(simulate_trade(f, 0, self.plan, self.cfg)["status"], "cancelled")

    def test_stop_loss_is_minus_one_r(self):
        f = self.frame([(95, 97, 94, 96), (98, 101, 97, 99), (99, 99, 89, 89), (89, 90, 88, 89)])
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertEqual(r["exit_reason"], "stop-loss")
        self.assertAlmostEqual(r["net_r"], -1.0)

    def test_gap_down_fills_at_open(self):
        f = self.frame([(95, 97, 94, 96), (98, 101, 97, 99), (85, 86, 84, 85), (85, 86, 84, 85)])
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertAlmostEqual(r["net_r"], -1.5)               # (85 - 100) / 10

    def test_t1_then_trail(self):
        f = self.frame([(95, 97, 94, 96), (98, 101, 97, 100), (110, 121, 109, 118), (118, 119, 112, 112),
                        (112, 113, 105, 106)], ema=0.0)
        f.loc[f.index[4], "ema20"] = 108.0                     # close 106 < EMA20 -> trail exit
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertTrue(r["t1_hit"])
        self.assertEqual(r["exit_reason"], "EMA20 trail")
        self.assertAlmostEqual(r["net_r"], 0.5 * 2.0 + 0.5 * 0.6)  # half at 120, half at 106

    def test_breakeven_after_t1(self):
        f = self.frame([(95, 97, 94, 96), (98, 101, 97, 100), (110, 121, 109, 118), (118, 119, 99, 99)], ema=0.0)
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertEqual(r["exit_reason"], "breakeven stop")
        self.assertAlmostEqual(r["net_r"], 1.0)                # 0.5 x 2R + 0.5 x 0

    def test_same_bar_stop_wins(self):
        f = self.frame([(95, 97, 94, 96), (98, 125, 89, 100), (100, 101, 99, 100)])
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertEqual(r["exit_reason"], "stop-loss")

    def test_time_stop(self):
        f = self.frame([(95, 97, 94, 96)] + [(100, 101, 99, 103)] * 8)
        r = simulate_trade(f, 0, self.plan, self.cfg)
        self.assertEqual(r["exit_reason"], "time stop")
        self.assertEqual(r["bars_held"], 5)
        self.assertAlmostEqual(r["net_r"], 0.3)

    def test_costs_in_r(self):
        cfg = replace(self.cfg, round_trip_cost_pct=0.5)
        f = self.frame([(95, 97, 94, 96), (98, 101, 97, 99), (99, 99, 89, 89)])
        r = simulate_trade(f, 0, self.plan, cfg)
        self.assertAlmostEqual(r["net_r"], -1.0 - 0.005 * 100 / 10)


class TestSelection(unittest.TestCase):
    def test_filters_first_reason_wins(self):
        cfg = Config()
        df = pd.DataFrame({
            "bars": [300, 300, 100], "close": [200, 30, 200], "adtv20": [50, 50, 50], "ema20": [190] * 3,
            "ema50": [180] * 3, "ema200": [150] * 3, "atr": [4] * 3, "rsi": [60] * 3, "atr_pct": [2] * 3,
            "ext_atr": [1] * 3,
        })
        r = apply_filters(df, cfg)
        self.assertEqual(r.iloc[0], "")
        self.assertIn("price", r.iloc[1])
        self.assertIn("history", r.iloc[2])

    def test_pick_top_sector_cap_min_score_exclude(self):
        cfg = replace(Config(), top_n=3, max_per_sector=1, min_score=60)
        ranked = pd.DataFrame({
            "symbol": ["A", "B", "C", "D", "E"], "sector": ["IT", "IT", "Bank", "Pharma", "Auto"],
            "setup": ["breakout", "trend", "pullback", "none", "trend"], "score": [90, 85, 80, 79, 50],
        })
        self.assertEqual([ranked.loc[i, "symbol"] for i in pick_top(ranked, cfg)], ["A", "C"])
        self.assertEqual([ranked.loc[i, "symbol"] for i in pick_top(ranked, cfg, exclude={"A"})], ["B", "C"])

    def test_breakout_exhaustion_and_weekly_preset(self):
        from swing.scoring import score_technical

        cfg = Config()
        wcfg = cfg.weekly_preset()
        self.assertEqual(wcfg.min_score, 85.0)
        self.assertEqual(wcfg.top_n, 3)
        self.assertFalse(wcfg.allow_pullback)
        self.assertEqual(wcfg.min_sector_pct, 0.50)
        self.assertEqual(wcfg.min_rs_pct, 0.75)
        self.assertEqual(wcfg.min_room_r, 1.0)

        base = {
            "open": [100.0, 100.0], "close": [103.0, 108.0], "hh20": [101.0, 101.0],
            "ema20": [98.0, 98.0], "ema50": [95.0, 95.0], "ema200": [90.0, 90.0],
            "vol_ratio": [2.0, 2.0], "close_pos": [0.9, 0.9], "ext_atr": [1.5, 2.8],
            "chg_pct": [0.03, 0.08], "gap_pct": [0.01, 0.01], "bbw_pct": [0.3, 0.3],
            "touch_ema20": [False, False], "rsi": [62.0, 62.0], "dist52": [-0.02, -0.02],
            "mom126_pct": [0.9, 0.9], "mom252_pct": [0.9, 0.9], "rs60_pct": [0.9, 0.9],
            "slope_pct": [0.9, 0.9], "ud_ratio": [1.5, 1.5], "obv": [2.0, 2.0],
            "obv_ema20": [1.0, 1.0], "sector_pct": [0.8, 0.8],
        }
        sc = score_technical(pd.DataFrame(base), cfg)
        self.assertEqual(sc["setup"].iloc[0], "breakout")
        self.assertNotEqual(sc["setup"].iloc[1], "breakout")  # exhausted breakout rejected
        self.assertLess(sc["score_tech"].iloc[1], sc["score_tech"].iloc[0])
        self.assertGreater(sc["sc_sec"].iloc[0], 0.0)
        self.assertEqual(apply_filters(pd.DataFrame({
            "bars": [300, 300], "close": [200, 200], "adtv20": [50, 50], "ema20": [190, 190],
            "ema50": [180, 180], "ema200": [150, 150], "atr": [4, 4], "rsi": [60, 60],
            "atr_pct": [2, 2], "ext_atr": [1, 1], "sector_pct": [0.7, 0.3], "rs60_pct": [0.8, 0.8],
        }), wcfg).tolist(), ["", "sector < top 50%"])


class TestSite(unittest.TestCase):
    def test_site_keeps_archive(self):
        import json
        import tempfile
        from swing.report import write_site

        def data(asof, picks):
            return {"asof": asof, "regime": {"label": "Bullish"}, "regime_block": False,
                    "picks": [{"symbol": s, "setup_label": "Breakout", "score": 80.4} for s in picks]}

        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            write_site(data("2026-12-04", ["AAA"]), site)
            write_site(data("2026-12-11", ["BBB", "CCC"]), site, weekly_data=data("2026-12-11", ["DDD"]))
            write_site(data("2026-12-11", ["BBB"]), site)          # re-run same day replaces, not duplicates
            hist = json.loads((site / "history.json").read_text(encoding="utf-8"))
            self.assertEqual([h["asof"] for h in hist], ["2026-12-11", "2026-12-04"])
            self.assertEqual([p["symbol"] for p in hist[0]["picks"]], ["BBB"])
            self.assertTrue((site / "index.html").exists())
            self.assertTrue((site / "weekly.html").exists())
            self.assertTrue((site / "reports" / "swing_2026-12-04.html").exists())
            self.assertTrue((site / "reports" / "weekly_2026-12-11.html").exists())
            archive = (site / "archive.html").read_text(encoding="utf-8")
            self.assertIn("reports/swing_2026-12-04.html", archive)
            self.assertIn("weekly.html", archive)
            self.assertIn("BBB (Breakout · 80)", archive)


if __name__ == "__main__":
    unittest.main()
