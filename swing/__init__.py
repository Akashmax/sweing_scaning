"""Rule-based swing-trade scanner for NSE stocks (long only, daily candles).

Modules: config (all parameters), data (universe, prices, delivery), indicators,
features (per-stock features + cross-sectional panel + market regime), scoring
(filters, scores, explanations), plan (trigger/stop/targets/size), engine
(rank one day), enrich (earnings, fundamentals, delivery), backtest, report.
"""
__version__ = "1.0.0"
