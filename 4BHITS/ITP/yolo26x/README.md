# FLL Robot Game Livestream & Vision Tracker

A unified real-time computer vision system for FIRST LEGO League (FLL) tables. Combines an automated dual-table OBS/Livestream video wall, high-speed FastAPI vision backend, secure Tailwind CSS Match Control Studio, and a lightweight ONNX-powered LEGO robot tracker with predictive Kalman camera tracking.

Supports **Python 3.15.2** across **Windows**, **Linux**, and **macOS** with automatic hardware acceleration (native **OpenCV DNN ONNX** on Python 3.15+, optional **ONNX Runtime** on Python <3.15, **NVIDIA CUDA / TensorRT**, **Apple MPS**, and **CPU**).

---

## 1. One-Command Quick Start (`run.py`)

Clone the repo and run a single file with **Python 3.15.2** — no multi-GB PyTorch/CUDA downloads or `npm install` required:

- **Windows**:
  ```powershell
  py -3.15 run.py
  ```
- **Linux / macOS**:
  ```bash
  python3.15 run.py
  ```

On first launch, [`run.py`](./run.py) automatically:
1. Creates `.env` from [`.env.example`](./.env.example) if missing.
2. Checks and installs any missing lightweight runtime dependencies from [`requirements.txt`](./requirements.txt) (~65 MB total: OpenCV Headless with built-in DNN ONNX inference, NumPy, FastAPI, Uvicorn, WebSockets).
3. Starts both servers concurrently:
   - **Video Wall / OBS Display (Read-Only)**: `http://localhost:3000` (served from the pre-built Vite bundle in [`fll-robot-game-livestream/dist/`](./fll-robot-game-livestream/dist/))
   - **Match Control Studio (Secure)**: `http://<YOUR-LAN-IP>:8002`

*(If you prefer manual installation beforehand, run `pip install -r requirements.txt` first. Use `python run.py --dev` to run the Vite dev server, or `python run.py --no-install` to skip the startup package check.)*

---

## 2. Security & `.env` Configuration

Edit `.env` to configure your video source and Control Studio password:

```env
VIDEO_SOURCE=0
CONTROL_PASSWORD=your-strong-password
```

- **If `CONTROL_PASSWORD` is left blank**, the server generates a secure temporary password and prints it once in the terminal on startup.
- All mutating and camera-calibration/recording endpoints on `:8002` are protected server-side with **PBKDF2-HMAC-SHA256** verification, signed **`HttpOnly` + `SameSite=Lax`** session cookies, **`X-CSRF-Token`** validation, login brute-force rate limiting (`429` after 5 failed attempts), strict CORS, and a strict `Content-Security-Policy`.
- The Video Wall (`:3000`) uses only public read-only state/stream endpoints (`GET /api/state`, `WS /ws`, `GET /video-stream/*`).

---

## 3. Core Features

### Predictive Kalman Tracking & Last-Position Hold
- **2D Constant-Velocity Kalman Filter**: Smoothly predicts robot motion between detection ticks at 60 FPS and applies bounded velocity look-ahead while driving so spectators see ahead of the robot's path.
- **Last-Position Hold**: When the robot stops or is temporarily occluded, velocity damps smoothly to zero and the camera stays focused on its **last known position** for up to 15 seconds (zooming back out only after extended absence or on Match Reset / Reset Zoom).
- The Control Studio live preview shows the green robot box alongside a cyan prediction aim crosshair and velocity vector while keeping the Video Wall broadcast feed completely clean.

### Tailwind CSS Control Studio (`:8002`)
- **Dark Broadcast Studio UI** with an instant **Dark / Light theme toggle** and offline-compiled Tailwind CSS (works without internet at tournament venues).
- **Live Whole-Camera View & Robot Drive Areas**: Always shows the full uncropped camera/video picture right on the Control Studio with draggable/resizable **Red** and **Blue** drive-area boxes overlaid directly on top.
- **Hot-Plug Camera & Video Selection**: Automatically detects newly plugged-in USB cameras while running (`Scan Cameras` + 4s auto-scan) and lets you switch live between any connected camera, any recording in `videos/`, or a custom RTSP/file path without restarting.
- Also includes Match Timer + 10s Pre-Countdown, Team Assignment & Swap, Live Tracker Streams, Raw Camera Recording, Team Roster `.txt` import/editor, and Video Wall Framing switcher.

### Aspect-Preserving Video Wall Framing (`:3000`)
- Eliminates idle full-table squishing (`object-fit: fill`) with three live-switchable framing modes controlled from the Control Studio:
  - **Ambient Fill** *(default)*: Full table at true aspect ratio centered over a soft blurred ambient backdrop.
  - **Fit (Bars)**: Full table at true aspect ratio with clean dark letterbox bars.
  - **Cover**: Edge-to-edge fill at true aspect ratio.

---

## 4. Docker Deployment

- **Standard Lightweight Image (Python 3.15, ~300 MB)**:
  ```bash
  cp .env.example .env
  docker compose up -d --build
  ```
- **NVIDIA DGX Spark (GB10 TensorRT)**:
  ```bash
  DOCKERFILE=Dockerfile.dgx docker compose up -d --build
  ```

---

## 5. Optional: Custom Model Training & TensorRT Export

Only needed if you want to train a new detector on custom labeled footage or export a hardware-specific TensorRT `.engine`:

```bash
pip install -r requirements-train.txt
python run.py extract --video-dir videos --auto-label
python run.py train
python run.py export        # Exports models/best.onnx (or pass --export-only best.pt for .engine)
python run.py track         # Standalone OpenCV debug window
```

---

## 6. Running Automated Tests

```bash
python -m pytest -v tests/test_upgrades.py
```
