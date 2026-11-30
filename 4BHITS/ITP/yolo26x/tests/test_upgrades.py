import os
from pathlib import Path
import sys
import numpy as np
import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
VISION_DIR = ROOT_DIR / "fll-vision"
if str(VISION_DIR) not in sys.path:
	sys.path.insert(0, str(VISION_DIR))

from src.app.detector import DetectorHybrid, OnnxYoloDetector
from src.app.logging import setup_logging
from src.app.main import app, pipeline, state_manager
from src.app.security import auth_manager, rate_limiter
from src.app.sources import list_video_files, resolve_requested_source
from src.app.tracker import PredictiveCameraTracker
from src.tools.video_source import VideoSource


@pytest.fixture()
def auth_env(monkeypatch):
	"""Configure deterministic test password and clean up match_state.json / rate limits."""
	state_file = VISION_DIR / "match_state.json"
	original_state = state_file.read_text(encoding="utf-8") if state_file.exists() else None
	monkeypatch.setenv("CONTROL_PASSWORD", "test-fll-secret-123")
	monkeypatch.delenv("CONTROL_PASSWORD_HASH", raising=False)
	auth_manager.reload_from_env()
	rate_limiter._attempts.clear()
	yield "test-fll-secret-123"
	rate_limiter._attempts.clear()
	if original_state is not None:
		state_file.write_text(original_state, encoding="utf-8")


def test_onnx_inference_and_hybrid_loader():
	onnx_path = ROOT_DIR / "models" / "best.onnx"
	assert onnx_path.is_file(), "models/best.onnx must exist for lightweight setup"

	det = OnnxYoloDetector(str(onnx_path))
	dummy = np.zeros((720, 480, 3), dtype=np.uint8)
	preds = det.predict(dummy, conf_thresh=0.25)
	assert isinstance(preds, list)

	hybrid = DetectorHybrid()
	assert hybrid.onnx_model is not None or hybrid.yolo_model is not None


def test_kalman_prediction_lookahead_and_last_position_hold():
	tracker = PredictiveCameraTracker(hold_sec=15.0)
	fw, fh = 640, 1080
	now = 100.0
	dt = 1.0 / 60.0

	# Drive robot diagonally from (160, 200) at vx=+180 px/s, vy=+240 px/s with 15 Hz detections
	state = None
	for step_idx in range(90):  # 1.5s
		t = now + step_idx * dt
		if step_idx % 4 == 0:
			rx = 160.0 + 180.0 * (step_idx * dt)
			ry = 200.0 + 240.0 * (step_idx * dt)
			tracker.observe(rx, ry, fw, fh, t)
		state = tracker.step(fw, fh, dt, t)

	assert state is not None
	assert state.mode == "tracking"
	last_rx = 160.0 + 180.0 * (88 * dt)
	last_ry = 200.0 + 240.0 * (88 * dt)
	# Predicted aim point should lead slightly ahead of current robot position
	assert state.pred_x > last_rx
	assert state.pred_y > last_ry
	assert state.win_w < fw * 0.85

	# Now stop sending detections (robot stopped or occluded) -> must hold last position up to 15s
	hold_t = now + 90 * dt + 5.0
	for i in range(60):
		state = tracker.step(fw, fh, dt, hold_t + i * dt)
	assert state.mode == "holding"
	# Velocity should have damped to ~0 and camera must stay zoomed near last position
	assert abs(state.vx) < 1.0 and abs(state.vy) < 1.0
	assert state.win_w < fw * 0.85
	assert abs(state.cam_x - state.pred_x) < 15.0

	# After 15s absence -> transitions to idle and zooms back out to full frame
	idle_t = now + 88 * dt + 16.0
	for i in range(120):
		state = tracker.step(fw, fh, dt, idle_t + i * dt)
	assert state.mode == "idle"
	assert state.win_w > fw * 0.95

	# Reset immediately clears lock back to idle
	tracker.observe(300.0, 400.0, fw, fh, idle_t + 3.0)
	tracker.reset(fw, fh)
	reset_state = tracker.step(fw, fh, dt, idle_t + 3.1)
	assert reset_state.mode == "idle"
	assert reset_state.win_w == pytest.approx(float(fw), rel=0.05)


