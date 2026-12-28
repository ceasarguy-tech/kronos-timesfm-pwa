"""Market data ingestion for TW & US equities via yfinance with short-term covariate caching."""

from __future__ import annotations

import datetime as dt
import math
import threading
import time
from dataclasses import dataclass
from typing import Any

from app.engine.market_rules import (
    MarketType,
    daily_limit_pct_int,
    parse_symbol_candidates,
    round_to_tick,
)

# Short-lived in-memory cache for benchmark indices (^TWII, SPY, ^VIX) to avoid redundant downloads.
_BENCHMARK_CACHE: dict[str, tuple[float, dict[str, float]]] = {}
_BENCHMARK_LOCK = threading.Lock()
_BENCHMARK_TTL_SEC = 1800  # 30 minutes


@dataclass
class StockDataBundle:
    input_symbol: str
    symbol: str
    display_code: str
    name: str
    market: MarketType
    currency: str
    exchange: str
    as_of: str
    last_close: float
    prev_close: float | None
    change_pct: float | None
    daily_limit_pct: int
    bars: list[dict[str, Any]]
    covariates: dict[str, dict[str, float]]


def _extract_bars_from_df(df: Any, market: MarketType) -> list[dict[str, Any]]:
    """Convert yfinance auto_adjust=True DataFrame into clean chronological OHLCV dicts."""
    if df is None or df.empty:
        return []

    # Flatten MultiIndex columns if yfinance returns (Price, Ticker)
    cols = df.columns
    if hasattr(cols, "nlevels") and cols.nlevels > 1:
        df = df.copy()
        df.columns = [c[0] for c in df.columns]

    bars: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        try:
            o = float(row["Open"])
            h = float(row["High"])
            l = float(row["Low"])
            c = float(row["Close"])
            v = float(row.get("Volume", 0.0) or 0.0)
        except (KeyError, TypeError, ValueError):
            continue

        if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)):
            continue
        if not math.isfinite(v) or v < 0:
            v = 0.0

        date_str = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
        bars.append(
            {
                "date": date_str,
                "open": round(o, 4),
                "high": round(max(h, o, c), 4),
                "low": round(min(l, o, c), 4),
                "close": round(c, 4),
                "volume": float(v),
            }
        )

    # Deduplicate by date keeping latest row
    dedup: dict[str, dict[str, Any]] = {}
    for b in bars:
        dedup[b["date"]] = b
    ordered = [dedup[k] for k in sorted(dedup.keys())]
    if ordered:
        ordered[-1]["close"] = round_to_tick(ordered[-1]["close"], market)
    return ordered


def _fetch_benchmark_close_map(ticker: str) -> dict[str, float]:
    now = time.time()
    with _BENCHMARK_LOCK:
        cached = _BENCHMARK_CACHE.get(ticker)
        if cached and (now - cached[0]) < _BENCHMARK_TTL_SEC:
            return cached[1]

    import yfinance as yf

    out: dict[str, float] = {}
    try:
        df = yf.Ticker(ticker).history(period="2y", interval="1d", auto_adjust=True)
        if df is not None and not df.empty:
            for idx, row in df.iterrows():
                try:
                    c = float(row["Close"])
                except (KeyError, TypeError, ValueError):
                    continue
                if math.isfinite(c) and c > 0:
                    d = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
                    out[d] = c
    except Exception:
        out = {}

    if out:
        with _BENCHMARK_LOCK:
            _BENCHMARK_CACHE[ticker] = (now, out)
    return out


