import importlib.util
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
VISION_DIR = REPO_ROOT / "fll-vision"
if str(VISION_DIR) not in sys.path:
	sys.path.insert(0, str(VISION_DIR))

from src.app.detector import (  # noqa: E402
	DetectorHybrid,
	OnnxYoloDetector,
	is_human_hand_or_arm,
	resolve_target_class_ids,
)


def _load_live_tracking_module():
	spec = importlib.util.spec_from_file_location("live_tracking_mod", REPO_ROOT / "3_live_tracking.py")
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	return mod


def _make_bare_detector() -> DetectorHybrid:
	"""Creates a DetectorHybrid with ML models disabled for deterministic unit tests."""
	det = DetectorHybrid()
	det.onnx_model = None
	det.yolo_model = None
	return det


def _make_onnx_parser(imgsz: int = 640, target_class_ids=(0,)) -> OnnxYoloDetector:
	det = OnnxYoloDetector.__new__(OnnxYoloDetector)
	det.imgsz_w = imgsz
	det.imgsz_h = imgsz
	det.target_class_ids = target_class_ids
	return det


def _paint_skin_patch(img: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> None:
	"""Fills a BGR region with a color inside the YCrCb+HSV human skin manifold."""
	# BGR (110, 145, 200) -> YCrCb ~(158, 158, 101), HSV ~(11, 115, 200)
	img[y1:y2, x1:x2] = (110, 145, 200)


def _paint_cyan_patch(img: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> None:
	"""Fills a BGR region with SPIKE Prime cyan/azure."""
	# BGR (210, 165, 20) -> HSV ~(96, 231, 210)
	img[y1:y2, x1:x2] = (210, 165, 20)


# ---------------------------------------------------------------------------
# 1. No small-robot or white/cyan-SPIKE bias
# ---------------------------------------------------------------------------
def test_no_small_robot_or_white_color_bias_in_yolo_filtering():
	det = _make_bare_detector()
	# Neutral dark-green mat background (no white, no cyan)
	frame = np.full((600, 360, 3), (45, 65, 40), dtype=np.uint8)

	# Large dark/red/green robot (~12.5% of frame area, 0% white, 0% cyan) at higher conf
	large_dark_box = (40.0, 220.0, 190.0, 400.0, 0.78)  # 150x180 = 27000 / 216000 = 12.5%
	frame[220:400, 40:190] = (25, 30, 35)
	frame[250:320, 60:140] = (30, 170, 40)  # green accent
	frame[330:380, 90:160] = (20, 210, 220)  # yellow wheel/accent

	# Smaller bright-white robot (~2.8% of frame area) at slightly lower conf
	small_white_box = (220.0, 120.0, 280.0, 220.0, 0.72)  # 60x100 = 6000 / 216000 = 2.8%
	frame[120:220, 220:280] = (240, 240, 240)

	# Previously, area_ratio > 0.055 gave 0.80x penalty (0.78*0.8=0.624) and white gave 1.35x (0.72*1.35=0.972)!
	# Now the higher-confidence large dark/green/yellow robot MUST win.
	res = det._filter_yolo_candidates(frame, [small_white_box, large_dark_box])
	assert res is not None
	rx, ry, rw, rh = res
	cx = rx + rw * 0.5
	cy = ry + rh * 0.5
	assert 40 <= cx <= 190 and 220 <= cy <= 400

	# Single dark/black/red robot with zero white and zero cyan must also pass cleanly
	det.reset()
	frame_only_dark = np.full((600, 360, 3), (45, 65, 40), dtype=np.uint8)
	frame_only_dark[200:380, 90:250] = (20, 20, 190)  # red/dark custom robot
	res_dark = det._filter_yolo_candidates(frame_only_dark, [(90.0, 200.0, 250.0, 380.0, 0.65)])
	assert res_dark is not None


def test_large_dark_robot_in_motion_fallback_not_dropped():
	det = _make_bare_detector()
	bg = np.full((600, 360, 3), (40, 70, 45), dtype=np.uint8)

	# Prime background model with 2 static frames
	assert det.detect(bg) is None
	assert det.detect(bg) is None

	# Large dark robot (~50% table width, ~36% table height) moving across mat
	for step in range(3):
		frame = bg.copy()
		x1 = 60 + step * 20
		y1 = 180 + step * 15
		x2 = x1 + 180  # 50% of 360px width (exceeded old 0.38 cap)
		y2 = y1 + 210  # 35% of 600px height (exceeded old 0.28 cap)
		frame[y1:y2, x1:x2] = (25, 25, 30)
		frame[y1 + 20 : y1 + 70, x1 + 20 : x1 + 80] = (30, 180, 40)
		res = det.detect(frame)

	assert res is not None, "Large moving dark/green robot should be tracked by motion fallback"


def test_live_tracking_no_color_or_small_size_bias():
	lt = _load_live_tracking_module()
	# Single-table view with large dark robot (>35% area was previously dropped; up to 55% now allowed)
	frame = np.full((480, 360, 3), (50, 70, 45), dtype=np.uint8)
	frame[80:300, 40:300] = (20, 25, 30)  # 260x220 = 57200 / 172800 = 33.1%
	res = lt.select_best_robot_detection(
		results=None,
		frame_w=360,
		frame_h=480,
		conf_threshold=0.55,
		last_center=None,
		frame=frame,
		candidates=[(40.0, 80.0, 300.0, 300.0, 0.75)],
	)
	assert res is not None

	# Very large robot (~42% area, previously > MAX_BOX_AREA_RATIO=0.35)
	frame2 = np.full((480, 360, 3), (50, 70, 45), dtype=np.uint8)
	frame2[60:330, 45:315] = (25, 25, 25)  # 270x270 = 72900 / 172800 = 42.2%
	res2 = lt.select_best_robot_detection(
		results=None,
		frame_w=360,
		frame_h=480,
		conf_threshold=0.55,
		last_center=None,
		frame=frame2,
		candidates=[(45.0, 60.0, 315.0, 330.0, 0.75)],
	)
	assert res2 is not None

	# Dual-table motion fallback allows wide robot with attachments (>13% frame_w / >22% frame_h)
	frame_w, frame_h = 1280, 720
	dual_frame = np.full((frame_h, frame_w, 3), (50, 70, 45), dtype=np.uint8)
	# Right table ROI center ~ 0.65 * 1280 = 832; wide robot 220x220 (17.2% w, 30.6% h)
	rx1, ry1, rx2, ry2 = 720, 220, 940, 440
	dual_frame[ry1:ry2, rx1:rx2] = (25, 30, 35)
	mw, mh = 240, 135
	mask = np.zeros((mh, mw), dtype=np.uint8)
	mx1 = int(rx1 * mw / frame_w)
	my1 = int(ry1 * mh / frame_h)
	mx2 = int(rx2 * mw / frame_w)
	my2 = int(ry2 * mh / frame_h)
	mask[my1:my2, mx1:mx2] = 255
	m_det = lt.detect_motion_fallback(mask, frame_w, frame_h, frame=dual_frame, last_center=None)
	assert m_det is not None


# ---------------------------------------------------------------------------
# 2. Home/hands/loose-parts false positives & symmetric border handling
# ---------------------------------------------------------------------------
def test_hands_with_cyan_and_white_home_floor_rejected():
	# Reproduces the top-right Home corner screenshot case: white launch floor + blue parts + hands
	frame = np.full((580, 450, 3), (50, 80, 50), dtype=np.uint8)
	# Top-right white Home launch corner
	frame[0:180, 270:450] = (242, 242, 242)
	# Loose cyan parts inside candidate box (325, 35, 415, 150)
	_paint_cyan_patch(frame, 340, 50, 395, 110)
	# Human hands/wrists reaching in from right edge (overlapping border & adjacent to box)
	_paint_skin_patch(frame, 385, 65, 448, 140)

	assert is_human_hand_or_arm(frame, (325, 35, 415, 150)) is True

	det = _make_bare_detector()
	assert det._filter_yolo_candidates(frame, [(325.0, 35.0, 415.0, 150.0, 0.80)]) is None


def test_border_rejection_is_horizontally_symmetric():
	fw, fh = 450, 580
	# Case A: Non-cyan dark robot parked near left border vs mirrored near right border
	frame_robot_left = np.full((fh, fw, 3), (50, 80, 50), dtype=np.uint8)
	frame_robot_left[240:320, 10:90] = (30, 30, 35)  # x1=10 (<10% fw), no skin
	bbox_left = (10, 240, 90, 320)

	frame_robot_right = cv2.flip(frame_robot_left, 1)
	bbox_right = (fw - bbox_left[2], bbox_left[1], fw - bbox_left[0], bbox_left[3])

	assert is_human_hand_or_arm(frame_robot_left, bbox_left) is False
	assert is_human_hand_or_arm(frame_robot_right, bbox_right) is False

	# Case B: Hands + loose cyan parts on left border vs mirrored on right border
	frame_hand_left = np.full((fh, fw, 3), (242, 242, 242), dtype=np.uint8)
	_paint_cyan_patch(frame_hand_left, 45, 50, 95, 110)
	_paint_skin_patch(frame_hand_left, 0, 60, 65, 130)
	h_bbox_left = (30, 40, 115, 145)

	frame_hand_right = cv2.flip(frame_hand_left, 1)
	h_bbox_right = (fw - h_bbox_left[2], h_bbox_left[1], fw - h_bbox_left[0], h_bbox_left[3])

	assert is_human_hand_or_arm(frame_hand_left, h_bbox_left) is True
	assert is_human_hand_or_arm(frame_hand_right, h_bbox_right) is True


def test_stationary_corner_blue_parts_do_not_trigger_robot():
	det = _make_bare_detector()
	frame = np.full((580, 450, 3), (55, 85, 55), dtype=np.uint8)
	# White quarter-circle launch area in top-right + loose cyan LEGO pieces
	frame[0:160, 290:450] = (245, 245, 245)
	_paint_cyan_patch(frame, 340, 40, 400, 105)
	# Even a fake bright square + cyan on mat must not trigger a stationary heuristic hallucination
	frame[220:260, 80:120] = (240, 240, 240)
	_paint_cyan_patch(frame, 65, 225, 130, 255)

	for _ in range(4):
		assert det.detect(frame) is None


# ---------------------------------------------------------------------------
# 3. ONNX output parsing (YOLOv8 [1, 5, N] & YOLO26 [1, 300, 6]) + class filter
# ---------------------------------------------------------------------------
def test_onnx_parser_yolov8_single_and_multiclass():
	parser = _make_onnx_parser(imgsz=640, target_class_ids=(0,))

	# Single-class YOLOv8 format: [1, 5, N] -> (cx, cy, w, h, conf)
	raw_v8 = np.zeros((1, 5, 20), dtype=np.float32)
	# Two overlapping boxes for same robot -> NMS should keep highest conf (0.85)
	raw_v8[0, :, 0] = [320, 320, 100, 100, 0.85]
	raw_v8[0, :, 1] = [322, 321, 98, 99, 0.70]
	# Low-conf box -> filtered
	raw_v8[0, :, 2] = [100, 100, 60, 60, 0.30]
	# Second valid robot elsewhere
	raw_v8[0, :, 3] = [500, 500, 80, 80, 0.65]

	res = parser.parse_raw_output(raw_v8, iw=640, ih=640, scale=1.0, pad_x=0.0, pad_y=0.0, conf_thresh=0.55)
	assert len(res) == 2
	assert pytest.approx(res[0][4], abs=1e-4) == 0.85
	assert pytest.approx(res[1][4], abs=1e-4) == 0.65

	# Multi-class YOLOv8 format: [1, 6, N] (cls0=robot, cls1=hand)
	raw_mc = np.zeros((1, 6, 20), dtype=np.float32)
	raw_mc[0, :, 0] = [200, 200, 80, 80, 0.10, 0.92]  # class 1 (hand) -> MUST be filtered
	raw_mc[0, :, 1] = [400, 400, 90, 90, 0.78, 0.05]  # class 0 (robot) -> MUST be kept
	raw_mc[0, :, 2] = [100, 100, 50, 50, 0.40, 0.10]  # below conf_thresh

	res_mc = parser.parse_raw_output(raw_mc, iw=640, ih=640, scale=1.0, pad_x=0.0, pad_y=0.0, conf_thresh=0.55)
	assert len(res_mc) == 1
	assert pytest.approx(res_mc[0][4], abs=1e-4) == 0.78
	assert pytest.approx(res_mc[0][0], abs=1e-2) == 355.0


def test_onnx_parser_yolo26_end2end_format_and_class_filtering():
	parser = _make_onnx_parser(imgsz=640, target_class_ids=(0,))

	# End-to-end YOLO26 format: [1, 300, 6] -> (x1, y1, x2, y2, conf, cls)
	raw_y26 = np.zeros((1, 300, 6), dtype=np.float32)
	raw_y26[0, 0] = [100.0, 140.0, 220.0, 260.0, 0.91, 1.0]  # class 1 (non-robot) -> filtered
	raw_y26[0, 1] = [260.0, 200.0, 380.0, 360.0, 0.82, 0.0]  # class 0 (robot) -> kept
	raw_y26[0, 2] = [50.0, 50.0, 120.0, 120.0, 0.45, 0.0]    # below conf_thresh -> filtered
	raw_y26[0, 3] = [300.0, 300.0, 300.0, 350.0, 0.99, 0.0]  # degenerate zero-width -> filtered

	# Test with letterbox scale=0.5, pad_x=20, pad_y=10
	res = parser.parse_raw_output(raw_y26, iw=1200, ih=1200, scale=0.5, pad_x=20.0, pad_y=10.0, conf_thresh=0.55)
	assert len(res) == 1
	x1, y1, x2, y2, conf = res[0]
	assert pytest.approx(conf, abs=1e-4) == 0.82
	assert pytest.approx((x1, y1, x2, y2), abs=1e-2) == (480.0, 380.0, 720.0, 700.0)


def test_resolve_target_class_ids_variants():
	assert resolve_target_class_ids("{0: 'item'}") == (0,)
	assert resolve_target_class_ids("{0: 'lego_robot'}") == (0,)
	assert resolve_target_class_ids({0: "hand", 1: "lego_robot", 2: "loose_parts"}) == (1,)
	assert resolve_target_class_ids(["mission_model", "Robot", "hand"]) == (1,)
	assert resolve_target_class_ids(None) == (0,)


def test_select_best_robot_detection_filters_non_robot_classes():
	lt = _load_live_tracking_module()

	class _FakeBoxes:
		def __init__(self):
			import torch

			self.xyxy = torch.tensor([[100.0, 100.0, 200.0, 200.0], [220.0, 220.0, 320.0, 320.0]])
			self.conf = torch.tensor([0.95, 0.72])
			self.cls = torch.tensor([1.0, 0.0])  # box 0 is class 1 (non-robot), box 1 is class 0 (robot)

		def __len__(self):
			return len(self.xyxy)

	class _FakeResult:
		boxes = _FakeBoxes()

	frame = np.full((480, 360, 3), (45, 65, 45), dtype=np.uint8)
	frame[220:320, 220:320] = (30, 30, 35)
	det = lt.select_best_robot_detection(
		results=[_FakeResult()],
		frame_w=360,
		frame_h=480,
		conf_threshold=0.55,
		last_center=None,
		frame=frame,
		target_class_ids=(0,),
	)
	assert det is not None
	assert det[0:4] == (220, 220, 320, 320)
	assert pytest.approx(det[6], abs=1e-4) == 0.72


def test_robot_over_bright_peach_mat_and_near_wood_rail_not_rejected():
	# Bright printed peach mat (Y > 165) around/inside bbox corners + wood rail outside bbox
	frame = np.full((600, 384, 3), (170, 200, 250), dtype=np.uint8)  # Y ~ 211 (bright peach mat)
	# Wooden rail along right edge (x=355..384)
	_paint_skin_patch(frame, 355, 0, 384, 600)
	# Dark robot parked at x=280..350 (near border ~91% of width, zero skin inside)
	frame[480:545, 280:350] = (25, 30, 35)
	assert is_human_hand_or_arm(frame, (280, 480, 350, 545)) is False

	# Robot sitting directly on bright peach mat with 40% mat corners visible inside bbox
	frame2 = np.full((600, 384, 3), (170, 200, 250), dtype=np.uint8)
	frame2[260:330, 140:210] = (30, 35, 30)
	assert is_human_hand_or_arm(frame2, (130, 250, 220, 340)) is False


def test_motion_fallback_rejects_thin_wall_slivers_and_single_frame_teleports():
	det = _make_bare_detector()
	bg = np.full((600, 360, 3), (45, 70, 45), dtype=np.uint8)
	assert det.detect(bg) is None
	assert det.detect(bg) is None

	# Thin wall-edge sliver (aspect > 3.2) must be rejected
	for _ in range(3):
		f_sliver = bg.copy()
		f_sliver[0:24, 60:240] = (220, 220, 220)  # 180x24 = 7.5:1 sliver
		assert det.detect(f_sliver) is None

	# Single-frame teleport across table must reset confirm_streak and not emit jump
	f_top = bg.copy()
	f_top[40:110, 140:210] = (25, 25, 30)
	assert det.detect(f_top) is None  # confirm_streak = 1

	f_bot = bg.copy()
	f_bot[450:520, 140:210] = (25, 25, 30)  # > 50% jump away from f_top
	assert det.detect(f_bot) is None  # teleport resets confirm_streak to 1!
