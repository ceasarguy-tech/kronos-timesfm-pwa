"""Pydantic schemas for forecast API requests and responses."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


MarketType = Literal["TW", "US"]
DirectionType = Literal["偏多", "偏空", "震盪"]
ModelStateType = Literal["not_loaded", "loading", "ready", "error", "mock"]


class ForecastRequest(BaseModel):
    symbol: str = Field(
        ...,
        min_length=1,
        max_length=24,
        description="股票代號，例如台股 2330 / 2330.TW / 8069.TWO，或美股 NVDA / AAPL / BRK.B",
    )
    horizon: Literal[5, 10] = Field(
        default=5,
        description="預測未來交易日數（5 或 10）",
    )
    include_ai_summary: bool = Field(
        default=True,
        description="是否生成 Gemini 雙模型白話解讀摘要",
    )
    force_refresh: bool = Field(
        default=False,
        description="是否忽略快取強制重新抓取資料並推論",
    )


class HistoryBar(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class KronosDayForecast(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    bandLow: float
    bandHigh: float


class TimesFMDayForecast(BaseModel):
    date: str
    close: float
    bandLow: float
    bandHigh: float
    p20: float
    p80: float


class ModelForecastSummary(BaseModel):
    status: Literal["ok", "error"]
    model: str
    error: str | None = None
    asOf: str | None = None
    baseClose: float | None = None
    endClose: float | None = None
    expectedPct: float | None = None
    direction: DirectionType | None = None
    bandLowEnd: float | None = None
    bandHighEnd: float | None = None
    limitClamped: bool = False
    mode: str | None = None
    latencySec: float | None = None
    days: list[KronosDayForecast] | list[TimesFMDayForecast] = Field(default_factory=list)


class ConsensusSummary(BaseModel):
    agreement: Literal["雙多共振", "雙空共振", "雙震盪盤整", "模型分歧", "單模型結果", "無可用預測"]
    consensusDirection: DirectionType | None = None
    avgEndClose: float | None = None
    avgExpectedPct: float | None = None
    modelSpreadPct: float | None = None
    overlapBandLow: float | None = None
    overlapBandHigh: float | None = None
    combinedRangeLow: float | None = None
    combinedRangeHigh: float | None = None
    confidenceLabel: Literal["高共識", "中度參考", "高分歧／高波動", "單模型參考"]


class AISummary(BaseModel):
    source: Literal["gemini", "rule_based", "disabled"]
    model: str | None = None
    headline: str
    plainSummary: str
    keySignals: list[str] = Field(default_factory=list)
    riskNotes: list[str] = Field(default_factory=list)
    watchLevels: str | None = None
    warning: str | None = None


class MarketMeta(BaseModel):
    inputSymbol: str
    symbol: str
    displayCode: str
    name: str
    market: MarketType
    currency: str
    exchange: str
    asOf: str
    lastClose: float
    prevClose: float | None = None
    changePct: float | None = None
    dailyLimitPct: int
    barsCount: int
    covariateIndices: list[str] = Field(default_factory=list)


class StructureAnchor(BaseModel):
    mode: Literal["bullish_bos", "bearish_rebound"]
    mode_label: str
    p0: float
    t0_date: str
    atr0: float
    bos_date: str | None = None
    bos_price: float | None = None
    anchor_quality: Literal["高權重起錨", "一般起錨", "空方反彈觀察"]
    spring_detected: bool = False
    volume_confirmed: bool = False
    peak_price: float | None = None
    peak_date: str | None = None


class StructureGannPoint(BaseModel):
    date: str
    value: float


class StructureGannLevels(BaseModel):
    gann_1x1_today: float | None = None
    gann_1x1_status: Literal["線上強勢", "貼線測試", "跌破轉弱", "突破下降線", "線下弱勢", "超出區間"]
    gann_1x1_out_of_range: bool = False
    gann_1x1_slope: float
    gann_1x1_series: list[StructureGannPoint] = Field(default_factory=list)
    p50: float
    p625: float
    p75: float
    wave_high: float
    wave_high_date: str
    anchor_point: dict[str, str | float]
    resistance_price: float
    resistance_tests: int = 0
    fourth_test_breakout_hint: bool = False


class StructureUpcomingWindow(BaseModel):
    date: str
    day_offset: int
    window_day: int


class StructureBalanceStatus(BaseModel):
    d_now: int
    D_max: int | None = None
    r_now: float
    R_max: float | None = None
    first_leg: bool = False
    time_overbalance: bool = False
    price_overbalance: bool = False
    days_from_anchor: int
    in_time_window: bool = False
    matched_window: int | None = None
    days_from_peak: int | None = None
    peak_window_match: int | None = None
    days_from_trough: int | None = None
    trough_window_match: int | None = None
    dual_window_resonance: bool = False
    upcoming_windows: list[StructureUpcomingWindow] = Field(default_factory=list)


class StructureIChingStage(BaseModel):
    stage_id: Literal[1, 2, 3, 4, 5, 6]
    name: str
    action_hint: str
    reason: str


class StructureDivergenceAlert(BaseModel):
    level: Literal["green", "yellow", "orange", "red"]
    emoji: str
    title: str
    conclusion: str
    detail: str


class StructureDiagnosis(BaseModel):
    window_bars: int = 65
    bars_analyzed: int
    data_sufficiency: Literal["full", "partial"] = "full"
    data_note: str | None = None
    atr14: float
    vol_ma20: float
    anchor: StructureAnchor
    gann_levels: StructureGannLevels
    balance_status: StructureBalanceStatus
    iching_stage: StructureIChingStage
    divergence_alert: StructureDivergenceAlert
    enhanced_summary: str


class ForecastResponse(BaseModel):
    meta: MarketMeta
    horizon: Literal[5, 10]
    cached: bool
    generatedAt: str
    totalLatencySec: float
    history: list[HistoryBar]
    kronos: ModelForecastSummary
    timesfm: ModelForecastSummary
    consensus: ConsensusSummary
    structure_diagnosis: StructureDiagnosis | None = None
    structure_diagnosis_by_window: dict[str, StructureDiagnosis] | None = None
    aiSummary: AISummary
    disclaimer: str = "本系統為開源時間序列模型（Kronos / TimesFM 3.0）與確定性江恩／易經結構指標之統計推演與 AI 輔助整理，僅供個人研究參考，不構成任何投資建議。"


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    authRequired: bool
    geminiConfigured: bool
    geminiModel: str
    hfTokenConfigured: bool
    mockModels: bool
    models: dict[str, dict[str, str | None]]
    cacheEntries: int
    timestamp: str
