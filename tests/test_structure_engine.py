"""Unit tests for the deterministic I-Ching Six-Line x Gann structure diagnosis engine."""

from __future__ import annotations

import datetime as dt

from app.engine.structure_engine import CONFIG, diagnose_structure
from app.schemas import ConsensusSummary, ModelForecastSummary


def _make_bars_from_closes(
    closes: list[float],
    volumes: list[float] | None = None,
    start_date: dt.date = dt.date(2025, 1, 2),
) -> list[dict[str, float | str]]:
    bars: list[dict[str, float | str]] = []
    cur = start_date
    for i, c in enumerate(closes):
        while cur.weekday() >= 5:
            cur += dt.timedelta(days=1)
        prev = closes[i - 1] if i > 0 else c
        o = (prev + c) / 2.0
        h = max(o, c) * 1.008
        l = min(o, c) * 0.992
        vol = volumes[i] if volumes is not None else 1_000_000.0
        bars.append(
            {
                "date": cur.isoformat(),
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(l, 2),
                "close": round(c, 2),
                "volume": float(vol),
            }
        )
        cur += dt.timedelta(days=1)
    return bars


def _bullish_ai(base_close: float) -> tuple[ModelForecastSummary, ModelForecastSummary, ConsensusSummary]:
    k = ModelForecastSummary(
        status="ok",
        model="kronos",
        asOf="2026-12-24",
        baseClose=base_close,
        endClose=round(base_close * 1.04, 2),
        expectedPct=4.0,
        direction="偏多",
        bandLowEnd=round(base_close * 0.99, 2),
        bandHighEnd=round(base_close * 1.07, 2),
        days=[],
    )
    t = ModelForecastSummary(
        status="ok",
        model="timesfm",
        asOf="2026-12-24",
        baseClose=base_close,
        endClose=round(base_close * 1.03, 2),
        expectedPct=3.0,
        direction="偏多",
        bandLowEnd=round(base_close * 0.985, 2),
        bandHighEnd=round(base_close * 1.06, 2),
        days=[],
    )
    c = ConsensusSummary(
        agreement="雙多共振",
        consensusDirection="偏多",
        avgEndClose=round(base_close * 1.035, 2),
        avgExpectedPct=3.5,
        modelSpreadPct=1.0,
        overlapBandLow=round(base_close * 0.99, 2),
        overlapBandHigh=round(base_close * 1.06, 2),
        combinedRangeLow=round(base_close * 0.985, 2),
        combinedRangeHigh=round(base_close * 1.07, 2),
        confidenceLabel="高共識",
    )
    return k, t, c


def test_case_a_healthy_bullish_pullback_within_balance():
    """(a) Standard bullish uptrend with healthy pullback inside time & price balance -> Stage 3 & Green alert."""
    closes: list[float] = []
    # 1. Base & initial swing high around 106, then pullback to 96
    closes += [100.0 + i * 0.15 for i in range(25)]
    closes += [104.5, 105.5, 106.0, 104.5, 102.0, 99.5, 97.5, 96.0, 97.0, 98.5]
    # 2. Bullish BOS breakout above 106 -> steady rally to 116
    closes += [101.0, 104.0, 107.0, 109.0, 111.0, 112.5, 114.0, 115.0, 116.0]
    # 3. Completed healthy pullback #1 (3.0%, < 2.5*ATR): 5 trading days (116 -> 113 -> 117), then rally to 124
    closes += [115.0, 114.0, 113.5, 113.0, 114.5, 117.0, 119.0, 121.0, 122.5, 124.0]
    # 4. Ongoing healthy pullback #2: only 2 days, ~2.0% drop (124 -> 121.5)
    closes += [122.8, 121.5]

    bars = _make_bars_from_closes(closes)
    k, t, c = _bullish_ai(bars[-1]["close"])
    diag = diagnose_structure(bars, market="TW", horizon=5, kronos=k, timesfm=t, consensus=c)

    assert diag.anchor.mode == "bullish_bos"
    assert diag.balance_status.time_overbalance is False
    assert diag.balance_status.price_overbalance is False
    assert diag.balance_status.D_max is not None and diag.balance_status.d_now <= diag.balance_status.D_max
    assert diag.iching_stage.stage_id in (3, 5)
    assert diag.divergence_alert.level == "green"
    assert len(diag.gann_levels.gann_1x1_series) >= 5


