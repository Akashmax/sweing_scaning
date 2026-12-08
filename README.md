# Swing Scanner (NSE) — top swing setups with a complete trade plan

> Ye sirf educational/research ke liye hai, SEBI-registered investment advice nahi hai.
> Levels ek rule-based plan hain, guaranteed outcome nahi.

Ek script chalao → Nifty 200 + Smallcap 250 ke ~450 stocks scan hote hain → top 5 swing setups milte hain. Har setup ke saath ye sab milta hai:
- entry trigger, stop-loss, T1, trailing exit aur quantity
- ~20 parameters ki pass/fail checklist
- candlestick chart, "kyun" aur "risk" notes
- market regime
- backtest

> **Naye laptop par setup, roz (Mon–Fri) shaam automatic run aur phone par live link: [SETUP.md](SETUP.md) dekhein.**
> Windows par seedha `setup_windows.bat` → `run_scan.bat` → `schedule_task.bat`. Isme AI ki zaroorat nahi hai.

## Install (ek baar)

```bash
pip install -r requirements.txt
```

Python 3.10+ chahiye. Data free sources se aata hai:
- prices: Yahoo Finance (`yfinance`)
- index list: niftyindices.com
- delivery %: NSE bhavcopy archive

## Chalana

```bash
python swing_scan.py --open              # scan + HTML report browser me
python swing_scan.py --backtest          # + pichhle 12 mahine ka backtest
python swing_scan.py --capital 300000 --risk 0.75
python swing_scan.py --universe nifty500 --min-adtv 5
python swing_scan.py --universe file:my_list.csv      # apni list (Symbol column)
python swing_scan.py --backtest --period 5y --bt-months 46   # lamba backtest
python -m unittest discover -s tests -v  # tests
```

**Kab chalayein:** market band hone ke baad, 3:45 PM IST ke baad. Usse pehle chalane par aaj ka adhoora candle apne aap hata diya jaata hai aur pichhle close par scan hota hai.

Output `reports/` folder me banta hai:
- `swing_YYYY-MM-DD.html`: poori report — charts, checklist, watchlist, backtest. Light aur dark mode dono.
- `swing_YYYY-MM-DD.csv`: top picks ka plan.
- `swing_YYYY-MM-DD_backtest_trades.csv`: har backtest trade (sirf `--backtest` ke saath).

### Saare CLI options

| Option | Default | Kya karta hai |
|---|---|---|
| `--capital` | 500000 | Trading capital (₹) |
| `--risk` | 1.0 | Har trade me capital ka kitna % risk |
| `--top` | 5 | Kitne picks |
| `--universe` | nifty200+smallcap250 | nifty50/100/200/500, midcap150, smallcap250 (`+` se jodo) ya `file:path.csv` |
| `--min-adtv` | 10 | 20-din avg traded value, ₹ crore |
| `--min-score` | 60 | Isse kam score wala pick nahi banega |
| `--max-per-sector` | 2 | Ek sector me max picks |
| `--all-regimes` | off | Neutral/Bearish market me bhi picks do (default: sirf Bullish) |
| `--backtest`, `--bt-months`, `--period`, `--max-open` | off, 12, 3y, 8 | Backtest settings |
| `--no-earnings`, `--no-fundamentals`, `--no-delivery` | off | Extra checks band (fast run) |
| `--refresh` | off | Cache ignore karke naya data |
| `--include-today` | off | 3:45 PM se pehle bhi aaj ka candle use karo (adhoora!) |
| `--out`, `--open`, `-v` | reports/ | Output folder, browser me kholna, detailed logs |
| `--site` | off | Ek chhoti website bhi banao (jaise `--site docs`): `index.html` = latest, `archive.html` = purani reports |

Baaki saari settings ek jagah hain: [swing/config.py](swing/config.py). Isme har threshold ke saath comment likha hai.

## Tool kaise sochta hai

**1. Market regime.** Nifty 50 ko EMA20/50/200 ke against dekha jaata hai; saath me India VIX aur breadth (kitne % stocks apne EMA50 ke upar hain).
- Bullish = size ×1
- Neutral = ×0.75
- Bearish = ×0.5
- VIX 22 se upar ho to size aur kam hota hai.
- **Default rule: nayi entries sirf Bullish regime me.** Backtest me isse drawdown aadha hua; neeche numbers dekhein.

**2. Hard filters.** Har stock ko ye sab pass karna hota hai:
- price ≥ ₹50
- ADTV ≥ ₹10 cr
- 1 saal ka data
- close > EMA200 aur EMA50 > EMA200
- RSI ≤ 78
- ATR% 1.2–7
- EMA20 se 3 ATR se zyada upar nahi

**3. Setup (entry timing):**
- **Breakout:** pichhle 20-din high ke upar close, volume ≥ 1.5×, candle ke upper hisse me close, level se ≤ 3% upar.
- **Pullback:** strong uptrend me EMA20 tak aakar green candle se bounce; RSI 40–60.
- **Squeeze (VCP/NR7):** Bollinger bandwidth 6 mahine me sabse tight 20% me, 52W high ke 8% andar.
- **Trend continuation:** EMA20 ke upar, 20-din high ke 2% andar.

**4. Score (0–100):**

| Component | Points | Kya mapta hai |
|---|---|---|
| Momentum | 40 | 6-mahine return + 12-mahine return (last mahina chhodkar), poore universe me percentile |
| Relative strength | 15 | 3-mahine me Nifty ke against return, percentile |
| Trend | 20 | EMA alignment + EMA50 slope percentile |
| Setup | 15 | Breakout 100%, pullback 80%, squeeze 70%, trend 50% |
| Volume | 10 | Up/down volume ≥ 1.2×, OBV apne EMA20 ke upar |

