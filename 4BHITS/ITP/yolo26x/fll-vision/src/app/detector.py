import ast
from collections import deque
import math
import os
from typing import Optional, Sequence, Tuple
import cv2
import numpy as np

try:
	import onnxruntime as ort
except Exception:
	ort = None

try:
	import torch
	from ultralytics import YOLO
except Exception:
	torch = None
	YOLO = None

from .config import (
	AUTO_ENHANCE_ENABLED,
	CONFIRM_FRAMES,
	DETECTION_HEIGHT,
	DETECTION_WIDTH,
	MAX_AREA_RATIO,
	MAX_BBOX_H_RATIO,
	MAX_BBOX_W_RATIO,
	MAX_STEP_RATIO,
	MIN_AREA_RATIO,
	MIN_MOTION_PIXELS,
	TARGET_BRIGHTNESS,
	YOLO_CONF,
	YOLO_IMGSZ,
)


_AUTO_CLASSES = object()


def resolve_target_class_ids(names) -> tuple[int, ...]:
	"""
	Resolves target robot class IDs from Ultralytics `names` metadata (dict, list, or string).
	Single-class models always resolve to their single class ID; multi-class models match
	names containing 'robot' (falling back to (0,) if none match).
	"""
	if isinstance(names, str):
		try:
			names = ast.literal_eval(names)
		except Exception:
			names = None

	entries: list[tuple[int, str]] = []
	if isinstance(names, dict):
		for k, v in names.items():
			try:
				entries.append((int(k), str(v)))
			except Exception:
				continue
	elif isinstance(names, (list, tuple)):
		entries = [(idx, str(v)) for idx, v in enumerate(names)]

	if not entries:
		return (0,)
	if len(entries) == 1:
		return (entries[0][0],)

	robot_ids = tuple(sorted(idx for idx, label in entries if "robot" in label.lower()))
	return robot_ids if robot_ids else (0,)


def is_human_hand_or_arm(frame: np.ndarray, bbox: Tuple[int, int, int, int]) -> bool:
	"""
	Rejects human hands, fingers, and arms using interior YCrCb + HSV flesh masks
	(excluding bright printed peach mat artwork Y > 165 and outside-box wood rails)
	with tight symmetric border checks and zero small-robot or color bias.
	"""
	if frame is None or frame.size == 0:
		return False

	fh, fw = frame.shape[:2]
	if fh <= 0 or fw <= 0:
		return False

	x1, y1, x2, y2 = bbox
	x1 = max(0, min(fw - 1, int(x1)))
	y1 = max(0, min(fh - 1, int(y1)))
	x2 = max(x1 + 1, min(fw, int(x2)))
	y2 = max(y1 + 1, min(fh, int(y2)))

	crop = frame[y1:y2, x1:x2]
	area = float((x2 - x1) * (y2 - y1))
	if area <= 0.0 or crop.size == 0:
		return False

	ycrcb = cv2.cvtColor(crop, cv2.COLOR_BGR2YCrCb)
	hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
	# Cap Y <= 165 so bright printed peach/tan mat artwork does not trigger skin masks
	skin_mask = cv2.bitwise_and(
		cv2.inRange(ycrcb, (40, 133, 77), (165, 177, 127)),
		cv2.inRange(hsv, (0, 25, 50), (22, 180, 255)),
	)
	true_skin_mask = cv2.bitwise_and(
		cv2.inRange(ycrcb, (40, 138, 77), (165, 177, 127)),
		cv2.inRange(hsv, (0, 30, 50), (17, 180, 255)),
	)
	skin_ratio = cv2.countNonZero(skin_mask) / area
	true_skin_ratio = cv2.countNonZero(true_skin_mask) / area

	if fw >= int(fh * 1.15):
		cx = (x1 + x2) * 0.5
		cy = (y1 + y2) * 0.5
		in_left = (fw * 0.22 <= cx <= fw * 0.515) and (fh * 0.11 <= cy <= fh * 0.955)
		in_right = (fw * 0.51 <= cx <= fw * 0.825) and (fh * 0.11 <= cy <= fh * 0.96)
		if not (in_left or in_right):
			return True
		if cx <= fw * 0.515:
			near_border = (
				x1 < fw * 0.235
				or x2 > fw * 0.50
				or y1 < fh * 0.13
				or y2 > fh * 0.92
			)
		else:
			near_border = (
				x1 < fw * 0.525
				or x2 > fw * 0.80
				or y1 < fh * 0.13
				or y2 > fh * 0.92
			)
	else:
		near_border = (
			x1 < fw * 0.04
			or x2 > fw * 0.96
			or y1 < fh * 0.04
			or y2 > fh * 0.96
		)

	if true_skin_ratio > 0.20 or skin_ratio > 0.28:
		return True
	if near_border and (true_skin_ratio > 0.14 or skin_ratio > 0.20):
		return True
	return False


