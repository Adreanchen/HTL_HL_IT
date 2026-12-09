"""
3_live_tracking.py
------------------
Real-time FLL LEGO Robot YOLO26x GPU Tracker with Smooth Optical Zoom & Panning.

Features:
- Opens webcam (`cv2.VideoCapture(0)`) with low-latency MJPG capture & auto-reconnect on disconnect.
- Runs custom-trained YOLO26x weights (`best.engine` / `best.pt`) on the GPU (`device='cuda:0'`) with FP16 acceleration.
- Strictly tracks the "robot" class while rejecting human hands, arms, and shadows via configurable
  confidence (`CONF_THRESHOLD`), bounding-box geometry, and motion gating.
- Calculates real-time (X, Y) center coordinates, draws bounding boxes + telemetry HUD, and drives a
  2-stage fluid-head Smooth Zoom In/Out & Panning camera view.
- Gracefully handles scenarios where the robot is temporarily out of frame or stationary by smoothly
  zooming back out to the full table view.

Hotkeys (while window is active):
    q / ESC : Quit gracefully
    v       : Toggle display mode (Side-by-Side Split View vs. Zoomed View Only vs. Tracker HUD Only)
    r       : Reset camera zoom & tracking state
    m       : Toggle require-movement gate (unfocus when robot is completely stationary)
    + / =   : Increase confidence threshold (+0.05) to be stricter against hands/shadows
    -       : Decrease confidence threshold (-0.05) to be more sensitive

Usage:
    python 3_live_tracking.py --weights best.pt --source 0 --conf 0.55
"""

import argparse
import ctypes
import math
import os
import sys
import time
from pathlib import Path
from typing import Optional, Tuple
import cv2
import numpy as np

_VISION_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fll-vision")
if _VISION_PATH not in sys.path:
	sys.path.insert(0, _VISION_PATH)

try:
	import torch
	from ultralytics import YOLO
except ImportError:
	torch = None
	YOLO = None

from src.app.detector import OnnxYoloDetector, is_human_hand_or_arm, resolve_target_class_ids
from src.app.tracker import PredictiveCameraTracker


# =====================================================================
# TUNABLE TRACKING & FALSE-POSITIVE REJECTION PARAMETERS
# =====================================================================
# 1. CONF_THRESHOLD (0.0 .. 1.0):
#    Minimum YOLO26x confidence score required to accept a "robot" detection.
#    - Increase (e.g. 0.60 - 0.75) if human hands, sleeves, or shadows trigger false positives.
#    - Decrease (e.g. 0.40 - 0.50) if the robot is missed during fast turns or motion blur.
CONF_THRESHOLD = 0.55

# 2. AREA & ASPECT RATIO GUARDS:
#    Rejects tiny mat specks (< MIN_BOX_AREA_RATIO) and full-frame intrusions
#    (> MAX_BOX_AREA_RATIO) without biasing against large robots with attachments.
MIN_BOX_AREA_RATIO = 0.0015
MAX_BOX_AREA_RATIO = 0.55

# 3. SMOOTH CAMERA ZOOM & FLUID-HEAD PANNING PHYSICS:
TARGET_FPS = 60
# Maximum frames per second to run AI/motion analysis (video capture, smooth zoom, HUD, and hotkeys still run at full FPS).
# Change this value (e.g. 10, 15, 30) to adjust the analysis rate, or set to <= 0 or None to analyze every frame.
ANALYSIS_FPS = 15
ROBOT_ZOOM_W = 0.58          # Zoomed window width as fraction of full frame width
ROBOT_ZOOM_ASPECT = 9.0 / 16.0
ROBOT_ZOOM_H_MAX = 0.62
TARGET_SMOOTH_SPEED = 8.0    # Stage-1 target trajectory smoothing rate
PAN_SPEED = 6.5              # Stage-2 fluid-head camera pan speed
ZOOM_SPEED = 4.5             # Stage-2 smooth zoom in/out speed
PAN_DEADZONE_RATIO = 0.012   # Deadzone ratio to prevent micro-jitter
OUT_OF_FRAME_HOLD_SEC = 15.0 # Seconds to hold last position before zooming out when lost


def enable_high_res_timer() -> None:
	"""Enables 1ms OS timer resolution on Windows for smooth 60 FPS frame pacing."""
	if sys.platform.startswith("win"):
		try:
			ctypes.windll.winmm.timeBeginPeriod(1)
		except Exception:
			pass


