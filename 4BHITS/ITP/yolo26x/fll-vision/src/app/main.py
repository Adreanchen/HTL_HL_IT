import asyncio
import os
from pathlib import Path
from typing import List, Optional

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.tools.video_source import probe_cameras

from .calibration import (
	DEFAULT_TABLE_ROIS,
	detect_table_rois,
	encode_raw_frame_jpeg,
	render_calibration_preview_jpeg,
)
from .config import LEFT_GPU, RIGHT_GPU, VIDEO_SOURCE
from .raw_recorder import RawVideoRecorder
from .raw_recording_routes import create_raw_recording_router
from .security import (
	SESSION_COOKIE_NAME,
	auth_manager,
	clear_session_cookie,
	get_allowed_origins,
	get_client_ip,
	rate_limiter,
	require_auth,
	require_auth_csrf,
	security_headers_middleware,
	session_manager,
	set_session_cookie,
)
from .sources import list_video_files, resolve_requested_source
from .state import WORKSPACE_ROOT, MatchStateManager
from .stream import FrameBroadcaster, mjpeg_stream
from .worker import VisionPipeline

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
CONTROLLER_HTML_PATH = os.path.join(STATIC_DIR, "controller.html")

app = FastAPI(title="FLL Vision & Match Control")

app.middleware("http")(security_headers_middleware)
app.add_middleware(
	CORSMiddleware,
	allow_origins=get_allowed_origins(),
	allow_credentials=True,
	allow_methods=["GET", "POST", "OPTIONS"],
	allow_headers=["Content-Type", "X-CSRF-Token"],
)

if os.path.isdir(STATIC_DIR):
	app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

state_manager = MatchStateManager()
left_broadcaster = FrameBroadcaster()
right_broadcaster = FrameBroadcaster()
left_control_broadcaster = FrameBroadcaster(on_viewer_change=lambda d: pipeline.adjust_control_viewers(d))
right_control_broadcaster = FrameBroadcaster(on_viewer_change=lambda d: pipeline.adjust_control_viewers(d))
raw_control_broadcaster = FrameBroadcaster(on_viewer_change=lambda d: pipeline.adjust_raw_viewers(d))

pipeline = VisionPipeline(
	VIDEO_SOURCE,
	LEFT_GPU,
	RIGHT_GPU,
	left_broadcaster,
	right_broadcaster,
	left_control_broadcaster,
	right_control_broadcaster,
	raw_control_broadcaster=raw_control_broadcaster,
	initial_rois=state_manager.get_table_rois(),
	workspace_root=WORKSPACE_ROOT,
)

raw_recorder = RawVideoRecorder(Path(WORKSPACE_ROOT) / "videos")
pipeline.set_raw_frame_hook(raw_recorder.on_frame)
app.include_router(create_raw_recording_router(raw_recorder))


class LoginRequest(BaseModel):
	password: str


class TeamsUpdateRequest(BaseModel):
	red: str
	blue: str


class TeamListUpdateRequest(BaseModel):
	teams: Optional[List[str]] = None
	text: Optional[str] = None


class TimerStartRequest(BaseModel):
	preCountEnabled: Optional[bool] = None


class TimerSettingsRequest(BaseModel):
	preCountEnabled: bool


class VideoWallFramingRequest(BaseModel):
	mode: str


class SourceSelectRequest(BaseModel):
	source: str


class TableBoxModel(BaseModel):
	x1: float
	y1: float
	x2: float
	y2: float


class ManualCalibrationRequest(BaseModel):
	left: TableBoxModel
	right: TableBoxModel


@app.on_event("startup")
def startup_event():
	pipeline.start()


@app.on_event("shutdown")
def shutdown_event():
	raw_recorder.stop()
	pipeline.stop()


@app.get("/", response_class=HTMLResponse)
@app.get("/control", response_class=HTMLResponse)
async def remote_controller_ui():
	with open(CONTROLLER_HTML_PATH, "r", encoding="utf-8") as f:
		html = f.read()
	return HTMLResponse(
		content=html,
		headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
	)


