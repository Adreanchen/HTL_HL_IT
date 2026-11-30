"""
run.py — Single-File Launcher for FLL Vision & Livestream
---------------------------------------------------------
Run the entire project (auto-bootstrapping lightweight runtime dependencies if missing,
Video Wall Livestream on :3000, and Secure Control Studio on :8002) with one command:

    python run.py

Optional flags & subcommands:
    python run.py --dev                       # Run Vite dev server instead of pre-built static dist/
    python run.py --no-install                # Skip automatic pip check/install on startup
    python run.py extract --video match.mp4   # 1. Extract frames to dataset/raw/
    python run.py train                       # 2. Train YOLO model (requires requirements-train.txt)
    python run.py export                      # 3. Export best.pt to ONNX & TensorRT (.engine on CUDA)
    python run.py track                       # 4. Run standalone OpenCV live tracker window
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from multiprocessing import freeze_support
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VISION_DIR = os.path.join(ROOT_DIR, "fll-vision")
FRONTEND_DIR = os.path.join(ROOT_DIR, "fll-robot-game-livestream")
FRONTEND_DIST_DIR = os.path.join(FRONTEND_DIR, "dist")
FRONTEND_LEGACY_BUILD_DIR = os.path.join(FRONTEND_DIR, "build")
REQUIREMENTS_FILE = os.path.join(ROOT_DIR, "requirements.txt")

_RUNTIME_MODULES = (
	"cv2",
	"numpy",
	"yaml",
	"fastapi",
	"uvicorn",
	"websockets",
)


def _ensure_env_file() -> None:
	"""Create .env from .env.example on first run if missing."""
	env_path = os.path.join(ROOT_DIR, ".env")
	example_path = os.path.join(ROOT_DIR, ".env.example")
	if not os.path.isfile(env_path) and os.path.isfile(example_path):
		try:
			shutil.copy2(example_path, env_path)
			print("[SETUP] Created .env from .env.example (edit CONTROL_PASSWORD in .env to customize login).")
		except Exception as exc:
			print(f"[WARN] Could not create .env automatically: {exc}")


def _ensure_runtime_dependencies(skip_install: bool = False) -> None:
	"""Auto-install lightweight runtime packages from requirements.txt (~80 MB) if any are missing."""
	if skip_install or os.environ.get("SKIP_AUTO_INSTALL", "").strip().lower() in ("1", "true", "yes"):
		return
	missing = [mod for mod in _RUNTIME_MODULES if importlib.util.find_spec(mod) is None]
	if not missing:
		return
	if not os.path.isfile(REQUIREMENTS_FILE):
		raise FileNotFoundError(f"Missing runtime dependencies ({', '.join(missing)}) and requirements.txt not found.")
	print(f"[SETUP] Missing runtime packages ({', '.join(missing)}). Installing lightweight requirements (~80 MB)...")
	subprocess.run([sys.executable, "-m", "pip", "install", "-r", REQUIREMENTS_FILE], cwd=ROOT_DIR, check=True)


def _resolve_frontend_bundle_dir() -> str:
	if os.path.isfile(os.path.join(FRONTEND_DIST_DIR, "index.html")):
		return FRONTEND_DIST_DIR
	if os.path.isfile(os.path.join(FRONTEND_LEGACY_BUILD_DIR, "index.html")):
		return FRONTEND_LEGACY_BUILD_DIR
	return FRONTEND_DIST_DIR


class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
	allow_reuse_address = True
	daemon_threads = True


class _SPAStaticHandler(SimpleHTTPRequestHandler):
	"""Serves the built React Video Wall bundle with SPA fallback to index.html."""

	def do_GET(self) -> None:
		rel_path = urlsplit(self.path).path.lstrip("/")
		target = os.path.join(self.directory, rel_path)
		if rel_path and not os.path.exists(target):
			self.path = "/index.html"
		super().do_GET()

	def end_headers(self) -> None:
		if self.path in ("/", "/index.html"):
			self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
		super().end_headers()

	def log_message(self, format: str, *args) -> None:
		pass


def get_lan_ip() -> str:
	try:
		with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
			s.connect(("8.8.8.8", 80))
			return s.getsockname()[0]
	except Exception:
		return "localhost"


def run_vision_backend() -> None:
	"""Runs the FLL Vision & Match Control FastAPI server on port 8002."""
	if VISION_DIR not in sys.path:
		sys.path.insert(0, VISION_DIR)
	existing_py_path = os.environ.get("PYTHONPATH", "")
	if VISION_DIR not in existing_py_path.split(os.pathsep):
		os.environ["PYTHONPATH"] = (
			f"{VISION_DIR}{os.pathsep}{existing_py_path}" if existing_py_path else VISION_DIR
		)
	os.chdir(VISION_DIR)
	import uvicorn
	from src.app.logging import setup_logging
	from src.app.main import app, pipeline

	port = int(os.environ.get("BACKEND_PORT", "8002"))
	log_level = os.environ.get("LOG_LEVEL", "warning").strip().lower()
	setup_logging()
	try:
		uvicorn.run(
			app,
			host="0.0.0.0",
			port=port,
			log_level=log_level,
			access_log=(log_level in ("debug", "info")),
			timeout_graceful_shutdown=2,
		)
	finally:
		pipeline.stop()


def run_static_frontend() -> None:
	"""Serves the pre-built React production bundle (zero Node.js required)."""
	bundle_dir = _resolve_frontend_bundle_dir()
	if not os.path.isfile(os.path.join(bundle_dir, "index.html")):
		raise FileNotFoundError(
			f"Static frontend build not found at '{bundle_dir}'. Run `npm run build` in '{FRONTEND_DIR}'."
		)
	port = int(os.environ.get("FRONTEND_PORT", "3000"))
	handler = partial(_SPAStaticHandler, directory=bundle_dir)
	server = _ReuseThreadingHTTPServer(("0.0.0.0", port), handler)

	def _handle_stop(signum, frame):
		raise KeyboardInterrupt()

	signal.signal(signal.SIGTERM, _handle_stop)
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
	finally:
		server.server_close()


def run_full_stack(dev_frontend: bool = False, skip_install: bool = False) -> None:
	"""Bootstraps runtime deps if needed and starts both Vision Backend (:8002) and Video Wall (:3000)."""
	_ensure_env_file()
	_ensure_runtime_dependencies(skip_install=skip_install)

	npm_cmd = "npm.cmd" if sys.platform.startswith("win") else "npm"
	frontend_port = int(os.environ.get("FRONTEND_PORT", "3000"))
	backend_port = int(os.environ.get("BACKEND_PORT", "8002"))

	bundle_dir = _resolve_frontend_bundle_dir()
	has_static_bundle = os.path.isfile(os.path.join(bundle_dir, "index.html"))
	force_static = os.environ.get("SERVE_STATIC_FRONTEND", "").strip().lower() in ("1", "true", "yes")
	use_static_frontend = force_static or (has_static_bundle and not dev_frontend)

	# Only install node_modules if explicitly running Vite dev mode
	if not use_static_frontend:
		node_modules = os.path.join(FRONTEND_DIR, "node_modules")
		if os.path.isdir(FRONTEND_DIR) and not os.path.isdir(node_modules):
			if shutil.which(npm_cmd) is None:
				raise RuntimeError("npm is required for --dev mode, or build static dist/ first.")
			print("[SETUP] Installing lightweight Vite frontend packages...")
			subprocess.run([npm_cmd, "install"], cwd=FRONTEND_DIR, check=True)

	lan_ip = get_lan_ip()
	print("=" * 68)
	print("  FLL ROBOT GAME LIVESTREAM & VISION TRACKER")
	print("=" * 68)
	print(f"  Video Wall / OBS Display : http://{lan_ip}:{frontend_port}" + (" (static)" if use_static_frontend else " (dev)"))
	print(f"  Control Studio (Secure)  : http://{lan_ip}:{backend_port}")
	print("  Press Ctrl+C (or send SIGTERM) to stop everything.")
	print("=" * 68, flush=True)

	def _handle_sigterm(signum, frame):
		raise KeyboardInterrupt()

	signal.signal(signal.SIGTERM, _handle_sigterm)

	procs = []
	try:
		# 1. Start Vision Backend (Port 8002)
		vision_proc = subprocess.Popen(
			[sys.executable, os.path.abspath(__file__), "--backend"],
			cwd=ROOT_DIR,
		)
		procs.append(vision_proc)

		# 2. Start Frontend Video Wall (Port 3000)
		if use_static_frontend and has_static_bundle:
			frontend_proc = subprocess.Popen(
				[sys.executable, os.path.abspath(__file__), "--frontend"],
				cwd=ROOT_DIR,
			)
			procs.append(frontend_proc)
		elif os.path.isdir(FRONTEND_DIR):
			env = os.environ.copy()
			env.setdefault("BROWSER", "none")
			env.setdefault("PORT", str(frontend_port))
			frontend_proc = subprocess.Popen(
				[npm_cmd, "run", "dev"],
				cwd=FRONTEND_DIR,
				env=env,
			)
			procs.append(frontend_proc)

		# Monitor child processes until interrupted
		while True:
			for p in procs:
				if p.poll() is not None:
					raise RuntimeError(f"Process (PID {p.pid}) exited with code {p.returncode}.")
			time.sleep(0.5)

	except KeyboardInterrupt:
		pass
	except Exception as exc:
		print(f"\n[ERROR] Shutting down ({exc})...", flush=True)
	finally:
		for p in procs:
			if p.poll() is None:
				try:
					if sys.platform.startswith("win"):
						subprocess.run(
							["taskkill", "/F", "/T", "/PID", str(p.pid)],
							stdout=subprocess.DEVNULL,
							stderr=subprocess.DEVNULL,
						)
					else:
						p.terminate()
				except Exception:
					pass
		if not sys.platform.startswith("win"):
			for p in procs:
				if p.poll() is None:
					try:
						p.wait(timeout=5)
					except subprocess.TimeoutExpired:
						p.kill()


def main() -> None:
	freeze_support()
	args = sys.argv[1:]
	dev_frontend = "--dev" in args
	skip_install = "--no-install" in args
	clean_args = [a for a in args if a not in ("--dev", "--no-install")]

	if clean_args:
		cmd = clean_args[0].lower()
		rest = clean_args[1:]
		if cmd == "--backend":
			run_vision_backend()
			return
		elif cmd == "--frontend":
			run_static_frontend()
			return
		elif cmd == "extract":
			_ensure_runtime_dependencies(skip_install=skip_install)
			sys.exit(subprocess.call([sys.executable, os.path.join(ROOT_DIR, "1_extract_frames.py"), *rest]))
		elif cmd == "train":
			sys.exit(subprocess.call([sys.executable, os.path.join(ROOT_DIR, "2_train_model.py"), *rest]))
		elif cmd == "export":
			default_weights = "best.pt" if os.path.isfile(os.path.join(ROOT_DIR, "best.pt")) else os.path.join("models", "best.pt")
			if rest and rest[0] == "--onnx":
				weights = rest[1] if len(rest) > 1 else default_weights
				target = ["--export-onnx", weights]
			elif rest:
				target = ["--export-only", *rest]
			else:
				target = ["--export-onnx", default_weights]
			sys.exit(subprocess.call([sys.executable, os.path.join(ROOT_DIR, "2_train_model.py"), *target]))
		elif cmd == "track":
			_ensure_runtime_dependencies(skip_install=skip_install)
			sys.exit(subprocess.call([sys.executable, os.path.join(ROOT_DIR, "3_live_tracking.py"), *rest]))
		elif cmd in ("-h", "--help", "help"):
			print(__doc__.strip())
			return

	run_full_stack(dev_frontend=dev_frontend, skip_install=skip_install)


if __name__ == "__main__":
	main()