class OnnxYoloDetector:
	"""
	Lightweight ONNX YOLO object detector requiring zero PyTorch or Ultralytics.
	Uses `onnxruntime` when installed, or OpenCV's built-in `cv2.dnn` ONNX engine
	(allowing zero-extra-dependency ONNX inference on Python 3.15+).
	Supports both standard YOLOv8/v11 output tensors [1, 4+nc, N] (via OpenCV NMS)
	and end-to-end NMS-free YOLO26 tensors [1, N, 6].
	"""

	def __init__(self, model_path: str, target_class_ids: Optional[Sequence[int]] = _AUTO_CLASSES):
		self.backend = "opencv_dnn"
		self.session = None
		self.net = None
		self.input_name = "images"
		self.imgsz_h = YOLO_IMGSZ
		self.imgsz_w = YOLO_IMGSZ
		self.input_dtype = np.float32
		self.target_class_ids: Optional[tuple[int, ...]] = (
			(0,)
			if target_class_ids is _AUTO_CLASSES
			else (tuple(int(c) for c in target_class_ids) if target_class_ids is not None else None)
		)

		if ort is not None:
			self.backend = "onnxruntime"
			available = ort.get_available_providers()
			preferred = [
				p
				for p in ("CUDAExecutionProvider", "DmlExecutionProvider", "CoreMLExecutionProvider", "CPUExecutionProvider")
				if p in available
			] or ["CPUExecutionProvider"]
			opts = ort.SessionOptions()
			opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
			self.session = ort.InferenceSession(model_path, sess_options=opts, providers=preferred)
			inp = self.session.get_inputs()[0]
			self.input_name = inp.name
			shape = inp.shape
			self.imgsz_h = int(shape[2]) if len(shape) >= 4 and isinstance(shape[2], int) and shape[2] > 0 else YOLO_IMGSZ
			self.imgsz_w = int(shape[3]) if len(shape) >= 4 and isinstance(shape[3], int) and shape[3] > 0 else YOLO_IMGSZ
			self.input_dtype = np.float16 if "float16" in str(inp.type).lower() else np.float32
			if target_class_ids is _AUTO_CLASSES:
				try:
					meta = self.session.get_modelmeta().custom_metadata_map or {}
					self.target_class_ids = resolve_target_class_ids(meta.get("names"))
				except Exception:
					self.target_class_ids = (0,)
		else:
			self.net = cv2.dnn.readNetFromONNX(model_path)
			if int(cv2.__version__.split(".", 1)[0]) < 5:
				self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
				self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)

	def _letterbox(self, image: np.ndarray):
		ih, iw = image.shape[:2]
		scale = min(self.imgsz_w / float(max(1, iw)), self.imgsz_h / float(max(1, ih)))
		nw = max(1, int(round(iw * scale)))
		nh = max(1, int(round(ih * scale)))
		resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR) if (nw != iw or nh != ih) else image
		dw = (self.imgsz_w - nw) * 0.5
		dh = (self.imgsz_h - nh) * 0.5
		top = int(round(dh - 0.1))
		bottom = int(round(dh + 0.1))
		left = int(round(dw - 0.1))
		right = int(round(dw + 0.1))
		padded = cv2.copyMakeBorder(
			resized,
			max(0, top),
			max(0, bottom),
			max(0, left),
			max(0, right),
			cv2.BORDER_CONSTANT,
			value=(114, 114, 114),
		)
		if padded.shape[0] != self.imgsz_h or padded.shape[1] != self.imgsz_w:
			padded = cv2.resize(padded, (self.imgsz_w, self.imgsz_h), interpolation=cv2.INTER_LINEAR)
		rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
		tensor = np.ascontiguousarray(rgb.transpose(2, 0, 1), dtype=self.input_dtype) / 255.0
		return tensor[np.newaxis, ...], scale, float(max(0, left)), float(max(0, top))

	def parse_raw_output(
		self,
		raw: np.ndarray,
		iw: int,
		ih: int,
		scale: float,
		pad_x: float,
		pad_y: float,
		conf_thresh: float = YOLO_CONF,
	):
		"""Parses raw ONNX output tensors for both YOLO26 [1, N, 6] and YOLOv8/v11 [1, 4+nc, N]."""
		if raw is None:
			return []
		raw = np.asarray(raw)
		if raw.ndim == 3:
			raw = raw[0]
		if raw.ndim != 2 or raw.shape[0] == 0:
			return []

		# End-to-end NMS-free YOLO26 format: [N, 6] -> (x1, y1, x2, y2, conf, cls)
		if raw.shape[1] in (6, 7) and raw.shape[0] <= 1000:
			results = []
			for row in raw:
				conf = float(row[4])
				if conf < conf_thresh or float(row[2]) <= float(row[0]) or float(row[3]) <= float(row[1]):
					continue
				cls_id = int(round(float(row[5])))
				if self.target_class_ids is not None and cls_id not in self.target_class_ids:
					continue
				x1 = max(0.0, min(float(iw), (float(row[0]) - pad_x) / scale))
				y1 = max(0.0, min(float(ih), (float(row[1]) - pad_y) / scale))
				x2 = max(x1 + 1.0, min(float(iw), (float(row[2]) - pad_x) / scale))
				y2 = max(y1 + 1.0, min(float(ih), (float(row[3]) - pad_y) / scale))
				results.append((x1, y1, x2, y2, conf))
			results.sort(key=lambda b: b[4], reverse=True)
			return results

		# Standard YOLOv8/v11 format: [4 + nc, N] -> transpose to [N, 4 + nc]
		if raw.shape[0] < raw.shape[1] and raw.shape[0] <= 128:
			preds = raw.T
		else:
			preds = raw
		if preds.ndim != 2 or preds.shape[1] < 5:
			return []

		cls_scores = preds[:, 4:]
		if cls_scores.shape[1] == 1:
			confs = cls_scores[:, 0]
			cls_ids = np.zeros(len(preds), dtype=np.int64)
		else:
			cls_ids = np.argmax(cls_scores, axis=1)
			confs = cls_scores[np.arange(len(preds)), cls_ids]

		keep_mask = confs >= conf_thresh
		if self.target_class_ids is not None:
			keep_mask = keep_mask & np.isin(cls_ids, self.target_class_ids)
		if not np.any(keep_mask):
			return []

		filtered = preds[keep_mask]
		f_confs = confs[keep_mask]
		cx = (filtered[:, 0] - pad_x) / scale
		cy = (filtered[:, 1] - pad_y) / scale
		bw = filtered[:, 2] / scale
		bh = filtered[:, 3] / scale

		nms_boxes = []
		nms_scores = []
		xyxy_list = []
		for i in range(len(filtered)):
			x1 = max(0.0, min(float(iw), float(cx[i] - bw[i] * 0.5)))
			y1 = max(0.0, min(float(ih), float(cy[i] - bh[i] * 0.5)))
			x2 = max(x1 + 1.0, min(float(iw), float(cx[i] + bw[i] * 0.5)))
			y2 = max(y1 + 1.0, min(float(ih), float(cy[i] + bh[i] * 0.5)))
			nms_boxes.append([int(round(x1)), int(round(y1)), int(round(x2 - x1)), int(round(y2 - y1))])
			nms_scores.append(float(f_confs[i]))
			xyxy_list.append((x1, y1, x2, y2, float(f_confs[i])))

		idxs = cv2.dnn.NMSBoxes(nms_boxes, nms_scores, float(conf_thresh), 0.45)
		if idxs is None or len(idxs) == 0:
			return []
		flat_idxs = np.asarray(idxs).reshape(-1).tolist()
		results = [xyxy_list[int(i)] for i in flat_idxs]
		results.sort(key=lambda b: b[4], reverse=True)
		return results

	def predict(self, image: np.ndarray, conf_thresh: float = YOLO_CONF):
		"""Returns list of (x1, y1, x2, y2, conf) sorted descending by confidence."""
		ih, iw = image.shape[:2]
		blob, scale, pad_x, pad_y = self._letterbox(image)
		if self.backend == "onnxruntime" and self.session is not None:
			outputs = self.session.run(None, {self.input_name: blob})
			if not outputs:
				return []
			raw = np.asarray(outputs[0])
		elif self.net is not None:
			self.net.setInput(blob)
			raw = np.asarray(self.net.forward())
		else:
			return []
		return self.parse_raw_output(raw, iw, ih, scale, pad_x, pad_y, conf_thresh=conf_thresh)