Live scan me top 25 candidates par extra checks hote hain:
- results 14 din ke andar: −10
- loss-making: −5
- high debt: −3
- NSE delivery %: ±

Grade: A ≥ 75, B ≥ 65. Picks: top 5, ek sector me max 2.

RSI, MACD, ADX, Supertrend, Bollinger, sector strength aur pichhle swing high ki doori bhi har stock ki checklist me dikhte hain. Lekin ye score me nahi hain, kyunki 2023–2026 ke test me inka koi bharosemand edge nahi mila (neeche dekhein).

**5. Trade plan (har pick ke liye):**
- **Buy above (trigger)** = signal candle ka high + 0.1 ATR. Ye buy-stop order hai, agle 2 session tak valid. Trigger na hit ho to skip.
- **Stop-loss** = recent swing low − 0.1 ATR, lekin doori 1.5–2.5 ATR ke beech rakhi jaati hai. Trigger se pehle SL toot jaye to order cancel.
- **T1 = 2R:** yahan ⅓ quantity book karein aur SL entry price par le aayein.
- **Baaki position:** daily close EMA20 ke neeche aaye tab exit, ya 30 session baad. Chart par 3R ka "reference" level sirf andaaze ke liye hai, exit nahi.
- **Quantity** = (capital × risk% × regime multiplier) ÷ (trigger − SL). Ek stock me max 25% capital.

## Backtest notes (08-Dec-2026 ko test kiya)

Backtest wahi rules har hafte pichhli date par chalata hai. Sirf us din tak ka data use hota hai (look-ahead nahi; tests me check kiya). Uske baad har pick ka trade simulate hota hai:
- costs 0.25% round-trip
- ek hi candle me SL aur target dono ho to SL pehle maana jaata hai
- gap-down me fill open par
- capital/position limit lagti hai

**Version 1 (purane rules)** — fixed 1.5R/3R targets, RSI/MACD/ADX-heavy score:
- pichhle 12 mahine me top picks avg **−0.16R/trade**, profit factor 0.71.
- Isliye rules badle.

**Current rules, Jan-2023 → Dec-2026 (193 weekly scans, `--period 5y`):**

| Version | Trades | Avg/trade | Win % | Profit factor | Simple return* | Max drawdown |
|---|---|---|---|---|---|---|
| Default (sirf Bullish regime) | 175 | +0.33R | 51% | 1.73 | +58% | −6.6% |
| `--all-regimes` | 325 | +0.14R | 43% | 1.25 | +50% | −11.1% |
| Nifty 50 (same period) | — | — | — | — | +43% | — |

\* Starting capital par simple (compounding nahi), 1% risk/trade, max 8 positions.

Saal-dar-saal (default), avg R per trade:

| 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|
| +0.99 | +0.03 | −0.04 | +0.38 |

Sabse zyada fayda strong trending saal (2023) me aaya. Choppy saal (2024–25) lagbhag flat rahe.

**Imaandari wali baatein:**
- Momentum-score aur trade-management chunte waqt 2023–2026 ka data dekha gaya tha. Isliye upar ke numbers pure out-of-sample nahi hain; future me edge kam ho sakta hai.
- Survivorship bias: aaj ke index stocks hi purani dates par use hue.
- Results, fundamentals aur delivery checks backtest me apply nahi hote.
- 10–20% ka saal-dar-saal fark normal hai. Ek-do mahine ke results se system judge na karein.
- Stops ATR-based hain, isliye kai baar 7–9% door hote hain. Quantity apne aap chhoti ho jaati hai, lekin gap risk rehta hai.

## Ye tool kya NAHI karta

- News, corporate actions, F&O ban, ASM/GSM lists ya promoter pledge check nahi karta. Trade se pehle khud dekhein.
- Intraday ya short-selling ke liye nahi hai. Sirf long swing, daily candles par.
- Yahoo data me kabhi-kabhi gap/galti hoti hai. Order lagane se pehle apne broker ke chart par level confirm karein.

## Files

```
swing_scan.py            CLI entry point
swing/config.py          saare parameters
swing/data.py            universe, prices (cache: .cache/), NSE delivery
swing/indicators.py      EMA, RSI, MACD, ATR, ADX, Bollinger, OBV, Supertrend, pivots
swing/features.py        per-stock features, cross-sectional panel, market regime
swing/scoring.py         filters, setups, score, "kyun/risk" text
swing/plan.py            trigger / SL / targets / resistance / quantity
swing/engine.py          ek din ki ranking (scan aur backtest dono)
swing/enrich.py          results date, fundamentals, delivery %
swing/backtest.py        walk-forward backtest
swing/report.py          console, CSV, HTML
swing/report_template.html
swing/seed/               index constituent lists (fallback jab niftyindices.com na khule)
tests/test_swing.py      unit tests (python -m unittest discover -s tests)

setup_windows.bat        ek baar: Python environment + libraries + tests
settings.bat             capital, risk, extra options, GitHub publish on/off
run_scan.bat             manual scan (report browser me khulti hai)
scheduled_scan.bat       Task Scheduler wala run (log: logs/scan.log)
schedule_task.bat/.ps1   Windows task banana (default: Mon–Fri 7 PM); remove_task.bat hataane ke liye
.github/workflows/swing-scan.yml   GitHub par Mon–Fri run + GitHub Pages website
docs/                    website: index.html (latest), archive.html, reports/, research.html
```

Ye sirf educational/research ke liye hai, SEBI-registered investment advice nahi hai.
