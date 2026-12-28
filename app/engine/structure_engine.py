"""Deterministic I-Ching Six-Line × Gann Space/Time Balance Swing Structure Engine (Phase 1).

Design invariants:
- Purely deterministic, zero GPU overhead, zero look-ahead bias (strictly causal).
- Market-isolated: TW and US equities are evaluated strictly on their own OHLCV series.
- All tunable hyperparameters live in `CONFIG` at the top of this module for Phase 2 backtesting.
"""

from __future__ import annotations

from collections import deque
import datetime as dt
import math
import statistics
from typing import Any

from app.engine.market_rules import MarketType, next_trading_dates, round_to_tick
from app.schemas import (
    ConsensusSummary,
    ModelForecastSummary,
    StructureAnchor,
    StructureBalanceStatus,
    StructureDiagnosis,
    StructureDivergenceAlert,
    StructureGannLevels,
    StructureGannPoint,
    StructureIChingStage,
    StructureUpcomingWindow,
)

# =============================================================================
# Centralized Hyperparameters (for Phase 2 backtesting & sensitivity analysis)
# =============================================================================
ATR_PERIOD = 14
VOL_MA_PERIOD = 20
SWING_LEFT = 3
SWING_RIGHT = 3
ZIGZAG_ATR_MULT = 2.5
SPRING_WINDOW_BARS = 3
SPRING_RECLAIM_BARS = 3
HIGH_VOL_MULT = 1.2
GANN_SLOPE_ALPHA = 0.15
GANN_BEAR_SLOPE_ALPHA = 0.25
GANN_ON_LINE_TOL_PCT = 0.01
RESISTANCE_LOOKBACK = 60
RESISTANCE_BAND_PCT = 0.015
RESISTANCE_MIN_GAP_BARS = 3
GANN_TIME_WINDOWS = [7, 13, 21, 30, 45, 60, 90]
TIME_WINDOW_TOL_DAYS = 1
BOS_RECENT_DAYS = 5
VOL_CONVERGENCE_RATIO = 0.85
EXTENDED_MA_PERIOD = 20
EXTENDED_DIST_PCT = 0.12
LOOKBACK_BARS = 250
DEFAULT_STRUCTURE_WINDOW = 65
SHORT_STRUCTURE_WINDOW = 45
STRUCTURE_WINDOWS = [65, 45]
BEAR_FLIP_DRAWDOWN_PCT = 25.0
GANN_BEAR_MIN_PRICE_RATIO = 0.50
VISIBLE_GANN_HISTORY = 45

CONFIG: dict[str, Any] = {
    "ATR_PERIOD": ATR_PERIOD,
    "VOL_MA_PERIOD": VOL_MA_PERIOD,
    "SWING_LEFT": SWING_LEFT,
    "SWING_RIGHT": SWING_RIGHT,
    "ZIGZAG_ATR_MULT": ZIGZAG_ATR_MULT,
    "SPRING_WINDOW_BARS": SPRING_WINDOW_BARS,
    "SPRING_RECLAIM_BARS": SPRING_RECLAIM_BARS,
    "HIGH_VOL_MULT": HIGH_VOL_MULT,
    "GANN_SLOPE_ALPHA": GANN_SLOPE_ALPHA,
    "GANN_BEAR_SLOPE_ALPHA": GANN_BEAR_SLOPE_ALPHA,
    "GANN_ON_LINE_TOL_PCT": GANN_ON_LINE_TOL_PCT,
    "RESISTANCE_LOOKBACK": RESISTANCE_LOOKBACK,
    "RESISTANCE_BAND_PCT": RESISTANCE_BAND_PCT,
    "RESISTANCE_MIN_GAP_BARS": RESISTANCE_MIN_GAP_BARS,
    "GANN_TIME_WINDOWS": list(GANN_TIME_WINDOWS),
    "TIME_WINDOW_TOL_DAYS": TIME_WINDOW_TOL_DAYS,
    "BOS_RECENT_DAYS": BOS_RECENT_DAYS,
    "VOL_CONVERGENCE_RATIO": VOL_CONVERGENCE_RATIO,
    "EXTENDED_MA_PERIOD": EXTENDED_MA_PERIOD,
    "EXTENDED_DIST_PCT": EXTENDED_DIST_PCT,
    "LOOKBACK_BARS": LOOKBACK_BARS,
    "DEFAULT_STRUCTURE_WINDOW": DEFAULT_STRUCTURE_WINDOW,
    "SHORT_STRUCTURE_WINDOW": SHORT_STRUCTURE_WINDOW,
    "STRUCTURE_WINDOWS": list(STRUCTURE_WINDOWS),
    "BEAR_FLIP_DRAWDOWN_PCT": BEAR_FLIP_DRAWDOWN_PCT,
    "GANN_BEAR_MIN_PRICE_RATIO": GANN_BEAR_MIN_PRICE_RATIO,
    "VISIBLE_GANN_HISTORY": VISIBLE_GANN_HISTORY,
}


def _fmt_price(val: float | None, market: MarketType) -> str:
    if val is None or not math.isfinite(val):
        return "--"
    prefix = "NT$" if market == "TW" else "$"
    return f"{prefix}{val:,.2f}"


def compute_atr(bars: list[dict[str, Any]], period: int = ATR_PERIOD) -> list[float]:
    """Strictly causal 14-day Wilder ATR series."""
    n = len(bars)
    if n == 0:
        return []
    trs: list[float] = []
    for i, b in enumerate(bars):
        h = float(b["high"])
        l = float(b["low"])
        if i == 0:
            tr = max(0.0, h - l)
        else:
            prev_c = float(bars[i - 1]["close"])
            tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)

    atrs: list[float] = []
    for i in range(n):
        if i < period:
            atrs.append(sum(trs[: i + 1]) / (i + 1))
        elif i == period:
            atrs.append(sum(trs[1 : period + 1]) / period)
        else:
            prev_atr = atrs[-1]
            atrs.append(((prev_atr * (period - 1)) + trs[i]) / period)
    return atrs


def compute_sma(values: list[float], period: int) -> list[float]:
    """Strictly causal simple moving average."""
    out: list[float] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= period:
            running -= values[i - period]
            out.append(running / period)
        else:
            out.append(running / (i + 1))
    return out


def compute_valid_vol_ma(values: list[float], period: int = VOL_MA_PERIOD) -> list[float]:
    """Strictly causal volume moving average excluding anomalous volume <= 0 or NaN bars."""
    buf: deque[float] = deque(maxlen=period)
    out: list[float] = []
    for v in values:
        if math.isfinite(v) and v > 0.0:
            buf.append(v)
        out.append(sum(buf) / len(buf) if buf else 0.0)
    return out