class AutoEnhancer:
	"""
	Real-time automatic brightness (adaptive gamma), contrast (soft percentile stretch),
	and white-balance normalizer using a 1x256x3 Look-Up Table (cv2.LUT).
	Smooths lighting parameters over time so camera brightness never flickers.
	"""

	def __init__(self, target_luma: float = TARGET_BRIGHTNESS):
		self.target_luma = float(target_luma)
		self._initialized = False
		self._mean_b = 128.0
		self._mean_g = 128.0
		self._mean_r = 128.0
		self._mean_luma = 128.0
		self._p_low = 8.0
		self._p_high = 245.0
		self._lut = np.arange(256, dtype=np.uint8).reshape(1, 256, 1).repeat(3, axis=2)

	def update_from_sample(self, sample_bgr: np.ndarray) -> None:
		if not AUTO_ENHANCE_ENABLED or sample_bgr is None or sample_bgr.size == 0:
			return

		# Subsample 4x for <0.05ms statistics calculation
		sub = sample_bgr[::4, ::4]
		b = sub[:, :, 0].astype(np.float32)
		g = sub[:, :, 1].astype(np.float32)
		r = sub[:, :, 2].astype(np.float32)
		luma = 0.114 * b + 0.587 * g + 0.299 * r

		# Ignore pure black letterboxing (<10) when estimating scene exposure
		valid = luma[luma > 10.0]
		if valid.size < 32:
			valid = luma.reshape(-1)

		cur_luma = float(np.mean(valid))
		cur_low = float(np.percentile(valid, 3))
		cur_high = float(np.percentile(valid, 98))
		cur_b = max(24.0, float(np.mean(b)))
		cur_g = max(24.0, float(np.mean(g)))
		cur_r = max(24.0, float(np.mean(r)))

		if not self._initialized:
			self._initialized = True
			self._mean_luma = cur_luma
			self._p_low = cur_low
			self._p_high = cur_high
			self._mean_b = cur_b
			self._mean_g = cur_g
			self._mean_r = cur_r
		else:
			a = 0.08
			self._mean_luma += (cur_luma - self._mean_luma) * a
			self._p_low += (cur_low - self._p_low) * a
			self._p_high += (cur_high - self._p_high) * a
			self._mean_b += (cur_b - self._mean_b) * a
			self._mean_g += (cur_g - self._mean_g) * a
			self._mean_r += (cur_r - self._mean_r) * a

		# 1. Soft contrast stretch (clamped so dark noise is never over-amplified)
		lo = max(0.0, min(42.0, self._p_low * 0.65))
		hi = min(255.0, max(lo + 145.0, self._p_high))
		x = np.arange(256, dtype=np.float32)
		norm = np.clip((x - lo) / max(1.0, hi - lo), 0.0, 1.0)

		# 2. Adaptive gamma for automatic brightness normalization
		mid = max(28.0, min(225.0, (self._mean_luma - lo) / max(1.0, hi - lo) * 255.0))
		gamma = math.log(max(0.15, min(0.85, self.target_luma / 255.0))) / math.log(mid / 255.0)
		gamma = max(0.68, min(1.42, gamma))
		curved = np.power(norm, gamma) * 255.0

		# 3. Gentle gray-world auto white balance (clamped to +-9% per channel)
		avg_rgb = (self._mean_b + self._mean_g + self._mean_r) / 3.0
		gain_b = max(0.91, min(1.09, avg_rgb / self._mean_b))
		gain_g = max(0.93, min(1.07, avg_rgb / self._mean_g))
		gain_r = max(0.91, min(1.09, avg_rgb / self._mean_r))

		lut = np.empty((1, 256, 3), dtype=np.uint8)
		lut[0, :, 0] = np.clip(curved * gain_b, 0.0, 255.0).astype(np.uint8)
		lut[0, :, 1] = np.clip(curved * gain_g, 0.0, 255.0).astype(np.uint8)
		lut[0, :, 2] = np.clip(curved * gain_r, 0.0, 255.0).astype(np.uint8)
		self._lut = lut

	def apply(self, img: np.ndarray) -> np.ndarray:
		if not AUTO_ENHANCE_ENABLED or not self._initialized or img is None:
			return img
		return cv2.LUT(img, self._lut)


