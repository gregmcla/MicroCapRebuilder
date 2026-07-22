"""Market indices endpoints."""

from fastapi import APIRouter
from typing import Optional
from datetime import datetime, timedelta
import yfinance as yf
import pandas as pd

router = APIRouter(prefix="/api/market")


def _fetch_index(symbol: str) -> dict:
    """Fetch a single index using yf.Ticker (isolated, no global state)."""
    try:
        ticker = yf.Ticker(symbol)
        hist = ticker.history(period="1mo")
        if hist.empty or len(hist) < 2:
            return {"value": 0.0, "change_pct": 0.0, "sparkline": []}

        closes = hist["Close"].dropna().tolist()
        sparkline = closes[-20:] if len(closes) >= 20 else closes
        current_value = float(closes[-1])
        prev_close = float(closes[-2])
        change_pct = ((current_value - prev_close) / prev_close * 100) if prev_close > 0 else 0.0

        return {
            "value": round(current_value, 2),
            "change_pct": round(change_pct, 2),
            "sparkline": [round(p, 2) for p in sparkline],
        }
    except Exception as e:
        print(f"Error fetching {symbol}: {e}")
        return {"value": 0.0, "change_pct": 0.0, "sparkline": []}


@router.get("/indices")
def get_market_indices():
    """Fetch S&P 500, Russell 2000, VIX with sparkline data."""
    sp500 = _fetch_index("^GSPC")
    russell = _fetch_index("^RUT")
    vix = _fetch_index("^VIX")

    return {
        "sp500": {"name": "S&P 500", **sp500},
        "russell2000": {"name": "Russell 2000", **russell},
        "vix": {"name": "VIX", **vix},
    }


@router.get("/chart/{ticker}")
def get_chart_data(ticker: str, range: str = "1M", interval: Optional[str] = None):
    """Fetch OHLCV data with technical indicators for candlestick charts.

    Args:
        ticker: Stock ticker symbol
        range: Time range (1D, 5D, 1M, 3M, YTD, ALL, 20D)
        interval: Optional interval override (auto-selected if not provided)

    Returns:
        dict: Chart data with OHLCV and technical indicators
    """
    # Map range to yfinance period and interval
    range_map = {
        "1D": ("1d", "5m"),
        "5D": ("5d", "15m"),
        "1M": ("1mo", "1d"),
        "3M": ("3mo", "1d"),
        "YTD": ("ytd", "1d"),
        "ALL": ("max", "1d"),
        "20D": ("1mo", "1d"),  # 20 trading days ≈ 1 month
    }

    period, default_interval = range_map.get(range, ("1mo", "1d"))
    interval = interval or default_interval

    try:
        # Fetch historical data via the cached session (audit 8.8 / CLAUDE.md:
        # OHLCV must go through yf_session.cached_download, never yf.download —
        # for the curl_cffi session, the tiered cache, and CacheLogger). The
        # cache key includes period+interval, so chart ranges don't collide.
        from yf_session import cached_download
        data = cached_download(
            ticker,
            period=period,
            interval=interval,
            progress=False,
        )

        if data.empty:
            return {
                "ticker": ticker,
                "range": range,
                "data": [],
                "indicators": {"rsi": [], "sma_20": [], "sma_50": []}
            }

        # Normalize to simple columns regardless of yfinance version/MultiIndex
        if isinstance(data.columns, pd.MultiIndex):
            # Try to find the ticker in the second level, fallback to first available
            tickers_available = data.columns.get_level_values(1).unique().tolist()
            actual = ticker if ticker in tickers_available else (tickers_available[0] if tickers_available else None)
            if actual:
                data = data.xs(actual, axis=1, level=1)
            else:
                data.columns = data.columns.get_level_values(0)

        def _col_1d(col_name: str) -> list:
            """Extract a column as a guaranteed-1D Python list."""
            if col_name not in data.columns:
                return [0.0] * len(data)
            col = data[col_name]
            if hasattr(col, "squeeze"):
                col = col.squeeze()
            # Handle case where squeeze still returns 2D (DataFrame)
            if isinstance(col, pd.DataFrame):
                col = col.iloc[:, 0]
            return col.tolist()

        df = pd.DataFrame({
            "time": data.index,
            "open": _col_1d("Open"),
            "high": _col_1d("High"),
            "low": _col_1d("Low"),
            "close": _col_1d("Close"),
            "volume": _col_1d("Volume"),
        })

        # Calculate RSI (14-period)
        delta = df["close"].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))

        # Calculate moving averages
        sma_20 = df["close"].rolling(window=20).mean()
        sma_50 = df["close"].rolling(window=50).mean()

        # Convert to JSON-serializable format
        ohlcv_data = []
        for i, row in df.iterrows():
            ohlcv_data.append({
                "time": int(row["time"].timestamp() * 1000),  # milliseconds
                "open": round(float(row["open"]), 2),
                "high": round(float(row["high"]), 2),
                "low": round(float(row["low"]), 2),
                "close": round(float(row["close"]), 2),
                "volume": int(row["volume"]),
            })

        # Convert indicators to lists (handle NaN)
        rsi_list = [round(float(v), 2) if pd.notna(v) else None for v in rsi]
        sma_20_list = [round(float(v), 2) if pd.notna(v) else None for v in sma_20]
        sma_50_list = [round(float(v), 2) if pd.notna(v) else None for v in sma_50]

        return {
            "ticker": ticker,
            "range": range,
            "data": ohlcv_data,
            "indicators": {
                "rsi": rsi_list,
                "sma_20": sma_20_list,
                "sma_50": sma_50_list,
            }
        }

    except Exception as e:
        # Graceful degradation on error
        print(f"ERROR fetching chart data for {ticker} (range={range}): {type(e).__name__}: {e}")
        import traceback
        traceback.print_exc()
        return {
            "ticker": ticker,
            "range": range,
            "data": [],
            "indicators": {"rsi": [], "sma_20": [], "sma_50": []}
        }
