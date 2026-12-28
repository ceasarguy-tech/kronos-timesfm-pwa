"""FastAPI server serving the dual-model forecast API and Android-first PWA."""

from __future__ import annotations

import asyncio
import datetime as dt
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.cache import ForecastCache
from app.config import Settings
from app.engine.consensus import build_consensus
from app.engine.gemini_summary import build_rule_based_summary, generate_dual_model_summary
from app.engine.kronos_runner import KronosRunner
from app.engine.market_data import StockDataBundle, build_synthetic_bundle, fetch_stock_bundle
from app.engine.market_rules import TAIPEI_TZ
from app.engine.structure_engine import diagnose_structure_windows
from app.engine.timesfm_runner import TimesFMRunner
from app.schemas import (
    AISummary,
    ForecastRequest,
    ForecastResponse,
    HealthResponse,
    HistoryBar,
    MarketMeta,
)
from app.security import SlidingWindowRateLimiter, get_client_ip, verify_api_key

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    kronos_runner = KronosRunner(cfg)
    timesfm_runner = TimesFMRunner(cfg)
    cache = ForecastCache(cfg.cache_db_path, ttl_seconds=cfg.cache_ttl_seconds)
    limiter = SlidingWindowRateLimiter(max_requests=cfg.rate_limit_per_minute, window_seconds=60)

    def _warmup_models_background() -> None:
        for runner in (kronos_runner, timesfm_runner):
            try:
                runner.ensure_loaded()
            except Exception:
                # Keep server alive; individual runner records its last_error for /v1/health
                pass

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if cfg.preload_models and not cfg.mock_models:
            threading.Thread(target=_warmup_models_background, daemon=True).start()
        yield

    app = FastAPI(
        title="Kronos × TimesFM 3.0 雙模型股票預測 API",
        version="1.0.0",
        description="支援台股與美股 5/10 日即時雙模型預測、Gemini 白話解讀與 Android PWA。",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(cfg.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "X-Gemini-API-Key"],
    )

    @app.get("/v1/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        k_status = kronos_runner.status_dict()
        t_status = timesfm_runner.status_dict()
        degraded = k_status["state"] == "error" and t_status["state"] == "error"
        return HealthResponse(
            status="degraded" if degraded else "ok",
            authRequired=bool(cfg.app_api_key),
            geminiConfigured=bool(cfg.gemini_api_key),
            geminiModel=cfg.gemini_model,
            hfTokenConfigured=bool(cfg.hf_token),
            mockModels=cfg.mock_models,
            models={"kronos": k_status, "timesfm": t_status},
            cacheEntries=cache.count(),
            timestamp=dt.datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
        )

    @app.post("/v1/models/warmup")
    async def warmup_models(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> JSONResponse:
        verify_api_key(x_api_key, cfg.app_api_key)
        threading.Thread(target=_warmup_models_background, daemon=True).start()
        return JSONResponse(
            {
                "started": True,
                "models": {
                    "kronos": kronos_runner.status_dict(),
                    "timesfm": timesfm_runner.status_dict(),
                },
            }
        )

    @app.post("/v1/forecast", response_model=ForecastResponse)
    async def forecast(
        req: ForecastRequest,
        request: Request,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        x_gemini_api_key: str | None = Header(default=None, alias="X-Gemini-API-Key"),
    ) -> ForecastResponse:
        verify_api_key(x_api_key, cfg.app_api_key)
        limiter.check(get_client_ip(request))

        t0 = time.perf_counter()

        try:
            bundle: StockDataBundle = await asyncio.to_thread(
                build_synthetic_bundle if cfg.mock_models else fetch_stock_bundle,
                req.symbol,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"抓取市場行情資料失敗：{exc}",
            ) from exc

        effective_gemini_key = (x_gemini_api_key or "").strip() or cfg.gemini_api_key
        ai_cache_tag = (
            "ai-off"
            if not req.include_ai_summary
            else ("ai-gemini" if effective_gemini_key else "ai-rule")
        )
        # Never share cache across user-supplied custom keys when force_refresh is set;
        # base numeric forecasts share the same trading-day cache key cleanly.
        cache_key = f"{bundle.market}:{bundle.symbol}:{bundle.as_of}:h{req.horizon}:{ai_cache_tag}:v6"

        if not req.force_refresh:
            cached_payload = cache.get(cache_key)
            if cached_payload is not None:
                cached_payload["cached"] = True
                cached_payload["totalLatencySec"] = round(time.perf_counter() - t0, 3)
                return ForecastResponse.model_validate(cached_payload)

        # Run Kronos and TimesFM 3.0 in worker threads
        kronos_task = asyncio.to_thread(kronos_runner.predict, bundle, req.horizon)
        timesfm_task = asyncio.to_thread(timesfm_runner.predict, bundle, req.horizon)
        kronos_res, timesfm_res = await asyncio.gather(kronos_task, timesfm_task)

        meta = MarketMeta(
            inputSymbol=bundle.input_symbol,
            symbol=bundle.symbol,
            displayCode=bundle.display_code,
            name=bundle.name,
            market=bundle.market,
            currency=bundle.currency,
            exchange=bundle.exchange,
            asOf=bundle.as_of,
            lastClose=bundle.last_close,
            prevClose=bundle.prev_close,
            changePct=bundle.change_pct,
            dailyLimitPct=bundle.daily_limit_pct,
            barsCount=len(bundle.bars),
            covariateIndices=list(bundle.covariates.keys()),
        )

        consensus = build_consensus(kronos_res, timesfm_res, bundle.market)

        # Run deterministic I-Ching x Gann structure diagnosis across 65-day & 45-day windows
        # (indicators warmed up on up to 250 bars of single-market history, zero GPU cost)
        structure_by_window = None
        structure_diag = None
        try:
            structure_by_window = diagnose_structure_windows(
                bars=bundle.bars,
                market=bundle.market,
                horizon=req.horizon,
                kronos=kronos_res,
                timesfm=timesfm_res,
                consensus=consensus,
                windows=[65, 45],
            )
            structure_diag = structure_by_window.get("65")
        except Exception:
            structure_by_window = None
            structure_diag = None

        if not req.include_ai_summary:
            ai_summary = AISummary(
                source="disabled",
                model=None,
                headline=f"{meta.displayCode} 未來 {req.horizon} 日雙模型推演完成（未啟用 AI 解讀）",
                plainSummary=(
                    structure_diag.enhanced_summary
                    if structure_diag is not None
                    else "您已關閉白話解讀摘要，可直接參考上方雙模型目標價、機率區間與走勢圖。"
                ),
            )
        elif kronos_res.status != "ok" and timesfm_res.status != "ok":
            ai_summary = build_rule_based_summary(
                meta,
                req.horizon,
                kronos_res,
                timesfm_res,
                consensus,
                warning="兩個預測模型皆未成功回傳結果，無法產生 AI 解讀。",
                structure=structure_diag,
            )
        else:
            ai_summary = await asyncio.to_thread(
                generate_dual_model_summary,
                meta,
                req.horizon,
                kronos_res,
                timesfm_res,
                consensus,
                effective_gemini_key,
                cfg.gemini_model,
                structure_diag,
            )

        history_bars = [
            HistoryBar(
                date=b["date"],
                open=b["open"],
                high=b["high"],
                low=b["low"],
                close=b["close"],
                volume=b["volume"],
            )
            for b in bundle.bars[-45:]
        ]

        response = ForecastResponse(
            meta=meta,
            horizon=req.horizon,
            cached=False,
            generatedAt=dt.datetime.now(TAIPEI_TZ).isoformat(timespec="seconds"),
            totalLatencySec=round(time.perf_counter() - t0, 2),
            history=history_bars,
            kronos=kronos_res,
            timesfm=timesfm_res,
            consensus=consensus,
            structure_diagnosis=structure_diag,
            structure_diagnosis_by_window=structure_by_window,
            aiSummary=ai_summary,
        )

        # Cache only when at least one model succeeded
        if kronos_res.status == "ok" or timesfm_res.status == "ok":
            cache.set(cache_key, response.model_dump())

        return response

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def manifest() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "index.html",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