def resolve_weights_path(preferred: str, use_cuda: bool = False) -> str:
	"""Finds trained `.engine` / `.onnx` / `.pt` weights across common output locations."""
	candidates = []
	if preferred and preferred != "best.pt":
		candidates.append(preferred)
	if use_cuda and YOLO is not None:
		candidates.extend(
			[
				"best.engine",
				os.path.join("models", "best.engine"),
				os.path.join("runs", "detect", "fll_robot_yolo26x", "weights", "best.engine"),
			]
		)
	candidates.extend(
		[
			os.path.join("models", "best.onnx"),
			"best.onnx",
		]
	)
	if YOLO is not None and torch is not None:
		candidates.extend(
			[
				preferred,
				"best.pt",
				os.path.join("models", "best.pt"),
				os.path.join("runs", "detect", "fll_robot_yolo26x", "weights", "best.pt"),
				os.path.join("runs", "detect", "train", "weights", "best.pt"),
			]
		)
	for path in candidates:
		if path and os.path.isfile(path):
			return path

	print(
		f"[WARN] Custom trained weights '{preferred}' not found yet.\n"
		"[WARN] Falling back to base 'yolo26x.pt' so you can test the live tracking pipeline now.\n"
		"[WARN] Run `python 2_train_model.py` after labeling to generate your custom `best.pt`."
	)
	return "yolo26x.pt"


def open_camera_robust(source, width: int = 1280, height: int = 720, fps: int = TARGET_FPS):
	"""
	Opens a webcam index (e.g. 0) or video file path with low-latency DirectShow + MJPG settings.
	Returns an opened `cv2.VideoCapture` instance or `None` if unavailable.
	"""
	if isinstance(source, int) and sys.platform.startswith("win"):
		cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
		if cap.isOpened():
			cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
			cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
			cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
			cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
			cap.set(cv2.CAP_PROP_FPS, fps)
			ret, frame = cap.read()
			if ret and frame is not None:
				return cap
			cap.release()

	cap = cv2.VideoCapture(source)
	if cap.isOpened():
		cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
		cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
		cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
		cap.set(cv2.CAP_PROP_FPS, fps)
		ret, frame = cap.read()
		if ret and frame is not None:
			return cap
		cap.release()

	return None


class SmoothCameraController:
	"""
	Predictive Kalman-filtered virtual camera that leads smoothly ahead of moving robots
	and holds focus on the robot's last known position when stopped or occluded.
	"""

	def __init__(self):
		self._tracker = PredictiveCameraTracker(
			hold_sec=OUT_OF_FRAME_HOLD_SEC,
			zoom_w_ratio=ROBOT_ZOOM_W,
			preserve_frame_aspect=True,
		)
		self.last_state = None

	def reset(self, frame_w: int, frame_h: int) -> None:
		self._tracker.reset(frame_w, frame_h)
		self.last_state = None

	def update(
		self,
		frame_w: int,
		frame_h: int,
		target_center: Optional[Tuple[int, int]],
		dt: float,
		is_new_observation: bool = True,
	) -> Tuple[int, int, int, int]:
		now = time.perf_counter()
		if target_center is not None and is_new_observation:
			self._tracker.observe(float(target_center[0]), float(target_center[1]), frame_w, frame_h, now)

		state = self._tracker.step(frame_w, frame_h, dt, now)
		self.last_state = state

		win_w = max(64, min(frame_w, int(round(state.win_w))))
		win_h = max(64, min(frame_h, int(round(state.win_h))))

		if win_w >= frame_w - 2 and win_h >= frame_h - 2:
			return 0, 0, frame_w, frame_h

		wx = max(0, int(round(state.cam_x - win_w * 0.5)))
		wy = max(0, int(round(state.cam_y - win_h * 0.5)))
		if wx + win_w > frame_w:
			wx = max(0, frame_w - win_w)
		if wy + win_h > frame_h:
			wy = max(0, frame_h - win_h)
		return wx, wy, win_w, win_h


