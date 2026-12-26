"""Unit tests for dual-model consensus logic."""

from __future__ import annotations

from app.engine.consensus import build_consensus
from app.schemas import ModelForecastSummary


def _make_summary(end_close: float, pct: float, direction: str, low: float, high: float) -> ModelForecastSummary:
    return ModelForecastSummary(
        status="ok",
        model="test",
        asOf="2026-12-24",
        baseClose=100.0,
        endClose=end_close,
        expectedPct=pct,
        direction=direction,
        bandLowEnd=low,
        bandHighEnd=high,
        days=[],
    )


def test_dual_bullish_consensus():
    k = _make_summary(104.0, 4.0, "偏多", 101.0, 107.0)
    t = _make_summary(103.0, 3.0, "偏多", 100.5, 106.0)
    c = build_consensus(k, t, "US")
    assert c.agreement == "雙多共振"
    assert c.confidenceLabel == "高共識"
    assert c.avgEndClose == 103.5
    assert c.modelSpreadPct == 1.0
    assert c.overlapBandLow == 101.0
    assert c.overlapBandHigh == 106.0


def test_divergence_consensus():
    k = _make_summary(106.0, 6.0, "偏多", 102.0, 109.0)
    t = _make_summary(96.0, -4.0, "偏空", 92.0, 99.0)
    c = build_consensus(k, t, "US")
    assert c.agreement == "模型分歧"
    assert c.confidenceLabel == "高分歧／高波動"
    assert c.modelSpreadPct == 10.0
    assert c.overlapBandLow is None
    assert c.overlapBandHigh is None


def test_single_model_fallback():
    k = _make_summary(103.0, 3.0, "偏多", 100.0, 106.0)
    t = ModelForecastSummary(status="error", model="timesfm", error="missing HF_TOKEN", days=[])
    c = build_consensus(k, t, "US")
    assert c.agreement == "單模型結果"
    assert c.confidenceLabel == "單模型參考"
    assert c.avgEndClose == 103.0
