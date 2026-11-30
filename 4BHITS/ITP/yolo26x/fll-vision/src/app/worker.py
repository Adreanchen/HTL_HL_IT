import ctypes
import multiprocessing
from multiprocessing.shared_memory import SharedMemory
import os
import struct
import sys
import threading
import time
import traceback
from typing import Optional
import cv2
import numpy as np

from src.tools.video_source import VideoSource, enable_high_res_timer

from .calibration import DEFAULT_TABLE_ROIS, encode_raw_frame_jpeg, sanitize_table_rois
from .config import (
	ANALYSIS_HEIGHT,
	ANALYSIS_WIDTH,
	DETECTION_FPS,
	JPEG_QUALITY,
	MAX_OUTPUT_HEIGHT,
	MAX_OUTPUT_WIDTH,
	STOPPED_HOLD_SEC,
	STREAM_HEIGHT,
	STREAM_WIDTH,
	TARGET_FPS,
)
from .detector import AutoEnhancer, DetectorHybrid
from .sources import describe_source
from .stream import HEADER_STRUCT, JPEG_SLOT_BYTES
from .tracker import CameraState, PredictiveCameraTracker

MAX_FRAME_W = STREAM_WIDTH
MAX_FRAME_H = STREAM_HEIGHT
FRAME_SHM_BYTES = MAX_FRAME_W * MAX_FRAME_H * 3
OUT_SHM_BYTES = 16 + 2 * JPEG_SLOT_BYTES

# Control block: stop_flag(i), ctrl_viewers(i), reset_seq(i), frame_seq(q), frame_w(i), frame_h(i), 8 ROI doubles
CTRL_STRUCT = struct.Struct("<iiiqii8d")
CTRL_SHM_BYTES = 128


def _get_detection_timing(detection_fps: Optional[float], stopped_hold_sec: float) -> tuple[float, float]:
	"""Return (det_interval, det_hold_sec), guarding non-positive/None DETECTION_FPS and low-FPS hold gaps."""
	if detection_fps is not None and detection_fps > 0:
		det_interval = 1.0 / float(detection_fps)
		det_hold_sec = max(stopped_hold_sec, det_interval * 1.5)
	else:
		det_interval = 0.0
		det_hold_sec = stopped_hold_sec
	return det_interval, det_hold_sec


def _compute_analysis_size(
	table_w: int,
	table_h: int,
	frame_w: int,
	frame_h: int,
	max_w: int = ANALYSIS_WIDTH,
	max_h: int = ANALYSIS_HEIGHT,
) -> tuple[int, int]:
	"""Compute proportional analysis size within the full-frame ANALYSIS_WIDTH x ANALYSIS_HEIGHT budget."""
	if max_w > 0 and max_h > 0 and frame_w > 0 and frame_h > 0:
		scale = min(1.0, max_w / float(frame_w), max_h / float(frame_h))
	else:
		scale = 1.0
	if scale >= 1.0:
		return table_w, table_h
	aw = max(4, min(table_w, int(round(table_w * scale))))
	ah = max(4, min(table_h, int(round(table_h * scale))))
	return aw, ah


def _scale_bbox_from_analysis(
	bbox,
	analysis_w: int,
	analysis_h: int,
	table_w: int,
	table_h: int,
):
	"""Map a detection bbox (x, y, w, h) from analysis resolution back to table_view coordinates."""
	if bbox is None:
		return None
	bx, by, bw, bh = bbox
	if analysis_w == table_w and analysis_h == table_h:
		x = max(0, min(table_w - 1, int(round(bx))))
		y = max(0, min(table_h - 1, int(round(by))))
		w = max(1, min(table_w - x, int(round(bw))))
		h = max(1, min(table_h - y, int(round(bh))))
		return (x, y, w, h)
	sx = table_w / float(max(1, analysis_w))
	sy = table_h / float(max(1, analysis_h))
	x = max(0, min(table_w - 1, int(round(bx * sx))))
	y = max(0, min(table_h - 1, int(round(by * sy))))
	w = max(1, min(table_w - x, int(round(bw * sx))))
	h = max(1, min(table_h - y, int(round(bh * sy))))
	return (x, y, w, h)


