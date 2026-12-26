"""Thread-safe singleton runner for Google Research TimesFM 3.0 forecasting."""

from __future__ import annotations

import datetime as dt
import math
import os
import threading
import time
import warnings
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
from app.schemas import ModelForecastSummary, TimesFMDayForecast


def align_series_by_dates(dates: list[str], date_map: dict[str, float]) -> list[float] | None:
    """Align external market covariate series to stock dates using forward-fill and leading backfill."""
    if not dates or not date_map:
        return None
    sorted_keys = sorted(date_map.keys())
    aligned: list[float | None] = []
    last_val: float | None = None

    for d in dates:
        v = date_map.get(d)
        if v is not None:
            last_val = v
            aligned.append(v)
        elif last_val is not None:
            aligned.append(last_val)
        else:
            prior = None
            for k in sorted_keys:
                if k <= d:
                    prior = date_map[k]
                else:
                    break
            if prior is not None:
                last_val = prior
                aligned.append(prior)
            else:
                aligned.append(None)

    first_valid = next((x for x in aligned if x is not None), None)
    if first_valid is None:
        return None
    return [float(first_valid if x is None else x) for x in aligned]


def build_covariates_matrix(
    bars: list[dict[str, Any]],
    covariates: dict[str, dict[str, float]],
) -> tuple[Any, str]:
    """Build [num_covs, context_len] float32 array for TimesFM 3.0 past_only_covariates."""
    import numpy as np

    dates = [str(b["date"]) for b in bars]
    opens = [float(b["open"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    log_vols = [math.log1p(max(0.0, float(b.get("volume", 0.0)))) for b in bars]

    channels: list[list[float]] = [opens, highs, lows, log_vols]
    used_indices: list[str] = []

    for idx_name, idx_map in covariates.items():
        aligned = align_series_by_dates(dates, idx_map)
        if aligned is not None:
            channels.append(aligned)
            used_indices.append(idx_name)

    mode = "covariates-ohlcv"
    if used_indices:
        mode += "+" + "+".join(used_indices)
    return np.asarray(channels, dtype=np.float32), mode


class TimesFMRunner:
    """Lazy/preloaded singleton wrapper around google/timesfm-3.0-pytorch."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self._forecaster: Any = None
        self._median_idx: int = 4
        self.state: str = "mock" if settings.mock_models else "not_loaded"
        self.last_error: str | None = None

    def ensure_loaded(self) -> None:
        if self.settings.mock_models:
            self.state = "mock"
            return
        if self._forecaster is not None:
            return
        with self._load_lock:
            if self._forecaster is not None:
                return
            self.state = "loading"
            self.last_error = None
            try:
                if self.settings.hf_token and not os.environ.get("HF_TOKEN"):
                    os.environ["HF_TOKEN"] = self.settings.hf_token

                from timesfm3.torch.evaluator import TimesFM3Evaluator

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    self._forecaster = TimesFM3Evaluator.from_pretrained(
                        self.settings.timesfm_model,
                        device="cpu",
                        per_core_batch_size=1,
                    )
                self._median_idx = int(
                    getattr(self._forecaster.config, "median_quantile_index", 4)
                )
                self.state = "ready"
            except Exception as exc:
                self.state = "error"
                msg = str(exc)
                if "401" in msg or "403" in msg or "gated" in msg.lower():
                    msg = (
                        f"{msg}（請確認已在 Hugging Face 同意 google/timesfm-3.0-pytorch "
                        "條款並於 Space Secrets 設定 HF_TOKEN）"
                    )
                self.last_error = msg
                raise RuntimeError(msg) from exc

    def status_dict(self) -> dict[str, str | None]:
        return {
            "state": self.state,
            "model": self.settings.timesfm_model,
            "error": self.last_error,
        }

    def predict(self, bundle: StockDataBundle, horizon: int) -> ModelForecastSummary:
        t0 = time.perf_counter()
        if self.settings.mock_models:
            return self._mock_predict(bundle, horizon, t0)

        try:
            self.ensure_loaded()
            import numpy as np

            use_bars = bundle.bars[-self.settings.timesfm_lookback :]
            if len(use_bars) < 32:
                raise ValueError("TimesFM 3.0 推論至少需要 32 根有效日 K。")

            as_of = str(use_bars[-1]["date"])
            last_date = dt.date.fromisoformat(as_of)
            future_dates = next_trading_dates(last_date, horizon, bundle.market)
            base_close = round_to_tick(float(use_bars[-1]["close"]), bundle.market)
            closes_arr = np.asarray([float(b["close"]) for b in use_bars], dtype=np.float32)
            cov_arr, mode_label = build_covariates_matrix(use_bars, bundle.covariates)

            with self._infer_lock:
                try:
                    outputs = list(
                        self._forecaster.predict_batch(
                            contexts=[closes_arr],
                            horizon=horizon,
                            past_only_covariates=[cov_arr],
                            ts_ids=[bundle.symbol],
                            return_quantiles=True,
                            use_symmetric_averaging=self.settings.timesfm_symmetric,
                            make_positive=True,
                            sort_quantiles=True,
                        )
                    )
                except Exception:
                    mode_label = "univariate-close-fallback"
                    outputs = list(
                        self._forecaster.predict_batch(
                            contexts=[closes_arr],
                            horizon=horizon,
                            past_only_covariates=None,
                            ts_ids=[bundle.symbol],
                            return_quantiles=True,
                            use_symmetric_averaging=self.settings.timesfm_symmetric,
                            make_positive=True,
                            sort_quantiles=True,
                        )
                    )

            out = outputs[0]
            days_out, clamped = _postprocess_timesfm(
                median_arr=out.forecast,
                quantiles_arr=out.quantiles,
                future_dates=future_dates,
                base_close=base_close,
                pred_len=horizon,
                market=bundle.market,
                median_idx=self._median_idx,
            )
            end_close = days_out[-1].close
            exp_pct = (
                round(((end_close - base_close) / base_close) * 100.0, 2)
                if base_close > 0
                else 0.0
            )
            return ModelForecastSummary(
                status="ok",
                model=self.settings.timesfm_model,
                asOf=as_of,
                baseClose=base_close,
                endClose=end_close,
                expectedPct=exp_pct,
                direction=classify_direction(exp_pct),
                bandLowEnd=days_out[-1].bandLow,
                bandHighEnd=days_out[-1].bandHigh,
                limitClamped=clamped,
                mode=mode_label,
                latencySec=round(time.perf_counter() - t0, 2),
                days=days_out,
            )
        except Exception as exc:
            return ModelForecastSummary(
                status="error",
                model=self.settings.timesfm_model,
                error=f"TimesFM 3.0 推論失敗：{exc}",
                latencySec=round(time.perf_counter() - t0, 2),
                days=[],
            )

    def _mock_predict(
        self, bundle: StockDataBundle, horizon: int, t0: float
    ) -> ModelForecastSummary:
        last_date = dt.date.fromisoformat(bundle.as_of)
        future_dates = next_trading_dates(last_date, horizon, bundle.market)
        base_close = bundle.last_close
        closes = [b["close"] for b in bundle.bars[-30:]]
        momentum = (closes[-1] - closes[0]) / max(closes[0], 1e-6)
        step_drift = max(-0.01, min(0.012, momentum / 32.0 + 0.0012))

        days: list[TimesFMDayForecast] = []
        prev = base_close
        for i, d_obj in enumerate(future_dates, start=1):
            ld, lu = calc_daily_limits(prev, bundle.market)
            raw_c = prev * (1.0 + step_drift + math.cos(i * 0.5) * 0.0025)
            c = round_to_tick(min(lu, max(ld, raw_c)), bundle.market)
            w_outer = 0.016 * math.sqrt(i)
            w_inner = 0.009 * math.sqrt(i)
            bl = min(c, round_to_tick(c * (1.0 - w_outer), bundle.market))
            p20 = min(c, max(bl, round_to_tick(c * (1.0 - w_inner), bundle.market)))
            bh = max(c, round_to_tick(c * (1.0 + w_outer), bundle.market))
            p80 = max(c, min(bh, round_to_tick(c * (1.0 + w_inner), bundle.market)))
            days.append(
                TimesFMDayForecast(
                    date=d_obj.isoformat(),
                    close=c,
                    bandLow=bl,
                    bandHigh=bh,
                    p20=p20,
                    p80=p80,
                )
            )
            prev = c

        end_close = days[-1].close
        exp_pct = round(((end_close - base_close) / base_close) * 100.0, 2)
        return ModelForecastSummary(
            status="ok",
            model=f"{self.settings.timesfm_model} (mock)",
            asOf=bundle.as_of,
            baseClose=base_close,
            endClose=end_close,
            expectedPct=exp_pct,
            direction=classify_direction(exp_pct),
            bandLowEnd=days[-1].bandLow,
            bandHighEnd=days[-1].bandHigh,
            limitClamped=False,
            mode="mock-covariates",
            latencySec=round(time.perf_counter() - t0, 3),
            days=days,
        )


def _postprocess_timesfm(
    median_arr: Any,
    quantiles_arr: Any | None,
    future_dates: list[dt.date],
    base_close: float,
    pred_len: int,
    market: MarketType,
    median_idx: int = 4,
) -> tuple[list[TimesFMDayForecast], bool]:
    days_out: list[TimesFMDayForecast] = []
    prev_c = float(base_close)
    prev_bl = float(base_close)
    prev_bh = float(base_close)
    clamped_any = False

    for i in range(pred_len):
        ld_c, lu_c = calc_daily_limits(prev_c, market)
        ld_bl, _ = calc_daily_limits(prev_bl, market)
        _, lu_bh = calc_daily_limits(prev_bh, market)

        raw_c = float(median_arr[i])
        if not math.isfinite(raw_c) or raw_c <= 0:
            raw_c = prev_c

        if quantiles_arr is not None and len(quantiles_arr) > i:
            q_row = quantiles_arr[i]
            n_q = len(q_row)
            raw_p10 = float(q_row[0]) if n_q >= 1 else raw_c
            raw_p20 = float(q_row[1]) if n_q >= 2 else raw_p10
            raw_p50 = float(q_row[min(median_idx, n_q - 1)]) if n_q >= 1 else raw_c
            raw_p80 = float(q_row[n_q - 2]) if n_q >= 2 else raw_c
            raw_p90 = float(q_row[n_q - 1]) if n_q >= 1 else raw_c
            if not (math.isfinite(raw_c) and raw_c > 0) and math.isfinite(raw_p50) and raw_p50 > 0:
                raw_c = raw_p50
        else:
            raw_p10 = raw_c * 0.97
            raw_p20 = raw_c * 0.985
            raw_p80 = raw_c * 1.015
            raw_p90 = raw_c * 1.03

        c_clamped = min(lu_c, max(ld_c, raw_c))
        if abs(c_clamped - raw_c) > 1e-6:
            clamped_any = True

        bl_clamped = min(c_clamped, max(ld_bl, raw_p10))
        bh_clamped = max(c_clamped, min(lu_bh, raw_p90))
        if (raw_p10 < ld_bl and abs(bl_clamped - raw_p10) > 1e-6) or (
            raw_p90 > lu_bh and abs(bh_clamped - raw_p90) > 1e-6
        ):
            clamped_any = True

        p20_clamped = min(c_clamped, max(bl_clamped, raw_p20))
        p80_clamped = max(c_clamped, min(bh_clamped, raw_p80))

        pc = round_to_tick(c_clamped, market)
        bl = min(round_to_tick(bl_clamped, market), pc)
        p20 = min(max(round_to_tick(p20_clamped, market), bl), pc)
        bh = max(round_to_tick(bh_clamped, market), pc)
        p80 = max(min(round_to_tick(p80_clamped, market), bh), pc)

        days_out.append(
            TimesFMDayForecast(
                date=future_dates[i].isoformat(),
                close=pc,
                bandLow=bl,
                bandHigh=bh,
                p20=p20,
                p80=p80,
            )
        )
        prev_c = pc
        prev_bl = bl
        prev_bh = bh

    return days_out, clamped_any
