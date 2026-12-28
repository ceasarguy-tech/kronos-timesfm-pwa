"""Plain-language Traditional Chinese dual-model summary generator via Gemini API.

Uses the current google-genai SDK Interactions API (default model: gemini-helium)
with structured JSON output, and gracefully falls back to a deterministic rule-based
summary when no Gemini API key is provided or if the upstream API fails.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from app.schemas import (
    AISummary,
    ConsensusSummary,
    MarketMeta,
    ModelForecastSummary,
    StructureDiagnosis,
)


class _GeminiStructuredSummary(BaseModel):
    headline: str = Field(
        description="一句 20-38 字的繁體中文重點標題，點出雙模型共識或分歧、以及易經／江恩結構警示方向。"
    )
    plainSummary: str = Field(
        description="150-260 字台灣繁體中文白話解讀：前半段說明 Kronos 與 TimesFM 3.0 的走勢與區間，後半段自然銜接易經六爻位階、江恩 50% 平衡位／1×1 角度線與時間空間平衡狀態，避免艱深術語。"
    )
    keySignals: list[str] = Field(
        description="3-4 點精簡條列（每點 18-42 字），整理雙模型目標價與易經／江恩關鍵節奏重點。"
    )
    riskNotes: list[str] = Field(
        description="2-3 點風險提醒（每點 18-42 字），指出機率下緣、假突破或時間／空間超越平衡風險。"
    )
    watchLevels: str = Field(
        description="一句關鍵觀察價位橫條，同時列出「AI 重疊區間」與「江恩 50% 平衡／1×1 防守位」。"
    )


SYSTEM_INSTRUCTION = """你是一位專業但說話直白易懂的台灣量化研究助理，負責向手機用戶解讀兩個開源時間序列模型（Kronos 與 TimesFM 3.0）未來 5/10 日的統計推演，並結合「易經六爻 × 江恩空間與時間平衡」結構診斷。