def _is_parent_alive(parent_pid: int) -> bool:
	if sys.platform.startswith("win"):
		try:
			handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, parent_pid)
			if not handle:
				return False
			exit_code = ctypes.c_ulong()
			ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
			ctypes.windll.kernel32.CloseHandle(handle)
			return bool(ok and exit_code.value == 259)
		except Exception:
			return True
	return os.getppid() == parent_pid


def _get_safe_window(cx: float, cy: float, frame_w: int, frame_h: int, view_w: int, view_h: int):
	left = max(0, int(round(cx - view_w * 0.5)))
	top = max(0, int(round(cy - view_h * 0.5)))
	if left + view_w > frame_w:
		left = max(0, frame_w - view_w)
	if top + view_h > frame_h:
		top = max(0, frame_h - view_h)
	return left, top


def _write_jpeg_slot(shm: SharedMemory, seq: int, jpeg_bytes: bytes) -> int:
	n = len(jpeg_bytes)
	if 0 < n <= JPEG_SLOT_BYTES:
		next_seq = seq + 1
		slot_offset = 16 + (next_seq & 1) * JPEG_SLOT_BYTES
		shm.buf[slot_offset : slot_offset + n] = jpeg_bytes
		HEADER_STRUCT.pack_into(shm.buf, 0, next_seq, n)
		return next_seq
	return seq


