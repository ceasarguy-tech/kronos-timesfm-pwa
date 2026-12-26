"""Plain-language Traditional Chinese dual-model summary generator via Gemini API.

Uses the current google-genai SDK Interactions API (default model: gemini-helium)
with structured JSON output, and gracefully falls back to a deterministic rule-based
summary when no Gemini API key is provided or if the upstream API fails.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from app.schemas import AISummary, ConsensusSummary, MarketMeta, ModelForecastSummary


class _GeminiStructuredSummary(BaseModel):
    headline: str = Field(
        description="一句 20-36 字的繁體中文重點標題，點出雙模型共識或分歧與方向。"
    )
    plainSummary: str = Field(
        description="120-220 字台灣繁體中文白話解讀，說明 Kronos 與 TimesFM 3.0 各自看到的走勢、區間寬度、共識或分歧原因，避免艱深術語。"
    )
    keySignals: list[str] = Field(
        description="3 點精簡條列（每點 18-40 字），整理具體價位、漲跌幅與兩模型比較重點。"
    )
    riskNotes: list[str] = Field(
        description="2 點風險提醒（每點 18-40 字），指出機率區間下緣、波動擴大或模型分歧風險。"
    )
    watchLevels: str = Field(
        description="一句關鍵觀察價位區間，例如支撐／壓力或兩模型重疊區間。"
    )


SYSTEM_INSTRUCTION = """你是一位專業但說話直白易懂的台灣量化研究助理，負責向手機用戶解讀兩個開源時間序列模型（Kronos 與 TimesFM 3.0）對單一股票未來 5 日或 10 日的統計推演結果。

