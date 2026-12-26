"""Dual-model consensus and divergence calculator for Kronos + TimesFM 3.0."""

from __future__ import annotations

from app.engine.market_rules import MarketType, classify_direction, round_to_tick
from app.schemas import ConsensusSummary, ModelForecastSummary


def build_consensus(
    kronos: ModelForecastSummary,
    timesfm: ModelForecastSummary,
    market: MarketType,
) -> ConsensusSummary:
    k_ok = kronos.status == "ok" and kronos.endClose is not None and kronos.expectedPct is not None
    t_ok = (
        timesfm.status == "ok"
        and timesfm.endClose is not None
        and timesfm.expectedPct is not None
    )

    if not k_ok and not t_ok:
        return ConsensusSummary(
            agreement="無可用預測",
            consensusDirection=None,
            confidenceLabel="高分歧／高波動",
        )

    if k_ok and not t_ok:
        return ConsensusSummary(
            agreement="單模型結果",
            consensusDirection=kronos.direction,
            avgEndClose=kronos.endClose,
            avgExpectedPct=kronos.expectedPct,
            modelSpreadPct=None,
            combinedRangeLow=kronos.bandLowEnd,
            combinedRangeHigh=kronos.bandHighEnd,
            confidenceLabel="單模型參考",
        )

    if t_ok and not k_ok:
        return ConsensusSummary(
            agreement="單模型結果",
            consensusDirection=timesfm.direction,
            avgEndClose=timesfm.endClose,
            avgExpectedPct=timesfm.expectedPct,
            modelSpreadPct=None,
            combinedRangeLow=timesfm.bandLowEnd,
            combinedRangeHigh=timesfm.bandHighEnd,
            confidenceLabel="單模型參考",
        )

    assert kronos.endClose is not None and timesfm.endClose is not None
    assert kronos.expectedPct is not None and timesfm.expectedPct is not None

    avg_close = round_to_tick((kronos.endClose + timesfm.endClose) / 2.0, market)
    avg_pct = round((kronos.expectedPct + timesfm.expectedPct) / 2.0, 2)
    spread_pct = round(abs(kronos.expectedPct - timesfm.expectedPct), 2)

    k_dir = kronos.direction
    t_dir = timesfm.direction
    if k_dir == "偏多" and t_dir == "偏多":
        agreement = "雙多共振"
        consensus_dir = "偏多"
    elif k_dir == "偏空" and t_dir == "偏空":
        agreement = "雙空共振"
        consensus_dir = "偏空"
    elif k_dir == "震盪" and t_dir == "震盪":
        agreement = "雙震盪盤整"
        consensus_dir = "震盪"
    else:
        agreement = "模型分歧"
        consensus_dir = classify_direction(avg_pct)

    lows = [x for x in (kronos.bandLowEnd, timesfm.bandLowEnd) if x is not None]
    highs = [x for x in (kronos.bandHighEnd, timesfm.bandHighEnd) if x is not None]
    combined_low = min(lows) if lows else None
    combined_high = max(highs) if highs else None

    overlap_low: float | None = None
    overlap_high: float | None = None
    if len(lows) == 2 and len(highs) == 2:
        cand_low = max(lows)
        cand_high = min(highs)
        if cand_low <= cand_high:
            overlap_low = cand_low
            overlap_high = cand_high

    if agreement in {"雙多共振", "雙空共振", "雙震盪盤整"} and spread_pct <= 3.0:
        confidence = "高共識"
    elif agreement == "模型分歧" or spread_pct >= 6.0:
        confidence = "高分歧／高波動"
    else:
        confidence = "中度參考"

    return ConsensusSummary(
        agreement=agreement,
        consensusDirection=consensus_dir,
        avgEndClose=avg_close,
        avgExpectedPct=avg_pct,
        modelSpreadPct=spread_pct,
        overlapBandLow=overlap_low,
        overlapBandHigh=overlap_high,
        combinedRangeLow=combined_low,
        combinedRangeHigh=combined_high,
        confidenceLabel=confidence,
    )