# ---------------------------------------------------------------------------
# Authentication & Session Endpoints
# ---------------------------------------------------------------------------
@app.post("/api/auth/login")
async def auth_login(payload: LoginRequest, request: Request):
	client_ip = get_client_ip(request)
	retry_after = rate_limiter.check(client_ip)
	if retry_after is not None:
		return JSONResponse(
			status_code=429,
			content={"detail": f"Too many login attempts. Try again in {retry_after}s."},
			headers={"Retry-After": str(retry_after)},
		)

	if not auth_manager.verify(payload.password):
		rate_limiter.record_failure(client_ip)
		raise HTTPException(status_code=401, detail="Invalid password")

	rate_limiter.reset(client_ip)
	cookie_val, csrf_token = session_manager.create_session()
	resp = JSONResponse(content={"authenticated": True, "csrfToken": csrf_token})
	set_session_cookie(resp, cookie_val, request, max_age=session_manager.ttl_seconds)
	return resp


@app.post("/api/auth/logout")
async def auth_logout(request: Request):
	session_manager.revoke_cookie(request.cookies.get(SESSION_COOKIE_NAME))
	resp = JSONResponse(content={"authenticated": False})
	clear_session_cookie(resp, request)
	return resp


@app.get("/api/auth/me")
async def auth_me(request: Request):
	session = session_manager.validate_cookie(request.cookies.get(SESSION_COOKIE_NAME))
	if session is None:
		return {"authenticated": False}
	return {"authenticated": True, "csrfToken": session["csrf_token"]}


# ---------------------------------------------------------------------------
# Public Read-Only Video Wall State & Streams
# ---------------------------------------------------------------------------
@app.get("/api/state")
async def get_match_state():
	return state_manager.get_snapshot()


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
	await state_manager.connect(websocket)
	try:
		while True:
			message = await websocket.receive_text()
			if message == "ping":
				await websocket.send_json(state_manager.get_snapshot())
	except WebSocketDisconnect:
		pass
	except Exception:
		pass
	finally:
		state_manager.disconnect(websocket)


@app.get("/left")
@app.get("/video-stream/red-team")
def left():
	return mjpeg_stream(left_broadcaster)


@app.get("/right")
@app.get("/video-stream/blue-team")
def right():
	return mjpeg_stream(right_broadcaster)


# ---------------------------------------------------------------------------
# Protected Control Studio Endpoints (Session Cookie + CSRF)
# ---------------------------------------------------------------------------
@app.post("/api/teams", dependencies=[Depends(require_auth_csrf)])
async def update_teams(payload: TeamsUpdateRequest):
	snapshot = state_manager.set_teams(payload.red, payload.blue)
	await state_manager.broadcast()
	return snapshot


@app.post("/api/teams/swap", dependencies=[Depends(require_auth_csrf)])
async def swap_teams():
	snapshot = state_manager.swap_teams()
	await state_manager.broadcast()
	return snapshot


@app.post("/api/team-list", dependencies=[Depends(require_auth_csrf)])
async def update_team_list(payload: TeamListUpdateRequest):
	raw_items: List[str] = []
	if payload.teams is not None:
		raw_items = payload.teams
	elif payload.text is not None:
		raw_items = payload.text.splitlines()

	try:
		snapshot = state_manager.set_team_list(raw_items)
	except ValueError as exc:
		raise HTTPException(status_code=400, detail=str(exc)) from exc

	await state_manager.broadcast()
	return snapshot


@app.post("/api/timer/start", dependencies=[Depends(require_auth_csrf)])
async def start_timer(payload: Optional[TimerStartRequest] = Body(default=None)):
	prev_version = state_manager.get_snapshot()["version"]
	pre_count = payload.preCountEnabled if payload is not None else None
	snapshot = state_manager.start_timer(pre_count_enabled=pre_count)
	if snapshot["version"] != prev_version:
		await state_manager.broadcast()
	return snapshot


@app.post("/api/timer/reset", dependencies=[Depends(require_auth_csrf)])
async def reset_timer():
	pipeline.reset_tracking()
	snapshot = state_manager.reset_timer()
	await state_manager.broadcast()
	return snapshot


@app.post("/api/tracking/reset", dependencies=[Depends(require_auth_csrf)])
async def reset_tracking():
	pipeline.reset_tracking()
	return {"ok": True}


@app.post("/api/timer/settings", dependencies=[Depends(require_auth_csrf)])
async def update_timer_settings(payload: TimerSettingsRequest):
	prev_version = state_manager.get_snapshot()["version"]
	snapshot = state_manager.set_timer_settings(payload.preCountEnabled)
	if snapshot["version"] != prev_version:
		await state_manager.broadcast()
	return snapshot


