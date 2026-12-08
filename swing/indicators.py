"""Technical indicators (pure pandas / numpy, no TA library needed).

All functions take pandas Series aligned on the same DatetimeIndex and return
Series (or tuples of Series) on that index. Wilder-style smoothing is used for
RSI, ATR and ADX, matching what most charting platforms show.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def wilder(s: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (an EMA with alpha = 1/n)."""
    return s.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = wilder(gain, n)
    avg_loss = wilder(loss, n)
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - 100.0 / (1.0 + rs)
    # No losses in the window -> RSI 100; no movement at all -> 50.
    out = out.where(avg_loss != 0, np.where(avg_gain > 0, 100.0, 50.0))
    return out.where(avg_gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return line, sig, line - sig


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    tr.iloc[0] = high.iloc[0] - low.iloc[0]
    return tr


def atr(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14) -> pd.Series:
    return wilder(true_range(high, low, close), n)


def adx(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 14):
    """Returns (ADX, +DI, -DI)."""
    up = high.diff()
    down = -low.diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=high.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=high.index)
    tr_s = wilder(true_range(high, low, close), n)
    pdi = 100.0 * wilder(plus_dm, n) / tr_s.replace(0.0, np.nan)
    mdi = 100.0 * wilder(minus_dm, n) / tr_s.replace(0.0, np.nan)
    dx = 100.0 * (pdi - mdi).abs() / (pdi + mdi).replace(0.0, np.nan)
    return wilder(dx, n), pdi, mdi


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0):
    """Returns (middle, upper, lower, bandwidth) where bandwidth = (upper-lower)/middle."""
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    upper, lower = mid + k * sd, mid - k * sd
    return mid, upper, lower, (upper - lower) / mid


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff()).fillna(0.0)
    return (direction * volume).cumsum()


def supertrend(high: pd.Series, low: pd.Series, close: pd.Series, n: int = 10, mult: float = 3.0):
    """Classic Supertrend. Returns (line, direction) where direction is +1 (up) / -1 (down)."""
    a = atr(high, low, close, n).to_numpy()
    h, l, c = high.to_numpy(), low.to_numpy(), close.to_numpy()
    mid = (h + l) / 2.0
    basic_up, basic_dn = mid + mult * a, mid - mult * a
    size = len(c)
    final_up = np.full(size, np.nan)
    final_dn = np.full(size, np.nan)
    line = np.full(size, np.nan)
    direction = np.zeros(size)
    start = int(np.argmax(~np.isnan(a))) if np.any(~np.isnan(a)) else size
    for i in range(start, size):
        if i == start:
            final_up[i], final_dn[i] = basic_up[i], basic_dn[i]
            direction[i] = 1.0 if c[i] >= mid[i] else -1.0
        else:
            final_up[i] = basic_up[i] if (basic_up[i] < final_up[i - 1] or c[i - 1] > final_up[i - 1]) else final_up[i - 1]
            final_dn[i] = basic_dn[i] if (basic_dn[i] > final_dn[i - 1] or c[i - 1] < final_dn[i - 1]) else final_dn[i - 1]
            if direction[i - 1] < 0 and c[i] > final_up[i]:
                direction[i] = 1.0
            elif direction[i - 1] > 0 and c[i] < final_dn[i]:
                direction[i] = -1.0
            else:
                direction[i] = direction[i - 1]
        line[i] = final_dn[i] if direction[i] > 0 else final_up[i]
    idx = close.index
    return pd.Series(line, index=idx), pd.Series(direction, index=idx)


def pivot_high_mask(high: pd.Series, left: int = 5, right: int = 5) -> pd.Series:
    """True where the bar's high is the highest of the surrounding left+right bars.

    A pivot at bar i is only *known* at bar i+right; callers must respect that lag.
    """
    win = left + right + 1
    roll_max = high.rolling(win, center=True, min_periods=win).max()
    return (high == roll_max) & roll_max.notna()
