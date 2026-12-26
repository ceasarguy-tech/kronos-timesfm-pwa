# Hugging Face Spaces Docker image (CPU-basic 16GB RAM, port 7860, non-root uid=1000)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=7860 \
    HOME=/home/user \
    HF_HOME=/home/user/.cache/huggingface \
    APP_DATA_DIR=/home/user/data \
    PRELOAD_MODELS=true

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user required by Hugging Face Spaces
RUN useradd -m -u 1000 user \
    && mkdir -p /home/user/app /home/user/.cache/huggingface /home/user/data \
    && chown -R user:user /home/user

WORKDIR /home/user/app

# Install CPU-only PyTorch first to keep image size compact and fast on HF CPU Spaces
RUN pip install --upgrade pip \
    && pip install --index-url https://download.pytorch.org/whl/cpu torch

COPY --chown=user:user requirements.txt ./
RUN pip install -r requirements.txt

COPY --chown=user:user app ./app

USER user
EXPOSE 7860

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
