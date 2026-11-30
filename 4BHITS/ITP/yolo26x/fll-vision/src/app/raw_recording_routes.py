from fastapi import APIRouter, Depends

from .raw_recorder import RawVideoRecorder
from .security import require_auth, require_auth_csrf


def create_raw_recording_router(recorder: RawVideoRecorder) -> APIRouter:
	router = APIRouter(prefix="/api/raw-recording", tags=["raw-recording"])

	@router.get("/status", dependencies=[Depends(require_auth)])
	def get_raw_recording_status():
		return recorder.status()

	@router.post("/start", dependencies=[Depends(require_auth_csrf)])
	def start_raw_recording():
		return {"ok": True, **recorder.start()}

	@router.post("/stop", dependencies=[Depends(require_auth_csrf)])
	def stop_raw_recording():
		return {"ok": True, **recorder.stop()}

	@router.post("/toggle", dependencies=[Depends(require_auth_csrf)])
	def toggle_raw_recording():
		return {"ok": True, **recorder.toggle()}

	return router