class MotionActivityGate:
	"""
	Fast frame-difference motion gate so that if there is zero movement on the table,
	the camera does not stay focused on a stationary object.
	"""

	def __init__(self, width: int = 240, height: int = 135):
		self.width = width
		self.height = height
		self.prev_blur: Optional[np.ndarray] = None
		self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))

	def get_motion_mask(self, frame: np.ndarray) -> np.ndarray:
		small = cv2.resize(frame, (self.width, self.height), interpolation=cv2.INTER_AREA)
		blur = cv2.GaussianBlur(small, (5, 5), 0)
		if self.prev_blur is None:
			self.prev_blur = blur
			return np.zeros((self.height, self.width), dtype=np.uint8)

		diff = np.max(cv2.absdiff(blur, self.prev_blur), axis=2)
		self.prev_blur = blur
		base = float(cv2.mean(diff)[0])
		th = max(14, min(36, int(round(base * 2.2 + 11.0))))
		_, mask = cv2.threshold(diff, th, 255, cv2.THRESH_BINARY)
		opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)
		if cv2.countNonZero(opened) > int(self.width * self.height * 0.45):
			return np.zeros((self.height, self.width), dtype=np.uint8)
		return opened

	def is_bbox_moving(self, motion_mask: np.ndarray, bbox: Tuple[int, int, int, int], fw: int, fh: int) -> bool:
		x1, y1, x2, y2 = bbox
		sx = self.width / float(max(1, fw))
		sy = self.height / float(max(1, fh))
		mx1 = max(0, int(x1 * sx) - 2)
		my1 = max(0, int(y1 * sy) - 2)
		mx2 = min(self.width, int(x2 * sx) + 2)
		my2 = min(self.height, int(y2 * sy) + 2)
		if mx2 <= mx1 or my2 <= my1:
			return False
		active_px = int(cv2.countNonZero(motion_mask[my1:my2, mx1:mx2]))
		return active_px >= 10


def select_best_robot_detection(
	results,
	frame_w: int,
	frame_h: int,
	conf_threshold: float,
	last_center: Optional[Tuple[int, int]],
	motion_gate: Optional[MotionActivityGate] = None,
	motion_mask: Optional[np.ndarray] = None,
	require_motion: bool = False,
	frame: Optional[np.ndarray] = None,
	candidates=None,
	target_class_ids: Optional[Tuple[int, ...]] = (0,),
) -> Optional[Tuple[int, int, int, int, int, int, float]]:
	"""
	Extracts the best "robot" bounding box `(x1, y1, x2, y2, cx, cy, conf)` from YOLO or ONNX output.
	Applies confidence, class ID, area, skin/hand rejection, and optional movement filtering
	without biasing against large or non-white/non-cyan robots.
	"""
	raw_items = []
	if candidates is not None:
		for x1, y1, x2, y2, conf in candidates:
			raw_items.append((float(x1), float(y1), float(x2), float(y2), float(conf), 0))
	else:
		if not results or len(results) == 0:
			return None
		boxes = results[0].boxes
		if boxes is None or len(boxes) == 0:
			return None
		xyxy_arr = boxes.xyxy.detach().cpu().numpy()
		conf_arr = boxes.conf.detach().cpu().numpy()
		cls_arr = boxes.cls.detach().cpu().numpy() if boxes.cls is not None else np.zeros(len(conf_arr))
		for i in range(len(xyxy_arr)):
			cls_id = int(round(float(cls_arr[i])))
			if target_class_ids is not None and cls_id not in target_class_ids:
				continue
			raw_items.append(
				(
					float(xyxy_arr[i][0]),
					float(xyxy_arr[i][1]),
					float(xyxy_arr[i][2]),
					float(xyxy_arr[i][3]),
					float(conf_arr[i]),
					cls_id,
				)
			)

	if not raw_items:
		return None

	total_area = float(frame_w * frame_h)
	best_candidate = None
	best_score = -1.0

	for x1_f, y1_f, x2_f, y2_f, conf, _ in raw_items:
		if conf < conf_threshold:
			continue

		x1 = max(0, min(frame_w - 1, int(round(x1_f))))
		y1 = max(0, min(frame_h - 1, int(round(y1_f))))
		x2 = max(x1 + 1, min(frame_w, int(round(x2_f))))
		y2 = max(y1 + 1, min(frame_h, int(round(y2_f))))

		bw = x2 - x1
		bh = y2 - y1
		area = float(bw * bh)

		# Reject specks or full-frame intrusions
		if area < total_area * MIN_BOX_AREA_RATIO or area > total_area * MAX_BOX_AREA_RATIO:
			continue

		is_moving = False
		if motion_gate is not None and motion_mask is not None:
			is_moving = motion_gate.is_bbox_moving(motion_mask, (x1, y1, x2, y2), frame_w, frame_h)

		if require_motion and not is_moving:
			continue

		if frame is not None and is_human_hand_or_arm(frame, (x1, y1, x2, y2)):
			continue

		cx = int(round((x1 + x2) * 0.5))
		cy = int(round((y1 + y2) * 0.5))

		# Score by confidence with a gentle continuity bonus near previous tracked center
		score = conf * (1.15 if is_moving else 1.0)
		if last_center is not None:
			dist = math.hypot(cx - last_center[0], cy - last_center[1])
			if dist < max(frame_w, frame_h) * 0.35:
				score *= 1.25

		if score > best_score:
			best_score = score
			best_candidate = (x1, y1, x2, y2, cx, cy, conf)

	return best_candidate


