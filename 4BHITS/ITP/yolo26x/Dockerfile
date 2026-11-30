# syntax=docker/dockerfile:1.7
# ==============================================================================
# FLL Robot Game Livestream & Vision Tracker (Lightweight ONNX Runtime Image)
# ~350 MB multi-stage build (for NVIDIA DGX Spark TensorRT, use Dockerfile.dgx)
# ==============================================================================
FROM node:22-slim AS frontend-builder

WORKDIR /workspace/fll-robot-game-livestream

COPY fll-robot-game-livestream/package.json ./
RUN npm install --no-audit --no-fund

COPY fll-robot-game-livestream/ ./
COPY fll-vision/src/app/static /workspace/fll-vision/src/app/static
RUN npm run build:css && npm run build

# ------------------------------------------------------------------------------
# Stage 2: Slim Python 3.15 + OpenCV DNN (ONNX) + FastAPI
# ------------------------------------------------------------------------------
FROM python:3.15-slim AS runtime

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SERVE_STATIC_FRONTEND=1 \
    FRONTEND_PORT=3000 \
    BACKEND_PORT=8002 \
    PYTHONPATH=/app:/app/fll-vision

RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgomp1 \
    ffmpeg \
    v4l-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app
COPY --from=frontend-builder /workspace/fll-robot-game-livestream/dist /app/fll-robot-game-livestream/dist
COPY --from=frontend-builder /workspace/fll-vision/src/app/static/controller.css /app/fll-vision/src/app/static/controller.css

RUN mkdir -p /app/videos /app/models /app/runs /app/dataset/raw

EXPOSE 3000 8002

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8002/api/state', timeout=3)" || exit 1

ENTRYPOINT ["python3", "run.py"]