def test_kalman_stationary_no_drift_and_teleport_guard():
	tracker = PredictiveCameraTracker(hold_sec=15.0)
	fw, fh = 640, 1080
	now = 10.0
	dt = 1.0 / 60.0

	for i in range(60):
		t = now + i * dt
		if i % 4 == 0:
			tracker.observe(320.0, 540.0, fw, fh, t)
		state = tracker.step(fw, fh, dt, t)

	assert state.mode == "tracking"
	assert abs(state.vx) < 2.0 and abs(state.vy) < 2.0
	assert abs(state.pred_x - 320.0) < 3.0
	assert abs(state.pred_y - 540.0) < 3.0

	# Teleport > 35% of frame height -> velocity must reset cleanly to 0
	tracker.observe(100.0, 100.0, fw, fh, now + 1.1)
	s_after = tracker.step(fw, fh, dt, now + 1.1 + dt)
	assert abs(s_after.vx) < 1.0 and abs(s_after.vy) < 1.0


def test_security_auth_csrf_ratelimit_cors_and_framing(auth_env):
	client = TestClient(app)

	# 1. Public read-only endpoints remain open
	r_state = client.get("/api/state", headers={"Origin": "http://localhost:3000"})
	assert r_state.status_code == 200
	assert r_state.headers.get("access-control-allow-origin") == "http://localhost:3000"
	assert "videoWallFraming" in r_state.json()

	# Non-allowlisted origin must not get ACAO header
	r_evil = client.get("/api/state", headers={"Origin": "https://evil.example.com"})
	assert r_evil.status_code == 200
	assert r_evil.headers.get("access-control-allow-origin") is None

	# Security headers present & strict CSP without unsafe-inline
	csp = r_state.headers.get("content-security-policy", "")
	assert "default-src 'self'" in csp
	assert "unsafe-inline" not in csp
	assert r_state.headers.get("x-content-type-options") == "nosniff"
	assert r_state.headers.get("x-frame-options") == "DENY"

	# 2. Protected endpoints reject unauthenticated requests
	for method, path, body in [
		("POST", "/api/teams", {"red": "A", "blue": "B"}),
		("POST", "/api/teams/swap", None),
		("POST", "/api/timer/start", {}),
		("POST", "/api/timer/reset", None),
		("POST", "/api/video-wall/framing", {"mode": "fit"}),
		("POST", "/api/raw-recording/toggle", None),
		("GET", "/api/raw-recording/status", None),
		("GET", "/api/raw-frame", None),
		("GET", "/api/calibration-preview", None),
	]:
		resp = client.request(method, path, json=body)
		assert resp.status_code == 401, f"{method} {path} should require auth"

	# 3. Login sets HttpOnly cookie and returns CSRF token
	login_res = client.post("/api/auth/login", json={"password": auth_env})
	assert login_res.status_code == 200
	csrf = login_res.json()["csrfToken"]
	set_cookie = login_res.headers.get("set-cookie", "")
	assert "fll_session=" in set_cookie
	assert "httponly" in set_cookie.lower()
	assert "samesite=lax" in set_cookie.lower()

	# 4. POST without CSRF token is rejected with 403
	no_csrf = client.post("/api/video-wall/framing", json={"mode": "cover"})
	assert no_csrf.status_code == 403

	# 5. POST with valid CSRF token succeeds and persists framing mode
	ok_framing = client.post(
		"/api/video-wall/framing",
		json={"mode": "cover"},
		headers={"X-CSRF-Token": csrf},
	)
	assert ok_framing.status_code == 200
	assert ok_framing.json()["videoWallFraming"] == "cover"
	assert state_manager.get_snapshot()["videoWallFraming"] == "cover"

	# Invalid framing mode returns 400
	bad_framing = client.post(
		"/api/video-wall/framing",
		json={"mode": "stretch"},
		headers={"X-CSRF-Token": csrf},
	)
	assert bad_framing.status_code == 400

	# Restore framing back to ambient
	client.post("/api/video-wall/framing", json={"mode": "ambient"}, headers={"X-CSRF-Token": csrf})

	# 6. Logout revokes session
	out = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
	assert out.status_code == 200
	after_logout = client.post("/api/timer/reset", headers={"X-CSRF-Token": csrf})
	assert after_logout.status_code == 401

	# 7. Rate limiter triggers 429 after 5 failed attempts
	for _ in range(5):
		bad = client.post("/api/auth/login", json={"password": "wrong"})
		assert bad.status_code == 401
	blocked = client.post("/api/auth/login", json={"password": "wrong"})
	assert blocked.status_code == 429
	assert "retry-after" in {k.lower() for k in blocked.headers.keys()}


