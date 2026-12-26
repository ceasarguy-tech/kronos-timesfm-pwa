"""Thread-safe singleton runner for Kronos-small financial K-line forecasting."""

from __future__ import annotations

import datetime as dt
import math
import threading
import time
from typing import Any

from app.config import Settings
from app.engine.market_data import StockDataBundle
from app.engine.market_rules import (
    MarketType,
    calc_daily_limits,
    classify_direction,
    next_trading_dates,
    round_to_tick,
)
from app.schemas import KronosDayForecast, ModelForecastSummary


class KronosRunner:
    """Lazy/preloaded singleton wrapper around NeoQuasar/Kronos-small."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._predictor: Any = None
        self.state: str = "mock" if settings.mock_models else "not_loaded"
        self.last_error: str | None = None

    def ensure_loaded(self) -> None:
        if self.settings.mock_models:
            self.state = "mock"
            return
        if self._predictor is not None:
            return
        with self._load_lock:
            if self._predictor is not None:
                return
            self.state = "loading"
            self.last_error = None
            try:
                import torch
                from app.engine.kronos_model import Kronos, KronosPredictor, KronosTokenizer

                device = "cuda" if torch.cuda.is_available() else "cpu"
                tokenizer = KronosTokenizer.from_pretrained(self.settings.kronos_tokenizer)
                model = Kronos.from_pretrained(self.settings.kronos_model)
                self._predictor = KronosPredictor(
                    model, tokenizer, device=device, max_context=512
                )
                self.state = "ready"
            except Exception as exc:
                self.state = "error"
                self.last_error = str(exc)
                raise

    def status_dict(self) -> dict[str, str | None]:
        return {
            "state": self.state,
            "model": self.settings.kronos_model,
            "error": self.last_error,
        }

    def predict(self, bundle: StockDataBundle, horizon: int) -> ModelForecastSummary:
        t0 = time.perf_counter()
        if self.settings.mock_models:
            return self._mock_predict(bundle, horizon, t0)

        try:
            self.ensure_loaded()
            import numpy as np
            import pandas as pd
            import torch

            df = pd.DataFrame(bundle.bars[-self.settings.kronos_lookback :])
            df["timestamps"] = pd.to_datetime(df["date"])
            for col in ("open", "high", "low", "close", "volume"):
                df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
            df = df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
            if len(df) < 60:
                raise ValueError("Kronos 推論至少需要 60 根有效日 K。")

            as_of = str(df["date"].iloc[-1])
            last_date = dt.date.fromisoformat(as_of)
            future_dates = next_trading_dates(last_date, horizon, bundle.market)
            future_index = pd.DatetimeIndex([pd.Timestamp(d) for d in future_dates])
            base_close = round_to_tick(float(df["close"].iloc[-1]), bundle.market)

            clamped_paths: list[list[dict[str, float]]] = []
            clamped_days_total = 0
            code_seed = sum(ord(ch) for ch in bundle.symbol) % 97
            samples = self.settings.kronos_samples

            with self._infer_lock:
                for k in range(samples):
                    seed = 42 + k * 17 + code_seed + horizon
                    torch.manual_seed(seed)
                    np.random.seed(seed)
                    pred_df = self._predictor.predict(
                        df=df[["open", "high", "low", "close", "volume"]],
                        x_timestamp=df["timestamps"],
                        y_timestamp=pd.Series(future_index),
                        pred_len=horizon,
                        T=0.85,
                        top_p=0.9,
                        sample_count=1,
                        verbose=False,
                    )
                    c_path, c_days = _clamp_sample_path(
                        pred_df, base_close, horizon, bundle.market
                    )
                    clamped_paths.append(c_path)
                    clamped_days_total += c_days

            days_out = _aggregate_paths(
                clamped_paths, future_dates, base_close, horizon, bundle.market
            )
            end_close = days_out[-1].close
            exp_pct = (
                round(((end_close - base_close) / base_close) * 100.0, 2)
                if base_close > 0
                else 0.0
            )
            return ModelForecastSummary(
                status="ok",
                model=self.settings.kronos_model,
                asOf=as_of,
                baseClose=base_close,
                endClose=end_close,
                expectedPct=exp_pct,
                direction=classify_direction(exp_pct),
                bandLowEnd=days_out[-1].bandLow,
                bandHighEnd=days_out[-1].bandHigh,
                limitClamped=clamped_days_total > 0,
                mode=f"ohlcv-samples-{samples}",
                latencySec=round(time.perf_counter() - t0, 2),
                days=days_out,
            )
        except Exception as exc:
            return ModelForecastSummary(
                status="error",
                model=self.settings.kronos_model,
                error=f"Kronos 推論失敗：{exc}",
                latencySec=round(time.perf_counter() - t0, 2),
                days=[],
            )

    def _mock_predict(
        self, bundle: StockDataBundle, horizon: int, t0: float
    ) -> ModelForecastSummary:
        last_date = dt.date.fromisoformat(bundle.as_of)
        future_dates = next_trading_dates(last_date, horizon, bundle.market)
        base_close = bundle.last_close
        closes = [b["close"] for b in bundle.bars[-20:]]
        momentum = (closes[-1] - closes[0]) / max(closes[0], 1e-6)
        step_drift = max(-0.012, min(0.015, momentum / 25.0 + 0.002))

        days: list[KronosDayForecast] = []
        prev = base_close
        for i, d_obj in enumerate(future_dates, start=1):
            ld, lu = calc_daily_limits(prev, bundle.market)
            raw_c = prev * (1.0 + step_drift + math.sin(i * 0.7) * 0.004)
            c = round_to_tick(min(lu, max(ld, raw_c)), bundle.market)
            o = round_to_tick(min(lu, max(ld, prev * 1.001)), bundle.market)
            h = round_to_tick(min(lu, max(o, c) * 1.01), bundle.market)
            l = round_to_tick(max(ld, min(o, c) * 0.99), bundle.market)
            spread = 0.012 * math.sqrt(i)
            bl = round_to_tick(min(c, c * (1.0 - spread)), bundle.market)
            bh = round_to_tick(max(c, c * (1.0 + spread)), bundle.market)
            days.append(
                KronosDayForecast(
                    date=d_obj.isoformat(),
                    open=o,
                    high=max(h, o, c),
                    low=min(l, o, c),
                    close=c,
                    bandLow=min(bl, c),
                    bandHigh=max(bh, c),
                )
            )
            prev = c

        end_close = days[-1].close
        exp_pct = round(((end_close - base_close) / base_close) * 100.0, 2)
        return ModelForecastSummary(
            status="ok",
            model=f"{self.settings.kronos_model} (mock)",
            asOf=bundle.as_of,
            baseClose=base_close,
            endClose=end_close,
            expectedPct=exp_pct,
            direction=classify_direction(exp_pct),
            bandLowEnd=days[-1].bandLow,
            bandHighEnd=days[-1].bandHigh,
            limitClamped=False,
            mode="mock-ohlcv",
            latencySec=round(time.perf_counter() - t0, 3),
            days=days,
        )


def _clamp_sample_path(
    path_df: Any, base_close: float, pred_len: int, market: MarketType
) -> tuple[list[dict[str, float]], int]:
    rows: list[dict[str, float]] = []
    prev_c = float(base_close)
    clamped_days = 0
    for i in range(pred_len):
        ld, lu = calc_daily_limits(prev_c, market)
        raw_o = float(path_df["open"].iloc[i])
        raw_h = float(path_df["high"].iloc[i])
        raw_l = float(path_df["low"].iloc[i])
        raw_c = float(path_df["close"].iloc[i])

        o = min(lu, max(ld, raw_o if math.isfinite(raw_o) else prev_c))
        c = min(lu, max(ld, raw_c if math.isfinite(raw_c) else prev_c))
        h = min(lu, max(ld, max(raw_h if math.isfinite(raw_h) else max(o, c), o, c)))
        l = min(lu, max(ld, min(raw_l if math.isfinite(raw_l) else min(o, c), o, c)))

        if (
            abs(o - raw_o) > 1e-6
            or abs(h - raw_h) > 1e-6
            or abs(l - raw_l) > 1e-6
            or abs(c - raw_c) > 1e-6
        ):
            clamped_days += 1

        rows.append({"open": o, "high": h, "low": l, "close": c})
        prev_c = c
    return rows, clamped_days


def _aggregate_paths(
    clamped_paths: list[list[dict[str, float]]],
    future_dates: list[dt.date],
    base_close: float,
    pred_len: int,
    market: MarketType,
) -> list[KronosDayForecast]:
    import numpy as np

    closes_mat = np.array([[row["close"] for row in p] for p in clamped_paths], dtype=float)
    band_lows = np.percentile(closes_mat, 15, axis=0)
    band_highs = np.percentile(closes_mat, 85, axis=0)

    days_out: list[KronosDayForecast] = []
    prev_c = base_close
    for i in range(pred_len):
        ld, lu = calc_daily_limits(prev_c, market)
        raw_o = float(np.median([p[i]["open"] for p in clamped_paths]))
        raw_h = float(np.median([p[i]["high"] for p in clamped_paths]))
        raw_l = float(np.median([p[i]["low"] for p in clamped_paths]))
        raw_c = float(np.median([p[i]["close"] for p in clamped_paths]))

        po = round_to_tick(min(lu, max(ld, raw_o)), market)
        pc = round_to_tick(min(lu, max(ld, raw_c)), market)
        ph = round_to_tick(min(lu, max(ld, max(raw_h, po, pc))), market)
        pl = round_to_tick(min(lu, max(ld, min(raw_l, po, pc))), market)
        ph = max(ph, po, pc)
        pl = min(pl, po, pc)

        bl = min(round_to_tick(min(float(band_lows[i]), pc), market), pc)
        bh = max(round_to_tick(max(float(band_highs[i]), pc), market), pc)
        days_out.append(
            KronosDayForecast(
                date=future_dates[i].isoformat(),
                open=po,
                high=ph,
                low=pl,
                close=pc,
                bandLow=bl,
                bandHigh=bh,
            )
        )
        prev_c = pc
    return days_out
