"""Swing scanner — top swing-trade setups from NSE stocks with a full trade plan.

Usage (examples):
    python swing_scan.py                         # scan, write HTML + CSV report
    python swing_scan.py --open                  # ...and open the report in the browser
    python swing_scan.py --backtest              # also test the same rules on the last 12 months
    python swing_scan.py --with-weekly           # daily scan + Weekly Elite (weekly.html)
    python swing_scan.py --weekly --backtest     # Weekly Elite high-accuracy mode only
    python swing_scan.py --capital 300000 --risk 0.75 --top 5
    python swing_scan.py --universe nifty500 --min-adtv 5
    python swing_scan.py --universe file:my_watchlist.csv
    python swing_scan.py --backtest --period 5y --bt-months 46   # longer backtest

Ye sirf educational/research ke liye hai, SEBI-registered investment advice nahi hai.
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
import webbrowser
from dataclasses import asdict
from pathlib import Path

import pandas as pd

from swing.config import Config
from swing.data import BENCHMARK, VIX, download_prices, load_universe, now_ist
from swing.engine import build_resistance, pick_top, rank_day
from swing.features import build_panel, market_regime
from swing.plan import position_size
from swing.report import DISCLAIMER, console_summary, pick_record, watch_record, write_csv, write_html
from swing.scoring import explain

ROOT = Path(__file__).resolve().parent
log = logging.getLogger("swing")


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="NSE swing-trade scanner (educational).",
                                formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    d = Config()
    p.add_argument("--capital", type=float, default=d.capital, help="trading capital in ₹")
    p.add_argument("--risk", type=float, default=d.risk_pct, help="%% of capital risked per trade")
    p.add_argument("--top", type=int, default=d.top_n, help="number of picks")
    p.add_argument("--universe", default=d.universe,
                   help="'+'-joined: nifty50, nifty100, nifty200, nifty500, midcap150, smallcap250; or file:path.csv")
    p.add_argument("--min-adtv", type=float, default=d.min_adtv_cr, help="min 20-day avg traded value, ₹ crore")
    p.add_argument("--min-score", type=float, default=d.min_score, help="min score for a pick")
    p.add_argument("--max-per-sector", type=int, default=d.max_per_sector)
    p.add_argument("--all-regimes", action="store_true",
                   help="give picks in Neutral/Bearish markets too (default: only when Nifty regime is Bullish)")
    p.add_argument("--weekly", action="store_true",
                   help="run Weekly Elite high-accuracy preset (score>=85, top 3, no pullback, RS/sector/room filters)")
    p.add_argument("--with-weekly", action="store_true",
                   help="also generate the Weekly Elite report (weekly.html in --site) from the same data")
    p.add_argument("--max-open", type=int, default=d.max_open_positions, help="backtest: max open positions")
    p.add_argument("--backtest", action="store_true", help="also run the walk-forward backtest")
    p.add_argument("--bt-months", type=int, default=d.bt_months,
                   help="backtest length; needs --period about 1 year longer (e.g. --bt-months 36 --period 5y)")
    p.add_argument("--period", default=d.price_period, help="price history to download: 2y, 3y, 5y, 10y")
    p.add_argument("--refresh", action="store_true", help="ignore cached prices/universe")
    p.add_argument("--include-today", action="store_true",
                   help="use today's candle even before 15:45 IST (it is still forming!)")
    p.add_argument("--no-earnings", action="store_true")
    p.add_argument("--no-fundamentals", action="store_true")
    p.add_argument("--no-delivery", action="store_true")
    p.add_argument("--out", default=str(ROOT / "reports"), help="output folder")
    p.add_argument("--open", action="store_true", help="open the HTML report when done")
    p.add_argument("--site", default=None,
                   help="also build a small website in this folder (index.html = latest, weekly.html, archive.html, reports/)")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def make_config(a: argparse.Namespace) -> Config:
    cfg = Config()
    cfg.capital, cfg.risk_pct, cfg.top_n = a.capital, a.risk, a.top
    cfg.universe, cfg.min_adtv_cr, cfg.min_score = a.universe, a.min_adtv, a.min_score
    cfg.max_per_sector, cfg.bt_months, cfg.price_period = a.max_per_sector, a.bt_months, a.period
    cfg.bullish_only, cfg.max_open_positions = not a.all_regimes, a.max_open
    cfg.use_earnings, cfg.use_fundamentals, cfg.use_delivery = not a.no_earnings, not a.no_fundamentals, not a.no_delivery
    if a.weekly:
        cfg = cfg.weekly_preset()
    return cfg


def _build_report_data(
    cfg: Config,
    day: pd.DataFrame,
    panel: pd.DataFrame,
    per_sym: dict[str, pd.DataFrame],
    res_map: dict,
    bench: pd.DataFrame,
    vix: pd.DataFrame | None,
    regime: dict,
    asof: pd.Timestamp,
    uni: pd.DataFrame,
    companies: dict[str, str],
    cache: Path,
    run_bt: bool,
    extras_cache: dict[str, dict],
    say,
    title_prefix: str | None = None,
) -> dict:
    """Rank one config against the already-built panel and optionally run its walk-forward backtest."""
    ranked, reasons = rank_day(day, per_sym, res_map, cfg)
    ranked["final"] = ranked["score"]
    with_setup = ranked[ranked["setup"] != "none"] if cfg.require_setup else ranked

    extras: dict[str, dict] = {}
    if cfg.use_earnings or cfg.use_fundamentals or cfg.use_delivery:
        top = with_setup.head(cfg.enrich_top)
        if len(top):
            missing_top = top[~top["symbol"].isin(extras_cache)]
            if len(missing_top):
                say(f"[5/6] Top {len(missing_top)} candidates: results date, fundamentals, NSE delivery %...")
                from swing.enrich import enrich
                trading_days = [d.date() for d in bench.index[bench.index <= asof]]
                extras_cache.update(enrich(missing_top, asof.date(), trading_days, cfg, cache))
            extras = {s: extras_cache[s] for s in top["symbol"] if s in extras_cache}
            adj = pd.Series({s: e.get("adj", 0.0) for s, e in extras.items()})
            ranked.loc[ranked["symbol"].isin(adj.index), "final"] = (
                ranked["score"] + ranked["symbol"].map(adj).fillna(0.0)).clip(0, 100)
    else:
        say("[5/6] Enrichment skipped")

    ranked = ranked.sort_values("final", ascending=False)
    picks_idx = pick_top(ranked, cfg, score_col="final")
    regime_block = cfg.bullish_only and regime["label"] != "Bullish"
    if regime_block:
        picks_idx = []
    picks = []
    for k, idx in enumerate(picks_idx, 1):
        r = ranked.loc[idx]
        ex = extras.get(r["symbol"], {})
        plan = {c: r[c] for c in ("trigger", "stop", "t1", "t2", "ref", "risk", "risk_pct", "resistance", "room_r")}
        for c in ("t2", "resistance", "room_r"):
            plan[c] = None if plan[c] is None or pd.isna(plan[c]) else float(plan[c])
        size = position_size(plan, cfg, regime["mult"])
        why, risks = explain(r, plan, regime, ex, cfg)
        picks.append(pick_record(k, r, size, ex, why, risks, per_sym[r["symbol"]],
                                 companies.get(r["symbol"], r["symbol"]), cfg))

    rest = ranked[(~ranked.index.isin(picks_idx)) & (ranked["setup"] != "none")].head(15 if picks_idx else 20)
    watch = [watch_record(r, companies.get(r["symbol"], r["symbol"]), cfg) for _, r in rest.iterrows()]

    reason_counts = reasons[reasons != ""].value_counts()
    data = {
        "asof": asof.strftime("%Y-%m-%d"),
        "generated": now_ist().strftime("%d %b %Y, %H:%M IST"),
        "universe": cfg.universe,
        "config": asdict(cfg),
        "regime": regime,
        "counts": {
            "universe": int(len(uni)), "with_data": int(len(day)), "passed": int(len(ranked)),
            "with_setup": int(len(with_setup)),
            "eligible": int(((ranked["setup"] != "none") & (ranked["final"] >= cfg.min_score)).sum()),
        },
        "reasons": [{"reason": k, "n": int(v)} for k, v in reason_counts.items()],
        "picks": picks,
        "watch": watch,
        "regime_block": regime_block,
        "backtest": None,
        "disclaimer": DISCLAIMER,
    }
    if title_prefix:
        data["title_prefix"] = title_prefix

    if run_bt:
        say(f"[6/6] Backtest: last {cfg.bt_months} months, har {cfg.bt_step_days} session par scan...")
        from swing.backtest import run_backtest
        bt = run_backtest(panel, per_sym, res_map, bench, vix, cfg, log=say)
        trades = bt.pop("trades")
        cols = ["signal_date", "symbol", "sector", "setup", "regime", "score", "entry_date", "entry", "stop",
                "t1", "t2", "exit_date", "exit_reason", "bars_held", "ret_pct", "net_r"]
        bt["trades"] = trades[cols].to_dict("records") if len(trades) else []
        data["backtest"] = bt
    else:
        say("[6/6] Backtest skipped (--backtest se chalayein)")
    return data


def main(argv=None) -> int:
    a = parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    cfg = make_config(a)
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    t0 = time.time()
    say = lambda m: print(m, flush=True)

    say(f"[1/6] Universe load: {cfg.universe}")
    uni = load_universe(cfg.universe, cache, refresh=a.refresh)
    sectors = dict(zip(uni["Symbol"], uni["Industry"]))
    companies = dict(zip(uni["Symbol"], uni["Company"]))

    say(f"[2/6] {len(uni)} stocks + Nifty + VIX ka daily data ({cfg.price_period})...")
    tickers = [f"{s}.NS" for s in uni["Symbol"]]
    raw = download_prices(tickers + [BENCHMARK, VIX], cfg.price_period, cache,
                          refresh=a.refresh, include_today=a.include_today)
    bench = raw.pop(BENCHMARK, None)
    vix = raw.pop(VIX, None)
    if bench is None or bench.empty:
        say("Nifty 50 data nahi mila — network check karein aur dobara chalayein.")
        return 2
    prices = {t[:-3]: df for t, df in raw.items() if t.endswith(".NS")}
    if not prices:
        say("Kisi bhi stock ka data nahi mila.")
        return 2

    # the scan date = latest date most stocks have; drop stale (suspended/delisted) series
    last_dates = pd.Series({s: df.index[-1] for s, df in prices.items()})
    asof = last_dates.mode().iloc[0]
    stale = last_dates[last_dates < asof - pd.Timedelta(days=7)].index
    prices = {s: df.loc[:asof] for s, df in prices.items() if s not in stale}
    bench = bench.loc[:asof]
    if vix is not None:
        vix = vix.loc[:asof]

    say(f"[3/6] Indicators + panel ({len(prices)} stocks, as of {asof.date()})...")
    panel, per_sym = build_panel(prices, bench["close"], sectors)
    res_map = build_resistance(per_sym)
    regime = market_regime(bench, vix, panel, asof)
    day = panel[panel["date"] == asof]

    say("[4/6] Filters, scoring, trade plans...")
    extras_cache: dict[str, dict] = {}
    prefix = "Swing Scanner (Weekly Elite)" if a.weekly else None
    data = _build_report_data(cfg, day, panel, per_sym, res_map, bench, vix, regime, asof,
                              uni, companies, cache, a.backtest, extras_cache, say, title_prefix=prefix)

    weekly_data = None
    if a.with_weekly and not a.weekly:
        say("[+] Generating Weekly Elite high-accuracy report (weekly.html)...")
        wcfg = cfg.weekly_preset()
        weekly_data = _build_report_data(wcfg, day, panel, per_sym, res_map, bench, vix, regime, asof,
                                         uni, companies, cache, a.backtest, extras_cache, say,
                                         title_prefix="Swing Scanner (Weekly Elite)")

    out = Path(a.out)
    stem = "weekly" if a.weekly else "swing"
    html_path = write_html(data, out / f"{stem}_{data['asof']}.html")
    csv_path = write_csv(data, out / f"{stem}_{data['asof']}.csv")
    if data["backtest"] and data["backtest"]["trades"]:
        pd.DataFrame(data["backtest"]["trades"]).to_csv(out / f"{stem}_{data['asof']}_backtest_trades.csv",
                                                        index=False, encoding="utf-8-sig")
    if a.site:
        from swing.report import write_site, write_html as _wh
        if a.weekly:
            site = Path(a.site)
            (site / "reports").mkdir(parents=True, exist_ok=True)
            site_weekly = _wh({**data, "title_prefix": "Swing Scanner (Weekly Elite)",
                               "nav": [{"href": "index.html", "text": "Daily report"},
                                       {"href": "archive.html", "text": "Purani reports"}]}, site / "weekly.html")
            _wh({**data, "title_prefix": "Swing Scanner (Weekly Elite)",
                 "nav": [{"href": "../index.html", "text": "Daily report"},
                         {"href": "../weekly.html", "text": "Weekly High-Accuracy"},
                         {"href": "../archive.html", "text": "Purani reports"}]},
                site / "reports" / f"weekly_{data['asof']}.html")
            print(f" Weekly site: {site_weekly.resolve()}")
            if a.open:
                html_path = site_weekly
        else:
            site_index = write_site(data, Path(a.site), weekly_data=weekly_data)
            print(f" Website: {site_index.resolve()}")
            if weekly_data:
                print(f" Weekly site: {(Path(a.site) / 'weekly.html').resolve()}")
            if a.open:
                html_path = site_index
    data["report_path"] = str(html_path)
    print(console_summary(data))
    if weekly_data:
        print("\n=== WEEKLY ELITE SUMMARY ===")
        print(console_summary(weekly_data))
    print(f" CSV: {csv_path}   ({time.time() - t0:.0f}s)")
    if a.open:
        webbrowser.open(html_path.resolve().as_uri())
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
