"""Modal.com serverless deployment entrypoint for PulseForecast (FastAPI + Android PWA).

Deploy with:
    pip install modal
    modal setup
    modal deploy modal_app.py

Required Modal Secret named `pulseforecast-secrets` with keys:
    - APP_API_KEY: your chosen password/key to protect the forecast API
    - HF_TOKEN: Hugging Face Read token (after accepting google/timesfm-3.0-pytorch terms)
    - GEMINI_API_KEY: Google AI Studio API key (optional; can also be supplied from PWA settings)
"""

from __future__ import annotations

from pathlib import Path

import modal

APP_NAME = "pulseforecast"
SECRET_NAME = "pulseforecast-secrets"
HF_CACHE_VOLUME_NAME = "pulseforecast-hf-cache"
HF_CACHE_MOUNT_PATH = "/cache/huggingface"

LOCAL_APP_DIR = Path(__file__).resolve().parent / "app"
LOCAL_REQ_FILE = Path(__file__).resolve().parent / "requirements.txt"

app = modal.App(APP_NAME)
hf_cache_vol = modal.Volume.from_name(HF_CACHE_VOLUME_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("git", "ca-certificates")
    .pip_install("torch", index_url="https://download.pytorch.org/whl/cpu")
    .pip_install_from_requirements(str(LOCAL_REQ_FILE))
    .env(
        {
            "PYTHONUNBUFFERED": "1",
            "HF_HOME": HF_CACHE_MOUNT_PATH,
            "HF_HUB_CACHE": f"{HF_CACHE_MOUNT_PATH}/hub",
            "APP_DATA_DIR": "/tmp/pulseforecast_data",
            "PRELOAD_MODELS": "true",
        }
    )
    .add_local_dir(LOCAL_APP_DIR, remote_path="/root/app")
)


@app.function(
    image=image,
    cpu=4.0,
    memory=8192,
    timeout=300,
    scaledown_window=300,
    max_containers=1,
    volumes={HF_CACHE_MOUNT_PATH: hf_cache_vol},
    secrets=[modal.Secret.from_name(SECRET_NAME)],
)
@modal.concurrent(max_inputs=16)
@modal.asgi_app()
def web():
    """Serve both the FastAPI forecast API and the Android-first PWA on a single HTTPS URL."""
    import sys

    if "/root" not in sys.path:
        sys.path.insert(0, "/root")

    from app.main import create_app

    return create_app()


@app.function(
    image=image,
    cpu=2.0,
    memory=8192,
    timeout=600,
    volumes={HF_CACHE_MOUNT_PATH: hf_cache_vol},
    secrets=[modal.Secret.from_name(SECRET_NAME)],
)
def download_weights() -> dict[str, str]:
    """One-time helper to pre-download Kronos & TimesFM 3.0 weights into the persistent Modal Volume.

    Run via:
        modal run modal_app.py::download_weights
    """
    import os
    import sys

    if "/root" not in sys.path:
        sys.path.insert(0, "/root")

    from app.config import Settings
    from app.engine.kronos_runner import KronosRunner
    from app.engine.timesfm_runner import TimesFMRunner

    cfg = Settings.from_env()
    if cfg.hf_token and not os.environ.get("HF_TOKEN"):
        os.environ["HF_TOKEN"] = cfg.hf_token

    results: dict[str, str] = {}
    for name, runner in (("kronos", KronosRunner(cfg)), ("timesfm", TimesFMRunner(cfg))):
        try:
            runner.ensure_loaded()
            results[name] = "ready"
        except Exception as exc:
            results[name] = f"error: {exc}"

    hf_cache_vol.commit()
    print("Model weight cache status:", results)
    return results