class DetectorHybrid:
	"""
	Hybrid LEGO Robot & Multi-Horizon Motion Detector optimized for FLL tables.
	Detects and tracks the LEGO robot both when moving across the field and when
	standing stationary (in the corner launch areas or on the mat), while ignoring
	human hands/arms reaching in and returning None when no robot is present.
	"""

	def __init__(self):
		self.kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
		self.kernel_dilate = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
		self.kernel_close = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15))
		self.kernel_small = np.ones((2, 2), dtype=np.uint8)
		self.kernel_hub = np.ones((3, 3), dtype=np.uint8)
		self.kernel_cluster = np.ones((9, 9), dtype=np.uint8)

		self.history = deque(maxlen=5)
		self.bg_float = None
		self.last_center = None
		self.pending_center = None
		self.confirm_streak = 0
		self.miss_streak = 0
		self.smooth_bbox = None

		self.onnx_model = None
		self.yolo_model = None
		self.yolo_device = "cpu"
		self.yolo_half = False

		repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
		use_cuda = bool(torch is not None and torch.cuda.is_available())

		# 1. Prefer TensorRT .engine if CUDA + PyTorch + Ultralytics are installed
		if use_cuda and YOLO is not None:
			self.yolo_device = "cuda:0"
			self.yolo_half = True
			for cand_path in (
				os.path.join(repo_root, "best.engine"),
				os.path.join(repo_root, "models", "best.engine"),
				os.path.join(repo_root, "fll-vision", "best.engine"),
			):
				if os.path.isfile(cand_path):
					try:
						self.yolo_model = YOLO(cand_path, task="detect")
						break
					except Exception:
						self.yolo_model = None

		# 2. On CUDA systems without TensorRT .engine or CUDA ONNX Runtime, prefer PyTorch FP16 (.pt) over CPU ONNX
		ort_has_cuda = bool(ort is not None and "CUDAExecutionProvider" in ort.get_available_providers())
		if self.yolo_model is None and use_cuda and not ort_has_cuda and YOLO is not None:
			self.yolo_device = "cuda:0"
			self.yolo_half = True
			for cand_path in (
				os.path.join(repo_root, "models", "best.pt"),
				os.path.join(repo_root, "best.pt"),
				os.path.join(repo_root, "fll-vision", "best.pt"),
			):
				if os.path.isfile(cand_path):
					try:
						self.yolo_model = YOLO(cand_path, task="detect")
						break
					except Exception:
						self.yolo_model = None

		# 3. Default lightweight path: ONNX (via onnxruntime or OpenCV DNN on Python 3.15+)
		if self.yolo_model is None:
			for cand_path in (
				os.path.join(repo_root, "models", "best.onnx"),
				os.path.join(repo_root, "best.onnx"),
				os.path.join(repo_root, "fll-vision", "best.onnx"),
			):
				if os.path.isfile(cand_path):
					try:
						self.onnx_model = OnnxYoloDetector(cand_path)
						break
					except Exception:
						self.onnx_model = None

		# 4. Optional PyTorch (.pt) fallback when Ultralytics is installed and ONNX is absent
		if self.yolo_model is None and self.onnx_model is None and YOLO is not None and torch is not None:
			self.yolo_device = "cuda:0" if use_cuda else "cpu"
			self.yolo_half = use_cuda
			for cand_path in (
				os.path.join(repo_root, "models", "best.pt"),
				os.path.join(repo_root, "best.pt"),
				os.path.join(repo_root, "fll-vision", "best.pt"),
			):
				if os.path.isfile(cand_path):
					try:
						self.yolo_model = YOLO(cand_path, task="detect")
						break
					except Exception:
						self.yolo_model = None

	def reset(self):
		self.last_center = None
		self.pending_center = None
		self.confirm_streak = 0
		self.miss_streak = 0
		self.smooth_bbox = None

	def _decay_and_none(self):
		self.miss_streak += 1
		if self.miss_streak >= 3:
			self.confirm_streak = 0
			self.last_center = None
			self.pending_center = None
			self.smooth_bbox = None
		return None

	def _update_smooth_bbox(self, raw_cx: float, raw_cy: float, raw_w: float, raw_h: float, orig_w: int, orig_h: int):
		self.miss_streak = 0
		self.confirm_streak = max(CONFIRM_FRAMES, self.confirm_streak + 1)
		if self.smooth_bbox is None:
			self.smooth_bbox = (raw_cx, raw_cy, raw_w, raw_h)
		else:
			scx, scy, sw, sh = self.smooth_bbox
			jump = math.hypot(raw_cx - scx, raw_cy - scy)
			if jump > max(orig_w, orig_h) * 0.35:
				self.smooth_bbox = (raw_cx, raw_cy, raw_w, raw_h)
			else:
				if jump > 2.0:
					scx += (raw_cx - scx) * 0.68
					scy += (raw_cy - scy) * 0.68
				sw += (raw_w - sw) * 0.35
				sh += (raw_h - sh) * 0.35
				self.smooth_bbox = (scx, scy, sw, sh)

		scx, scy, sw, sh = self.smooth_bbox
		fx = max(0, int(round(scx - sw * 0.5)))
		fy = max(0, int(round(scy - sh * 0.5)))
		fw_box = max(16, min(orig_w - fx, int(round(sw))))
		fh_box = max(16, min(orig_h - fy, int(round(sh))))
		return (fx, fy, fw_box, fh_box)

	def _filter_yolo_candidates(self, table_frame: np.ndarray, xyxy_conf_list, motion_mask=None):
		"""
		Filters YOLO candidates against geometric and skin/hand-rejection guards without
		small-robot or SPIKE white/cyan color bias, then scores valid candidates by
		confidence, motion activity, and tracking continuity.
		"""
		orig_h, orig_w = table_frame.shape[:2]
		min_motion_px = max(12, int(MIN_MOTION_PIXELS * 0.35))
		max_step = max(DETECTION_WIDTH, DETECTION_HEIGHT) * MAX_STEP_RATIO

		best_score = -1.0
		best_raw = None

		for x1, y1, x2, y2, conf in xyxy_conf_list:
			ix1 = max(0, min(orig_w - 1, int(round(x1))))
			iy1 = max(0, min(orig_h - 1, int(round(y1))))
			ix2 = max(ix1 + 1, min(orig_w, int(round(x2))))
			iy2 = max(iy1 + 1, min(orig_h, int(round(y2))))
			area = float((ix2 - ix1) * (iy2 - iy1))
			frame_area = float(max(1, orig_w * orig_h))
			area_ratio = area / frame_area
			if area_ratio < MIN_AREA_RATIO or area_ratio > MAX_AREA_RATIO:
				continue
			if is_human_hand_or_arm(table_frame, (ix1, iy1, ix2, iy2)):
				continue

			raw_w = max(16.0, x2 - x1)
			raw_h = max(16.0, y2 - y1)
			raw_cx = x1 + raw_w * 0.5
			raw_cy = y1 + raw_h * 0.5
			det_cx = raw_cx * DETECTION_WIDTH / float(orig_w)
			det_cy = raw_cy * DETECTION_HEIGHT / float(orig_h)

			score = float(conf)

			if motion_mask is not None:
				mx1 = max(0, int(ix1 * DETECTION_WIDTH / float(orig_w)) - 2)
				my1 = max(0, int(iy1 * DETECTION_HEIGHT / float(orig_h)) - 2)
				mx2 = min(DETECTION_WIDTH, int(ix2 * DETECTION_WIDTH / float(orig_w)) + 2)
				my2 = min(DETECTION_HEIGHT, int(iy2 * DETECTION_HEIGHT / float(orig_h)) + 2)
				if mx2 > mx1 and my2 > my1:
					active_px = int(cv2.countNonZero(motion_mask[my1:my2, mx1:mx2]))
					if active_px >= min_motion_px:
						score *= 1.15

			if self.last_center is not None:
				dist = math.hypot(det_cx - self.last_center[0], det_cy - self.last_center[1])
				if dist <= max_step:
					score *= 1.25

			if score > best_score:
				best_score = score
				best_raw = (raw_cx, raw_cy, raw_w, raw_h, det_cx, det_cy)

		if best_raw is None:
			return None

		raw_cx, raw_cy, raw_w, raw_h, det_cx, det_cy = best_raw
		self.last_center = (det_cx, det_cy)
		self.pending_center = (det_cx, det_cy)
		return self._update_smooth_bbox(raw_cx, raw_cy, raw_w, raw_h, orig_w, orig_h)

	def detect(self, table_frame: np.ndarray):
		orig_h, orig_w = table_frame.shape[:2]
		if orig_h < 16 or orig_w < 16:
			return None

		# 1. Multi-horizon motion differencing on raw un-enhanced frame
		small = cv2.resize(table_frame, (DETECTION_WIDTH, DETECTION_HEIGHT), interpolation=cv2.INTER_AREA)
		blur = cv2.GaussianBlur(small, (5, 5), 0)

		total_area = float(DETECTION_WIDTH * DETECTION_HEIGHT)
		first_frame = False
		if not self.history or self.bg_float is None:
			first_frame = True
			self.history.append(blur)
			self.bg_float = blur.astype(np.float32)
			motion_mask = np.zeros((DETECTION_HEIGHT, DETECTION_WIDTH), dtype=np.uint8)
			low_motion = True
		else:
			prev_1 = self.history[-1]
			prev_2 = self.history[-2] if len(self.history) >= 2 else self.history[-1]
			prev_long = self.history[0]
			self.history.append(blur)

			d1 = np.max(cv2.absdiff(blur, prev_1), axis=2)
			d2 = np.max(cv2.absdiff(blur, prev_2), axis=2)
			diff_short = np.maximum(d1, (d2 * 0.75).astype(np.uint8))
			diff_long = np.max(cv2.absdiff(blur, prev_long), axis=2)

			bg_u8 = cv2.convertScaleAbs(self.bg_float)
			diff_bg = np.max(cv2.absdiff(blur, bg_u8), axis=2)

			base_s = float(cv2.mean(d1)[0])
			base_l = float(cv2.mean(diff_long)[0])
			th_1 = max(14, min(36, int(round(base_s * 2.2 + 11.0))))
			th_short = max(15, min(38, int(round(base_s * 2.2 + 12.0))))
			th_long = max(16, min(42, int(round(base_l * 2.2 + 13.0))))

			_, mask_1 = cv2.threshold(d1, th_1, 255, cv2.THRESH_BINARY)
			_, mask_s = cv2.threshold(diff_short, th_short, 255, cv2.THRESH_BINARY)
			_, mask_l = cv2.threshold(np.maximum(diff_long, diff_bg), th_long, 255, cv2.THRESH_BINARY)

			mask_1 = cv2.morphologyEx(mask_1, cv2.MORPH_OPEN, self.kernel_open)
			mask_s = cv2.morphologyEx(mask_s, cv2.MORPH_OPEN, self.kernel_open)
			mask_l = cv2.morphologyEx(mask_l, cv2.MORPH_OPEN, self.kernel_open)

			motion_mask = cv2.bitwise_and(mask_s, mask_l)

			live_step_px = cv2.countNonZero(mask_1)
			motion_px = cv2.countNonZero(motion_mask)
			low_motion = (
				live_step_px < (MIN_MOTION_PIXELS // 2)
				or motion_px < MIN_MOTION_PIXELS
				or motion_px > total_area * 0.70
			)
			if low_motion:
				if motion_px > total_area * 0.70:
					self.bg_float = blur.astype(np.float32)
				else:
					cv2.accumulateWeighted(blur, self.bg_float, 0.25)
			else:
				static_mask = cv2.bitwise_not(cv2.dilate(mask_s, self.kernel_open))
				cv2.accumulateWeighted(blur, self.bg_float, 0.12, mask=static_mask)

		# 2. Primary ML Detector (ONNX via onnxruntime/OpenCV DNN; TensorRT/PyTorch when installed)
		active_motion_mask = None if first_frame else motion_mask
		if self.onnx_model is not None:
			try:
				cands = self.onnx_model.predict(table_frame, conf_thresh=YOLO_CONF)
				if cands:
					matched = self._filter_yolo_candidates(table_frame, cands, motion_mask=active_motion_mask)
					if matched is not None:
						return matched
			except Exception:
				pass

		if self.yolo_model is not None and torch is not None:
			try:
				is_end2end = bool(getattr(getattr(self.yolo_model, "model", None), "end2end", False))
				target_cls_ids = resolve_target_class_ids(getattr(self.yolo_model, "names", None))
				predict_kwargs = {
					"source": table_frame,
					"device": self.yolo_device,
					"conf": YOLO_CONF,
					"imgsz": YOLO_IMGSZ,
					"half": self.yolo_half,
					"verbose": False,
				}
				if is_end2end:
					predict_kwargs["nms"] = False
				with torch.inference_mode():
					res = self.yolo_model.predict(**predict_kwargs)
				if res and len(res) > 0 and res[0].boxes is not None and len(res[0].boxes) > 0:
					boxes = res[0].boxes
					xyxy = boxes.xyxy.detach().cpu().numpy()
					confs = boxes.conf.detach().cpu().numpy()
					cls_arr = boxes.cls.detach().cpu().numpy() if boxes.cls is not None else np.zeros(len(confs))
					cands = [
						(
							float(xyxy[int(idx)][0]),
							float(xyxy[int(idx)][1]),
							float(xyxy[int(idx)][2]),
							float(xyxy[int(idx)][3]),
							float(confs[int(idx)]),
						)
						for idx in np.argsort(-confs)
						if int(round(float(cls_arr[int(idx)]))) in target_cls_ids
					]
					matched = self._filter_yolo_candidates(table_frame, cands, motion_mask=active_motion_mask)
					if matched is not None:
						return matched
			except Exception:
				pass

		if low_motion:
			if first_frame:
				return None
			return self._decay_and_none()

		min_contour_motion = max(16, int(MIN_MOTION_PIXELS * 0.45))
		mask = cv2.morphologyEx(motion_mask, cv2.MORPH_CLOSE, self.kernel_close)
		contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

		scale_x = orig_w / float(DETECTION_WIDTH)
		scale_y = orig_h / float(DETECTION_HEIGHT)
		candidates = []
		for c in contours:
			area = cv2.contourArea(c)
			if area < total_area * MIN_AREA_RATIO or area > total_area * MAX_AREA_RATIO:
				continue
			bx, by, bw, bh = cv2.boundingRect(c)
			if bw < 6 or bh < 6:
				continue
			if bw > DETECTION_WIDTH * MAX_BBOX_W_RATIO or bh > DETECTION_HEIGHT * MAX_BBOX_H_RATIO:
				continue
			b_area = float(max(1, bw * bh))
			extent = area / b_area
			if extent < 0.25:
				continue
			hull_area = max(1.0, float(cv2.contourArea(cv2.convexHull(c))))
			if (area / hull_area) < 0.40:
				continue
			phys_w = bw * scale_x
			phys_h = bh * scale_y
			aspect = max(phys_w, phys_h) / max(1.0, min(phys_w, phys_h))
			if aspect > 3.2:
				continue
			active_px = int(cv2.countNonZero(motion_mask[by : by + bh, bx : bx + bw]))
			if active_px < min_contour_motion:
				continue
			fx1 = max(0, min(orig_w - 1, int(round(bx * scale_x))))
			fy1 = max(0, min(orig_h - 1, int(round(by * scale_y))))
			fx2 = max(fx1 + 1, min(orig_w, int(round((bx + bw) * scale_x))))
			fy2 = max(fy1 + 1, min(orig_h, int(round((by + bh) * scale_y))))
			if is_human_hand_or_arm(table_frame, (fx1, fy1, fx2, fy2)):
				continue
			candidates.append((bx, by, bw, bh, bx + bw * 0.5, by + bh * 0.5, active_px))

		if not candidates:
			return self._decay_and_none()

		self.miss_streak = 0
		max_step = max(DETECTION_WIDTH, DETECTION_HEIGHT) * MAX_STEP_RATIO

		def _score_candidate(cand):
			active_px = float(cand[6])
			if self.last_center is not None:
				dist = math.hypot(cand[4] - self.last_center[0], cand[5] - self.last_center[1])
				if dist <= max_step:
					return active_px * 1.5
			return active_px

		primary = max(candidates, key=_score_candidate)

		px1, py1 = primary[0], primary[1]
		px2, py2 = px1 + primary[2], py1 + primary[3]
		merge_pad = 16
		for cand in candidates:
			cx1, cy1 = cand[0], cand[1]
			cx2, cy2 = cx1 + cand[2], cy1 + cand[3]
			if (
				cx1 <= px2 + merge_pad
				and cx2 >= px1 - merge_pad
				and cy1 <= py2 + merge_pad
				and cy2 >= py1 - merge_pad
			):
				px1 = min(px1, cx1)
				py1 = min(py1, cy1)
				px2 = max(px2, cx2)
				py2 = max(py2, cy2)

		bw_merged = px2 - px1
		bh_merged = py2 - py1
		if bw_merged > DETECTION_WIDTH * MAX_BBOX_W_RATIO or bh_merged > DETECTION_HEIGHT * MAX_BBOX_H_RATIO:
			px1, py1, bw_merged, bh_merged = primary[0], primary[1], primary[2], primary[3]

		mcx = px1 + bw_merged * 0.5
		mcy = py1 + bh_merged * 0.5
		cont_radius = max(DETECTION_WIDTH, DETECTION_HEIGHT) * 0.28
		if self.pending_center is None or math.hypot(mcx - self.pending_center[0], mcy - self.pending_center[1]) > cont_radius:
			self.pending_center = (mcx, mcy)
			self.last_center = (mcx, mcy)
			self.confirm_streak = 1
			return None

		self.pending_center = (mcx, mcy)
		self.last_center = (mcx, mcy)
		self.confirm_streak = min(CONFIRM_FRAMES + 2, self.confirm_streak + 1)

		if self.confirm_streak < CONFIRM_FRAMES:
			return None
		raw_cx = mcx * scale_x
		raw_cy = mcy * scale_y
		raw_w = bw_merged * scale_x
		raw_h = bh_merged * scale_y

		return self._update_smooth_bbox(raw_cx, raw_cy, raw_w, raw_h, orig_w, orig_h)
