"""Integration tests for FastAPI forecast API, X-API-Key auth, cache, and PWA routes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def _make_test_client(tmp_path: Path, api_key: str = "secret-test-key") -> TestClient:
    settings = Settings(
        app_api_key=api_key,
        gemini_api_key="",
        gemini_model="gemini-helium",
        hf_token="",
        kronos_model="NeoQuasar/Kronos-small",
        kronos_tokenizer="NeoQuasar/Kronos-Tokenizer-base",
        timesfm_model="google/timesfm-3.0-pytorch",
        kronos_lookback=120,
        kronos_samples=3,
        timesfm_lookback=128,
        timesfm_symmetric=True,
        preload_models=False,
        cache_db_path=tmp_path / "cache.sqlite3",
        cache_ttl_seconds=3600,
        rate_limit_per_minute=30,
        mock_models=True,
        cors_origins=("*",),
    )
    return TestClient(create_app(settings))


def test_health_and_pwa_assets(tmp_path: Path):
    client = _make_test_client(tmp_path)

    r_health = client.get("/v1/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["status"] == "ok"
    assert body["authRequired"] is True
    assert body["mockModels"] is True

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "PulseForecast" in r_home.text

    r_manifest = client.get("/manifest.webmanifest")
    assert r_manifest.status_code == 200
    assert r_manifest.json()["display"] == "standalone"

    r_sw = client.get("/sw.js")
    assert r_sw.status_code == 200
    assert "pulseforecast-shell" in r_sw.text


def test_api_key_enforcement(tmp_path: Path):
    client = _make_test_client(tmp_path, api_key="my-strong-key")

    r_missing = client.post("/v1/forecast", json={"symbol": "2330", "horizon": 5})
    assert r_missing.status_code == 401

    r_wrong = client.post(
        "/v1/forecast",
        headers={"X-API-Key": "wrong-key"},
        json={"symbol": "2330", "horizon": 5},
    )
    assert r_wrong.status_code == 401


def test_tw_and_us_forecast_5d_10d_and_cache(tmp_path: Path):
    client = _make_test_client(tmp_path, api_key="my-strong-key")
    headers = {"X-API-Key": "my-strong-key"}

    # First call: TW 2330 5-day
    r1 = client.post("/v1/forecast", headers=headers, json={"symbol": "2330", "horizon": 5})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["cached"] is False
    assert d1["meta"]["market"] == "TW"
    assert d1["meta"]["currency"] == "TWD"
    assert d1["meta"]["dailyLimitPct"] == 10
    assert len(d1["kronos"]["days"]) == 5
    assert len(d1["timesfm"]["days"]) == 5
    assert d1["aiSummary"]["source"] == "rule_based"
    assert d1["aiSummary"]["headline"]
    assert d1["structure_diagnosis"] is not None
    assert d1["structure_diagnosis"]["window_bars"] == 65
    assert d1["structure_diagnosis"]["bars_analyzed"] == 65
    assert d1["structure_diagnosis_by_window"] is not None
    assert set(d1["structure_diagnosis_by_window"].keys()) == {"65", "45"}
    assert d1["structure_diagnosis_by_window"]["65"]["window_bars"] == 65
    assert d1["structure_diagnosis_by_window"]["45"]["window_bars"] == 45
    assert d1["structure_diagnosis_by_window"]["45"]["bars_analyzed"] == 45
    assert 1 <= d1["structure_diagnosis"]["iching_stage"]["stage_id"] <= 6
    assert d1["structure_diagnosis"]["divergence_alert"]["level"] in {"green", "yellow", "orange", "red"}

    # Second identical call hits SQLite cache
    r2 = client.post("/v1/forecast", headers=headers, json={"symbol": "2330", "horizon": 5})
    assert r2.status_code == 200
    assert r2.json()["cached"] is True

    # US NVDA 10-day forecast
    r3 = client.post("/v1/forecast", headers=headers, json={"symbol": "NVDA", "horizon": 10})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["meta"]["market"] == "US"
    assert d3["meta"]["currency"] == "USD"
    assert d3["meta"]["dailyLimitPct"] == 18
    assert len(d3["kronos"]["days"]) == 10
    assert len(d3["timesfm"]["days"]) == 10
    assert d3["structure_diagnosis"] is not None
    assert d3["structure_diagnosis"]["window_bars"] == 65
    assert d3["structure_diagnosis"]["bars_analyzed"] == 65
    assert set(d3["structure_diagnosis_by_window"].keys()) == {"65", "45"}
