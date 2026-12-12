"""Turns a scan (and optional backtest) into a console summary, CSV files and an HTML report."""
from __future__ import annotations

import html as _html
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .config import Config
from .scoring import SETUP_LABELS, grade

DISCLAIMER = "Ye sirf educational/research ke liye hai, SEBI-registered investment advice nahi hai."
TEMPLATE = Path(__file__).with_name("report_template.html")


# --------------------------------------------------------------------------- helpers
def clean(obj):
    """Make numpy/pandas values JSON-safe (NaN -> None)."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (pd.Timestamp,)):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        return None if (math.isnan(obj) or math.isinf(obj)) else round(float(obj), 4)
    return obj


def _r(x, mult=1.0, nd=2):
    return None if x is None or pd.isna(x) else round(float(x) * mult, nd)


def _f(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) or pd.isna(x) else float(x)


def checklist(row: pd.Series, plan: dict, extras: dict, cfg: Config) -> list[dict]:
    """Every swing parameter with a pass / fail / unknown verdict and the value behind it."""
    items = []

    def add(name, detail, ok):
        items.append({"name": name, "detail": detail, "ok": None if ok is None else bool(ok)})

    m6 = "n/a" if pd.isna(row["mom126"]) else f"{row['mom126']*100:+.0f}%"
    m12 = "n/a" if pd.isna(row["mom252"]) else f"{row['mom252']*100:+.0f}%"
    mp = (row["mom126_pct"] + row["mom252_pct"]) / 2
    add("Price momentum 6M / 12M (skip 1M)", f"6M {m6} · 12M {m12} · universe percentile {mp*100:.0f}", mp >= 0.6)
    aligned = row["close"] > row["ema20"] > row["ema50"] > row["ema200"]
    add("Trend alignment (EMA 20/50/200)",
        f"Close {row['close']:,.2f} · EMA20 {row['ema20']:,.2f} · EMA50 {row['ema50']:,.2f} · EMA200 {row['ema200']:,.2f}", aligned)
    add("EMA50 slope (10 din)", f"{row['ema50_slope']*100:+.2f}%", row["ema50_slope"] > 0)
    add("Supertrend (10, 3)", "Up" if row["st_up"] else "Down", row["st_up"])
    add("ADX(14) trend strength", f"ADX {row['adx']:.0f} · +DI {row['pdi']:.0f} / −DI {row['mdi']:.0f}",
        row["adx"] >= 20 and row["pdi"] > row["mdi"])
    add("RSI(14) zone", f"{row['rsi']:.1f} (swing ke liye 50–70 ideal)", 50 <= row["rsi"] <= 70)
    add("MACD (12, 26, 9)",
        f"MACD {row['macd']:.2f} vs signal {row['macd_sig']:.2f}; histogram "
        f"{'badh raha' if row['macd_hist'] > row['hist_prev'] else 'ghat raha'}",
        row["macd"] > row["macd_sig"])
    vol_need = cfg.breakout_vol_mult if row["setup"] == "breakout" else 1.0
    add("Volume vs 20D avg", f"{row['vol_ratio']:.2f}x (chahiye ≥ {vol_need:g}x)", row["vol_ratio"] >= vol_need)
    add("Up/Down volume (20D)", f"{row['ud_ratio']:.2f}x", row["ud_ratio"] >= 1.0)
    add("OBV", ("EMA20 ke upar" if row["obv"] > row["obv_ema20"] else "EMA20 ke neeche")
        + ("; 20-din high" if row["obv_hi20"] else ""), row["obv"] > row["obv_ema20"])
    add("Relative strength 1M vs Nifty", f"{row['rs20']*100:+.1f}% (percentile {row['rs20_pct']*100:.0f})", row["rs20"] > 0)
    add("Relative strength 3M vs Nifty", f"{row['rs60']*100:+.1f}% (percentile {row['rs60_pct']*100:.0f})", row["rs60"] > 0)
    add("52W high se doori", f"{row['dist52']*100:.1f}% (52W high ₹{row['hi52']:,.2f})", row["dist52"] >= -0.15)
    add("EMA20 se extension", f"{row['ext_atr']:.1f} ATR (≤ 2 theek)", row["ext_atr"] <= 2)
    add("Volatility ATR(14)", f"₹{row['atr']:,.2f} = {row['atr_pct']:.1f}% (1.2–4.5% comfortable)",
        cfg.min_atr_pct <= row["atr_pct"] <= 4.5)
    sq = pd.notna(row["bbw_pct"]) and row["bbw_pct"] <= 0.35
    add("Bollinger squeeze (info)", (f"Bandwidth 6M percentile {row['bbw_pct']*100:.0f}" if pd.notna(row["bbw_pct"]) else "n/a")
        + ("" if sq else " — squeeze nahi; sirf squeeze setup ke liye zaroori"), True if sq else None)
    add("Sector strength", f"{row['sector']} — sector rank percentile {row['sector_pct']*100:.0f}", row["sector_pct"] >= 0.5)
    if plan["resistance"] is None or pd.isna(plan["resistance"]):
        add("Pichhla swing high (supply)", "Upar koi pichhla swing high nahi (blue sky)", True)
    else:
        add("Pichhla swing high (supply)", f"₹{plan['resistance']:,.2f} = {plan['room_r']:.1f}R door (≥ 1R theek)",
            plan["room_r"] >= 1)
    add("Liquidity (ADTV 20D)", f"₹{row['adtv20']:,.0f} cr/din", row["adtv20"] >= cfg.min_adtv_cr)
    if "earnings_days" in extras:
        d = extras.get("earnings_days")
        add("Results / earnings date",
            "Agla date Yahoo data me nahi — NSE/BSE announcements par khud check karein" if d is None
            else f"{extras['earnings_date']} ({d} din me)",
            None if d is None else d > cfg.earnings_window_days)
    if extras.get("deliv_per") is not None:
        avg = extras.get("deliv_avg")
        add("Delivery % (NSE)", f"{extras['deliv_per']:.0f}% on {extras.get('deliv_date')}"
            + (f" · 20D avg {avg:.0f}%" if avg is not None else ""), extras["deliv_per"] >= 35)
    if "fund_flags" in extras and ("pe" in extras or extras.get("fund_flags")):
        flags = extras.get("fund_flags", [])
        add("Fundamental red flags", "; ".join(flags) if flags else "Koi nahi (loss / high debt check)", not flags)
    return items


def chart_series(feats: pd.DataFrame, asof: pd.Timestamp, bars: int = 130) -> dict:
    f = feats.loc[:asof].tail(bars)
    vol20 = feats["volume"].rolling(20, min_periods=1).mean().loc[f.index]
    r = lambda s, n=2: [None if pd.isna(x) else round(float(x), n) for x in s]
    return {
        "d": [d.strftime("%Y-%m-%d") for d in f.index],
        "o": r(f["open"]), "h": r(f["high"]), "l": r(f["low"]), "c": r(f["close"]),
        "v": r(f["volume"], 0), "v20": r(vol20, 0), "e20": r(f["ema20"]), "e50": r(f["ema50"]),
    }


IND_COLS = ["open", "high", "low", "close", "volume", "chg_pct", "gap_pct", "ema20", "ema50", "ema200",
            "mom126", "mom252", "mom126_pct", "mom252_pct", "slope_pct",
            "ema50_slope", "adx", "pdi", "mdi", "st_up", "rsi", "macd", "macd_sig", "macd_hist", "roc20",
            "atr", "atr_pct", "bbw_pct", "nr7", "vol_ratio", "ud_ratio", "obv_hi20", "rs20", "rs60",
            "rs20_pct", "rs60_pct", "rs_line_hi", "hh20", "hh55", "hi52", "dist52", "ext_atr", "adtv20",
            "sector_pct", "close_pos"]
COMP_COLS = ["sc_mom", "sc_rs", "sc_trend", "sc_setup", "sc_vol", "sc_sec"]
PLAN_COLS = ["trigger", "stop", "t1", "t2", "ref", "risk", "risk_pct", "swing_low", "stop_basis", "resistance", "room_r"]


def pick_record(rank: int, row: pd.Series, size: dict, extras: dict, why: list, risks: list,
                feats: pd.DataFrame, company: str, cfg: Config) -> dict:
    plan = {k: row[k] for k in PLAN_COLS}
    for k in ("t2", "resistance", "room_r"):
        plan[k] = _f(plan[k])
    return {
        "rank": rank, "symbol": row["symbol"], "company": company, "sector": row["sector"],
        "setup": row["setup"], "setup_label": SETUP_LABELS[row["setup"]],
        "score": row["final"], "score_tech": row["score"], "grade": grade(row["final"]),
        "comps": {**{k: row[k] for k in COMP_COLS}, "adj": extras.get("adj", 0.0)},
        "plan": plan, "size": size, "ind": {k: row[k] for k in IND_COLS},
        "extras": {k: v for k, v in extras.items() if k not in ("adj",)},
        "why": why, "risks": risks, "checks": checklist(row, plan, extras, cfg),
        "chart": chart_series(feats, row["date"]),
    }


def watch_record(row: pd.Series, company: str, cfg: Config) -> dict:
    return {
        "symbol": row["symbol"], "company": company, "sector": row["sector"],
        "setup": SETUP_LABELS[row["setup"]], "score": row["final"], "close": row["close"],
        "chg_pct": row["chg_pct"], "trigger": row["trigger"], "stop": row["stop"], "risk_pct": row["risk_pct"],
        "rsi": row["rsi"], "adx": row["adx"], "rs20": row["rs20"], "vol_ratio": row["vol_ratio"],
        "room_r": _f(row["room_r"]), "below_min": bool(row["final"] < cfg.min_score),
    }


# --------------------------------------------------------------------------- outputs
def write_html(data: dict, path: Path) -> Path:
    html = TEMPLATE.read_text(encoding="utf-8")
    payload = json.dumps(clean(data), ensure_ascii=False).replace("</", "<\\/")
    title_prefix = data.get("title_prefix", "Swing Scan")
    html = html.replace("/*__DATA__*/null", payload).replace("__TITLE__", f"{title_prefix} · {data['asof']}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path


ARCHIVE_PAGE = """<!DOCTYPE html>
<html lang="hi-Latn"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Swing Scanner · purani reports</title>
<style>
:root{color-scheme:light dark;--plane:#f9f9f9;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--border:rgba(11,11,11,.1);--link:#257de0}
@media (prefers-color-scheme:dark){:root{--plane:#0b0b0b;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--border:rgba(255,255,255,.1);--link:#338ced}}
body{margin:0;background:var(--plane);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:900px;margin:0 auto;padding:24px 16px 48px}h1{font-size:24px;margin:0 0 4px}a{color:var(--link)}
p{color:var(--ink2);margin:0 0 16px}.card{background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}th{text-align:left;color:var(--ink2);font-weight:560;font-size:12.5px;padding:10px 12px;border-bottom:1px solid var(--grid)}
td{padding:10px 12px;border-bottom:1px solid var(--grid);vertical-align:top}td.d{white-space:nowrap}
footer{margin-top:24px;font-size:13px;color:var(--ink2)}
</style></head><body><div class="wrap">
<h1>Swing Scanner · purani reports</h1>
<p>__NAV__</p>
<div class="card"><table><thead><tr><th scope="col">Date (close)</th><th scope="col">Market</th><th scope="col">Picks (setup · score)</th></tr></thead>
<tbody>__ROWS__</tbody></table></div>
<footer>__DISCLAIMER__</footer></div></body></html>
"""


def write_site(data: dict, site: Path, weekly_data: dict | None = None) -> Path:
    """Static website for phone viewing: index.html (daily), weekly.html (weekly elite), reports/<date>.html, archive.html.

    `history.json` keeps one line per scan date so the archive survives re-runs.
    """
    site = Path(site)
    (site / "reports").mkdir(parents=True, exist_ok=True)
    name = f"swing_{data['asof']}.html"
    has_research = (site / "research.html").exists()
    has_weekly = weekly_data is not None or (site / "weekly.html").exists()

    if weekly_data is not None:
        wnav = [{"href": "index.html", "text": "Daily report"}, {"href": "archive.html", "text": "Purani reports"}]
        if has_research:
            wnav.append({"href": "research.html", "text": "Long-term research shortlist"})
        w_payload = {**weekly_data, "title_prefix": "Swing Scanner (Weekly Elite)", "nav": wnav}
        write_html(w_payload, site / "weekly.html")
        write_html({**weekly_data, "title_prefix": "Swing Scanner (Weekly Elite)",
                    "nav": [{"href": "../index.html", "text": "Daily report"},
                            {"href": "../weekly.html", "text": "Weekly High-Accuracy"},
                            {"href": "../archive.html", "text": "Purani reports"}]},
                   site / "reports" / f"weekly_{weekly_data['asof']}.html")

    nav = []
    if has_weekly:
        nav.append({"href": "weekly.html", "text": "Weekly High-Accuracy"})
    nav.append({"href": "archive.html", "text": "Purani reports"})
    if has_research:
        nav.append({"href": "research.html", "text": "Long-term research shortlist"})
    write_html({**data, "nav": nav}, site / "index.html")
    rep_nav = [{"href": "../index.html", "text": "Latest daily"}]
    if has_weekly:
        rep_nav.append({"href": "../weekly.html", "text": "Weekly High-Accuracy"})
    rep_nav.append({"href": "../archive.html", "text": "Purani reports"})
    write_html({**data, "nav": rep_nav}, site / "reports" / name)

    hist_path = site / "history.json"
    hist = json.loads(hist_path.read_text(encoding="utf-8")) if hist_path.exists() else []
    hist = [h for h in hist if h.get("asof") != data["asof"]]
    hist.append({
        "asof": data["asof"], "file": f"reports/{name}", "regime": data["regime"]["label"],
        "regime_block": bool(data.get("regime_block")),
        "picks": [{"symbol": p["symbol"], "setup": p["setup_label"], "score": round(float(p["score"]))}
                  for p in data["picks"]],
    })
    hist.sort(key=lambda h: h["asof"], reverse=True)
    hist_path.write_text(json.dumps(hist, ensure_ascii=False, indent=1), encoding="utf-8")

    esc = _html.escape
    rows = []
    for h in hist:
        picks = ", ".join(f"{p['symbol']} ({p['setup']} · {p['score']})" for p in h["picks"]) or (
            "Koi pick nahi — regime filter" if h.get("regime_block") else "Koi pick nahi")
        rows.append(f'<tr><td class="d"><a href="{esc(h["file"])}">{esc(h["asof"])}</a></td>'
                    f'<td>{esc(h["regime"])}</td><td>{esc(picks)}</td></tr>')
    nav_parts = ['<a href="index.html">Latest daily</a>']
    if has_weekly:
        nav_parts.append('<a href="weekly.html">Weekly High-Accuracy</a>')
    if has_research:
        nav_parts.append('<a href="research.html">Long-term research shortlist</a>')
    nav_html = " · ".join(nav_parts)
    page = (ARCHIVE_PAGE.replace("__NAV__", nav_html).replace("__ROWS__", "\n".join(rows))
            .replace("__DISCLAIMER__", esc(DISCLAIMER)))
    (site / "archive.html").write_text(page, encoding="utf-8")
    (site / ".nojekyll").touch()  # serve files as-is on GitHub Pages
    return site / "index.html"


def write_csv(data: dict, path: Path) -> Path:
    rows = []
    for p in data["picks"]:
        rows.append({
            "rank": p["rank"], "symbol": p["symbol"], "company": p["company"], "sector": p["sector"],
            "setup": p["setup_label"], "score": round(p["score"], 1), "grade": p["grade"],
            "close": p["ind"]["close"], "trigger": round(p["plan"]["trigger"], 2), "stop": round(p["plan"]["stop"], 2),
            "t1": round(p["plan"]["t1"], 2), "t1_book_pct": data["config"]["t1_book_pct"],
            "t2": None if p["plan"]["t2"] is None else round(p["plan"]["t2"], 2),
            "after_t1": f"trail: close < EMA{data['config']['trail_ema']}" if p["plan"]["t2"] is None else "T2",
            "ref_3r": round(p["plan"]["ref"], 2), "risk_pct": round(p["plan"]["risk_pct"], 2),
            "resistance": p["plan"]["resistance"], "room_r": p["plan"]["room_r"], "qty": p["size"]["qty"],
            "capital_used": round(p["size"]["capital_used"]), "risk_amount": round(p["size"]["risk_amount"]),
            "rsi": round(p["ind"]["rsi"], 1), "adx": round(p["ind"]["adx"], 1), "atr_pct": round(p["ind"]["atr_pct"], 2),
            "vol_ratio": round(p["ind"]["vol_ratio"], 2), "mom6m_pct": _r(p["ind"]["mom126"], 100),
            "mom12m_pct": _r(p["ind"]["mom252"], 100), "rs3m_vs_nifty_pct": _r(p["ind"]["rs60"], 100),
            "earnings_date": p["extras"].get("earnings_date"), "deliv_per": p["extras"].get("deliv_per"),
            "why": " | ".join(p["why"]), "risks": " | ".join(p["risks"]),
        })
    df = pd.DataFrame(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def _inr(x: float) -> str:
    return f"₹{x:,.2f}" if abs(x) < 1000 else f"₹{x:,.0f}"


def console_summary(data: dict) -> str:
    rg = data["regime"]
    out = []
    line = "─" * 78
    out.append(line)
    out.append(f" SWING SCAN · data as of {data['asof']} close · universe {data['universe']} "
               f"({data['counts']['with_data']} stocks)")
    out.append(f" Market: {rg['label']} (size x{rg['mult']:.2f}) · Nifty {rg['nifty']:,.0f} · "
               f"VIX {rg['vix']:.1f} · breadth >EMA50 {rg['breadth50']:.0f}%" if rg.get("vix") is not None else
               f" Market: {rg['label']} (size x{rg['mult']:.2f}) · Nifty {rg['nifty']:,.0f}")
    for n in rg.get("notes", []):
        out.append(f"   ! {n}")
    c = data["counts"]
    out.append(f" Funnel: {c['with_data']} → filters pass {c['passed']} → setup {c['with_setup']} → picks {len(data['picks'])}")
    out.append(line)
    if not data["picks"] and data.get("regime_block"):
        out.append(f" Market regime {rg['label']} — rule: nayi entries sirf Bullish regime me. Watchlist report me hai"
                   " (override: --all-regimes).")
    elif not data["picks"]:
        out.append(" Aaj koi stock saare criteria pass nahi kar paaya — cash bhi ek position hai.")
    for p in data["picks"]:
        pl, sz = p["plan"], p["size"]
        res = "blue sky" if pl["resistance"] is None else f"{_inr(pl['resistance'])} ({pl['room_r']:.1f}R)"
        out.append(f" #{p['rank']} {p['symbol']:<12} {p['setup_label']:<20} score {p['score']:.0f} ({p['grade']})  "
                   f"close {_inr(p['ind']['close'])}  [{p['sector']}]")
        cfg = data["config"]
        rest = f"T2 {_inr(pl['t2'])}" if pl["t2"] is not None else f"baaki: close < EMA{cfg['trail_ema']} par exit"
        out.append(f"    Buy above {_inr(pl['trigger'])} | SL {_inr(pl['stop'])} (-{pl['risk_pct']:.1f}%) | "
                   f"T1 {_inr(pl['t1'])} ({cfg['t1_book_pct']:.0f}% book) | {rest}")
        out.append(f"    {cfg['ref_r']:g}R ref {_inr(pl['ref'])} | pichhla swing high {res}")
        out.append(f"    Qty {sz['qty']} | capital {_inr(sz['capital_used'])} | risk {_inr(sz['risk_amount'])}"
                   + (" (position cap laga)" if sz["capped"] else ""))
        for w in p["why"][:3]:
            out.append(f"    + {w}")
        for r in p["risks"][:2]:
            out.append(f"    - {r}")
    bt = data.get("backtest")
    if bt and bt["summary"].get("trades"):
        s, b = bt["summary"], bt["baseline"]
        out.append(line)
        out.append(f" BACKTEST {bt['start']} → {bt['end']} ({bt['rebalances']} weekly scans)")
        pf = f"{s['profit_factor']:.2f}" if s.get("profit_factor") is not None else "n/a"
        out.append(f"   Top picks: {s['trades']} trades · win {s['win_rate']:.0f}% · avg {s['avg_r']:+.2f}R · "
                   f"PF {pf} · return {s['total_return_pct']:+.1f}% (at {data['config']['risk_pct']}% risk) · "
                   f"max DD {s['max_drawdown_pct']:.1f}% · Nifty {s['nifty_return_pct']:+.1f}%")
        out.append(f"   All setups (baseline): {b.get('trades', 0)} trades · win {b.get('win_rate', 0):.0f}% · "
                   f"avg {b.get('avg_r', 0):+.2f}R")
    out.append(line)
    out.append(f" Report: {data.get('report_path', '')}")
    out.append(" " + DISCLAIMER)
    return "\n".join(out)