def _render_views(
	table_img: np.ndarray,
	cam_state: CameraState,
	bbox,
	need_control_view: bool,
	enhancer: Optional[AutoEnhancer] = None,
):
	"""
	Returns (wall_img, ctrl_img):
	- wall_img: Clean zoomed-in broadcast view for the Video Wall (auto-enhanced, no tracking overlays).
	- ctrl_img: Full-table Control Panel monitor view with robot rectangle, prediction aim crosshair & status.
	"""
	t_h, t_w = table_img.shape[:2]

	win_w = max(64, min(t_w, int(round(cam_state.win_w))))
	win_h = max(64, min(t_h, int(round(cam_state.win_h))))

	if win_w >= t_w - 2 and win_h >= t_h - 2:
		wx, wy, win_w, win_h = 0, 0, t_w, t_h
		cropped = table_img
	else:
		wx, wy = _get_safe_window(cam_state.cam_x, cam_state.cam_y, t_w, t_h, win_w, win_h)
		cropped = table_img[wy : wy + win_h, wx : wx + win_w]

	target_h = min(t_h, MAX_OUTPUT_HEIGHT)
	target_w = max(64, int(round(target_h * (win_w / float(max(1, win_h))))))
	if target_w > MAX_OUTPUT_WIDTH:
		target_w = MAX_OUTPUT_WIDTH
		target_h = min(MAX_OUTPUT_HEIGHT, max(64, int(round(target_w * (win_h / float(max(1, win_w)))))))

	if cropped.shape[1] != target_w or cropped.shape[0] != target_h:
		wall_img = cv2.resize(cropped, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
	else:
		wall_img = cropped.copy()

	if enhancer is not None:
		wall_img = enhancer.apply(wall_img)

	if not need_control_view:
		return wall_img, None

	ctrl_h = min(t_h, 560)
	ctrl_w = max(64, int(round(ctrl_h * (t_w / float(max(1, t_h))))))
	if t_w != ctrl_w or t_h != ctrl_h:
		ctrl_img = cv2.resize(table_img, (ctrl_w, ctrl_h), interpolation=cv2.INTER_LINEAR)
	else:
		ctrl_img = table_img.copy()

	if enhancer is not None:
		ctrl_img = enhancer.apply(ctrl_img)

	sx = ctrl_w / float(max(1, t_w))
	sy = ctrl_h / float(max(1, t_h))

	if bbox is not None:
		bx, by, bw, bh = bbox
		rx1 = max(2, int(round(bx * sx)))
		ry1 = max(2, int(round(by * sy)))
		rx2 = min(ctrl_w - 3, int(round((bx + bw) * sx)))
		ry2 = min(ctrl_h - 3, int(round((by + bh) * sy)))

		# High-contrast dark outline + bright green rectangle around the tracked/stopped LEGO robot
		cv2.rectangle(ctrl_img, (rx1 - 1, ry1 - 1), (rx2 + 1, ry2 + 1), (10, 15, 10), 5)
		cv2.rectangle(ctrl_img, (rx1, ry1), (rx2, ry2), (0, 240, 75), 3)

	if cam_state.mode in ("tracking", "holding"):
		px = max(4, min(ctrl_w - 5, int(round(cam_state.pred_x * sx))))
		py = max(4, min(ctrl_h - 5, int(round(cam_state.pred_y * sy))))
		marker_color = (255, 210, 0) if cam_state.mode == "tracking" else (0, 185, 255)
		if bbox is not None:
			bx, by, bw, bh = bbox
			rcx = max(4, min(ctrl_w - 5, int(round((bx + bw * 0.5) * sx))))
			rcy = max(4, min(ctrl_h - 5, int(round((by + bh * 0.5) * sy))))
			if abs(px - rcx) + abs(py - rcy) >= 6:
				cv2.arrowedLine(ctrl_img, (rcx, rcy), (px, py), (255, 210, 0), 2, tipLength=0.35)
		cv2.drawMarker(ctrl_img, (px, py), marker_color, markerType=cv2.MARKER_CROSS, markerSize=14, thickness=2)

		tag = "TRACK + PREDICT" if cam_state.mode == "tracking" else "HOLD LAST POS"
		tag_bg = (15, 23, 42)
		cv2.rectangle(ctrl_img, (8, 8), (154, 30), tag_bg, -1)
		cv2.putText(ctrl_img, tag, (14, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.45, marker_color, 1, cv2.LINE_AA)

	return wall_img, ctrl_img


def side_worker_process(
	side: str,
	parent_pid: int,
	gpu_id: int,
	ctrl_shm_name: str,
	frame_shm_name: str,
	wall_out_shm_name: str,
	ctrl_out_shm_name: str,
):
	"""
	Dedicated OS process for one FLL table ("left" = Red, "right" = Blue).
	"""
	enable_high_res_timer()
	cv2.setNumThreads(2)

	ctrl_shm = SharedMemory(name=ctrl_shm_name)
	frame_shm = SharedMemory(name=frame_shm_name)
	wall_out_shm = SharedMemory(name=wall_out_shm_name)
	ctrl_out_shm = SharedMemory(name=ctrl_out_shm_name)

	raw_buffer = np.ndarray((MAX_FRAME_H, MAX_FRAME_W, 3), dtype=np.uint8, buffer=frame_shm.buf)

	state_lock = threading.Lock()
	shared_det = {
		"bbox": None,
		"last_seen": 0.0,
		"det_seq": 0,
		"running": True,
	}

	def read_ctrl():
		vals = CTRL_STRUCT.unpack_from(ctrl_shm.buf, 0)
		stop_flag, ctrl_viewers, reset_seq, seq, fw, fh = (
			vals[0],
			vals[1],
			vals[2],
			vals[3],
			vals[4],
			vals[5],
		)
		roi = vals[6:10] if side == "left" else vals[10:14]
		return stop_flag, ctrl_viewers, reset_seq, seq, fw, fh, roi

	def slice_table(fw: int, fh: int, roi):
		x1 = max(0, min(fw - 4, int(fw * roi[0])))
		y1 = max(0, min(fh - 4, int(fh * roi[1])))
		x2 = max(x1 + 4, min(fw, int(fw * roi[2])))
		y2 = max(y1 + 4, min(fh, int(fh * roi[3])))
		return raw_buffer[y1:y2, x1:x2]

	det_interval, det_hold_sec = _get_detection_timing(DETECTION_FPS, STOPPED_HOLD_SEC)

	def detection_loop():
		detector = DetectorHybrid()
		last_seq = -1
		active_roi = None
		active_reset_seq = None
		active_analysis_size = None
		logged_error = False

		while shared_det["running"]:
			t0 = time.perf_counter()
			try:
				stop_flag, _, reset_seq, seq, fw, fh, roi = read_ctrl()
				if stop_flag != 0:
					break
				if seq <= 0 or fw <= 0 or fh <= 0:
					time.sleep(0.005)
					continue

				table_slice = slice_table(fw, fh, roi)
				t_h, t_w = table_slice.shape[:2]
				aw, ah = _compute_analysis_size(t_w, t_h, fw, fh)

				if active_roi is None:
					active_roi = roi
					active_reset_seq = reset_seq
					active_analysis_size = (aw, ah)
				elif active_roi != roi:
					active_roi = roi
					active_reset_seq = reset_seq
					active_analysis_size = (aw, ah)
					detector = DetectorHybrid()
					with state_lock:
						shared_det["bbox"] = None
						shared_det["last_seen"] = 0.0
				elif active_reset_seq != reset_seq or active_analysis_size != (aw, ah):
					active_reset_seq = reset_seq
					active_analysis_size = (aw, ah)
					detector.reset()
					with state_lock:
						shared_det["bbox"] = None
						shared_det["last_seen"] = 0.0

				if seq == last_seq:
					time.sleep(0.004)
					continue

				last_seq = seq
				if (aw, ah) != (t_w, t_h):
					analysis_frame = cv2.resize(table_slice, (aw, ah), interpolation=cv2.INTER_AREA)
				else:
					analysis_frame = table_slice.copy()
				det_bbox = detector.detect(analysis_frame)
				bbox = _scale_bbox_from_analysis(det_bbox, aw, ah, t_w, t_h)

				now = time.perf_counter()
				with state_lock:
					if bbox is not None:
						shared_det["bbox"] = bbox
						shared_det["last_seen"] = now
						shared_det["det_seq"] += 1
					elif shared_det["bbox"] is not None and (now - shared_det["last_seen"]) > det_hold_sec:
						shared_det["bbox"] = None
			except Exception:
				if not logged_error:
					logged_error = True
					traceback.print_exc()
				time.sleep(0.01)

			if det_interval > 0.0:
				elapsed = time.perf_counter() - t0
				if elapsed < det_interval:
					time.sleep(det_interval - elapsed)

	det_thread = threading.Thread(target=detection_loop, daemon=True)
	det_thread.start()

	try:
		frame_interval = 1.0 / TARGET_FPS
		encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY]
		stream_enhancer = AutoEnhancer()
		cam_tracker = PredictiveCameraTracker()

		last_rendered_seq: int = -1
		last_enhance_seq: int = -1
		last_ctrl_viewers: int = 0
		last_bbox = None
		last_mode = "idle"
		last_det_seq: int = -1
		last_reset_seq: int = -1
		wall_seq: int = 0
		ctrl_seq: int = 0
		active_roi = None
		prev_t = time.perf_counter()
		last_parent_check = prev_t

		while True:
			t0 = time.perf_counter()
			dt = max(0.001, min(0.1, t0 - prev_t))
			prev_t = t0

			if (t0 - last_parent_check) > 0.5:
				last_parent_check = t0
				if not _is_parent_alive(parent_pid):
					break

			stop_flag, ctrl_viewers, reset_seq, seq, fw, fh, roi = read_ctrl()
			if stop_flag != 0:
				break
			if seq <= 0 or fw <= 0 or fh <= 0:
				time.sleep(0.01)
				continue

			table_view = slice_table(fw, fh, roi)
			t_h, t_w = table_view.shape[:2]

			if active_roi != roi or reset_seq != last_reset_seq:
				active_roi = roi
				last_reset_seq = reset_seq
				cam_tracker.reset(t_w, t_h)
				last_rendered_seq = -1

			# Update automatic brightness/contrast/white-balance LUT every 3rd camera frame
			if seq != last_enhance_seq and (seq % 3 == 1 or last_enhance_seq == -1):
				last_enhance_seq = seq
				stream_enhancer.update_from_sample(table_view)

			with state_lock:
				det_seq = shared_det["det_seq"]
				raw_bbox = shared_det["bbox"]
				last_seen = shared_det["last_seen"]
				bbox = (
					raw_bbox
					if (raw_bbox is not None and (t0 - last_seen) <= det_hold_sec)
					else None
				)

			if det_seq != last_det_seq and raw_bbox is not None:
				last_det_seq = det_seq
				bx, by, bw, bh = raw_bbox
				cam_tracker.observe(bx + bw * 0.5, by + bh * 0.5, t_w, t_h, t0)

			cam_state = cam_tracker.step(t_w, t_h, dt, t0)

			need_ctrl = ctrl_viewers > 0
			ctrl_just_opened = need_ctrl and last_ctrl_viewers == 0
			bbox_changed = bbox != last_bbox
			mode_changed = cam_state.mode != last_mode
			last_ctrl_viewers = ctrl_viewers
			last_bbox = bbox
			last_mode = cam_state.mode

			if (
				seq != last_rendered_seq
				or cam_state.is_animating
				or wall_seq == 0
				or ctrl_just_opened
				or bbox_changed
				or mode_changed
			):
				last_rendered_seq = seq
				wall_img, ctrl_img = _render_views(
					table_view,
					cam_state,
					bbox,
					need_control_view=need_ctrl,
					enhancer=stream_enhancer,
				)

				ok_w, jpeg_w = cv2.imencode(".jpg", wall_img, encode_params)
				if ok_w:
					wall_bytes = jpeg_w.tobytes()
					wall_seq = _write_jpeg_slot(wall_out_shm, wall_seq, wall_bytes)

					if need_ctrl and ctrl_img is not None:
						ok_c, jpeg_c = cv2.imencode(".jpg", ctrl_img, encode_params)
						if ok_c:
							ctrl_seq = _write_jpeg_slot(ctrl_out_shm, ctrl_seq, jpeg_c.tobytes())

			elapsed = time.perf_counter() - t0
			if elapsed < frame_interval:
				time.sleep(frame_interval - elapsed)
	finally:
		shared_det["running"] = False
		for shm in (ctrl_shm, frame_shm, wall_out_shm, ctrl_out_shm):
			try:
				shm.close()
			except Exception:
				pass


class VisionPipeline:
	"""
	Captures camera frames once into zero-copy SharedMemory and runs two independent
	OS worker processes (Left/Red Table & Right/Blue Table) across multiple CPU cores.
	"""

	def __init__(
		self,
		source_path,
		left_gpu,
		right_gpu,
		left_broadcaster,
		right_broadcaster,
		left_control_broadcaster,
		right_control_broadcaster,
		raw_control_broadcaster=None,
		initial_rois=None,
		workspace_root: Optional[str] = None,
	):
		self.source_path = source_path
		self.left_gpu = left_gpu
		self.right_gpu = right_gpu
		self.left_broadcaster = left_broadcaster
		self.right_broadcaster = right_broadcaster
		self.left_control_broadcaster = left_control_broadcaster
		self.right_control_broadcaster = right_control_broadcaster
		self.raw_control_broadcaster = raw_control_broadcaster
		self.workspace_root = workspace_root or os.path.abspath(
			os.path.join(os.path.dirname(__file__), "..", "..", "..")
		)

		self._rois = sanitize_table_rois(initial_rois or DEFAULT_TABLE_ROIS)
		self._lock = threading.Lock()
		self._source_op_lock = threading.Lock()
		self._source: Optional[VideoSource] = None
		self._source_gen = 0
		self._source_connected = False
		self._source_error: Optional[str] = None
		self._running = False
		self._ctrl_viewers = 0
		self._raw_viewers = 0
		self._raw_encode_last_t = 0.0
		self._reset_seq = 0
		self._frame_seq = 0
		self._frame_w = 0
		self._frame_h = 0
		self._latest_frame: Optional[np.ndarray] = None

		self._ctrl_shm: Optional[SharedMemory] = None
		self._frame_shm: Optional[SharedMemory] = None
		self._left_out_shm: Optional[SharedMemory] = None
		self._right_out_shm: Optional[SharedMemory] = None
		self._left_ctrl_out_shm: Optional[SharedMemory] = None
		self._right_ctrl_out_shm: Optional[SharedMemory] = None
		self._frame_array: Optional[np.ndarray] = None
		self._processes = []
		self._raw_frame_hook = None

	def _write_ctrl(self, stop_flag: int = 0) -> None:
		if self._ctrl_shm is None:
			return
		l_box = self._rois["left"]
		r_box = self._rois["right"]
		CTRL_STRUCT.pack_into(
			self._ctrl_shm.buf,
			0,
			stop_flag,
			self._ctrl_viewers,
			self._reset_seq,
			self._frame_seq,
			self._frame_w,
			self._frame_h,
			l_box["x1"],
			l_box["y1"],
			l_box["x2"],
			l_box["y2"],
			r_box["x1"],
			r_box["y1"],
			r_box["x2"],
			r_box["y2"],
		)

	def adjust_control_viewers(self, delta: int) -> None:
		with self._lock:
			self._ctrl_viewers = max(0, self._ctrl_viewers + delta)
			if self._running:
				self._write_ctrl(stop_flag=0)

	def adjust_raw_viewers(self, delta: int) -> None:
		latest = None
		with self._lock:
			prev = self._raw_viewers
			self._raw_viewers = max(0, self._raw_viewers + delta)
			if delta > 0 and prev == 0 and self._latest_frame is not None:
				latest = self._latest_frame.copy()
		if latest is not None and self.raw_control_broadcaster is not None:
			jpeg_bytes = encode_raw_frame_jpeg(latest, max_width=960)
			if jpeg_bytes:
				self.raw_control_broadcaster.update_jpeg(jpeg_bytes)

	def reset_tracking(self) -> None:
		with self._lock:
			self._reset_seq += 1
			if self._running:
				self._write_ctrl(stop_flag=0)

	def set_table_rois(self, rois: dict) -> dict:
		clean = sanitize_table_rois(rois)
		with self._lock:
			self._rois = clean
			self._reset_seq += 1
			self._write_ctrl(stop_flag=0 if self._running else 1)
		return clean

	def set_raw_frame_hook(self, callback) -> None:
		self._raw_frame_hook = callback

	def get_latest_frame(self) -> Optional[np.ndarray]:
		with self._lock:
			return self._latest_frame.copy() if self._latest_frame is not None else None

	def get_source_status(self) -> dict:
		with self._lock:
			src = self.source_path
			connected = self._source_connected
			fw, fh = self._frame_w, self._frame_h
			err = self._source_error
		info = describe_source(src, self.workspace_root)
		info["connected"] = bool(connected)
		info["resolution"] = [fw, fh] if (fw > 0 and fh > 0) else None
		info["error"] = err
		return info

	def switch_source(self, new_source) -> dict:
		"""Hot-swaps the active camera or video source while the pipeline keeps running."""
		with self._source_op_lock:
			with self._lock:
				self._source_gen += 1
				old_source = self._source
				self._source = None
				self._source_connected = False
				self._source_error = None
				self._latest_frame = None
				self._frame_seq = 0
				self._reset_seq += 1
				if self._running:
					self._write_ctrl(stop_flag=0)

			if old_source is not None:
				try:
					old_source.release()
				except Exception:
					pass

			with self._lock:
				self.source_path = new_source

			try:
				src_obj = VideoSource(new_source, on_frame=self._on_camera_frame, allow_fallback=False)
			except Exception as exc:
				with self._lock:
					self._source_error = str(exc)
					self._source_connected = False
				raise RuntimeError(f"Could not open source '{new_source}': {exc}") from exc

			with self._lock:
				self._source = src_obj
				self.source_path = src_obj.source
				self._source_connected = True
				self._source_error = None

			return self.get_source_status()

	def _on_camera_frame(self, frame: np.ndarray, frame_id: int) -> None:
		if not self._running or self._frame_array is None:
			return
		if self._raw_frame_hook is not None:
			try:
				self._raw_frame_hook(frame)
			except Exception:
				pass

		h, w = frame.shape[:2]
		if w > MAX_FRAME_W or h > MAX_FRAME_H:
			scale = min(MAX_FRAME_W / float(w), MAX_FRAME_H / float(h))
			w, h = int(w * scale), int(h * scale)
			frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)

		encode_raw = False
		with self._lock:
			self._latest_frame = frame
			self._source_connected = True
			self._source_error = None
			self._frame_array[:h, :w, :] = frame
			self._frame_w = w
			self._frame_h = h
			self._frame_seq = frame_id
			self._write_ctrl(stop_flag=0)
			if self.raw_control_broadcaster is not None and self._raw_viewers > 0:
				now = time.perf_counter()
				if (now - self._raw_encode_last_t) >= 0.065:
					self._raw_encode_last_t = now
					encode_raw = True

		if encode_raw and self.raw_control_broadcaster is not None:
			jpeg_bytes = encode_raw_frame_jpeg(frame, max_width=960)
			if jpeg_bytes:
				self.raw_control_broadcaster.update_jpeg(jpeg_bytes)

	def start(self) -> None:
		if self._running:
			return
		enable_high_res_timer()
		cv2.setNumThreads(2)
		self._running = True

		self._ctrl_shm = SharedMemory(create=True, size=CTRL_SHM_BYTES)
		self._frame_shm = SharedMemory(create=True, size=FRAME_SHM_BYTES)
		self._left_out_shm = SharedMemory(create=True, size=OUT_SHM_BYTES)
		self._right_out_shm = SharedMemory(create=True, size=OUT_SHM_BYTES)
		self._left_ctrl_out_shm = SharedMemory(create=True, size=OUT_SHM_BYTES)
		self._right_ctrl_out_shm = SharedMemory(create=True, size=OUT_SHM_BYTES)
		self._frame_array = np.ndarray((MAX_FRAME_H, MAX_FRAME_W, 3), dtype=np.uint8, buffer=self._frame_shm.buf)

		for out_s in (
			self._left_out_shm,
			self._right_out_shm,
			self._left_ctrl_out_shm,
			self._right_ctrl_out_shm,
		):
			HEADER_STRUCT.pack_into(out_s.buf, 0, 0, 0)

		self._write_ctrl(stop_flag=0)

		self.left_broadcaster.attach_shared_memory(self._left_out_shm)
		self.right_broadcaster.attach_shared_memory(self._right_out_shm)
		self.left_control_broadcaster.attach_shared_memory(self._left_ctrl_out_shm)
		self.right_control_broadcaster.attach_shared_memory(self._right_ctrl_out_shm)

		parent_pid = os.getpid()
		mp_ctx = multiprocessing.get_context("spawn")
		p_left = mp_ctx.Process(
			target=side_worker_process,
			args=(
				"left",
				parent_pid,
				self.left_gpu,
				self._ctrl_shm.name,
				self._frame_shm.name,
				self._left_out_shm.name,
				self._left_ctrl_out_shm.name,
			),
			daemon=True,
		)
		p_right = mp_ctx.Process(
			target=side_worker_process,
			args=(
				"right",
				parent_pid,
				self.right_gpu,
				self._ctrl_shm.name,
				self._frame_shm.name,
				self._right_out_shm.name,
				self._right_ctrl_out_shm.name,
			),
			daemon=True,
		)
		p_left.start()
		p_right.start()
		self._processes = [p_left, p_right]

		with self._lock:
			gen = self._source_gen
		threading.Thread(target=self._init_source, args=(gen,), daemon=True).start()

	def _init_source(self, gen: int) -> None:
		while self._running:
			with self._lock:
				if gen != self._source_gen:
					return
				target = self.source_path
			try:
				src_obj = VideoSource(target, on_frame=self._on_camera_frame, allow_fallback=True)
				with self._lock:
					if gen != self._source_gen or not self._running:
						src_obj.release()
						return
					self._source = src_obj
					self.source_path = src_obj.source
					self._source_connected = True
					self._source_error = None
				break
			except Exception as exc:
				with self._lock:
					if gen != self._source_gen:
						return
					self._source_error = str(exc)
					self._source_connected = False
				time.sleep(1.0)

	def stop(self) -> None:
		self._running = False
		with self._lock:
			self._source_gen += 1
			self._write_ctrl(stop_flag=1)

		self.left_broadcaster.stop()
		self.right_broadcaster.stop()
		self.left_control_broadcaster.stop()
		self.right_control_broadcaster.stop()
		if self.raw_control_broadcaster is not None:
			self.raw_control_broadcaster.stop()

		if self._source is not None:
			try:
				self._source.release()
			except Exception:
				pass
			self._source = None

		for proc in self._processes:
			try:
				proc.join(timeout=0.5)
				if proc.is_alive():
					proc.terminate()
					proc.join(timeout=0.3)
			except Exception:
				pass
		self._processes = []

		self._frame_array = None
		for shm_attr in (
			"_ctrl_shm",
			"_frame_shm",
			"_left_out_shm",
			"_right_out_shm",
			"_left_ctrl_out_shm",
			"_right_ctrl_out_shm",
		):
			shm = getattr(self, shm_attr, None)
			setattr(self, shm_attr, None)
			if shm is not None:
				try:
					shm.close()
				except Exception:
					pass
				try:
					shm.unlink()
				except Exception:
					pass
