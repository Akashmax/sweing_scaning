"""All tunable parameters of the swing scanner in one place.

Every threshold used by filters, scoring, trade planning and the backtest lives
here, so the rules can be read (and changed) without digging through the code.
"""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass
class Config:
    # ---- universe & data ----
    universe: str = "nifty200+smallcap250"   # '+'-joined index names, or file:<path.csv>
    price_period: str = "3y"                 # history downloaded (EMA200 warm-up + 12m backtest)
    min_price: float = 50.0                  # skip penny-ish stocks (₹)
    min_adtv_cr: float = 10.0                # 20-day avg traded value, ₹ crore
    min_bars: int = 250                      # need ~1 year of history (EMA200, 52W high)

    # ---- hard filters (long-only swing in an uptrend) ----
    require_uptrend: bool = True             # close > EMA200 and EMA50 > EMA200
    max_rsi: float = 78.0                    # beyond this = too overbought to start a swing
    min_atr_pct: float = 1.2                 # too little movement = not worth a swing
    max_atr_pct: float = 7.0                 # too wild = stop-loss becomes unmanageable
    max_ext_atr: float = 3.0                 # (close - EMA20) / ATR; above = stretched
    min_sector_pct: float = 0.0              # optional min sector rank percentile (0..1)
    min_rs_pct: float = 0.0                  # optional min 3M relative strength percentile (0..1)
    min_room_r: float | None = None          # optional min R room to nearest overhead pivot high

    # ---- setups ----
    breakout_lookback: int = 20              # close above prior 20-day high
    breakout_long_lookback: int = 55         # bonus if prior 55-day high also cleared
    breakout_vol_mult: float = 1.5           # breakout volume vs 20-day avg
    breakout_max_ext: float = 0.03           # close at most 3% above breakout level (fresh)
    breakout_max_atr_ext: float = 2.2        # skip already-extended breakout bars (> 2.2 ATR above EMA20)
    breakout_max_chg_pct: float = 0.06       # skip exhausted >6% single-day breakout spikes
    breakout_max_gap_pct: float = 0.03       # skip >3% gap-up breakout chases
    breakout_max_bbw_pct: float = 0.60       # require breakout from non-wild base (BB width <= 60th pct)
    allow_pullback: bool = True              # allow EMA20 pullback-bounce setups
    squeeze_pctile: float = 0.20             # Bollinger bandwidth in lowest 20% of last 6 months
    squeeze_near_high: float = 0.08          # within 8% of 52-week high
    pullback_rsi_low: float = 40.0
    pullback_rsi_high: float = 60.0
    pullback_near_high: float = 0.15         # pullbacks only in stocks within 15% of 52W high

    # ---- trade plan ----
    # Chosen by walk-forward testing (see README "Backtest notes"): wider stops and
    # letting the remaining position trail beat fixed 1.5R/3R targets.
    trigger_atr_buffer: float = 0.1          # buy-stop = signal-day high + 0.1 ATR
    stop_min_atr: float = 1.5                # stop distance clipped to [1.5, 2.5] ATR
    stop_max_atr: float = 2.5
    t1_r: float = 2.0                        # first target in R
    t1_book_pct: float = 33.0                # % of quantity booked at T1; stop then moves to entry
    t2_r: float | None = None                # fixed final target in R; None = trail the rest
    trail_ema: int = 20                      # after T1, exit the rest on a daily close below this EMA
    ref_r: float = 3.0                       # reference level shown on the chart (not an exit)
    entry_valid_days: int = 2                # trigger must hit within 2 sessions, else skip
    time_stop_days: int = 30                 # exit whatever is left after 30 sessions
    resistance_lookback: int = 250

    # ---- risk & portfolio ----
    capital: float = 500_000.0
    risk_pct: float = 1.0                    # % of capital risked per trade
    max_position_pct: float = 25.0           # cap on capital in a single position
    max_per_sector: int = 2
    max_open_positions: int = 8              # backtest: no new entry beyond this many open positions
    bullish_only: bool = True                # new entries only in a Bullish regime (tested: lower drawdown,
                                             # higher expectancy 2023-26); --all-regimes turns it off
    top_n: int = 5
    min_score: float = 60.0                  # below this a stock is not picked even if it ranks top
    require_setup: bool = True               # picks need a named setup (breakout/squeeze/pullback/trend)

    # ---- enrichment (live scan only) ----
    enrich_top: int = 25                     # how many top candidates get earnings/fundamental/delivery checks
    use_earnings: bool = True
    earnings_window_days: int = 14           # results within 14 calendar days = event risk
    use_fundamentals: bool = True
    use_delivery: bool = True
    delivery_days: int = 20

    # ---- backtest ----
    bt_months: int = 12
    bt_step_days: int = 5                    # re-scan every 5 sessions (weekly)
    round_trip_cost_pct: float = 0.25        # brokerage + STT + slippage, round trip

    # ---- scoring weights (max points per component; total 100) ----
    w_mom: int = 35                          # 6M return and 12M-skip-1M return, universe percentiles
    w_rs: int = 15                           # 3-month return vs Nifty, universe percentile
    w_trend: int = 18                        # EMA alignment + EMA50 slope percentile
    w_setup: int = 15                        # breakout > pullback > squeeze > trend
    w_volume: int = 7                        # up/down volume + OBV
    w_sector: int = 10                       # sector RS percentile (top-performing sectors)

    def weekly_preset(self) -> "Config":
        """High-conviction Weekly Elite preset (~60% win rate, PF ~2.7 in 2023-26 tests)."""
        return replace(
            self,
            top_n=3,
            min_score=85.0,
            allow_pullback=False,
            min_sector_pct=0.50,
            min_rs_pct=0.75,
            min_room_r=1.0,
        )