def fetch_stock_bundle(raw_symbol: str, min_bars: int = 60) -> StockDataBundle:
    """Fetch adjusted daily OHLCV and market covariates for a TW or US symbol."""
    market, display_code, candidates = parse_symbol_candidates(raw_symbol)

    import yfinance as yf

    chosen_symbol: str | None = None
    chosen_ticker: Any = None
    chosen_bars: list[dict[str, Any]] = []

    for candidate in candidates:
        try:
            ticker_obj = yf.Ticker(candidate)
            df = ticker_obj.history(period="2y", interval="1d", auto_adjust=True)
            bars = _extract_bars_from_df(df, market)
            if len(bars) >= min_bars:
                chosen_symbol = candidate
                chosen_ticker = ticker_obj
                chosen_bars = bars
                break
            if len(bars) > len(chosen_bars):
                chosen_symbol = candidate
                chosen_ticker = ticker_obj
                chosen_bars = bars
        except Exception:
            continue

    if not chosen_symbol or len(chosen_bars) < min_bars:
        raise ValueError(
            f"找不到足夠的日 K 資料（{raw_symbol}，已嘗試 {', '.join(candidates)}，"
            f"至少需 {min_bars} 個交易日，目前 {len(chosen_bars)} 筆）。請確認代號是否正確。"
        )

    # Best-effort metadata lookup (avoid failing if Yahoo info endpoint is throttled)
    name = display_code
    currency = "TWD" if market == "TW" else "USD"
    exchange = "TWSE/TPEx" if market == "TW" else "US"
    try:
        info = chosen_ticker.fast_info
        if info:
            cur = getattr(info, "currency", None) or (info.get("currency") if isinstance(info, dict) else None)
            exch = getattr(info, "exchange", None) or (info.get("exchange") if isinstance(info, dict) else None)
            if cur:
                currency = str(cur)
            if exch:
                exchange = str(exch)
    except Exception:
        pass

    try:
        full_info = chosen_ticker.info or {}
        short_name = full_info.get("shortName") or full_info.get("longName")
        if short_name:
            name = str(short_name).strip()
        if full_info.get("exchange"):
            exchange = str(full_info["exchange"])
    except Exception:
        pass

    if chosen_symbol.endswith(".TW") and exchange == "TWSE/TPEx":
        exchange = "TWSE"
    elif chosen_symbol.endswith(".TWO") and exchange == "TWSE/TPEx":
        exchange = "TPEx"

    # Fetch market covariates aligned to TW or US market
    cov_tickers = ["^TWII", "^VIX"] if market == "TW" else ["SPY", "^VIX"]
    covariates: dict[str, dict[str, float]] = {}
    for idx_symbol in cov_tickers:
        cmap = _fetch_benchmark_close_map(idx_symbol)
        if cmap:
            covariates[idx_symbol] = cmap

    last_bar = chosen_bars[-1]
    prev_bar = chosen_bars[-2] if len(chosen_bars) >= 2 else None
    last_close = round_to_tick(float(last_bar["close"]), market)
    prev_close = round_to_tick(float(prev_bar["close"]), market) if prev_bar else None
    change_pct = (
        round(((last_close - prev_close) / prev_close) * 100.0, 2)
        if prev_close and prev_close > 0
        else None
    )

    return StockDataBundle(
        input_symbol=raw_symbol.strip(),
        symbol=chosen_symbol,
        display_code=display_code,
        name=name,
        market=market,
        currency=currency,
        exchange=exchange,
        as_of=str(last_bar["date"]),
        last_close=last_close,
        prev_close=prev_close,
        change_pct=change_pct,
        daily_limit_pct=daily_limit_pct_int(market),
        bars=chosen_bars,
        covariates=covariates,
    )


def build_synthetic_bundle(raw_symbol: str) -> StockDataBundle:
    """Deterministic synthetic OHLCV bundle used in unit tests or offline mock mode."""
    market, display_code, candidates = parse_symbol_candidates(raw_symbol)
    symbol = candidates[0]
    base_price = 1020.0 if market == "TW" else 138.5
    seed_val = sum(ord(ch) for ch in display_code)
    bars: list[dict[str, Any]] = []
    cur_date = dt.date(2025, 12, 1)
    price = base_price * (0.9 + (seed_val % 20) * 0.01)

    while len(bars) < 260:
        if cur_date.weekday() < 5:
            drift = 0.0008 + math.sin((len(bars) + seed_val) * 0.14) * 0.011
            open_p = price * (1.0 + math.cos(len(bars) * 0.3) * 0.004)
            close_p = max(1.0, price * (1.0 + drift))
            high_p = max(open_p, close_p) * 1.012
            low_p = min(open_p, close_p) * 0.988
            vol = 18_000_000.0 * (0.8 + 0.4 * abs(math.sin(len(bars) * 0.25)))
            bars.append(
                {
                    "date": cur_date.isoformat(),
                    "open": round_to_tick(open_p, market),
                    "high": round_to_tick(high_p, market),
                    "low": round_to_tick(low_p, market),
                    "close": round_to_tick(close_p, market),
                    "volume": round(vol, 0),
                }
            )
            price = close_p
        cur_date += dt.timedelta(days=1)

    last_close = bars[-1]["close"]
    prev_close = bars[-2]["close"]
    change_pct = round(((last_close - prev_close) / prev_close) * 100.0, 2)
    return StockDataBundle(
        input_symbol=raw_symbol.strip(),
        symbol=symbol,
        display_code=display_code,
        name=f"{display_code} (Demo)" if market == "US" else f"台股 {display_code} (Demo)",
        market=market,
        currency="TWD" if market == "TW" else "USD",
        exchange="TWSE" if market == "TW" else "NASDAQ",
        as_of=bars[-1]["date"],
        last_close=last_close,
        prev_close=prev_close,
        change_pct=change_pct,
        daily_limit_pct=daily_limit_pct_int(market),
        bars=bars,
        covariates={},
    )