@app.post("/api/video-wall/framing", dependencies=[Depends(require_auth_csrf)])
async def update_video_wall_framing(payload: VideoWallFramingRequest):
	prev_version = state_manager.get_snapshot()["version"]
	try:
		snapshot = state_manager.set_video_wall_framing(payload.mode)
	except ValueError as exc:
		raise HTTPException(status_code=400, detail=str(exc)) from exc
	if snapshot["version"] != prev_version:
		await state_manager.broadcast()
	return snapshot


@app.post("/api/calibrate-tables", dependencies=[Depends(require_auth_csrf)])
async def calibrate_tables():
	frame = pipeline.get_latest_frame()
	if frame is None:
		raise HTTPException(status_code=503, detail="Camera feed is not ready yet.")
	detected_rois = detect_table_rois(frame)
	clean_rois = pipeline.set_table_rois(detected_rois)
	snapshot = state_manager.set_calibration(clean_rois, calibrated=True)
	await state_manager.broadcast()
	return snapshot


@app.post("/api/calibrate-tables/manual", dependencies=[Depends(require_auth_csrf)])
async def manual_calibrate_tables(payload: ManualCalibrationRequest):
	manual_rois = {
		"left": {"x1": payload.left.x1, "y1": payload.left.y1, "x2": payload.left.x2, "y2": payload.left.y2},
		"right": {"x1": payload.right.x1, "y1": payload.right.y1, "x2": payload.right.x2, "y2": payload.right.y2},
	}
	clean_rois = pipeline.set_table_rois(manual_rois)
	snapshot = state_manager.set_calibration(clean_rois, calibrated=True)
	await state_manager.broadcast()
	return snapshot


@app.post("/api/calibrate-tables/reset", dependencies=[Depends(require_auth_csrf)])
async def reset_table_calibration():
	clean_rois = pipeline.set_table_rois(DEFAULT_TABLE_ROIS)
	snapshot = state_manager.set_calibration(clean_rois, calibrated=False)
	await state_manager.broadcast()
	return snapshot


@app.get("/api/raw-frame", dependencies=[Depends(require_auth)])
async def raw_camera_frame():
	frame = pipeline.get_latest_frame()
	if frame is None:
		raise HTTPException(status_code=503, detail="Camera feed is not ready yet.")
	jpeg_bytes = encode_raw_frame_jpeg(frame)
	return Response(
		content=jpeg_bytes,
		media_type="image/jpeg",
		headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
	)


@app.get("/api/calibration-preview", dependencies=[Depends(require_auth)])
async def calibration_preview():
	frame = pipeline.get_latest_frame()
	if frame is None:
		raise HTTPException(status_code=503, detail="Camera feed is not ready yet.")
	jpeg_bytes = render_calibration_preview_jpeg(frame, state_manager.get_table_rois())
	return Response(
		content=jpeg_bytes,
		media_type="image/jpeg",
		headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
	)


@app.get("/api/sources", dependencies=[Depends(require_auth)])
async def list_sources():
	active_status = pipeline.get_source_status()
	active_raw = pipeline.source_path
	active_res = active_status.get("resolution")
	cameras, videos = await asyncio.gather(
		asyncio.to_thread(probe_cameras, active_raw, active_res),
		asyncio.to_thread(list_video_files, WORKSPACE_ROOT),
	)
	return {
		"active": active_status,
		"cameras": cameras,
		"videos": videos,
	}


@app.post("/api/sources/select", dependencies=[Depends(require_auth_csrf)])
async def select_source(payload: SourceSelectRequest):
	try:
		resolved = resolve_requested_source(payload.source, WORKSPACE_ROOT)
	except ValueError as exc:
		raise HTTPException(status_code=400, detail=str(exc)) from exc

	if raw_recorder.status().get("recording"):
		raw_recorder.stop()

	try:
		active_status = await asyncio.to_thread(pipeline.switch_source, resolved)
	except RuntimeError as exc:
		raise HTTPException(status_code=400, detail=str(exc)) from exc

	return {
		"ok": True,
		"active": active_status,
	}


@app.get("/video-stream/red-team/control", dependencies=[Depends(require_auth)])
def left_control():
	return mjpeg_stream(left_control_broadcaster)


@app.get("/video-stream/blue-team/control", dependencies=[Depends(require_auth)])
def right_control():
	return mjpeg_stream(right_control_broadcaster)


@app.get("/video-stream/raw/control", dependencies=[Depends(require_auth)])
def raw_control():
	return mjpeg_stream(raw_control_broadcaster)