def test_static_assets_and_csp_compliance():
	dist_index = ROOT_DIR / "fll-robot-game-livestream" / "dist" / "index.html"
	ctrl_css = ROOT_DIR / "fll-vision" / "src" / "app" / "static" / "controller.css"
	ctrl_html = ROOT_DIR / "fll-vision" / "src" / "app" / "static" / "controller.html"
	ctrl_js = ROOT_DIR / "fll-vision" / "src" / "app" / "static" / "controller.js"
	video_css = (
		ROOT_DIR
		/ "fll-robot-game-livestream"
		/ "src"
		/ "pages"
		/ "match-stream-page"
		/ "components"
		/ "video-stream"
		/ "VideoStream.css"
	)

	assert dist_index.is_file()
	assert ctrl_css.is_file()
	assert ctrl_js.is_file()

	html_text = ctrl_html.read_text(encoding="utf-8")
	assert "<style" not in html_text.lower()
	assert "<script>" not in html_text.lower()
	assert '/static/controller.css' in html_text
	assert '/static/controller.js' in html_text

	vcss = video_css.read_text(encoding="utf-8")
	assert "object-fit: fill" not in vcss
	assert "object-fit: contain" in vcss
	assert "object-fit: cover" in vcss


def test_sources_listing_and_switching_api(auth_env, monkeypatch):
	client = TestClient(app)

	# Unauthenticated requests to source endpoints & raw stream must fail with 401
	assert client.get("/api/sources").status_code == 401
	assert client.post("/api/sources/select", json={"source": "0"}).status_code == 401
	assert client.get("/video-stream/raw/control").status_code == 401

	# Check local video discovery & source resolution helpers
	videos = list_video_files(ROOT_DIR)
	assert isinstance(videos, list)
	assert resolve_requested_source("2", ROOT_DIR) == 2
	assert resolve_requested_source("rtsp://192.168.1.10/stream", ROOT_DIR) == "rtsp://192.168.1.10/stream"
	with pytest.raises(ValueError):
		resolve_requested_source("nonexistent_missing_video_123.mp4", ROOT_DIR)

	# Authenticate and test /api/sources + /api/sources/select
	login_res = client.post("/api/auth/login", json={"password": auth_env})
	assert login_res.status_code == 200
	csrf = login_res.json()["csrfToken"]

	monkeypatch.setattr("src.app.main.probe_cameras", lambda *args, **kwargs: [
		{"id": "0", "index": 0, "label": "Camera 0", "resolution": "1280x720", "active": True},
		{"id": "1", "index": 1, "label": "Camera 1", "resolution": "1920x1080", "active": False},
	])
	sources_res = client.get("/api/sources")
	assert sources_res.status_code == 200
	payload = sources_res.json()
	assert len(payload["cameras"]) == 2
	assert payload["cameras"][1]["id"] == "1"

	called = {}
	def fake_switch(new_src):
		called["source"] = new_src
		return {"id": str(new_src), "type": "camera", "label": f"Camera {new_src}", "connected": True, "resolution": [1920, 1080], "error": None}

	monkeypatch.setattr(pipeline, "switch_source", fake_switch)
	switch_res = client.post(
		"/api/sources/select",
		json={"source": "1"},
		headers={"X-CSRF-Token": csrf},
	)
	assert switch_res.status_code == 200
	assert called["source"] == 1
	assert switch_res.json()["active"]["label"] == "Camera 1"


def test_logging_level_and_native_video_fps():
	import logging

	logger = setup_logging()
	assert logger.level == logging.WARNING

	sample_videos = sorted((ROOT_DIR / "videos").glob("raw_*.mp4"))
	if sample_videos:
		vs = VideoSource(str(sample_videos[0]))
		try:
			assert vs.is_file is True
			# Recorded videos (~25 FPS) must play at native FPS, not sped up to 60 FPS
			assert 20.0 <= vs.fps <= 35.0
		finally:
			vs.release()