def test_case_b_time_overbalance_triggers_stage_6_red_alert():
    """(b) Ongoing pullback duration exceeds prior max pullback D_max -> time_overbalance=True, Stage 6, Red alert."""
    closes: list[float] = []
    # Initial swing high at 105, pullback to 95
    closes += [100.0] * 15
    closes += [102.0, 104.0, 106.0, 104.0, 101.0, 97.0, 95.0, 97.0]
    # Strong BOS rally to 130
    closes += [102.0, 108.0, 114.0, 120.0, 125.0, 130.0]
    # Short completed pullback #1: 3 days (130 -> 126 -> 133 -> 145)
    closes += [127.0, 126.0, 132.0, 137.0, 141.0, 145.0]
    # Long ongoing pullback #2: 9 trading days without new high (> D_max=3)
    closes += [143.0, 142.0, 141.5, 141.0, 140.5, 141.0, 140.0, 139.5, 139.0]

    bars = _make_bars_from_closes(closes)
    k, t, c = _bullish_ai(bars[-1]["close"])
    diag = diagnose_structure(bars, market="US", horizon=5, kronos=k, timesfm=t, consensus=c)

    assert diag.anchor.mode == "bullish_bos"
    assert diag.balance_status.D_max is not None
    assert diag.balance_status.d_now > diag.balance_status.D_max
    assert diag.balance_status.time_overbalance is True
    assert diag.iching_stage.stage_id == 6
    assert "上爻" in diag.iching_stage.name
    assert diag.divergence_alert.level == "red"
    assert diag.divergence_alert.emoji == "🔴"
    assert diag.divergence_alert.title == "紅燈・節奏失衡防守"
    assert diag.divergence_alert.conclusion == "多頭節奏已遭破壞，嚴禁加碼，優先執行分批停利與防守控管。"


def test_case_c_bearish_rebound_without_bullish_bos():
    """(c) Prolonged downtrend + rebound approaching 50% resistance without bullish BOS -> bearish_rebound & Stage 1."""
    closes: list[float] = []
    # Peak at 200, steady downtrend to 100
    closes += [190.0, 195.0, 200.0, 196.0, 190.0]
    closes += [200.0 - i * 2.5 for i in range(1, 41)]  # down to 100.0
    # Rebound from 100 toward 50% balance (~146), still well below peak and no bullish BOS
    closes += [102.0, 105.0, 109.0, 114.0, 120.0, 126.0, 132.0, 138.0, 144.0, 147.0]

    bars = _make_bars_from_closes(closes)
    k, t, c = _bullish_ai(bars[-1]["close"])
    diag = diagnose_structure(bars, market="TW", horizon=5, kronos=k, timesfm=t, consensus=c)

    assert diag.anchor.mode == "bearish_rebound"
    assert diag.anchor.peak_price is not None and diag.anchor.peak_price >= 195.0
    assert diag.gann_levels.p50 > diag.anchor.p0
    assert diag.gann_levels.p50 < diag.anchor.peak_price
    assert diag.iching_stage.stage_id == 1
    assert "初爻" in diag.iching_stage.name
    assert diag.divergence_alert.level == "yellow"


def test_case_d_short_history_ipo_guardrail():
    """(d) Newly listed stock with < 250 bars (e.g., 45 bars) degrades gracefully without crashing."""
    closes = [50.0 + i * 0.4 + (1.5 if i % 6 == 0 else -0.5) for i in range(45)]
    bars = _make_bars_from_closes(closes)

    diag = diagnose_structure(bars, market="TW", horizon=10)

    assert diag.bars_analyzed == 45
    assert diag.data_sufficiency == "partial"
    assert diag.data_note is not None and "45" in diag.data_note
    assert 1 <= diag.iching_stage.stage_id <= 6
    assert diag.gann_levels.p50 > 0
    assert CONFIG["ATR_PERIOD"] == 14
    assert CONFIG["ZIGZAG_ATR_MULT"] == 2.5
    assert CONFIG["GANN_SLOPE_ALPHA"] == 0.15
    assert CONFIG["GANN_BEAR_SLOPE_ALPHA"] == 0.25
    assert CONFIG["GANN_TIME_WINDOWS"] == [7, 13, 21, 30, 45, 60, 90]