def detect_motion_fallback(
	motion_mask: np.ndarray,
	frame_w: int,
	frame_h: int,
	frame: Optional[np.ndarray] = None,
	last_center: Optional[Tuple[int, int]] = None,
) -> Optional[Tuple[int, int, int, int, int, int, float]]:
	"""
	Fallback motion contour tracker used when a moving LEGO robot is not classified by YOLO
	(e.g. during fast motion blur), while rejecting human hands/arms without size or color bias.
	"""
	if cv2.countNonZero(motion_mask) < 20:
		return None

	closed = cv2.morphologyEx(
		motion_mask,
		cv2.MORPH_CLOSE,
		cv2.getStructuringElement(cv2.MORPH_RECT, (11, 11)),
	)
	contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
	if not contours:
		return None

	mw, mh = motion_mask.shape[1], motion_mask.shape[0]
	sx = frame_w / float(mw)
	sy = frame_h / float(mh)

	best_candidate = None
	best_score = -1.0

	for c in contours:
		area = cv2.contourArea(c)
		if area < 18 or area > (mw * mh * 0.55):
			continue

		bx, by, bw, bh = cv2.boundingRect(c)
		if bw <= 0 or bh <= 0:
			continue
		if (area / float(bw * bh)) < 0.25:
			continue
		hull_area = max(1.0, float(cv2.contourArea(cv2.convexHull(c))))
		if (area / hull_area) < 0.40:
			continue

		x1 = max(0, int(round(bx * sx)))
		y1 = max(0, int(round(by * sy)))
		x2 = min(frame_w, int(round((bx + bw) * sx)))
		y2 = min(frame_h, int(round((by + bh) * sy)))

		box_w = x2 - x1
		box_h = y2 - y1
		if box_w < 24 or box_h < 24:
			continue
		if max(box_w, box_h) / max(1.0, float(min(box_w, box_h))) > 3.2:
			continue
		if frame_w >= int(frame_h * 1.15):
			if box_w > int(frame_w * 0.25) or box_h > int(frame_h * 0.55):
				continue
			cx_cand = (x1 + x2) * 0.5
			cy_cand = (y1 + y2) * 0.5
			in_left = (frame_w * 0.22 <= cx_cand <= frame_w * 0.515) and (frame_h * 0.11 <= cy_cand <= frame_h * 0.955)
			in_right = (frame_w * 0.51 <= cx_cand <= frame_w * 0.825) and (frame_h * 0.11 <= cy_cand <= frame_h * 0.96)
			if not (in_left or in_right):
				continue

		if frame is not None and is_human_hand_or_arm(frame, (x1, y1, x2, y2)):
			continue

		cx = int(round((x1 + x2) * 0.5))
		cy = int(round((y1 + y2) * 0.5))
		score = float(area)
		if last_center is not None and math.hypot(cx - last_center[0], cy - last_center[1]) < max(frame_w, frame_h) * 0.35:
			score *= 1.35
		if score > best_score:
			best_score = score
			best_candidate = (x1, y1, x2, y2, cx, cy, 0.85)

	return best_candidate