規則：
1. 全程使用自然流暢的台灣繁體中文。
2. 只能引用輸入資料中的數字，不可編造未提供的財報、新聞、籌碼或目標價。
3. 前半段先說清楚「Kronos（K 線量價形態）」與「TimesFM 3.0（多變量＋大盤共變數）」的一致與分歧；後半段自然銜接易經位階、江恩 50% 平衡位／1×1 線與時間／空間超越平衡狀態（例如點出 AI 目標是否正撞上 50% 壓力位，或提醒已觸發時間超越平衡）。
4. watchLevels 必須同時呈現「AI 重疊／綜合區間」與「江恩 50% 平衡／1×1 防守位」。
5. 語氣客觀審慎，將預測與結構皆視為統計觀察參考，絕不喊單或保證獲利。
6. 嚴格遵守輸出的 JSON Schema。"""


def _format_price(val: float | None, currency: str) -> str:
    if val is None:
        return "—"
    prefix = "NT$" if currency == "TWD" else "$"
    return f"{prefix}{val:,.2f}"


def _build_combined_watch_levels(
    consensus: ConsensusSummary,
    cur: str,
    structure: StructureDiagnosis | None,
) -> str:
    if consensus.overlapBandLow is not None and consensus.overlapBandHigh is not None:
        ai_part = (
            f"AI 重疊區間 {_format_price(consensus.overlapBandLow, cur)}～"
            f"{_format_price(consensus.overlapBandHigh, cur)}"
        )
    else:
        ai_part = (
            f"AI 綜合區間 {_format_price(consensus.combinedRangeLow, cur)}～"
            f"{_format_price(consensus.combinedRangeHigh, cur)}"
        )
    if structure is None:
        return ai_part
    gl = structure.gann_levels
    p50_label = "反彈 50% 壓力" if structure.anchor.mode == "bearish_rebound" else "江恩 50% 平衡"
    gann_1x1_txt = (
        "超出區間"
        if gl.gann_1x1_out_of_range or gl.gann_1x1_today is None
        else _format_price(gl.gann_1x1_today, cur)
    )
    gann_part = f"{p50_label} {_format_price(gl.p50, cur)} ／ 1×1 線 {gann_1x1_txt}"
    return f"{ai_part} ｜ {gann_part}"


def build_rule_based_summary(
    meta: MarketMeta,
    horizon: int,
    kronos: ModelForecastSummary,
    timesfm: ModelForecastSummary,
    consensus: ConsensusSummary,
    warning: str | None = None,
    structure: StructureDiagnosis | None = None,
) -> AISummary:
    """Deterministic fallback summary so forecasts stay useful even without Gemini."""
    cur = meta.currency
    k_ok = kronos.status == "ok" and kronos.endClose is not None
    t_ok = timesfm.status == "ok" and timesfm.endClose is not None

    if consensus.agreement in {"雙多共振", "雙空共振", "雙震盪盤整"}:
        headline = (
            f"{meta.displayCode} 未來 {horizon} 日「{consensus.agreement}」（{consensus.avgExpectedPct:+.2f}%）"
            if consensus.avgExpectedPct is not None
            else f"{meta.displayCode} 未來 {horizon} 日雙模型一致"
        )
    elif consensus.agreement == "模型分歧":
        headline = (
            f"{meta.displayCode} 未來 {horizon} 日雙模型分歧（差距 {consensus.modelSpreadPct:.2f}%）"
            if consensus.modelSpreadPct is not None
            else f"{meta.displayCode} 未來 {horizon} 日雙模型出現分歧"
        )
    else:
        headline = f"{meta.displayCode} 未來 {horizon} 日預測摘要（{consensus.agreement}）"

    if structure is not None:
        headline += f" · {structure.divergence_alert.emoji} {structure.iching_stage.name}"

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
        parts.append("兩者方向或幅度落差較大，代表量價形態與大盤趨勢訊號尚未對齊。")
    elif consensus.agreement in {"雙多共振", "雙空共振"}:
        parts.append("兩套不同架構的模型給出同向訊號，短線統計方向參考性較高。")
    else:
        parts.append("整體預期區間偏向震盪整理。")

    if structure is not None:
        parts.append("在波段結構面，")
        parts.append(structure.enhanced_summary)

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
    if structure is not None:
        signals.append(
            f"易經×江恩：{structure.iching_stage.name}（{structure.iching_stage.action_hint}），{structure.divergence_alert.emoji} {structure.divergence_alert.title}"
        )

    risks = [
        "統計模型與結構指標皆依歷史量價計算，無法預知財報、法說會或突發總經事件。",
    ]
    if structure is not None and (
        structure.balance_status.time_overbalance or structure.balance_status.price_overbalance
    ):
        risks.append(
            "已觸發江恩時間或空間超越平衡警訊，短線節奏轉弱風險升高，宜以分批防守代替追價。"
        )
    elif (consensus.modelSpreadPct or 0.0) >= 4.0:
        risks.append(
            f"雙模型預測差達 {consensus.modelSpreadPct:.2f}%，短線方向不確定性偏高，建議嚴守部位控管。"
        )
    else:
        risks.append(
            f"留意組合下緣 {_format_price(consensus.combinedRangeLow, cur)} 是否守穩，跌破代表原有統計慣性失效。"
        )

    watch_levels = _build_combined_watch_levels(consensus, cur, structure)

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
    structure: StructureDiagnosis | None = None,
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
            structure=structure,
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

    if structure is not None:
        prompt_payload["structureDiagnosis"] = {
            "anchor": structure.anchor.model_dump(),
            "gannLevels": {
                "gann_1x1_today": structure.gann_levels.gann_1x1_today,
                "gann_1x1_status": structure.gann_levels.gann_1x1_status,
                "p50": structure.gann_levels.p50,
                "p625": structure.gann_levels.p625,
                "p75": structure.gann_levels.p75,
                "resistance_price": structure.gann_levels.resistance_price,
                "resistance_tests": structure.gann_levels.resistance_tests,
                "fourth_test_breakout_hint": structure.gann_levels.fourth_test_breakout_hint,
            },
            "balanceStatus": structure.balance_status.model_dump(),
            "ichingStage": structure.iching_stage.model_dump(),
            "divergenceAlert": structure.divergence_alert.model_dump(),
        }

    user_prompt = (
        f"請根據以下 {meta.displayCode}（{meta.name}）未來 {horizon} 個交易日的 "
        "Kronos、TimesFM 3.0 雙模型統計推演與易經六爻×江恩波段結構診斷數據，產出白話繁體中文解讀摘要：\n"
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
            generation_config={"max_output_tokens": 1000},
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
            watchLevels=parsed.watchLevels.strip()
            or _build_combined_watch_levels(consensus, meta.currency, structure),
        )
    except Exception as exc:
        return build_rule_based_summary(
            meta,
            horizon,
            kronos,
            timesfm,
            consensus,
            warning=f"Gemini 摘要呼叫失敗，已自動切換為規則版摘要（{exc}）。",
            structure=structure,
        )