規則：
1. 全程使用自然流暢的台灣繁體中文。
2. 只能引用輸入資料中的數字，不可編造未提供的財報、新聞、籌碼或目標價。
3. 清楚解釋「Kronos（專注 K 線量價形態）」與「TimesFM 3.0（通用時間序列＋大盤共變數）」的一致處與分歧點。
4. 語氣客觀審慎，將預測視為機率分布與參考區間，絕不喊單或保證獲利。
5. 嚴格遵守輸出的 JSON Schema。"""


def _format_price(val: float | None, currency: str) -> str:
    if val is None:
        return "—"
    prefix = "NT$" if currency == "TWD" else "$"
    return f"{prefix}{val:,.2f}"


def build_rule_based_summary(
    meta: MarketMeta,
    horizon: int,
    kronos: ModelForecastSummary,
    timesfm: ModelForecastSummary,
    consensus: ConsensusSummary,
    warning: str | None = None,
) -> AISummary:
    """Deterministic fallback summary so forecasts stay useful even without Gemini."""
    cur = meta.currency
    k_ok = kronos.status == "ok" and kronos.endClose is not None
    t_ok = timesfm.status == "ok" and timesfm.endClose is not None

    if consensus.agreement in {"雙多共振", "雙空共振", "雙震盪盤整"}:
        headline = (
            f"{meta.displayCode} 未來 {horizon} 日呈現「{consensus.agreement}」，"
            f"平均預期 {consensus.avgExpectedPct:+.2f}%"
            if consensus.avgExpectedPct is not None
            else f"{meta.displayCode} 未來 {horizon} 日雙模型一致"
        )
    elif consensus.agreement == "模型分歧":
        headline = (
            f"{meta.displayCode} 未來 {horizon} 日雙模型出現分歧（差距 {consensus.modelSpreadPct:.2f}%）"
            if consensus.modelSpreadPct is not None
            else f"{meta.displayCode} 未來 {horizon} 日雙模型出現分歧"
        )
    else:
        headline = f"{meta.displayCode} 未來 {horizon} 日預測摘要（{consensus.agreement}）"

    parts: list[str] = [
        f"以 {meta.asOf} 收盤價 {_format_price(meta.lastClose, cur)} 為基準，"
    ]
    if k_ok:
        parts.append(
            f"專攻 K 線形態的 Kronos 推演 {horizon} 日後目標價約 {_format_price(kronos.endClose, cur)}"
            f"（{kronos.expectedPct:+.2f}%，{kronos.direction}），15%–85% 區間落在 "
            f"{_format_price(kronos.bandLowEnd, cur)}～{_format_price(kronos.bandHighEnd, cur)}；"
        )
    if t_ok:
        parts.append(
            f"納入大盤共變數的 TimesFM 3.0 推演 {horizon} 日後約 {_format_price(timesfm.endClose, cur)}"
            f"（{timesfm.expectedPct:+.2f}%，{timesfm.direction}），p10–p90 機率帶落在 "
            f"{_format_price(timesfm.bandLowEnd, cur)}～{_format_price(timesfm.bandHighEnd, cur)}。"
        )

    if consensus.agreement == "模型分歧":
        parts.append("兩者方向或幅度落差較大，代表近期量價結構與大盤趨勢訊號並不一致，建議以區間思維觀察並縮小預期。")
    elif consensus.agreement in {"雙多共振", "雙空共振"}:
        parts.append("兩套不同架構的模型給出同向訊號，短線趨勢參考性較高，但仍需留意突發消息與區間下緣風險。")
    else:
        parts.append("整體預期區間偏向震盪整理，短線追高殺低勝率有限。")

    signals: list[str] = []
    if k_ok:
        signals.append(
            f"Kronos（K 線形態）：{horizon} 日目標 {_format_price(kronos.endClose, cur)}（{kronos.expectedPct:+.2f}%，{kronos.direction}）"
        )
    if t_ok:
        signals.append(
            f"TimesFM 3.0（多變量）：{horizon} 日目標 {_format_price(timesfm.endClose, cur)}（{timesfm.expectedPct:+.2f}%，{timesfm.direction}）"
        )
    if consensus.avgEndClose is not None and consensus.avgExpectedPct is not None:
        signals.append(
            f"雙模型綜合：{consensus.agreement}（{consensus.confidenceLabel}），平均落點 {_format_price(consensus.avgEndClose, cur)}（{consensus.avgExpectedPct:+.2f}%）"
        )

    risks = [
        f"統計模型僅根據歷史量價與指數共變數推演，無法預知財報、法說會或突發總經事件。",
        (
            f"雙模型預測差達 {consensus.modelSpreadPct:.2f}%，短線方向不確定性偏高，建議嚴守停損與部位控管。"
            if (consensus.modelSpreadPct or 0.0) >= 4.0
            else f"留意組合下緣 {_format_price(consensus.combinedRangeLow, cur)} 是否守穩，跌破代表原有統計慣性失效。"
        ),
    ]

    if consensus.overlapBandLow is not None and consensus.overlapBandHigh is not None:
        watch_levels = (
            f"雙模型高重疊區間：{_format_price(consensus.overlapBandLow, cur)} ～ "
            f"{_format_price(consensus.overlapBandHigh, cur)}"
        )
    else:
        watch_levels = (
            f"綜合參考區間：{_format_price(consensus.combinedRangeLow, cur)} ～ "
            f"{_format_price(consensus.combinedRangeHigh, cur)}"
        )

    return AISummary(
        source="rule_based",
        model=None,
        headline=headline,
        plainSummary="".join(parts),
        keySignals=signals,
        riskNotes=risks,
        watchLevels=watch_levels,
        warning=warning,
    )


def generate_dual_model_summary(
    meta: MarketMeta,
    horizon: int,
    kronos: ModelForecastSummary,
    timesfm: ModelForecastSummary,
    consensus: ConsensusSummary,
    api_key: str,
    model_name: str = "gemini-helium",
) -> AISummary:
    """Call Gemini Interactions API (google-genai) for structured Traditional Chinese interpretation."""
    if not api_key:
        return build_rule_based_summary(
            meta,
            horizon,
            kronos,
            timesfm,
            consensus,
            warning="未提供 Gemini API Key，目前顯示內建規則版白話摘要。",
        )

    prompt_payload: dict[str, Any] = {
        "stock": {
            "symbol": meta.symbol,
            "displayCode": meta.displayCode,
            "name": meta.name,
            "market": meta.market,
            "currency": meta.currency,
            "asOf": meta.asOf,
            "lastClose": meta.lastClose,
            "changePct": meta.changePct,
            "dailyLimitPct": meta.dailyLimitPct,
            "covariateIndices": meta.covariateIndices,
        },
        "horizonTradingDays": horizon,
        "kronos": {
            "status": kronos.status,
            "endClose": kronos.endClose,
            "expectedPct": kronos.expectedPct,
            "direction": kronos.direction,
            "band15To85End": [kronos.bandLowEnd, kronos.bandHighEnd],
            "limitClamped": kronos.limitClamped,
            "days": [d.model_dump() for d in kronos.days],
            "error": kronos.error,
        },
        "timesfm3": {
            "status": timesfm.status,
            "mode": timesfm.mode,
            "endClose": timesfm.endClose,
            "expectedPct": timesfm.expectedPct,
            "direction": timesfm.direction,
            "band10To90End": [timesfm.bandLowEnd, timesfm.bandHighEnd],
            "limitClamped": timesfm.limitClamped,
            "days": [d.model_dump() for d in timesfm.days],
            "error": timesfm.error,
        },
        "consensus": consensus.model_dump(),
    }

    user_prompt = (
        f"請根據以下 {meta.displayCode}（{meta.name}）未來 {horizon} 個交易日的 "
        "Kronos 與 TimesFM 3.0 雙模型統計推演數據，產出白話繁體中文解讀摘要：\n"
        + json.dumps(prompt_payload, ensure_ascii=False)
    )

    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        interaction = client.interactions.create(
            model=model_name,
            system_instruction=SYSTEM_INSTRUCTION,
            input=user_prompt,
            store=False,
            generation_config={"max_output_tokens": 900},
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": _GeminiStructuredSummary.model_json_schema(),
            },
        )
        raw_text = (interaction.output_text or "").strip()
        if not raw_text:
            raise ValueError("Gemini 回傳空白內容")

        parsed = _GeminiStructuredSummary.model_validate_json(raw_text)
        return AISummary(
            source="gemini",
            model=model_name,
            headline=parsed.headline.strip(),
            plainSummary=parsed.plainSummary.strip(),
            keySignals=[s.strip() for s in parsed.keySignals if s.strip()][:4],
            riskNotes=[r.strip() for r in parsed.riskNotes if r.strip()][:3],
            watchLevels=parsed.watchLevels.strip() or None,
        )
    except Exception as exc:
        return build_rule_based_summary(
            meta,
            horizon,
            kronos,
            timesfm,
            consensus,
            warning=f"Gemini 摘要呼叫失敗，已自動切換為規則版摘要（{exc}）。",
        )