def run_live_tracking(
	weights_path: str = "best.pt",
	source=0,
	conf_threshold: float = CONF_THRESHOLD,
	device: str = "cuda:0",
	imgsz: int = 1280,
	require_motion: bool = False,
) -> None:
	enable_high_res_timer()

	# Auto-resolve acceleration device
	dev_lower = str(device).strip().lower()
	has_cuda = bool(torch is not None and torch.cuda.is_available())
	has_mps = bool(torch is not None and hasattr(torch.backends, "mps") and torch.backends.mps.is_available())
	if dev_lower in ("auto", "default", ""):
		if has_cuda:
			device = "cuda:0"
		elif has_mps:
			device = "mps"
		else:
			device = "cpu"
	elif device.startswith("cuda") and not has_cuda:
		print("[WARN] CUDA is not available in current PyTorch environment; falling back to CPU.")
		device = "cpu"
	use_half = device.startswith("cuda")

	resolved_weights = resolve_weights_path(weights_path, use_cuda=use_half)
	onnx_model = None
	model = None
	if resolved_weights.lower().endswith(".onnx"):
		print(f"[INFO] Loading lightweight ONNX Runtime model: {resolved_weights}")
		onnx_model = OnnxYoloDetector(resolved_weights)
	else:
		if YOLO is None:
			raise RuntimeError("PyTorch/Ultralytics is required to load .pt/.engine weights. Export .onnx or install requirements-train.txt.")
		print(f"[INFO] Loading YOLO26x weights: {resolved_weights} on {device} (FP16={use_half})")
		model = YOLO(resolved_weights, task="detect")

	print(f"[INFO] Opening camera source: {source}...")
	cap = open_camera_robust(source)
	if cap is None and (source == 0 or str(source) == "0"):
		videos_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "videos")
		if os.path.isdir(videos_dir):
			mp4_files = sorted(
				os.path.join(videos_dir, f)
				for f in os.listdir(videos_dir)
				if f.lower().endswith(".mp4")
			)
			if mp4_files:
				source = mp4_files[0]
				print(f"[INFO] Webcam 0 unavailable; falling back to video file: {source}")
				cap = open_camera_robust(source)
	if cap is None:
		raise RuntimeError(f"Could not open video source '{source}'. Check that the webcam is connected.")

	camera_ctrl = SmoothCameraController()
	motion_gate = MotionActivityGate()

	last_detection: Optional[Tuple[int, int, int, int, int, int, float]] = None
	last_seen_time = 0.0
	last_center: Optional[Tuple[int, int]] = None
	analysis_interval = (1.0 / ANALYSIS_FPS) if (ANALYSIS_FPS is not None and ANALYSIS_FPS > 0) else 0.0
	last_analysis_time: Optional[float] = None
	view_mode = 0  # 0 = Split View (Tracker HUD + Smooth Zoom), 1 = Smooth Zoom Only, 2 = Tracker HUD Only

	window_name = "FLL YOLO26x Robot Tracker (q: quit | v: view | m: motion-gate | +/-: conf)"
	cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)

	prev_time = time.perf_counter()
	fps_ema = 60.0
	disconnect_streak = 0

	try:
		while True:
			now = time.perf_counter()
			dt = max(0.001, now - prev_time)
			prev_time = now
			fps_ema = fps_ema * 0.9 + (1.0 / dt) * 0.1

			ret, frame = cap.read()
			if not ret or frame is None:
				disconnect_streak += 1
				if isinstance(source, str):
					# Loop video file seamlessly
					cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
					continue

				if disconnect_streak >= 15:
					print("[WARN] Camera frame read failed. Attempting to reconnect webcam...")
					try:
						cap.release()
					except Exception:
						pass
					time.sleep(0.5)
					cap = open_camera_robust(source)
					disconnect_streak = 0
				else:
					time.sleep(0.01)
				continue

			disconnect_streak = 0
			frame_h, frame_w = frame.shape[:2]

			should_analyze = (
				last_analysis_time is None
				or analysis_interval <= 0.0
				or (now - last_analysis_time) >= analysis_interval
			)
			obs_center = None
			if should_analyze:
				last_analysis_time = now
				motion_mask = motion_gate.get_motion_mask(frame)

				det = None
				if onnx_model is not None:
					cands = onnx_model.predict(frame, conf_thresh=conf_threshold)
					det = select_best_robot_detection(
						results=None,
						frame_w=frame_w,
						frame_h=frame_h,
						conf_threshold=conf_threshold,
						last_center=last_center,
						motion_gate=motion_gate,
						motion_mask=motion_mask,
						require_motion=require_motion,
						frame=frame,
						candidates=cands,
						target_class_ids=onnx_model.target_class_ids,
					)
				elif model is not None:
					# Run YOLO inference on GPU/CPU
					is_end2end = bool(getattr(getattr(model, "model", None), "end2end", False))
					predict_kwargs = {
						"source": frame,
						"device": device,
						"conf": conf_threshold,
						"imgsz": imgsz,
						"half": use_half,
						"verbose": False,
					}
					if is_end2end:
						predict_kwargs["nms"] = False
					with torch.inference_mode():
						results = model.predict(**predict_kwargs)

					det = select_best_robot_detection(
						results=results,
						frame_w=frame_w,
						frame_h=frame_h,
						conf_threshold=conf_threshold,
						last_center=last_center,
						motion_gate=motion_gate,
						motion_mask=motion_mask,
						require_motion=require_motion,
						frame=frame,
						target_class_ids=resolve_target_class_ids(getattr(model, "names", None)),
					)

				# Fallback: Moving LEGO robot contour tracker (rejecting human hands/arms)
				if det is None:
					det = detect_motion_fallback(
						motion_mask=motion_mask,
						frame_w=frame_w,
						frame_h=frame_h,
						frame=frame,
						last_center=last_center,
					)

				if det is not None:
					last_detection = det
					last_seen_time = now
					last_center = (det[4], det[5])
					obs_center = (det[4], det[5])
				elif last_detection is not None and (now - last_seen_time) > 1.2:
					# Briefly lost/occluded: camera controller still holds last position for OUT_OF_FRAME_HOLD_SEC (15s)
					last_detection = None
					last_center = None

			wx, wy, win_w, win_h = camera_ctrl.update(
				frame_w,
				frame_h,
				obs_center,
				dt,
				is_new_observation=(obs_center is not None),
			)
			active_target = (last_detection[4], last_detection[5]) if last_detection is not None else None

			# 1. Build Smooth Zoomed View
			cropped = frame[wy : wy + win_h, wx : wx + win_w]
			zoom_view = cv2.resize(cropped, (frame_w, frame_h), interpolation=cv2.INTER_LINEAR)

			# 2. Build Full-Field Tracker HUD View
			hud_view = frame.copy()

			# Draw active smooth-zoom camera window rectangle in cyan
			if win_w < frame_w - 2 or win_h < frame_h - 2:
				cv2.rectangle(hud_view, (wx, wy), (wx + win_w, wy + win_h), (255, 200, 0), 2)

			# Draw robot bounding box and (X, Y) center coordinates
			if last_detection is not None:
				x1, y1, x2, y2, cx, cy, conf = last_detection
				cv2.rectangle(hud_view, (x1 - 1, y1 - 1), (x2 + 1, y2 + 1), (10, 15, 10), 4)
				cv2.rectangle(hud_view, (x1, y1), (x2, y2), (0, 240, 75), 2)

				# Draw center crosshair at (cx, cy)
				cv2.drawMarker(
					hud_view,
					(cx, cy),
					(0, 255, 255),
					markerType=cv2.MARKER_CROSS,
					markerSize=16,
					thickness=2,
				)

				label = f"ROBOT ({cx}, {cy}) | conf={conf:.2f}"
				cv2.rectangle(hud_view, (x1, max(0, y1 - 28)), (min(frame_w, x1 + 290), y1), (0, 180, 55), -1)
				cv2.putText(
					hud_view,
					label,
					(x1 + 6, max(18, y1 - 8)),
					cv2.FONT_HERSHEY_SIMPLEX,
					0.55,
					(255, 255, 255),
					2,
					cv2.LINE_AA,
				)

			# Telemetry status bar
			status_txt = (
				f"FPS: {fps_ema:4.1f} | Conf: {conf_threshold:.2f} | "
				f"MotionGate: {'ON' if require_motion else 'OFF'} | "
				f"Center: {active_target if active_target else 'IDLE (Full Table)'}"
			)
			cv2.rectangle(hud_view, (10, 10), (min(frame_w - 10, 680), 44), (15, 23, 42), -1)
			cv2.putText(
				hud_view,
				status_txt,
				(18, 33),
				cv2.FONT_HERSHEY_SIMPLEX,
				0.55,
				(255, 255, 255),
				1,
				cv2.LINE_AA,
			)

			if view_mode == 0:
				half_w = max(320, frame_w // 2)
				half_h = max(180, frame_h // 2)
				left_pane = cv2.resize(hud_view, (half_w, half_h), interpolation=cv2.INTER_AREA)
				right_pane = cv2.resize(zoom_view, (half_w, half_h), interpolation=cv2.INTER_AREA)
				cv2.putText(left_pane, "TRACKER HUD (Full Table)", (12, half_h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 240, 75), 2)
				cv2.putText(right_pane, "SMOOTH AUTO-ZOOM VIEW", (12, half_h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 200, 0), 2)
				display_img = np.hstack((left_pane, right_pane))
			elif view_mode == 1:
				display_img = zoom_view
			else:
				display_img = hud_view

			cv2.imshow(window_name, display_img)

			key = cv2.waitKey(1) & 0xFF
			if key in (27, ord("q"), ord("Q")):
				print("[INFO] Exit key pressed. Shutting down tracker...")
				break
			elif key in (ord("v"), ord("V")):
				view_mode = (view_mode + 1) % 3
			elif key in (ord("r"), ord("R")):
				camera_ctrl.reset(frame_w, frame_h)
				last_detection = None
				last_center = None
				last_seen_time = 0.0
				last_analysis_time = None
			elif key in (ord("m"), ord("M")):
				require_motion = not require_motion
				print(f"[INFO] Motion gate set to: {require_motion}")
			elif key in (ord("+"), ord("=")):
				conf_threshold = min(0.95, round(conf_threshold + 0.05, 2))
				print(f"[INFO] Confidence threshold increased to {conf_threshold:.2f}")
			elif key in (ord("-"), ord("_")):
				conf_threshold = max(0.15, round(conf_threshold - 0.05, 2))
				print(f"[INFO] Confidence threshold decreased to {conf_threshold:.2f}")

			# Handle window 'X' button close gracefully
			if cv2.getWindowProperty(window_name, cv2.WND_PROP_VISIBLE) < 1:
				break

	except KeyboardInterrupt:
		print("\n[INFO] Interrupted by user (Ctrl+C).")
	finally:
		try:
			if cap is not None:
				cap.release()
		except Exception:
			pass
		cv2.destroyAllWindows()
		print("[INFO] Camera released and windows closed cleanly.")


def parse_args():
	parser = argparse.ArgumentParser(
		description="Real-time YOLO26x FLL LEGO Robot Tracker with GPU acceleration and smooth zoom."
	)
	parser.add_argument(
		"--weights",
		"-w",
		type=str,
		default="best.pt",
		help="Path to trained YOLO26x weights (default: best.pt)",
	)
	parser.add_argument(
		"--source",
		"-s",
		type=str,
		default="0",
		help="Webcam index (default: 0) or path to video file",
	)
	parser.add_argument(
		"--conf",
		"-c",
		type=float,
		default=CONF_THRESHOLD,
		help=f"Confidence threshold 0..1 to reject hands/shadows (default: {CONF_THRESHOLD})",
	)
	parser.add_argument(
		"--device",
		type=str,
		default="auto",
		help="Inference device: 'auto' (CUDA -> MPS -> CPU), 'cuda:0', 'mps', or 'cpu' (default: auto)",
	)
	parser.add_argument(
		"--imgsz",
		type=int,
		default=1280,
		help="YOLO26x inference image size (default: 1280)",
	)
	parser.add_argument(
		"--track-stationary",
		action="store_true",
		default=True,
		help="Stay focused on stationary robots even when there is no movement (default: enabled)",
	)
	parser.add_argument(
		"--require-motion",
		action="store_true",
		default=False,
		help="Only track robots while they are actively moving",
	)
	return parser.parse_args()


if __name__ == "__main__":
	args = parse_args()
	src = int(args.source) if args.source.isdigit() else args.source
	try:
		run_live_tracking(
			weights_path=args.weights,
			source=src,
			conf_threshold=args.conf,
			device=args.device,
			imgsz=args.imgsz,
			require_motion=bool(args.require_motion),
		)
	except Exception as exc:
		print(f"[ERROR] {exc}", file=sys.stderr)
		sys.exit(1)