def test_case_e_bearish_rebound_dual_days_windows_and_peak_atr():
    """(e) bearish_rebound outputs days_from_peak & days_from_trough, dual window resonance, and uses peak_date ATR_14."""
    from app.engine.structure_engine import compute_atr

    # 20 calm bars at 200 -> peak at index 20 (plenty of >=14 bars for peak ATR_14),
    # then 22 bars falling steadily with escalating panic volatility to trough at index 42,
    # then 7 bars rebounding -> index 49 (days_from_peak = 29 -> hits 30±1; days_from_trough = 7 -> hits 7±1)
    closes: list[float] = []
    # 0..19: calm range near 196..199
    for i in range(20):
        closes.append(196.0 + (i % 4) * 0.5)
    # 20: clear peak at 205
    closes.append(205.0)
    # 21..42: 22-bar decline from 202 down to 120 (index 42 = trough)
    for i in range(1, 23):
        closes.append(round(205.0 - i * (85.0 / 22.0), 2))
    # 43..49: 7-bar rebound from 120 up to 145
    for i in range(1, 8):
        closes.append(round(120.0 + i * 3.5, 2))

    bars = _make_bars_from_closes(closes)
    # Inflate intraday range around the trough (bars 38..44) so trough ATR >> peak ATR
    for idx in range(38, 45):
        bars[idx]["high"] = round(float(bars[idx]["close"]) * 1.09, 2)
        bars[idx]["low"] = round(float(bars[idx]["close"]) * 0.91, 2)

    atrs = compute_atr(bars, period=CONFIG["ATR_PERIOD"])
    expected_peak_atr = atrs[20]
    trough_atr = atrs[42]
    assert trough_atr > expected_peak_atr * 1.5

    diag = diagnose_structure(bars, market="TW", horizon=5)
    assert diag.anchor.mode == "bearish_rebound"
    assert diag.balance_status.days_from_peak == 29
    assert diag.balance_status.peak_window_match == 30
    assert diag.balance_status.days_from_trough == 7
    assert diag.balance_status.trough_window_match == 7
    assert diag.balance_status.dual_window_resonance is True
    assert "空方反彈觀察中" in diag.enhanced_summary
    assert "首段推進中" not in diag.enhanced_summary
    assert "雙重時間窗共振" in diag.enhanced_summary

    # Descending 1x1 line must use peak_date ATR_14 rather than panic trough ATR
    assert abs(diag.anchor.atr0 - expected_peak_atr) < 1e-3
    assert diag.gann_levels.gann_1x1_slope < 0
    expected_slope = -CONFIG["GANN_BEAR_SLOPE_ALPHA"] * expected_peak_atr
    assert abs(diag.gann_levels.gann_1x1_slope - expected_slope) < 1e-3


def test_case_f_vol_ma20_excludes_zero_and_nan_volume_days():
    """(f) Inserting volume == 0 or NaN anomaly bars must not drag down VOL_MA20."""
    from app.engine.structure_engine import compute_valid_vol_ma

    closes = [100.0 + i * 0.2 for i in range(40)]
    vols = [2_000_000.0] * 40
    # Inject zero-volume holiday/data-glitch bars & NaN inside the final 20 bars
    vols[25] = 0.0
    vols[30] = 0.0
    vols[35] = float("nan")
    vols[38] = 0.0

    vol_ma = compute_valid_vol_ma(vols, period=20)
    assert vol_ma[-1] == 2_000_000.0

    bars = _make_bars_from_closes(closes, volumes=vols)
    diag = diagnose_structure(bars, market="TW", horizon=5)
    assert diag.vol_ma20 == 2_000_000.0


