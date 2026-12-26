"""Market-specific rules for Taiwan (TWSE/TPEx) and US (NYSE/NASDAQ) equities.

Handles:
- Symbol normalization and market detection
- Tick-size rounding (TW tiered tick table vs US $0.01 / $0.0001)
- Daily price guardrails (±10% for TW, ±18% hallucination guardrail for US)
- Trading calendar with 2026–2027 official TWSE & NYSE holidays (+ optional live TWSE fetch)
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import ssl
import urllib.request
from typing import Literal

MarketType = Literal["TW", "US"]

TAIPEI_TZ = dt.timezone(dt.timedelta(hours=8))
TW_DAILY_LIMIT_PCT = 0.10
US_DAILY_GUARDRAIL_PCT = 0.18
TWSE_HOLIDAY_URL = (
    "https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?date={year}0101&response=json"
)
USER_AGENT = "Mozilla/5.0 (compatible; KronosTimesFMPWA/1.0)"

# 2026–2027 NYSE / NASDAQ official holidays
BUILTIN_US_HOLIDAYS: set[str] = {
    # 2026
    "2026-01-01",  # New Year's Day
    "2026-01-19",  # MLK Day
    "2026-02-16",  # Presidents' Day
    "2026-04-03",  # Good Friday
    "2026-05-25",  # Memorial Day
    "2026-06-19",  # Juneteenth
    "2026-07-03",  # Independence Day (Observed)
    "2026-09-07",  # Labor Day
    "2026-11-26",  # Thanksgiving Day
    "2026-12-25",  # Christmas Day
    # 2027
    "2027-01-01",  # New Year's Day
    "2027-01-18",  # MLK Day
    "2027-02-15",  # Presidents' Day
    "2027-03-26",  # Good Friday
    "2027-05-31",  # Memorial Day
    "2027-06-18",  # Juneteenth (Observed)
    "2027-07-05",  # Independence Day (Observed)
    "2027-09-06",  # Labor Day
    "2027-11-25",  # Thanksgiving Day
    "2027-12-24",  # Christmas Day (Observed)
}

# 2026–2027 TWSE / TPEx official market holidays (fallback if TWSE API is unreachable)
BUILTIN_TW_HOLIDAYS: set[str] = {
    # 2026
    "2026-01-01",  # 元旦
    "2026-02-12",  # 春節前封關後休市
    "2026-02-13",
    "2026-02-16",  # 除夕
    "2026-02-17",  # 初一
    "2026-02-18",  # 初二
    "2026-02-19",  # 初三
    "2026-02-20",  # 春節補假
    "2026-02-27",  # 和平紀念日補假
    "2026-04-03",  # 兒童節補假
    "2026-04-06",  # 清明節補假
    "2026-05-01",  # 勞動節
    "2026-06-19",  # 端午節
    "2026-09-25",  # 中秋節
    "2026-09-28",  # 教師節
    "2026-10-09",  # 國慶日補假
    "2026-10-26",  # 光復節補假
    "2026-12-25",  # 行憲紀念日
    # 2027
    "2027-01-01",  # 元旦
    "2027-02-04",  # 春節休市
    "2027-02-05",
    "2027-02-08",
    "2027-02-09",
    "2027-02-10",
    "2027-02-11",
    "2027-02-12",
    "2027-03-01",  # 和平紀念日補假
    "2027-04-05",  # 兒童節/清明節
    "2027-04-06",
    "2027-04-30",  # 勞動節補假
    "2027-06-09",  # 端午節
    "2027-09-15",  # 中秋節
    "2027-09-28",  # 教師節
    "2027-10-11",  # 國慶日補假
    "2027-10-25",  # 光復節
    "2027-12-24",  # 行憲紀念日補假
}

_TW_HOLIDAY_CACHE: dict[int, set[str]] = {}
_TW_CODE_RE = re.compile(r"^\d{4,6}[A-Z]{0,2}$")
_TW_SUFFIX_RE = re.compile(r"^([0-9A-Z]{4,8})\.(TW|TWO)$")


def parse_symbol_candidates(raw_symbol: str) -> tuple[MarketType, str, list[str]]:
    """Parse user input into (market, display_code, yfinance_candidates).

    Examples:
        "2330"      -> ("TW", "2330", ["2330.TW", "2330.TWO"])
        "0050"      -> ("TW", "0050", ["0050.TW", "0050.TWO"])
        "8069.TWO"  -> ("TW", "8069", ["8069.TWO"])
        "2330.tw"   -> ("TW", "2330", ["2330.TW"])
        "nvda"      -> ("US", "NVDA", ["NVDA"])
        "BRK.B"     -> ("US", "BRK.B", ["BRK-B", "BRK.B"])
    """
    cleaned = raw_symbol.strip().upper().replace(" ", "")
    if not cleaned:
        raise ValueError("請輸入有效的股票代號（例如 2330、0050、NVDA、AAPL）。")

    # Strip optional leading market prefix like TW:2330 or US:NVDA
    explicit_market: MarketType | None = None
    if ":" in cleaned:
        prefix, rest = cleaned.split(":", 1)
        if prefix in {"TW", "TPE", "TWSE", "TPEX"}:
            explicit_market = "TW"
            cleaned = rest
        elif prefix in {"US", "NYSE", "NASDAQ"}:
            explicit_market = "US"
            cleaned = rest

    m_suffix = _TW_SUFFIX_RE.match(cleaned)
    if m_suffix:
        code, suffix = m_suffix.group(1), m_suffix.group(2)
        return "TW", code, [f"{code}.{suffix}"]

    if explicit_market == "TW" or _TW_CODE_RE.match(cleaned):
        return "TW", cleaned, [f"{cleaned}.TW", f"{cleaned}.TWO"]

    # Validate US ticker characters
    if not re.match(r"^[\^]?[A-Z0-9][A-Z0-9.\-]{0,11}$", cleaned):
        raise ValueError(f"無法辨識的股票代號格式：「{raw_symbol}」")

    if "." in cleaned and not cleaned.startswith("^"):
        yf_dash = cleaned.replace(".", "-")
        return "US", cleaned, [yf_dash, cleaned]

    return "US", cleaned, [cleaned]


def get_tick_size(price: float, market: MarketType) -> float:
    """Return official minimum price tick for TW or US market."""
    if market == "TW":
        if price < 10.0:
            return 0.01
        if price < 50.0:
            return 0.05
        if price < 100.0:
            return 0.1
        if price < 500.0:
            return 0.5
        if price < 1000.0:
            return 1.0
        return 5.0
    return 0.0001 if price < 1.0 else 0.01


def round_to_tick(price: float, market: MarketType) -> float:
    """Round price to market tick precision."""
    if not math.isfinite(price) or price <= 0:
        return 0.01
    step = get_tick_size(price, market)
    rounded = round(price / step) * step
    if market == "US" and rounded < 1.0:
        return round(max(0.0001, rounded), 4)
    return round(max(step, rounded), 2)


def calc_daily_limits(prev_close: float, market: MarketType) -> tuple[float, float]:
    """Compute next-day lower and upper price limits/guardrails."""
    if not math.isfinite(prev_close) or prev_close <= 0.01:
        return 0.01, 0.02

    pct = TW_DAILY_LIMIT_PCT if market == "TW" else US_DAILY_GUARDRAIL_PCT
    raw_down = max(0.01, prev_close * (1.0 - pct))
    raw_up = prev_close * (1.0 + pct)

    if market == "TW":
        # TWSE limits: ceil limit_down to tick, floor limit_up to tick
        step_d = get_tick_size(raw_down, "TW")
        step_u = get_tick_size(raw_up, "TW")
        limit_down = round(math.ceil((raw_down - 1e-9) / step_d) * step_d, 2)
        limit_up = round(math.floor((raw_up + 1e-9) / step_u) * step_u, 2)
    else:
        limit_down = round_to_tick(raw_down, "US")
        limit_up = round_to_tick(raw_up, "US")

    if limit_up < limit_down:
        limit_up = limit_down
    return limit_down, limit_up


def fetch_tw_holidays_for_year(year: int) -> set[str]:
    """Best-effort fetch of official TWSE holiday dates; cached in memory with offline fallback."""
    if year in _TW_HOLIDAY_CACHE:
        return _TW_HOLIDAY_CACHE[year]

    found: set[str] = {d for d in BUILTIN_TW_HOLIDAYS if d.startswith(f"{year}-")}
    try:
        req = urllib.request.Request(
            TWSE_HOLIDAY_URL.format(year=year),
            headers={"User-Agent": USER_AGENT},
        )
        ctx = ssl.create_default_context()
        with urllib.request.urlopen(req, timeout=4, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        for row in payload.get("data") or []:
            if not row:
                continue
            date_str = str(row[0]).strip()
            # TWSE formats ROC date like "115年02月16日" or "2026-02-16"
            m_roc = re.match(r"^(\d{3})年(\d{1,2})月(\d{1,2})日$", date_str)
            if m_roc:
                g_year = int(m_roc.group(1)) + 1911
                g_month = int(m_roc.group(2))
                g_day = int(m_roc.group(3))
                if g_year == year:
                    found.add(f"{g_year:04d}-{g_month:02d}-{g_day:02d}")
            elif re.match(r"^\d{4}-\d{2}-\d{2}$", date_str) and date_str.startswith(f"{year}-"):
                found.add(date_str)
    except Exception:
        pass

    _TW_HOLIDAY_CACHE[year] = found
    return found


def get_market_holidays(market: MarketType, years: list[int]) -> set[str]:
    """Return set of ISO holiday dates for the specified market and years."""
    if market == "US":
        return set(BUILTIN_US_HOLIDAYS)
    holidays: set[str] = set()
    for y in sorted(set(years)):
        holidays.update(fetch_tw_holidays_for_year(y))
    return holidays


def next_trading_dates(last_date: dt.date, count: int, market: MarketType) -> list[dt.date]:
    """Return the next `count` trading dates after `last_date`, excluding weekends and market holidays."""
    holidays = get_market_holidays(market, [last_date.year, last_date.year + 1])
    out: list[dt.date] = []
    cur = last_date + dt.timedelta(days=1)
    while len(out) < count:
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            out.append(cur)
        cur += dt.timedelta(days=1)
    return out


def classify_direction(expected_pct: float) -> Literal["偏多", "偏空", "震盪"]:
    if expected_pct >= 1.0:
        return "偏多"
    if expected_pct <= -1.0:
        return "偏空"
    return "震盪"


def daily_limit_pct_int(market: MarketType) -> int:
    return int(round((TW_DAILY_LIMIT_PCT if market == "TW" else US_DAILY_GUARDRAIL_PCT) * 100))