def _match_gann_window(days: int, windows: list[int], tol: int) -> int | None:
    for w in windows:
        if abs(days - w) <= tol:
            return w
    return None


def _detect_causal_swings(
    bars: list[dict[str, Any]],
    left: int = SWING_LEFT,
    right: int = SWING_RIGHT,
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    """Return swing highs/lows keyed by their *confirmation bar index* (strictly causal).

    A pivot at index `c` is only known at bar `confirm_idx = c + right`.
    """
    n = len(bars)
    highs_by_confirm: dict[int, list[dict[str, Any]]] = {}
    lows_by_confirm: dict[int, list[dict[str, Any]]] = {}

    for c in range(left, n - right):
        confirm_idx = c + right
        window_h = [float(bars[j]["high"]) for j in range(c - left, c + right + 1)]
        window_l = [float(bars[j]["low"]) for j in range(c - left, c + right + 1)]
        ch = float(bars[c]["high"])
        cl = float(bars[c]["low"])

        if ch >= max(window_h) and ch > min(window_h):
            highs_by_confirm.setdefault(confirm_idx, []).append(
                {"idx": c, "date": str(bars[c]["date"]), "price": ch, "confirm_idx": confirm_idx}
            )
        if cl <= min(window_l) and cl < max(window_l):
            lows_by_confirm.setdefault(confirm_idx, []).append(
                {"idx": c, "date": str(bars[c]["date"]), "price": cl, "confirm_idx": confirm_idx}
            )
    return highs_by_confirm, lows_by_confirm


def _check_spring_and_volume(
    bars: list[dict[str, Any]],
    p0_idx: int,
    bos_idx: int,
    prior_swing_lows: list[dict[str, Any]],
    vol_ma20: list[float],
    cfg: dict[str, Any],
) -> tuple[bool, bool]:
    """Detect Wyckoff Spring around P0 (±3 bars) with reclaim within 3 bars + >1.2x VOL_MA20."""
    win = int(cfg["SPRING_WINDOW_BARS"])
    reclaim_bars = int(cfg["SPRING_RECLAIM_BARS"])
    vol_mult = float(cfg["HIGH_VOL_MULT"])

    # Candidate prior swing lows strictly earlier than P0 - win
    older_lows = [sw for sw in prior_swing_lows if sw["idx"] < p0_idx - win]
    if not older_lows:
        return False, False

    ref_low = older_lows[-1]["price"]
    start_i = max(0, p0_idx - win)
    end_i = min(len(bars) - 1, p0_idx + win)

    spring_detected = False
    reclaim_vol_ok = False

    for i in range(start_i, end_i + 1):
        if float(bars[i]["low"]) < ref_low:
            # Check if close reclaims above ref_low within reclaim_bars
            for r in range(i, min(len(bars), i + reclaim_bars + 1)):
                if float(bars[r]["close"]) > ref_low:
                    spring_detected = True
                    v_ma = vol_ma20[r] if r < len(vol_ma20) else 0.0
                    raw_v = float(bars[r].get("volume", 0.0))
                    if math.isfinite(raw_v) and raw_v > 0 and v_ma > 0 and raw_v > vol_mult * v_ma:
                        reclaim_vol_ok = True
                    break
            if spring_detected:
                break

    bos_v_ma = vol_ma20[bos_idx] if bos_idx < len(vol_ma20) else 0.0
    bos_raw_v = float(bars[bos_idx].get("volume", 0.0))
    bos_vol_ok = (
        math.isfinite(bos_raw_v)
        and bos_raw_v > 0
        and bos_v_ma > 0
        and bos_raw_v > vol_mult * bos_v_ma
    )

    return spring_detected, (reclaim_vol_ok or bos_vol_ok)


def _make_bearish_rebound_anchor(
    bars: list[dict[str, Any]],
    atrs: list[float],
    market: MarketType,
    cfg: dict[str, Any],
    p_high_idx: int,
    last_bearish_break_idx: int = -1,
    global_offset: int = 0,
) -> dict[str, Any]:
    """Construct a bearish_rebound anchor from a given window peak index and subsequent lowest low."""
    n = len(bars)
    latest_close = float(bars[-1]["close"])
    p_high = float(bars[p_high_idx]["high"])
    low_search_start = p_high_idx if p_high_idx < n - 1 else 0
    p_low_idx = min(range(low_search_start, n), key=lambda i: float(bars[i]["low"]))
    p_low = float(bars[p_low_idx]["low"])

    atr_period = int(cfg["ATR_PERIOD"])
    if (global_offset + p_high_idx) >= atr_period - 1:
        peak_atr = float(atrs[p_high_idx])
    else:
        valid_atrs = atrs[atr_period - 1 :] if len(atrs) >= atr_period else atrs
        peak_atr = float(statistics.median(valid_atrs)) if valid_atrs else float(atrs[p_high_idx])

    return {
        "mode": "bearish_rebound",
        "mode_label": "空方結構／反彈觀察模式",
        "p0": round_to_tick(p_low, market),
        "t0_idx": p_low_idx,
        "t0_date": str(bars[p_low_idx]["date"]),
        "atr0": max(peak_atr, 1e-6),
        "bos_idx": None,
        "bos_date": None,
        "bos_price": None,
        "quality": "空方反彈觀察",
        "spring_detected": False,
        "volume_confirmed": False,
        "peak_price": round_to_tick(p_high, market),
        "peak_date": str(bars[p_high_idx]["date"]),
        "peak_idx": p_high_idx,
        "last_bearish_break_idx": last_bearish_break_idx if last_bearish_break_idx >= 0 else None,
        "latest_close": latest_close,
    }


def _find_objective_anchor(
    bars: list[dict[str, Any]],
    atrs: list[float],
    vol_ma20: list[float],
    market: MarketType,
    cfg: dict[str, Any],
    global_offset: int = 0,
) -> dict[str, Any]:
    """Module A: Strictly causal BOS anchor point with Bearish/Rebound fallback."""
    n = len(bars)
    left = int(cfg["SWING_LEFT"])
    right = int(cfg["SWING_RIGHT"])
    k_mult = float(cfg["ZIGZAG_ATR_MULT"])

    highs_by_confirm, lows_by_confirm = _detect_causal_swings(bars, left=left, right=right)

    confirmed_highs: list[dict[str, Any]] = []
    confirmed_lows: list[dict[str, Any]] = []

    valid_bos_list: list[dict[str, Any]] = []
    broken_high_indices: set[int] = set()
    last_bearish_break_idx: int = -1
    last_bearish_peak: dict[str, Any] | None = None

    for t in range(n):
        if t in highs_by_confirm:
            confirmed_highs.extend(highs_by_confirm[t])
        if t in lows_by_confirm:
            confirmed_lows.extend(lows_by_confirm[t])

        low_t = float(bars[t]["low"])
        close_t = float(bars[t]["close"])
        atr_t = max(atrs[t], 1e-6)

        # 1. Invalidate any prior bullish BOS once subsequent low < p0 or close < p0
        for cand in valid_bos_list:
            if not cand["invalidated"] and t > cand["t0_idx"] and (
                low_t < cand["p0_raw"] or close_t < cand["p0_raw"]
            ):
                cand["invalidated"] = True
                peak_seg_start = cand["t0_idx"]
                peak_idx = max(range(peak_seg_start, t + 1), key=lambda i: float(bars[i]["high"]))
                last_bearish_break_idx = t
                last_bearish_peak = {
                    "idx": peak_idx,
                    "date": str(bars[peak_idx]["date"]),
                    "price": float(bars[peak_idx]["high"]),
                }

        # 2. Check bullish BOS against the most recent unbroken confirmed swing high
        unbroken_highs = [h for h in confirmed_highs if h["idx"] not in broken_high_indices]
        if unbroken_highs:
            target_sh = unbroken_highs[-1]
            if close_t > target_sh["price"]:
                broken_high_indices.add(target_sh["idx"])
                seg_start = target_sh["idx"]
                p0_idx = min(range(seg_start, t + 1), key=lambda i: float(bars[i]["low"]))
                p0_price = float(bars[p0_idx]["low"])
                gain = close_t - p0_price
                if gain >= k_mult * atr_t:
                    spring_ok, vol_ok = _check_spring_and_volume(
                        bars, p0_idx, t, confirmed_lows, vol_ma20, cfg
                    )
                    quality = "高權重起錨" if (spring_ok and vol_ok) else "一般起錨"
                    valid_bos_list.append(
                        {
                            "p0_raw": p0_price,
                            "p0": round_to_tick(p0_price, market),
                            "t0_idx": p0_idx,
                            "t0_date": str(bars[p0_idx]["date"]),
                            "atr0": max(atrs[p0_idx], 1e-6),
                            "bos_idx": t,
                            "bos_date": str(bars[t]["date"]),
                            "bos_price": round_to_tick(target_sh["price"], market),
                            "quality": quality,
                            "spring_detected": spring_ok,
                            "volume_confirmed": vol_ok,
                            "invalidated": False,
                        }
                    )

    # Pick the latest (most recent) valid bullish BOS that has NOT been invalidated by low < p0
    surviving_bos = [c for c in valid_bos_list if not c["invalidated"]]
    if surviving_bos:
        chosen = dict(surviving_bos[-1])
        chosen.pop("p0_raw", None)
        chosen.pop("invalidated", None)
        return {
            "mode": "bullish_bos",
            "mode_label": "多頭 BOS 結構",
            **chosen,
            "peak_price": None,
            "peak_date": None,
            "peak_idx": None,
        }

    # Bearish / Rebound Fallback Mode
    if last_bearish_peak is not None:
        p_high_idx = last_bearish_peak["idx"]
    elif confirmed_highs:
        p_high_idx = max(confirmed_highs, key=lambda h: h["price"])["idx"]
    else:
        p_high_idx = max(range(n), key=lambda i: float(bars[i]["high"]))

    return _make_bearish_rebound_anchor(
        bars=bars,
        atrs=atrs,
        market=market,
        cfg=cfg,
        p_high_idx=p_high_idx,
        last_bearish_break_idx=last_bearish_break_idx,
        global_offset=global_offset,
    )


def _count_resistance_tests(
    bars: list[dict[str, Any]],
    resistance_price: float,
    cfg: dict[str, Any],
) -> int:
    """Count distinct entries into the resistance ±1.5% zone over the past 60 trading days."""
    if not bars or resistance_price <= 0:
        return 0
    lookback = int(cfg["RESISTANCE_LOOKBACK"])
    band_pct = float(cfg["RESISTANCE_BAND_PCT"])
    min_gap = int(cfg["RESISTANCE_MIN_GAP_BARS"])

    window = bars[-lookback:]
    lower_bound = resistance_price * (1.0 - band_pct)
    upper_bound = resistance_price * (1.0 + band_pct)

    tests = 0
    last_test_idx = -999
    in_zone = False
    for i, b in enumerate(window):
        h = float(b["high"])
        hit = lower_bound <= h <= upper_bound or h > upper_bound
        if hit:
            if not in_zone and (i - last_test_idx) >= min_gap:
                tests += 1
                last_test_idx = i
            in_zone = True
        else:
            in_zone = False
    return tests


def _compute_balance_status(
    bars: list[dict[str, Any]],
    anchor: dict[str, Any],
    future_dates: list[str],
    cfg: dict[str, Any],
) -> tuple[dict[str, Any], float, int]:
    """Module B (part 2): Time/Price Overbalance & Gann Time Windows."""
    n = len(bars)
    latest_close = float(bars[-1]["close"])
    windows = [int(w) for w in cfg["GANN_TIME_WINDOWS"]]
    tol = int(cfg["TIME_WINDOW_TOL_DAYS"])

    if anchor["mode"] == "bullish_bos":
        t0_idx = int(anchor["t0_idx"])
        # Track completed healthy pullbacks from T0 to today
        run_high = float(bars[t0_idx]["high"])
        run_high_idx = t0_idx
        pb_low = run_high
        in_pullback = False

        completed_d: list[int] = []
        completed_r: list[float] = []

        for t in range(t0_idx + 1, n):
            h = float(bars[t]["high"])
            l = float(bars[t]["low"])
            if h > run_high:
                if in_pullback:
                    pb_days = t - run_high_idx
                    pb_pct = (run_high - pb_low) / max(run_high, 1e-6)
                    if pb_days >= 1 and pb_pct >= 0.01:
                        completed_d.append(pb_days)
                        completed_r.append(pb_pct)
                run_high = h
                run_high_idx = t
                pb_low = l
                in_pullback = False
            else:
                if l < pb_low:
                    pb_low = l
                if (run_high - pb_low) / max(run_high, 1e-6) >= 0.01:
                    in_pullback = True

        p_h = run_high
        t_h_idx = run_high_idx
        d_now = (n - 1) - t_h_idx
        r_now = max(0.0, (p_h - latest_close) / max(p_h, 1e-6))

        d_max = max(completed_d) if completed_d else None
        r_max = max(completed_r) if completed_r else None
        first_leg = len(completed_d) == 0

        time_ob = d_max is not None and d_now > d_max
        price_ob = r_max is not None and r_now > r_max
        days_from_anchor = (n - 1) - t0_idx
        days_from_peak: int | None = None
        peak_window_match: int | None = None
        days_from_trough: int | None = None
        trough_window_match: int | None = None
        dual_window_resonance = False
        matched_win = _match_gann_window(days_from_anchor, windows, tol)
        in_time_window = matched_win is not None
    else:
        # Bearish rebound mode: track both peak->today decline days and trough->today rebound days
        peak_idx = int(anchor["peak_idx"]) if anchor["peak_idx"] is not None else 0
        trough_idx = int(anchor["t0_idx"])
        p_h = float(anchor["peak_price"] or bars[peak_idx]["high"])
        t_h_idx = peak_idx
        days_from_peak = (n - 1) - peak_idx
        days_from_trough = (n - 1) - trough_idx
        d_now = days_from_peak
        r_now = max(0.0, (p_h - latest_close) / max(p_h, 1e-6))
        d_max = None
        r_max = None
        first_leg = False
        time_ob = False
        price_ob = False
        days_from_anchor = days_from_peak

        peak_window_match = _match_gann_window(days_from_peak, windows, tol)
        trough_window_match = _match_gann_window(days_from_trough, windows, tol)
        dual_window_resonance = (
            peak_window_match is not None and trough_window_match is not None
        )
        matched_win = peak_window_match if peak_window_match is not None else trough_window_match
        in_time_window = matched_win is not None

    upcoming: list[StructureUpcomingWindow] = []
    seen_dates: set[str] = set()
    for step_idx, f_date in enumerate(future_dates, start=1):
        check_days = (
            [days_from_peak + step_idx, days_from_trough + step_idx]
            if days_from_peak is not None and days_from_trough is not None
            else [days_from_anchor + step_idx]
        )
        for fut_days in check_days:
            if f_date in seen_dates:
                break
            for w in windows:
                if fut_days == w:
                    upcoming.append(
                        StructureUpcomingWindow(
                            date=f_date,
                            day_offset=step_idx,
                            window_day=w,
                        )
                    )
                    seen_dates.add(f_date)
                    break

    balance = {
        "d_now": d_now,
        "D_max": d_max,
        "r_now": round(r_now * 100.0, 2),
        "R_max": round(r_max * 100.0, 2) if r_max is not None else None,
        "first_leg": first_leg,
        "time_overbalance": time_ob,
        "price_overbalance": price_ob,
        "days_from_anchor": days_from_anchor,
        "in_time_window": in_time_window,
        "matched_window": matched_win,
        "days_from_peak": days_from_peak,
        "peak_window_match": peak_window_match,
        "days_from_trough": days_from_trough,
        "trough_window_match": trough_window_match,
        "dual_window_resonance": dual_window_resonance,
        "upcoming_windows": upcoming,
    }
    return balance, p_h, t_h_idx


def _build_gann_levels(
    bars: list[dict[str, Any]],
    anchor: dict[str, Any],
    p_h: float,
    t_h_idx: int,
    future_dates: list[str],
    market: MarketType,
    cfg: dict[str, Any],
) -> StructureGannLevels:
    """Module B (part 1): Volatility-normalized Gann 1x1 line + space retracement levels."""
    n = len(bars)
    latest_close = float(bars[-1]["close"])
    alpha = float(cfg["GANN_SLOPE_ALPHA"])
    tol_pct = float(cfg["GANN_ON_LINE_TOL_PCT"])
    vis_hist = int(cfg["VISIBLE_GANN_HISTORY"])
    vis_start = max(0, n - vis_hist)

    atr0 = float(anchor["atr0"])
    p0 = float(anchor["p0"])

    series: list[StructureGannPoint] = []

    gann_out_of_range = False
    gann_today: float | None

    if anchor["mode"] == "bullish_bos":
        t0_idx = int(anchor["t0_idx"])
        slope = alpha * atr0

        def gann_val(bar_idx: int) -> float:
            return round_to_tick(max(0.01, p0 + slope * (bar_idx - t0_idx)), market)

        for idx in range(max(vis_start, t0_idx), n):
            series.append(StructureGannPoint(date=str(bars[idx]["date"]), value=gann_val(idx)))
        for step_i, f_date in enumerate(future_dates, start=1):
            series.append(StructureGannPoint(date=f_date, value=gann_val((n - 1) + step_i)))

        gann_today = gann_val(n - 1)
        rel_diff = (latest_close - gann_today) / max(gann_today, 1e-6)
        if abs(rel_diff) <= tol_pct:
            gann_status = "貼線測試"
        elif rel_diff > tol_pct:
            gann_status = "線上強勢"
        else:
            gann_status = "跌破轉弱"

        span = max(0.0, p_h - p0)
        p50 = round_to_tick(p0 + 0.5 * span, market)
        p625 = round_to_tick(p0 + 0.625 * span, market)
        p75 = round_to_tick(p0 + 0.75 * span, market)
        res_price = round_to_tick(p_h, market)
    else:
        peak_idx = int(anchor["peak_idx"]) if anchor["peak_idx"] is not None else 0
        p_high = float(anchor["peak_price"] or bars[peak_idx]["high"])
        bear_alpha = float(cfg.get("GANN_BEAR_SLOPE_ALPHA", GANN_BEAR_SLOPE_ALPHA))
        slope = -bear_alpha * atr0

        window_min_low = min(float(b["low"]) for b in bars)
        min_ratio = float(cfg.get("GANN_BEAR_MIN_PRICE_RATIO", GANN_BEAR_MIN_PRICE_RATIO))
        floor_cutoff = max(0.01, window_min_low * min_ratio)

        def raw_down(bar_idx: int) -> float:
            return p_high + slope * (bar_idx - peak_idx)

        for idx in range(max(vis_start, peak_idx), n):
            rv = raw_down(idx)
            if rv < floor_cutoff:
                break
            series.append(StructureGannPoint(date=str(bars[idx]["date"]), value=round_to_tick(rv, market)))

        for step_i, f_date in enumerate(future_dates, start=1):
            rv = raw_down((n - 1) + step_i)
            if rv < floor_cutoff:
                break
            series.append(StructureGannPoint(date=f_date, value=round_to_tick(rv, market)))

        raw_today = raw_down(n - 1)
        if raw_today < floor_cutoff:
            gann_today = None
            gann_status = "超出區間"
            gann_out_of_range = True
        else:
            gann_today = round_to_tick(raw_today, market)
            rel_diff = (latest_close - gann_today) / max(gann_today, 1e-6)
            if abs(rel_diff) <= tol_pct:
                gann_status = "貼線測試"
            elif rel_diff > tol_pct:
                gann_status = "突破下降線"
            else:
                gann_status = "線下弱勢"

        span = max(0.0, p_high - p0)
        p50 = round_to_tick(p0 + 0.5 * span, market)
        p625 = round_to_tick(p0 + 0.625 * span, market)
        p75 = round_to_tick(p0 + 0.75 * span, market)
        res_price = round_to_tick(p_high, market)

    res_tests = _count_resistance_tests(bars, res_price, cfg)

    return StructureGannLevels(
        gann_1x1_today=gann_today,
        gann_1x1_status=gann_status,
        gann_1x1_out_of_range=gann_out_of_range,
        gann_1x1_slope=round(slope, 4),
        gann_1x1_series=series,
        p50=p50,
        p625=p625,
        p75=p75,
        wave_high=round_to_tick(p_h, market),
        wave_high_date=str(bars[t_h_idx]["date"]),
        anchor_point={"date": str(anchor["t0_date"]), "price": float(anchor["p0"])},
        resistance_price=res_price,
        resistance_tests=res_tests,
        fourth_test_breakout_hint=res_tests >= 4,
    )


def _classify_iching_stage(
    bars: list[dict[str, Any]],
    atrs: list[float],
    vol_ma20: list[float],
    ma20: list[float],
    anchor: dict[str, Any],
    gann: StructureGannLevels,
    balance: dict[str, Any],
    cfg: dict[str, Any],
) -> StructureIChingStage:
    """Module C: Strict-priority I-Ching Qian Hexagram 6-stage state machine."""
    n = len(bars)
    latest_close = float(bars[-1]["close"])
    latest_vol = float(bars[-1].get("volume", 0.0))
    latest_vol_ma = vol_ma20[-1] if vol_ma20 else 0.0
    latest_ma20 = ma20[-1] if ma20 else latest_close
    dist_ma20 = (latest_close - latest_ma20) / max(latest_ma20, 1e-6)

    # Volatility contraction check: recent 5-day avg ATR vs 20-day avg ATR
    recent_atr = sum(atrs[-5:]) / max(1, len(atrs[-5:]))
    base_atr = sum(atrs[-20:]) / max(1, len(atrs[-20:]))
    vol_contracting = base_atr > 0 and (recent_atr / base_atr) <= float(cfg["VOL_CONVERGENCE_RATIO"])

    is_bull = anchor["mode"] == "bullish_bos"
    matched_win = balance["matched_window"]
    major_window_extended = (
        is_bull
        and dist_ma20 >= float(cfg["EXTENDED_DIST_PCT"])
        and bool(balance["in_time_window"])
        and (matched_win is not None and matched_win >= 21)
    )

    # Priority 1: Stage 6 — 上爻・亢龍有悔
    if is_bull and (
        balance["time_overbalance"]
        or balance["price_overbalance"]
        or gann.gann_1x1_status == "跌破轉弱"
        or major_window_extended
    ):
        reasons: list[str] = []
        if balance["time_overbalance"]:
            reasons.append(f"回檔天數 {balance['d_now']} 日已超過前波最大 {balance['D_max']} 日（時間超越平衡）")
        if balance["price_overbalance"]:
            reasons.append(f"回檔幅度 {balance['r_now']:.1f}% 已超過前波最大 {balance['R_max']:.1f}%（空間超越平衡）")
        if gann.gann_1x1_status == "跌破轉弱":
            reasons.append("收盤已跌破江恩 1×1 角度線")
        if major_window_extended:
            reasons.append(f"乖離 20MA 達 {dist_ma20 * 100:.1f}% 且正值第 {matched_win} 日江恩大時間窗")
        return StructureIChingStage(
            stage_id=6,
            name="上爻・亢龍有悔",
            action_hint="防守／分批停利",
            reason="；".join(reasons),
        )

    # Priority 2: Stage 1 — 初爻・潛龍勿用
    if not is_bull or latest_close < gann.p50:
        if not is_bull:
            reason = "目前處於空方結構／反彈觀察模式，尚未觸發有效多頭 BOS 轉強訊號。"
        else:
            reason = "收盤價已落於江恩 50% 平衡位下方，結構偏弱宜先觀望。"
        return StructureIChingStage(
            stage_id=1,
            name="初爻・潛龍勿用",
            action_hint="純觀察・不摸底",
            reason=reason,
        )

    # Priority 3: Stage 2 — 二爻・見龍在田
    bos_idx = anchor.get("bos_idx")
    recent_bos = bos_idx is not None and ((n - 1) - int(bos_idx)) <= int(cfg["BOS_RECENT_DAYS"])
    fourth_test_break = (
        gann.resistance_tests >= 4
        and latest_close >= gann.resistance_price * 0.995
        and latest_vol_ma > 0
        and latest_vol > float(cfg["HIGH_VOL_MULT"]) * latest_vol_ma
        and gann.gann_1x1_status != "跌破轉弱"
    )
    if recent_bos or fourth_test_break:
        if fourth_test_break:
            reason = f"近 60 日第 {gann.resistance_tests} 次測試前高帶量突破並站穩 1×1 線，屬新動能啟動觀察區。"
        else:
            reason = f"近 {cfg['BOS_RECENT_DAYS']} 日內剛完成多頭 BOS 鎖定新起錨點（{anchor['quality']}），須防初期假突破。"
        return StructureIChingStage(
            stage_id=2,
            name="二爻・見龍在田",
            action_hint="防假突破・試單觀察",
            reason=reason,
        )

    # Priority 4: Stage 3 — 三爻・終日乾乾
    if (
        balance["d_now"] >= 1
        and balance["r_now"] >= 1.5
        and not balance["time_overbalance"]
        and not balance["price_overbalance"]
        and (latest_close >= gann.p50 or gann.gann_1x1_status != "跌破轉弱")
    ):
        pb_desc = (
            f"回檔 {balance['d_now']} 日／{balance['r_now']:.1f}%（仍於前波平衡內）"
            if not balance["first_leg"]
            else f"首段推進後健康回測 {balance['d_now']} 日／{balance['r_now']:.1f}%"
        )
        return StructureIChingStage(
            stage_id=3,
            name="三爻・終日乾乾",
            action_hint="健康回測・觀察加碼",
            reason=f"{pb_desc}，且守穩江恩 50% 平衡位與 1×1 角度線支撐。",
        )

    # Priority 5: Stage 4 — 四爻・或躍在淵
    if latest_close >= gann.p50 and vol_contracting and balance["in_time_window"]:
        return StructureIChingStage(
            stage_id=4,
            name="四爻・或躍在淵",
            action_hint="表態前夕・準備抉擇",
            reason=f"維持在 50% 平衡位之上整理、波動率收斂，且正臨第 {matched_win} 日江恩時間窗（±1 日）。",
        )

    # Priority 6: Stage 5 — 五爻・飛龍在天
    return StructureIChingStage(
        stage_id=5,
        name="五爻・飛龍在天",
        action_hint="主升順勢・移動停利抱單",
        reason="站穩江恩 1×1 角度線之上且無時間／空間超越平衡，處於健康多頭推升節奏。",
    )


def _evaluate_divergence_alert(
    latest_close: float,
    anchor: dict[str, Any],
    gann: StructureGannLevels,
    balance: dict[str, Any],
    stage: StructureIChingStage,
    kronos: ModelForecastSummary | None,
    timesfm: ModelForecastSummary | None,
    consensus: ConsensusSummary | None,
    market: MarketType,
    horizon: int,
) -> StructureDivergenceAlert:
    """Module D: Cross-check AI (5/10-day) forecasts against I-Ching × Gann structure."""
    k_ok = kronos is not None and kronos.status == "ok"
    t_ok = timesfm is not None and timesfm.status == "ok"
    k_dir = kronos.direction if k_ok else None
    t_dir = timesfm.direction if t_ok else None
    any_bearish = k_dir == "偏空" or t_dir == "偏空"
    agreement = consensus.agreement if consensus is not None else "無可用預測"

    low_bands = [
        b
        for b in (
            kronos.bandLowEnd if k_ok else None,
            timesfm.bandLowEnd if t_ok else None,
        )
        if b is not None
    ]
    min_band_low = min(low_bands) if low_bands else None
    avg_end = consensus.avgEndClose if consensus is not None else None

    spread_note = ""
    if (
        consensus is not None
        and agreement in ("雙多共振", "雙空共振")
        and consensus.modelSpreadPct is not None
        and consensus.modelSpreadPct >= 10.0
    ):
        spread_note = (
            f" 兩模型雖同向但預期幅度差距達 {consensus.modelSpreadPct:.1f}%，"
            "短線應以較保守區間與結構關鍵位為準。"
        )

    def _with_spread(alert: StructureDivergenceAlert) -> StructureDivergenceAlert:
        if spread_note:
            alert.detail = f"{alert.detail}{spread_note}"
        return alert

    # 1. Stage 6 — 上爻・亢龍有悔: distinguish structural breakdown (Red) vs. overheated extension (Orange)
    if stage.stage_id == 6:
        is_structural_breakdown = (
            bool(balance["time_overbalance"])
            or bool(balance["price_overbalance"])
            or gann.gann_1x1_status == "跌破轉弱"
        )
        if is_structural_breakdown:
            return _with_spread(
                StructureDivergenceAlert(
                    level="red",
                    emoji="🔴",
                    title="紅燈・節奏失衡防守",
                    conclusion="多頭節奏已遭破壞，嚴禁加碼，優先執行分批停利與防守控管。",
                    detail=f"{stage.reason}；無論 AI 未來 {horizon} 日是否仍有反彈預估，皆應先尊重節奏失衡訊號。",
                )
            )
        bearish_consensus = agreement == "雙空共振" or (
            consensus is not None and consensus.consensusDirection == "偏空"
        )
        base_detail = (
            f"{stage.reason}；目前仍維持時間／空間平衡且站於 1×1 線（{_fmt_price(gann.gann_1x1_today, market)}）之上"
        )
        if bearish_consensus:
            detail_text = f"{base_detail}，且雙模型同步偏空吹哨，短線拉回風險升高。"
        else:
            detail_text = f"{base_detail}，建議以 1×1 線作為移動停利參考。"
        return _with_spread(
            StructureDivergenceAlert(
                level="orange",
                emoji="🟠",
                title="橘燈・過熱減碼警戒",
                conclusion="趨勢節奏尚未破壞，但短線乖離過熱且臨近變盤時間窗，嚴禁追高，建議收緊移動停利或分批鎖利。",
                detail=detail_text,
            )
        )

    # 2. Orange Light: Pre-Stage-6 Divergence Whistleblower
    lower_band_breaks_1x1 = (
        min_band_low is not None
        and gann.gann_1x1_today is not None
        and gann.gann_1x1_today > 0
        and min_band_low < gann.gann_1x1_today * 0.985
    )
    deep_downside_tail = (
        min_band_low is not None
        and latest_close > 0
        and ((latest_close - min_band_low) / latest_close) >= 0.06
    )
    if stage.stage_id in (4, 5) and (any_bearish or lower_band_breaks_1x1 or (deep_downside_tail and agreement == "模型分歧")):
        win_note = (
            f"且正臨第 {balance['matched_window']} 日江恩時間窗"
            if balance["in_time_window"]
            else "須留意近期變盤節奏"
        )
        return _with_spread(
            StructureDivergenceAlert(
                level="orange",
                emoji="🟠",
                title="橘燈・準上爻背離吹哨",
                conclusion="結構雖仍偏多，但 AI 機率帶已提前轉弱或下墜，建議收緊移動停利而非追高。",
                detail=f"目前位階為「{stage.name}」，但未來 {horizon} 日模型出現偏空或下緣跌破 1×1 線（{_fmt_price(gann.gann_1x1_today, market)}）訊號，{win_note}。",
            )
        )

    # 3. Yellow Light: Fake-Breakout / Resistance Caution
    bos_price = anchor.get("bos_price")
    breaks_bos = min_band_low is not None and bos_price is not None and min_band_low < float(bos_price) * 0.985
    pressing_p50 = (
        avg_end is not None
        and gann.p50 > 0
        and abs(avg_end - gann.p50) / gann.p50 <= 0.025
    )

    if stage.stage_id in (1, 2):
        if stage.stage_id == 1:
            extra = (
                f"AI 平均目標（{_fmt_price(avg_end, market)}）正逼近 50% 反彈平衡壓力位（{_fmt_price(gann.p50, market)}），"
                if pressing_p50
                else f"反彈關鍵 50% 平衡壓力位在 {_fmt_price(gann.p50, market)}，"
            )
            return _with_spread(
                StructureDivergenceAlert(
                    level="yellow",
                    emoji="🟡",
                    title="黃燈・反彈遇壓警戒",
                    conclusion="目前仍在空方結構／初爻觀察區，勿急於摸底追高，先看能否站上關鍵壓力並完成 BOS。",
                    detail=f"{extra}雙模型共識為「{agreement}」，建議以觀察為主。",
                )
            )
        # Stage 2
        if agreement == "模型分歧" or breaks_bos or pressing_p50 or any_bearish:
            return _with_spread(
                StructureDivergenceAlert(
                    level="yellow",
                    emoji="🟡",
                    title="黃燈・防假突破警戒",
                    conclusion="剛完成二爻突破但 AI 出現分歧或下檔區間回測破位，勿急追，靜待三爻健康回測。",
                    detail=f"雙模型共識「{agreement}」，未來 {horizon} 日下緣探至 {_fmt_price(min_band_low, market)}，建議等量縮回測守穩 1×1 線再評估。",
                )
            )
        return _with_spread(
            StructureDivergenceAlert(
                level="yellow",
                emoji="🟡",
                title="黃燈・初啟防假突破",
                conclusion="二爻剛站上起錨動能且 AI 偏正向，可小額試單觀察，待三爻回測確認真突破。",
                detail=f"起錨品質為「{anchor['quality']}」，防守基準可參考江恩 1×1 線 {_fmt_price(gann.gann_1x1_today, market)}。",
            )
        )

    # 4. Green Light: Trend Resonance
    if (
        stage.stage_id in (3, 5)
        and agreement == "雙多共振"
        and not balance["time_overbalance"]
        and not balance["price_overbalance"]
    ):
        action_word = "回落可偏正向觀察加碼節奏" if stage.stage_id == 3 else "可順勢沿 1×1 線移動停利抱單"
        return _with_spread(
            StructureDivergenceAlert(
                level="green",
                emoji="🟢",
                title="綠燈・順勢共振",
                conclusion=f"處於「{stage.name}」且雙模型偏多共振、時間與空間皆在平衡內，{action_word}。",
                detail=f"Kronos 與 TimesFM 3.0 同步看多（未來 {horizon} 日平均預期 {consensus.avgExpectedPct:+.2f}%），防守參考 1×1 線 {_fmt_price(gann.gann_1x1_today, market)}。",
            )
        )

    # Fallback Yellow for Stage 3/4/5 with neutral/divergent AI
    return _with_spread(
        StructureDivergenceAlert(
            level="yellow",
            emoji="🟡",
            title="黃燈・震盪節奏觀察",
            conclusion=f"結構位於「{stage.name}」，但 AI 未來 {horizon} 日呈現「{agreement}」，建議沿支撐區間耐心觀察。",
            detail=f"關鍵觀察江恩 50% 平衡位 {_fmt_price(gann.p50, market)} 與 1×1 角度線 {_fmt_price(gann.gann_1x1_today, market)} 是否守穩。",
        )
    )


def _diagnose_on_window(
    full_bars: list[dict[str, Any]],
    full_atrs: list[float],
    full_vol_ma20: list[float],
    full_ma20: list[float],
    full_closes: list[float],
    target_window: int,
    market: MarketType,
    horizon: int,
    kronos: ModelForecastSummary | None,
    timesfm: ModelForecastSummary | None,
    consensus: ConsensusSummary | None,
    future_dates: list[str],
    cfg: dict[str, Any],
) -> StructureDiagnosis:
    """Evaluate I-Ching × Gann structure strictly within the trailing `target_window` bars using pre-warmed indicators."""
    total_len = len(full_bars)
    win_len = min(total_len, max(10, target_window))
    global_offset = total_len - win_len

    use_bars = full_bars[global_offset:]
    atrs = full_atrs[global_offset:]
    vol_ma20 = full_vol_ma20[global_offset:]
    ma20 = full_ma20[global_offset:]
    closes = full_closes[global_offset:]

    anchor_raw = _find_objective_anchor(use_bars, atrs, vol_ma20, market, cfg, global_offset=global_offset)
    balance_raw, p_h, t_h_idx = _compute_balance_status(use_bars, anchor_raw, future_dates, cfg)

    # Forced bearish flip: if a bullish BOS has suffered deep drawdown (>= BEAR_FLIP_DRAWDOWN_PCT)
    # AND latest close is already below P50, invalidate the bullish anchor and switch to bearish_rebound.
    bear_flip_pct = float(cfg.get("BEAR_FLIP_DRAWDOWN_PCT", BEAR_FLIP_DRAWDOWN_PCT))
    if anchor_raw["mode"] == "bullish_bos":
        p0_val = float(anchor_raw["p0"])
        p50_check = p0_val + 0.5 * max(0.0, p_h - p0_val)
        if closes[-1] < p50_check and float(balance_raw["r_now"]) >= bear_flip_pct:
            win_peak_idx = max(range(win_len), key=lambda i: float(use_bars[i]["high"]))
            anchor_raw = _make_bearish_rebound_anchor(
                bars=use_bars,
                atrs=atrs,
                market=market,
                cfg=cfg,
                p_high_idx=win_peak_idx,
                global_offset=global_offset,
            )
            balance_raw, p_h, t_h_idx = _compute_balance_status(use_bars, anchor_raw, future_dates, cfg)

    gann_levels = _build_gann_levels(use_bars, anchor_raw, p_h, t_h_idx, future_dates, market, cfg)
    stage = _classify_iching_stage(use_bars, atrs, vol_ma20, ma20, anchor_raw, gann_levels, balance_raw, cfg)
    alert = _evaluate_divergence_alert(
        latest_close=closes[-1],
        anchor=anchor_raw,
        gann=gann_levels,
        balance=balance_raw,
        stage=stage,
        kronos=kronos,
        timesfm=timesfm,
        consensus=consensus,
        market=market,
        horizon=horizon,
    )

    data_note: str | None = None
    data_sufficiency = "full"
    if win_len < target_window:
        data_sufficiency = "partial"
        data_note = f"可用歷史資料共 {win_len} 個交易日（少於標準 {target_window} 日視窗），已依現有區間完成防呆計算。"

    anchor_model = StructureAnchor(
        mode=anchor_raw["mode"],
        mode_label=anchor_raw["mode_label"],
        p0=anchor_raw["p0"],
        t0_date=anchor_raw["t0_date"],
        atr0=round(float(anchor_raw["atr0"]), 4),
        bos_date=anchor_raw.get("bos_date"),
        bos_price=anchor_raw.get("bos_price"),
        anchor_quality=anchor_raw["quality"],
        spring_detected=bool(anchor_raw["spring_detected"]),
        volume_confirmed=bool(anchor_raw["volume_confirmed"]),
        peak_price=anchor_raw.get("peak_price"),
        peak_date=anchor_raw.get("peak_date"),
    )

    balance_model = StructureBalanceStatus(**balance_raw)

    # Concise enhanced summary text for UI & Gemini context
    if anchor_model.mode == "bearish_rebound":
        peak_tag = (
            f"（近 {balance_model.peak_window_match} 日窗）"
            if balance_model.peak_window_match is not None
            else ""
        )
        trough_tag = (
            f"（近 {balance_model.trough_window_match} 日窗）"
            if balance_model.trough_window_match is not None
            else ""
        )
        res_tag = "【雙重時間窗共振】" if balance_model.dual_window_resonance else ""
        rhythm_txt = (
            f"空方反彈觀察中：自高點下跌 {balance_model.days_from_peak} 日{peak_tag}／"
            f"低點反彈 {balance_model.days_from_trough} 日{trough_tag}{res_tag}，"
            f"距高點仍回落 {balance_model.r_now:.1f}%"
        )
        p50_label = "反彈 50% 壓力位"
    else:
        time_txt = (
            f"回檔 {balance_model.d_now} / {balance_model.D_max} 日（{'超越平衡' if balance_model.time_overbalance else '平衡內'}）"
            if balance_model.D_max is not None
            else f"距高點 {balance_model.d_now} 日（首段推進中）"
        )
        price_txt = (
            f"幅度 {balance_model.r_now:.1f}% / {balance_model.R_max:.1f}%（{'超越平衡' if balance_model.price_overbalance else '平衡內'}）"
            if balance_model.R_max is not None
            else f"距高點回落 {balance_model.r_now:.1f}%"
        )
        rhythm_txt = f"{time_txt}、{price_txt}"
        p50_label = "江恩 50% 平衡位"

    gann_1x1_desc = (
        "1×1 角度線 超出區間（急殺失真）"
        if gann_levels.gann_1x1_out_of_range or gann_levels.gann_1x1_today is None
        else f"1×1 角度線 {_fmt_price(gann_levels.gann_1x1_today, market)}（{gann_levels.gann_1x1_status}）"
    )

    enhanced_summary = (
        f"【{target_window} 日視窗】結構位階為「{stage.name}」（{stage.action_hint}），"
        f"{p50_label} {_fmt_price(gann_levels.p50, market)}、{gann_1x1_desc}；"
        f"節奏評估：{rhythm_txt}。"
        f"交叉警示：{alert.emoji} {alert.title}——{alert.conclusion}"
    )

    return StructureDiagnosis(
        window_bars=target_window,
        bars_analyzed=win_len,
        data_sufficiency=data_sufficiency,
        data_note=data_note,
        atr14=round(float(atrs[-1]), 4),
        vol_ma20=round(float(vol_ma20[-1]), 2),
        anchor=anchor_model,
        gann_levels=gann_levels,
        balance_status=balance_model,
        iching_stage=stage,
        divergence_alert=alert,
        enhanced_summary=enhanced_summary,
    )


def _prepare_warmup_context(
    bars: list[dict[str, Any]],
    market: MarketType,
    horizon: int,
    kronos: ModelForecastSummary | None,
    timesfm: ModelForecastSummary | None,
    future_dates: list[str] | None,
    cfg: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[float], list[float], list[float], list[float], list[str]]:
    """Warm up ATR_14, valid VOL_MA20, and MA20 across up to 250 bars of single-market history."""
    warmup_limit = int(cfg["LOOKBACK_BARS"])
    full_bars = bars[-warmup_limit:] if len(bars) > warmup_limit else list(bars)
    if len(full_bars) < 10:
        raise ValueError("結構診斷至少需要 10 根有效日 K。")

    if future_dates is None:
        if kronos and kronos.status == "ok" and kronos.days:
            future_dates = [d.date for d in kronos.days]
        elif timesfm and timesfm.status == "ok" and timesfm.days:
            future_dates = [d.date for d in timesfm.days]
        else:
            last_dt = dt.date.fromisoformat(str(full_bars[-1]["date"]))
            future_dates = [d.isoformat() for d in next_trading_dates(last_dt, horizon, market)]

    full_atrs = compute_atr(full_bars, period=int(cfg["ATR_PERIOD"]))
    full_vols = [float(b.get("volume", 0.0)) for b in full_bars]
    full_closes = [float(b["close"]) for b in full_bars]
    full_vol_ma20 = compute_valid_vol_ma(full_vols, int(cfg["VOL_MA_PERIOD"]))
    full_ma20 = compute_sma(full_closes, int(cfg["EXTENDED_MA_PERIOD"]))
    return full_bars, full_atrs, full_vol_ma20, full_ma20, full_closes, future_dates


def diagnose_structure(
    bars: list[dict[str, Any]],
    market: MarketType,
    horizon: int = 5,
    kronos: ModelForecastSummary | None = None,
    timesfm: ModelForecastSummary | None = None,
    consensus: ConsensusSummary | None = None,
    future_dates: list[str] | None = None,
    config_override: dict[str, Any] | None = None,
    lookback_bars: int | None = None,
) -> StructureDiagnosis:
    """Run I-Ching Six-Line × Gann diagnosis for a single structure window (default: 65 trading days)
    using up to 250 bars of indicator warmup."""
    cfg = dict(CONFIG)
    if config_override:
        cfg.update(config_override)

    full_bars, full_atrs, full_vol_ma20, full_ma20, full_closes, resolved_future = _prepare_warmup_context(
        bars=bars,
        market=market,
        horizon=horizon,
        kronos=kronos,
        timesfm=timesfm,
        future_dates=future_dates,
        cfg=cfg,
    )
    target_window = int(lookback_bars) if lookback_bars is not None else int(cfg["DEFAULT_STRUCTURE_WINDOW"])
    return _diagnose_on_window(
        full_bars=full_bars,
        full_atrs=full_atrs,
        full_vol_ma20=full_vol_ma20,
        full_ma20=full_ma20,
        full_closes=full_closes,
        target_window=target_window,
        market=market,
        horizon=horizon,
        kronos=kronos,
        timesfm=timesfm,
        consensus=consensus,
        future_dates=resolved_future,
        cfg=cfg,
    )


def diagnose_structure_windows(
    bars: list[dict[str, Any]],
    market: MarketType,
    horizon: int = 5,
    kronos: ModelForecastSummary | None = None,
    timesfm: ModelForecastSummary | None = None,
    consensus: ConsensusSummary | None = None,
    future_dates: list[str] | None = None,
    config_override: dict[str, Any] | None = None,
    windows: list[int] | None = None,
) -> dict[str, StructureDiagnosis]:
    """Compute structure diagnoses across multiple windows (default: 65-day quarterly & 45-day short swing)
    in a single pass sharing the 250-bar indicator warmup."""
    cfg = dict(CONFIG)
    if config_override:
        cfg.update(config_override)

    full_bars, full_atrs, full_vol_ma20, full_ma20, full_closes, resolved_future = _prepare_warmup_context(
        bars=bars,
        market=market,
        horizon=horizon,
        kronos=kronos,
        timesfm=timesfm,
        future_dates=future_dates,
        cfg=cfg,
    )
    target_windows = windows if windows is not None else [int(w) for w in cfg["STRUCTURE_WINDOWS"]]
    results: dict[str, StructureDiagnosis] = {}
    for w in target_windows:
        results[str(int(w))] = _diagnose_on_window(
            full_bars=full_bars,
            full_atrs=full_atrs,
            full_vol_ma20=full_vol_ma20,
            full_ma20=full_ma20,
            full_closes=full_closes,
            target_window=int(w),
            market=market,
            horizon=horizon,
            kronos=kronos,
            timesfm=timesfm,
            consensus=consensus,
            future_dates=resolved_future,
            cfg=cfg,
        )
    return results