def test_case_g_old_bos_invalidated_and_switches_to_new_bos_avgo_scenario():
    """(g) AVGO-like scenario: old March BOS low breached by Nov dip, then new base + volume BOS -> switches to new anchor & sane 1x1."""
    closes: list[float] = []
    # 1. Early base & swing high ~320, dip to ~290 (March low), then BOS rally to ~410
    closes += [305.0 + (i % 5) for i in range(15)]
    closes += [315.0, 320.0, 322.0, 316.0, 308.0, 298.0, 290.0, 294.0, 304.0, 315.0, 326.0]
    closes += [335.0 + i * 2.5 for i in range(30)]  # rally to ~407.5
    # 2. Deep correction breaking below old March low 290 down to 277.5 (Nov 25)
    closes += [405.0 - i * 4.2 for i in range(31)]  # down to ~279.0
    closes += [277.5, 282.0, 292.0, 304.0, 316.0, 322.0, 318.0, 312.0, 308.0, 315.0]
    # 3. New BOS breakout above secondary swing high ~322 with strong rally to ~398
    closes += [328.0, 342.0, 356.0, 370.0, 384.0, 392.0, 398.0]

    vols = [20_000_000.0] * len(closes)
    # Volume surge on new BOS breakout bar
    vols[-7] = 45_000_000.0

    bars = _make_bars_from_closes(closes, volumes=vols)
    k = ModelForecastSummary(
        status="ok",
        model="kronos",
        asOf=str(bars[-1]["date"]),
        baseClose=398.0,
        endClose=456.0,
        expectedPct=14.57,
        direction="偏多",
        bandLowEnd=410.0,
        bandHighEnd=485.0,
        days=[],
    )
    t = ModelForecastSummary(
        status="ok",
        model="timesfm",
        asOf=str(bars[-1]["date"]),
        baseClose=398.0,
        endClose=408.0,
        expectedPct=2.51,
        direction="偏多",
        bandLowEnd=385.0,
        bandHighEnd=432.0,
        days=[],
    )
    c = ConsensusSummary(
        agreement="雙多共振",
        consensusDirection="偏多",
        avgEndClose=432.0,
        avgExpectedPct=8.54,
        modelSpreadPct=12.06,
        overlapBandLow=410.0,
        overlapBandHigh=432.0,
        combinedRangeLow=385.0,
        combinedRangeHigh=485.0,
        confidenceLabel="高分歧／高波動",
    )

    diag = diagnose_structure(bars, market="US", horizon=10, kronos=k, timesfm=t, consensus=c)

    # Old March anchor (~290) was breached by 277.5 and invalidated; must switch to newer BOS anchor
    assert diag.anchor.mode == "bullish_bos"
    assert diag.anchor.t0_date > str(bars[30]["date"])
    # Gann 1x1 line at today must stay in a reasonable price range (not blown up to 2x-3x stock price)
    assert 250.0 <= diag.gann_levels.gann_1x1_today <= 460.0
    # Same-direction high spread (>= 10%) reminder must appear in divergence_alert.detail
    assert "預期幅度差距達 12.1%" in diag.divergence_alert.detail


def test_case_h_stage_6_overheated_returns_orange_not_red():
    """(h) Stage 6 triggered only by 20MA overextension + major Gann time window (within balance & above 1x1) -> Orange alert."""
    closes: list[float] = []
    # 1. Calm base & swing high at 106, pullback to trough 96 (t0_idx = 22)
    closes += [100.0] * 15  # 0..14
    closes += [102.0, 104.0, 106.0, 104.0, 101.0, 98.5, 97.0, 96.0]  # 15..22 (t0_idx = 22)
    # 2. 21 trading days from t0_idx=22 -> final index = 43 (days_from_anchor = 21, hits 21-day Gann window)
    # Gentle BOS above 106 then sharp surge in final bars so close is >15% above 20MA while well above 1x1 & at new high
    closes += [
        98.0, 101.0, 104.0, 107.5, 109.0, 110.0, 111.0,  # 23..29
        112.0, 113.0, 114.0, 115.0, 116.0, 117.0, 118.0,  # 30..36
        120.0, 123.0, 127.0, 132.0, 138.0, 145.0, 152.0,  # 37..43 (21 bars after index 22)
    ]

    bars = _make_bars_from_closes(closes)

    # Bearish dual-model consensus (AVGO-like overheated + AI bearish whistle)
    k_bear = ModelForecastSummary(
        status="ok",
        model="kronos",
        asOf=str(bars[-1]["date"]),
        baseClose=152.0,
        endClose=144.0,
        expectedPct=-5.26,
        direction="偏空",
        bandLowEnd=138.0,
        bandHighEnd=150.0,
        days=[],
    )
    t_bear = ModelForecastSummary(
        status="ok",
        model="timesfm",
        asOf=str(bars[-1]["date"]),
        baseClose=152.0,
        endClose=146.0,
        expectedPct=-3.95,
        direction="偏空",
        bandLowEnd=140.0,
        bandHighEnd=151.0,
        days=[],
    )
    c_bear = ConsensusSummary(
        agreement="雙空共振",
        consensusDirection="偏空",
        avgEndClose=145.0,
        avgExpectedPct=-4.61,
        modelSpreadPct=1.31,
        overlapBandLow=140.0,
        overlapBandHigh=150.0,
        combinedRangeLow=138.0,
        combinedRangeHigh=151.0,
        confidenceLabel="高共識",
    )

    diag = diagnose_structure(bars, market="US", horizon=5, kronos=k_bear, timesfm=t_bear, consensus=c_bear)

    assert diag.anchor.mode == "bullish_bos"
    assert diag.balance_status.time_overbalance is False
    assert diag.balance_status.price_overbalance is False
    assert diag.gann_levels.gann_1x1_status != "跌破轉弱"
    assert diag.balance_status.in_time_window is True
    assert diag.iching_stage.stage_id == 6
    assert diag.divergence_alert.level == "orange"
    assert diag.divergence_alert.emoji == "🟠"
    assert diag.divergence_alert.title == "橘燈・過熱減碼警戒"
    assert "節奏失衡" not in diag.divergence_alert.title
    assert "節奏失衡" not in diag.divergence_alert.conclusion
    assert "節奏失衡" not in diag.divergence_alert.detail
    assert "且雙模型同步偏空吹哨，短線拉回風險升高。" in diag.divergence_alert.detail


