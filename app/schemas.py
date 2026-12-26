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
    aiSummary: AISummary
    disclaimer: str = "本系統為開源時間序列模型（Kronos / TimesFM 3.0）之統計推演與 AI 輔助整理，僅供個人研究參考，不構成任何投資建議。"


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
