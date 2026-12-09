# syntax=docker/dockerfile:1.7
# ==============================================================================
# FLL Robot Game Livestream & Vision Tracker (Lightweight Single Container)
# Multi-stage build (~350 MB): Vite + Tailwind CSS + Python 3.15 OpenCV DNN ONNX
# For NVIDIA DGX Spark (GB10 CUDA / TensorRT), use Dockerfile.dgx + docker-compose.dgx.yml
# ==============================================================================
ARG PYTHON_VERSION=3.15

# ------------------------------------------------------------------------------
# Stage 1: Build Vite Video Wall bundle & Tailwind Control Studio CSS
# ------------------------------------------------------------------------------
FROM node:22-slim AS frontend-builder

WORKDIR /workspace/fll-robot-game-livestream

COPY fll-robot-game-livestream/package.json fll-robot-game-livestream/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY fll-robot-game-livestream/ ./
COPY fll-vision/src/app/static /workspace/fll-vision/src/app/static
RUN npm run build:css && npm run build

# ------------------------------------------------------------------------------
# Stage 2: Slim Python Runtime + OpenCV DNN (ONNX) + FastAPI
# ------------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SERVE_STATIC_FRONTEND=1 \
    SKIP_AUTO_INSTALL=1 \
    FRONTEND_PORT=3000 \
    BACKEND_PORT=8002 \
    LOG_LEVEL=warning \
    PYTHONPATH=/app:/app/fll-vision

RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgomp1 \
    ffmpeg \
    v4l-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python3 -c "import cv2, numpy, yaml, fastapi, uvicorn, websockets; print('Slim Runtime OK:', cv2.__version__, numpy.__version__)"

COPY . /app
COPY --from=frontend-builder /workspace/fll-robot-game-livestream/dist /app/fll-robot-game-livestream/dist
COPY --from=frontend-builder /workspace/fll-vision/src/app/static/controller.css /app/fll-vision/src/app/static/controller.css

RUN mkdir -p /app/videos /app/models /app/runs /app/dataset/raw

EXPOSE 3000 8002

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python3 -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"BACKEND_PORT\", \"8002\")}/api/state', timeout=3)" || exit 1

ENTRYPOINT ["python3", "run.py"]