def test_case_i_windowed_scan_ignores_stale_200d_peak_1513_scenario():
    """(i) 1513-like scenario: huge peak 200 bars ago, recent 65/45 bars form a double-bottom box -> P50/anchor stay in recent box."""
    from app.engine.structure_engine import diagnose_structure_windows

    closes: list[float] = []
    # 1. Stale peak ~260 about 180-200 bars ago, followed by slow slide into 150-168 box
    closes += [210.0 + i * 2.5 for i in range(20)]  # peaks around 257.5
    closes += [255.0 - i * 0.85 for i in range(115)]  # down to ~158
    # 2. Recent 65 bars: clean double-bottom box between 145 and 170
    closes += [160.0 - i * 1.0 for i in range(15)]  # down to 146
    closes += [145.0, 148.0, 152.0, 156.0, 160.0, 162.0, 158.0, 154.0, 150.0, 147.0]
    closes += [146.0, 149.0, 153.0, 157.0, 161.0, 164.0, 166.0, 168.0, 167.0, 165.0]
    closes += [164.0, 163.0, 164.5, 166.0, 167.5, 168.5, 169.0, 168.0, 167.0, 166.5]
    closes += [165.5, 166.0, 167.0, 168.0, 169.5, 170.0, 169.0, 168.0, 167.5, 168.5]
    closes += [169.0, 168.5, 168.0, 167.5, 168.0, 168.5, 169.0, 168.5, 168.0, 168.5]

    bars = _make_bars_from_closes(closes)
    assert len(bars) >= 200

    res = diagnose_structure_windows(bars, market="TW", horizon=5, windows=[65, 45])
    assert set(res.keys()) == {"65", "45"}

    for key, expected_win in (("65", 65), ("45", 45)):
        d = res[key]
        assert d.window_bars == expected_win
        assert d.bars_analyzed == expected_win
        # Must NOT be hijacked by the 257.5 peak from 180+ bars ago
        assert d.gann_levels.wave_high < 180.0
        assert 140.0 <= d.gann_levels.p50 <= 175.0
        assert d.anchor.p0 >= 140.0


def test_case_j_deep_drawdown_below_p50_forces_bearish_rebound_4958_scenario():
    """(j) 4958-like scenario: bullish BOS followed by >25% crash below P50 -> forced bearish_rebound & no 0.01 1x1 line."""
    closes: list[float] = []
    # Warmup bars
    closes += [100.0 + (i % 4) * 0.5 for i in range(40)]
    # Within trailing 65 bars: base at 98, swing high at 105, dip to 96, strong BOS rally to 170
    closes += [101.0, 103.0, 105.0, 103.0, 100.0, 97.0, 96.0, 98.0]
    closes += [102.0, 108.0, 115.0, 124.0, 134.0, 145.0, 156.0, 164.0, 170.0]
    # Severe >25% crash from 170 down to 118 (above p0=96 so low<p0 NOT triggered, yet below P50=(96+170)/2=133 and >30% drawdown!)
    closes += [164.0, 156.0, 148.0, 140.0, 133.0, 127.0, 122.0, 118.0, 120.0, 119.0]

    bars = _make_bars_from_closes(closes)
    diag = diagnose_structure(bars, market="TW", horizon=5, lookback_bars=65)

    assert CONFIG["BEAR_FLIP_DRAWDOWN_PCT"] == 25.0
    assert diag.anchor.mode == "bearish_rebound"
    assert diag.iching_stage.stage_id == 1
    assert diag.anchor.peak_price is not None and diag.anchor.peak_price >= 168.0
    # Rebound 50% resistance is recalculated between peak (~170) and post-peak trough (~118) -> ~144
    assert 138.0 <= diag.gann_levels.p50 <= 152.0
    # Ensure no degenerate 0.01 values in descending 1x1 series
    for pt in diag.gann_levels.gann_1x1_series:
        assert pt.value > 1.0
    if diag.gann_levels.gann_1x1_today is not None:
        assert diag.gann_levels.gann_1x1_today > 1.0


