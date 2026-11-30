import os
from pathlib import Path
from typing import List, Union

VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm"}


def list_video_files(workspace_root: Union[str, Path]) -> List[dict]:
	"""Returns available video recordings from <workspace>/videos and <workspace> root."""
	root = Path(workspace_root).resolve()
	items: List[dict] = []
	seen = set()

	search_dirs = [root / "videos", root]
	for directory in search_dirs:
		if not directory.is_dir():
			continue
		for entry in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
			if not entry.is_file() or entry.suffix.lower() not in VIDEO_EXTENSIONS:
				continue
			rel = entry.relative_to(root).as_posix()
			if rel in seen:
				continue
			seen.add(rel)
			try:
				size_mb = round(entry.stat().st_size / (1024 * 1024), 1)
			except OSError:
				size_mb = 0.0
			items.append(
				{
					"id": rel,
					"label": entry.name,
					"path": rel,
					"sizeMb": size_mb,
				}
			)
	return items


def resolve_requested_source(raw_source: str, workspace_root: Union[str, Path]):
	"""
	Validates and resolves a requested source string into a camera int, stream URL,
	or verified local video path.
	"""
	val = (raw_source or "").strip()
	if not val:
		raise ValueError("Please specify a camera index, video file, or stream URL.")

	if val.isdigit():
		idx = int(val)
		if idx < 0 or idx > 32:
			raise ValueError("Camera index must be between 0 and 32.")
		return idx

	lower = val.lower()
	if lower.startswith(("/dev/video", "rtsp://", "rtmp://", "http://", "https://")):
		return val

	root = Path(workspace_root).resolve()
	cand = Path(val)
	if not cand.is_absolute():
		cand = (root / cand).resolve()
	else:
		cand = cand.resolve()

	if not cand.is_file():
		raise ValueError(f"Video file not found: {val}")
	if cand.suffix.lower() not in VIDEO_EXTENSIONS:
		raise ValueError(f"Unsupported video file type: {cand.suffix}")
	return str(cand)


def normalize_source_id(source, workspace_root: Union[str, Path]) -> str:
	if isinstance(source, int):
		return str(source)
	raw = str(source)
	try:
		root = Path(workspace_root).resolve()
		p = Path(raw).resolve()
		return p.relative_to(root).as_posix()
	except Exception:
		return raw


def describe_source(source, workspace_root: Union[str, Path]) -> dict:
	norm_id = normalize_source_id(source, workspace_root)
	if isinstance(source, int):
		return {"id": norm_id, "type": "camera", "label": f"Camera {source}"}
	lower = str(source).lower()
	if lower.startswith("/dev/video"):
		return {"id": norm_id, "type": "camera", "label": f"Camera ({os.path.basename(norm_id)})"}
	if lower.startswith(("rtsp://", "rtmp://", "http://", "https://")):
		return {"id": norm_id, "type": "stream", "label": norm_id}
	return {"id": norm_id, "type": "video", "label": os.path.basename(norm_id)}
