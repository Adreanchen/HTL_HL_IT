"""
1_extract_frames.py
-------------------
Extracts frames from a single FLL match recording (`--video`) or a directory of
recordings (`--video-dir videos`), with automated color- and size-agnostic LEGO
robot bounding-box labeling (`--auto-label`), video-level train/valid splitting,
multi-scale zoomed crops, verified hard negatives, and preview collages.

Usage:
    # Build leak-free dataset_v2 from all videos in videos/:
    python 1_extract_frames.py --video-dir videos --auto-label --dataset-dir dataset_v2

    # Single video raw frame extraction to dataset/raw/:
    python 1_extract_frames.py --video match.mp4 --interval 10 --output dataset/raw
"""

import argparse
import glob
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple
import cv2
import numpy as np

DEFAULT_VIDEO_PATH = "match.mp4"
DEFAULT_VIDEO_DIR = "videos"
DEFAULT_OUTPUT_DIR = os.path.join("dataset", "raw")
DEFAULT_DATASET_DIR = "dataset_v2"
DEFAULT_FRAME_INTERVAL = 10
DEFAULT_AUTO_LABEL_INTERVAL = 20
DEFAULT_JPEG_QUALITY = 95

# Playable inner FLL table regions in 1280x720 dual-table reference framing
LEFT_TABLE_INNER = (330, 112, 646, 678)
RIGHT_TABLE_INNER = (682, 112, 1016, 684)

# Single-table crop regions (for training on both dual-table and single-table views)
LEFT_TABLE_CROP = (318, 50, 658, 695)
RIGHT_TABLE_CROP = (670, 50, 1028, 695)

# Static mat region used to estimate per-video camera alignment (dx, dy)
ALIGN_TEMPLATE_RECT = (700, 250, 850, 450)
ALIGN_SEARCH_RECT = (620, 180, 930, 520)

# Video-level split configuration for the 14 recordings in videos/
# Whole video held out for validation (dark SPIKE + 2nd robot + hands)
VALID_VIDEO_STEMS = {
	"raw_20261113_154831",
}
# Contiguous temporal block splits with 150-frame buffer gaps:
# [0, train_end) -> train, [train_end, valid_start) -> skipped gap, [valid_start, end) -> valid
# Ensures train sees both dark (155144) and bright (155437) grey Technic robots + both videobombe phases
TEMPORAL_SPLIT_VIDEOS: Dict[str, Tuple[int, int]] = {
	"raw_20261113_155437": (1850, 2000),
	"raw_20261113_155650": (450, 600),
	"videobombe": (5500, 5650),
}
# Videos containing static spare-parts bins on the top-left table (kept as hard negatives)
BIN_LEFT_TOP_VIDEOS = {"raw_20261113_153123"}


def find_default_video(preferred_path: str) -> str:
	"""Returns the preferred video path if it exists, or searches the workspace for an .mp4 file."""
	if os.path.isfile(preferred_path):
		return preferred_path

	for root_dir in (".", "videos", "fll-vision"):
		if not os.path.isdir(root_dir):
			continue
		for fname in sorted(os.listdir(root_dir)):
			if fname.lower().endswith(".mp4"):
				candidate = os.path.join(root_dir, fname)
				if os.path.isfile(candidate):
					return candidate
	return preferred_path


def extract_frames(
	video_path: str,
	output_dir: str = DEFAULT_OUTPUT_DIR,
	frame_interval: int = DEFAULT_FRAME_INTERVAL,
	prefix: str = "fll_frame",
	jpeg_quality: int = DEFAULT_JPEG_QUALITY,
) -> int:
	"""
	Reads an input video (.mp4) and saves every Nth frame to `output_dir`.
	Returns the total number of saved frames.
	"""
	if frame_interval < 1:
		raise ValueError(f"Frame interval must be >= 1 (got {frame_interval}).")

	out_path = Path(output_dir)
	out_path.mkdir(parents=True, exist_ok=True)

	if not os.path.isfile(video_path):
		raise FileNotFoundError(
			f"Input video not found at '{video_path}'.\n"
			f"Place your video file at '{video_path}' or run:\n"
			f"  python 1_extract_frames.py --video path/to/your_video.mp4"
		)

	cap = cv2.VideoCapture(video_path)
	if not cap.isOpened():
		raise RuntimeError(f"OpenCV could not open video file: '{video_path}'. Check codec/file integrity.")

	total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
	fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
	width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
	height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

	print(f"[INFO] Opened video : {video_path}")
	print(f"[INFO] Resolution   : {width}x{height} @ {fps:.2f} FPS ({total_frames} total frames)")
	print(f"[INFO] Output folder: {out_path.resolve()}")
	print(f"[INFO] Extracting every {frame_interval}th frame...")

	encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), int(max(50, min(100, jpeg_quality)))]
	frame_idx = 0
	saved_count = 0
	consecutive_read_failures = 0

	try:
		while True:
			ret, frame = cap.read()
			if not ret or frame is None:
				consecutive_read_failures += 1
				if total_frames > 0 and frame_idx < total_frames - 1 and consecutive_read_failures <= 5:
					frame_idx += 1
					continue
				break

			consecutive_read_failures = 0

			if frame_idx % frame_interval == 0:
				filename = f"{prefix}_{frame_idx:06d}.jpg"
				file_dest = out_path / filename
				ok = cv2.imwrite(str(file_dest), frame, encode_params)
				if not ok:
					print(f"[WARN] Failed to write frame {frame_idx} to {file_dest}", file=sys.stderr)
				else:
					saved_count += 1
					if saved_count % 25 == 0:
						progress = (
							f" ({(frame_idx / total_frames) * 100:.1f}%)"
							if total_frames > 0
							else ""
						)
						print(f"[INFO] Saved {saved_count} frames (at frame #{frame_idx}{progress})...")

			frame_idx += 1

	except KeyboardInterrupt:
		print("\n[INFO] Frame extraction interrupted by user. Closing video safely...")
	finally:
		cap.release()

	print(f"[SUCCESS] Extracted {saved_count} frames into '{out_path.resolve()}'.")
	return saved_count


def shift_rect(rect: Tuple[int, int, int, int], dx: int, dy: int, w: int, h: int) -> Tuple[int, int, int, int]:
	"""Shifts a rectangle (x1, y1, x2, y2) by (dx, dy) and clamps it inside (w, h)."""
	x1, y1, x2, y2 = rect
	return (
		max(0, min(w - 1, x1 + dx)),
		max(0, min(h - 1, y1 + dy)),
		max(1, min(w, x2 + dx)),
		max(1, min(h, y2 + dy)),
	)


def estimate_video_shift(video_path: str, ref_gray: np.ndarray) -> Tuple[int, int]:
	"""Estimates (dx, dy) camera/table offset of `video_path` relative to `ref_gray`."""
	tx1, ty1, tx2, ty2 = ALIGN_TEMPLATE_RECT
	sx1, sy1, sx2, sy2 = ALIGN_SEARCH_RECT
	tmpl = ref_gray[ty1:ty2, tx1:tx2]

	cap = cv2.VideoCapture(video_path)
	if not cap.isOpened():
		return 0, 0
	total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
	cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, total // 2))
	ok, frame = cap.read()
	cap.release()
	if not ok or frame is None:
		return 0, 0

	gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
	search = gray[sy1:sy2, sx1:sx2]
	res = cv2.matchTemplate(search, tmpl, cv2.TM_CCOEFF_NORMED)
	_, _, _, max_loc = cv2.minMaxLoc(res)
	dx = (sx1 + max_loc[0]) - tx1
	dy = (sy1 + max_loc[1]) - ty1
	if abs(dx) <= 4 and abs(dy) <= 4:
		return 0, 0
	return int(dx), int(dy)


def clean_launch_corners_in_median(
	med: np.ndarray,
	frames: Sequence[np.ndarray],
	dx: int = 0,
	dy: int = 0,
) -> np.ndarray:
	"""
	Replaces all four white launch corners in a median background with the median of
	the cleanest empty-corner frames (maximizing white mat pixels while penalizing
	saturated LEGO bricks, dark tires/shadows, and human skin).
	"""
	if len(frames) < 3:
		return med
	h, w = med.shape[:2]
	cleaned = med.copy()
	corners = [
		shift_rect((325, 105, 445, 255), dx, dy, w, h),
		shift_rect((325, 525, 445, 682), dx, dy, w, h),
		shift_rect((895, 105, 1022, 255), dx, dy, w, h),
		shift_rect((895, 520, 1022, 688), dx, dy, w, h),
	]
	top_k_n = max(3, min(8, len(frames) // 5))
	for (x1, y1, x2, y2) in corners:
		scored: List[Tuple[int, np.ndarray]] = []
		for f in frames:
			patch = f[y1:y2, x1:x2]
			hsv_p = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
			ycrcb_p = cv2.cvtColor(patch, cv2.COLOR_BGR2YCrCb)
			white_px = cv2.countNonZero(cv2.inRange(hsv_p, (0, 0, 150), (180, 45, 255)))
			sat_px = cv2.countNonZero(cv2.inRange(hsv_p, (0, 60, 40), (180, 255, 255)))
			dark_px = cv2.countNonZero(cv2.inRange(hsv_p, (0, 0, 0), (180, 255, 95)))
			skin_px = cv2.countNonZero(
				cv2.bitwise_and(
					cv2.inRange(ycrcb_p, (40, 133, 77), (255, 177, 127)),
					cv2.inRange(hsv_p, (0, 25, 45), (23, 185, 255)),
				)
			)
			score = white_px - 4 * sat_px - 3 * dark_px - 6 * skin_px
			scored.append((score, patch))
		scored.sort(key=lambda item: item[0], reverse=True)
		top_k = [p for _, p in scored[:top_k_n]]
		cleaned[y1:y2, x1:x2] = np.median(np.stack(top_k, axis=0), axis=0).astype(np.uint8)
	return cleaned


def sample_video_frames(video_path: str, count: int = 24) -> List[np.ndarray]:
	"""Uniformly samples up to `count` frames across a video."""
	cap = cv2.VideoCapture(video_path)
	if not cap.isOpened():
		return []
	total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
	if total <= 0:
		cap.release()
		return []
	indices = np.linspace(max(0, int(total * 0.02)), max(0, total - 1), num=min(count, total), dtype=int)
	frames: List[np.ndarray] = []
	for idx in indices:
		cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
		ok, frame = cap.read()
		if ok and frame is not None:
			frames.append(frame)
	cap.release()
	return frames


def build_rig_backgrounds(
	video_paths: List[str],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Tuple[int, int]]]:
	"""
	Finds primary alignment reference, estimates (dx, dy) shifts for all videos, and
	computes clean dual-exposure empty-table backgrounds for the aligned rig.
	"""
	ref_frame: Optional[np.ndarray] = None
	for vp in video_paths:
		if Path(vp).stem == "raw_20261113_153448":
			samples = sample_video_frames(vp, count=1)
			if samples:
				ref_frame = samples[0]
				break
	if ref_frame is None:
		for vp in video_paths:
			samples = sample_video_frames(vp, count=1)
			if samples:
				ref_frame = samples[0]
				break
	if ref_frame is None:
		raise RuntimeError("Could not read any valid frames from input videos.")

	ref_gray = cv2.cvtColor(ref_frame, cv2.COLOR_BGR2GRAY)
	shifts: Dict[str, Tuple[int, int]] = {}
	dark_samples: List[np.ndarray] = []
	bright_samples: List[np.ndarray] = []

	for vp in video_paths:
		stem = Path(vp).stem
		dx, dy = estimate_video_shift(vp, ref_gray)
		shifts[vp] = (dx, dy)
		if dx == 0 and dy == 0 and stem not in BIN_LEFT_TOP_VIDEOS:
			for f in sample_video_frames(vp, count=8):
				if float(f.mean()) < 120.0:
					dark_samples.append(f)
				else:
					bright_samples.append(f)

	if not dark_samples and not bright_samples:
		dark_samples = [ref_frame]

	med_dark = (
		clean_launch_corners_in_median(
			np.median(np.stack(dark_samples, axis=0), axis=0).astype(np.uint8),
			dark_samples,
		)
		if dark_samples
		else None
	)
	med_bright = (
		clean_launch_corners_in_median(
			np.median(np.stack(bright_samples, axis=0), axis=0).astype(np.uint8),
			bright_samples,
		)
		if bright_samples
		else None
	)

	if med_dark is None:
		med_dark = med_bright.copy()
	if med_bright is None:
		med_bright = med_dark.copy()

	print(
		f"[AUTO-LABEL] Clean rig backgrounds ready "
		f"(dark samples: {len(dark_samples)}, bright samples: {len(bright_samples)})."
	)
	return med_dark, med_bright, ref_gray, shifts


def build_shifted_video_backgrounds(
	video_path: str,
	dx: int,
	dy: int,
) -> Tuple[np.ndarray, np.ndarray]:
	"""Builds dedicated clean dual-exposure backgrounds for a camera-shifted video."""
	samples = sample_video_frames(video_path, count=90)
	dark_fs = [f for f in samples if float(f.mean()) < 122.5]
	bright_fs = [f for f in samples if float(f.mean()) >= 122.5]
	if not dark_fs and not bright_fs:
		raise RuntimeError(f"Could not sample frames for shifted video '{video_path}'.")

	bg_dark = (
		clean_launch_corners_in_median(
			np.median(np.stack(dark_fs, axis=0), axis=0).astype(np.uint8),
			dark_fs,
			dx=dx,
			dy=dy,
		)
		if dark_fs
		else None
	)
	bg_bright = (
		clean_launch_corners_in_median(
			np.median(np.stack(bright_fs, axis=0), axis=0).astype(np.uint8),
			bright_fs,
			dx=dx,
			dy=dy,
		)
		if bright_fs
		else None
	)
	if bg_dark is None:
		bg_dark = bg_bright.copy()
	if bg_bright is None:
		bg_bright = bg_dark.copy()
	print(
		f"[AUTO-LABEL] Dedicated shifted backgrounds built for {Path(video_path).name} "
		f"(shift=({dx:+d},{dy:+d}), dark={len(dark_fs)}, bright={len(bright_fs)})."
	)
	return bg_dark, bg_bright


def build_playable_table_mask(height: int, width: int, dx: int = 0, dy: int = 0) -> np.ndarray:
	"""Builds the binary mask for the inner playable Left and Right FLL tables."""
	mask = np.zeros((height, width), dtype=np.uint8)
	lx1, ly1, lx2, ly2 = shift_rect(LEFT_TABLE_INNER, dx, dy, width, height)
	rx1, ry1, rx2, ry2 = shift_rect(RIGHT_TABLE_INNER, dx, dy, width, height)
	mask[ly1:ly2, lx1:lx2] = 255
	mask[ry1:ry2, rx1:rx2] = 255
	return mask


def detect_lego_robots_in_frame(
	frame: np.ndarray,
	bg_dark: np.ndarray,
	bg_bright: np.ndarray,
	table_mask: np.ndarray,
	dx: int = 0,
	dy: int = 0,
	exclude_left_top_bins: bool = False,
) -> Tuple[List[Tuple[int, int, int, int]], int, float, float]:
	"""
	Detects LEGO robots of ANY color, shape, and size on the playable FLL tables
	using robust median-ratio exposure normalization, cast-shadow suppression,
	skin & outside-table person/arm removal, and foreground diff-edge verification.

	Returns:
		boxes: List of (x1, y1, x2, y2) bounding boxes in full-frame pixel coordinates.
		fg_skin_pixels: Count of foreground skin pixels on the table.
		max_left_fg_area: Largest non-skin foreground contour area on the left table
		                  (computed BEFORE outside-table person removal so ambiguous
		                  hand-held robots never become false left-table negatives).
		max_right_fg_area: Same on the right table.
	"""
	h, w = frame.shape[:2]
	is_dark = float(frame.mean()) < 121.5
	bg_ref = bg_dark if is_dark else bg_bright

	# Median pixel-ratio exposure normalization (robust to a robot crossing the strip)
	sx1, sy1, sx2, sy2 = shift_rect((420, 240, 920, 520), dx, dy, w, h)
	bg_patch = np.maximum(10.0, bg_ref[sy1:sy2, sx1:sx2].astype(np.float32))
	fr_patch = frame[sy1:sy2, sx1:sx2].astype(np.float32)
	gain = float(np.median(fr_patch / bg_patch))
	gain = min(1.35, max(0.70, gain))
	bg_adj = np.clip(bg_ref.astype(np.float32) * gain, 0, 255).astype(np.uint8)

	blur_f = cv2.GaussianBlur(frame, (5, 5), 0)
	blur_b = cv2.GaussianBlur(bg_adj, (5, 5), 0)
	diff = np.max(cv2.absdiff(blur_f, blur_b), axis=2)

	hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
	bg_hsv = cv2.cvtColor(bg_adj, cv2.COLOR_BGR2HSV)
	ycrcb = cv2.cvtColor(frame, cv2.COLOR_BGR2YCrCb)

	# Suppress cast shadows where brightness drops without hue shift
	v_ratio = hsv[:, :, 2].astype(np.float32) / np.maximum(1.0, bg_hsv[:, :, 2].astype(np.float32))
	h_abs = np.abs(hsv[:, :, 0].astype(np.int16) - bg_hsv[:, :, 0].astype(np.int16))
	h_diff = np.minimum(h_abs, 180 - h_abs)
	is_shadow = (v_ratio >= 0.50) & (v_ratio < 0.90) & (h_diff < 16) & (diff < 60)

	_, fg_raw = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
	fg_raw[is_shadow] = 0

	# Identify real human hands/arms vs pink/peach/orange LEGO bricks on the mat:
	# real hands/arms enter from the table perimeter/outside or form large smooth skin blobs
	skin_broad = cv2.bitwise_and(
		cv2.inRange(ycrcb, (40, 133, 77), (255, 177, 127)),
		cv2.inRange(hsv, (0, 25, 45), (23, 185, 255)),
	)
	skin_merged = cv2.dilate(skin_broad, np.ones((5, 5), np.uint8))
	table_inner_safe = cv2.erode(table_mask, np.ones((35, 35), np.uint8))
	perim_mask = table_inner_safe == 0
	num_sc, sc_labels, sc_stats, _ = cv2.connectedComponentsWithStats(skin_merged, connectivity=8)
	human_skin = np.zeros_like(skin_broad)
	for sid in range(1, num_sc):
		s_area = int(sc_stats[sid, cv2.CC_STAT_AREA])
		if s_area < 40:
			continue
		sx0 = int(sc_stats[sid, cv2.CC_STAT_LEFT])
		sy0 = int(sc_stats[sid, cv2.CC_STAT_TOP])
		sw0 = int(sc_stats[sid, cv2.CC_STAT_WIDTH])
		sh0 = int(sc_stats[sid, cv2.CC_STAT_HEIGHT])
		scomp = sc_labels[sy0:sy0 + sh0, sx0:sx0 + sw0] == sid
		touches_perim = bool(np.any(scomp & perim_mask[sy0:sy0 + sh0, sx0:sx0 + sw0]))
		if touches_perim:
			human_skin[sy0:sy0 + sh0, sx0:sx0 + sw0][scomp] = 255
	human_skin = cv2.bitwise_and(skin_broad, human_skin)

	fg_skin_pixels = int(cv2.countNonZero(cv2.bitwise_and(human_skin, cv2.bitwise_and(fg_raw, table_mask))))
	skin_dil = cv2.dilate(human_skin, np.ones((9, 9), np.uint8))
	fg_no_skin = cv2.bitwise_and(fg_raw, cv2.bitwise_not(skin_dil))

	# Track raw foreground components (with skin intact) that extend far outside the table
	# so severed bare forearms/sleeves cannot pass as standalone objects
	num_raw_cc, raw_labels, raw_stats, _ = cv2.connectedComponentsWithStats(fg_raw, connectivity=8)
	outside_mask = table_mask == 0
	outside_raw_cids = set()
	for rcid in range(1, num_raw_cc):
		if int(raw_stats[rcid, cv2.CC_STAT_AREA]) < 500:
			continue
		rx0 = int(raw_stats[rcid, cv2.CC_STAT_LEFT])
		ry0 = int(raw_stats[rcid, cv2.CC_STAT_TOP])
		rw0 = int(raw_stats[rcid, cv2.CC_STAT_WIDTH])
		rh0 = int(raw_stats[rcid, cv2.CC_STAT_HEIGHT])
		rcomp = raw_labels[ry0:ry0 + rh0, rx0:rx0 + rw0] == rcid
		if int(np.count_nonzero(rcomp & outside_mask[ry0:ry0 + rh0, rx0:rx0 + rw0])) >= 500:
			outside_raw_cids.add(rcid)

	# Measure raw non-skin foreground per table BEFORE person/torso removal so
	# hand-held or sleeve-adjacent robots are never misclassified as empty negatives
	split_x = min(w - 1, max(1, 660 + dx))
	raw_table_fg = cv2.bitwise_and(fg_no_skin, table_mask)

	def max_contour_area(bin_img: np.ndarray) -> float:
		cs, _ = cv2.findContours(bin_img, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
		return max((float(cv2.contourArea(c)) for c in cs), default=0.0)

	max_left_fg_area = max_contour_area(raw_table_fg[:, :split_x])
	max_right_fg_area = max_contour_area(raw_table_fg[:, split_x:])

	# Remove solid torso/shirt components extending outside table_mask (erode first to
	# avoid deleting an inner-table robot connected only by a thin 1-4px shadow bridge)
	fg_eroded = cv2.erode(fg_no_skin, np.ones((5, 5), np.uint8))
	num_cc, cc_labels, cc_stats, _ = cv2.connectedComponentsWithStats(fg_eroded, connectivity=8)
	fg_no_person = fg_no_skin.copy()
	for cid in range(1, num_cc):
		area_cc = int(cc_stats[cid, cv2.CC_STAT_AREA])
		if area_cc < 300:
			continue
		x0 = int(cc_stats[cid, cv2.CC_STAT_LEFT])
		y0 = int(cc_stats[cid, cv2.CC_STAT_TOP])
		w0 = int(cc_stats[cid, cv2.CC_STAT_WIDTH])
		h0 = int(cc_stats[cid, cv2.CC_STAT_HEIGHT])
		comp = cc_labels[y0:y0 + h0, x0:x0 + w0] == cid
		out_px = int(np.count_nonzero(comp & outside_mask[y0:y0 + h0, x0:x0 + w0]))
		if out_px >= 450 and (out_px / float(area_cc)) >= 0.22:
			# Dilate removed torso mask slightly to clear its 2px eroded rim inside table
			rm_mask = cv2.dilate(comp.astype(np.uint8) * 255, np.ones((7, 7), np.uint8)) > 0
			fg_no_person[y0:y0 + h0, x0:x0 + w0][rm_mask] = 0

	fg_table = cv2.bitwise_and(fg_no_person, table_mask)
	if exclude_left_top_bins:
		bx1, by1, bx2, by2 = shift_rect((325, 100, 650, 275), dx, dy, w, h)
		fg_table[by1:by2, bx1:bx2] = 0

	fg_clean = cv2.morphologyEx(fg_table, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
	fg_clean = cv2.morphologyEx(fg_clean, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))

	# Difference edges + dark/color presence reject white-mat sunlight glare & soft shadows
	diff_edges = cv2.Canny(diff, 45, 130)
	dark_mask = cv2.inRange(hsv, (0, 0, 0), (180, 255, 95))
	sat_mask = cv2.inRange(hsv, (0, 65, 40), (180, 255, 255))

	cnts, _ = cv2.findContours(fg_clean, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
	boxes: List[Tuple[int, int, int, int]] = []

	for c in cnts:
		area = float(cv2.contourArea(c))
		if area < 820.0 or area > 45000.0:
			continue
		x, y, bw, bh = cv2.boundingRect(c)
		if bw < 28 or bh < 28 or bw > 280 or bh > 280:
			continue
		box_area = float(bw * bh)
		if box_area < 1150.0:
			continue
		if max(bw, bh) / float(min(bw, bh)) > 3.2:
			continue

		x1, y1, x2, y2 = x, y, x + bw, y + bh
		skin_ratio = cv2.countNonZero(human_skin[y1:y2, x1:x2]) / box_area
		if skin_ratio > 0.14:
			continue

		fg_crop = fg_clean[y1:y2, x1:x2]
		fg_nz = max(1, cv2.countNonZero(fg_crop))
		fg_fill = fg_nz / box_area

		# Reject arms/sleeves/shadows connected via raw foreground to an outside-table person
		px1, py1, px2, py2 = max(0, x1 - 14), max(0, y1 - 14), min(w, x2 + 14), min(h, y2 + 14)
		skin_pad = cv2.countNonZero(cv2.bitwise_and(human_skin[py1:py2, px1:px2], table_mask[py1:py2, px1:px2]))
		cids_here = set(np.unique(raw_labels[y1:y2, x1:x2][fg_crop > 0]))
		out_connected = bool(cids_here & outside_raw_cids)
		if out_connected and (fg_fill < 0.50 or (skin_pad / float(fg_nz)) > 0.65):
			continue

		diff_edge_density = cv2.countNonZero(cv2.bitwise_and(diff_edges[y1:y2, x1:x2], fg_crop)) / float(fg_nz)
		dark_ratio = cv2.countNonZero(cv2.bitwise_and(dark_mask[y1:y2, x1:x2], fg_crop)) / float(fg_nz)
		sat_ratio = cv2.countNonZero(cv2.bitwise_and(sat_mask[y1:y2, x1:x2], fg_crop)) / float(fg_nz)
		mean_diff = float(diff[y1:y2, x1:x2][fg_crop > 0].mean())

		if mean_diff < 28.0:
			continue
		if diff_edge_density < 0.08 or (dark_ratio < 0.05 and sat_ratio < 0.08):
			continue

		boxes.append((x1, y1, x2, y2))

	return boxes, fg_skin_pixels, max_left_fg_area, max_right_fg_area


def format_yolo_labels(
	boxes: List[Tuple[int, int, int, int]],
	img_w: int,
	img_h: int,
	crop_rect: Optional[Tuple[int, int, int, int]] = None,
) -> List[str]:
	"""
	Formats a list of pixel bounding boxes `(x1, y1, x2, y2)` into normalized YOLO
	label lines (`0 cx cy w h`). If `crop_rect` is given, intersects and translates boxes
	into the crop coordinate space.
	"""
	lines: List[str] = []
	for x1, y1, x2, y2 in boxes:
		if crop_rect is not None:
			cx1, cy1, cx2, cy2 = crop_rect
			ix1 = max(x1, cx1)
			iy1 = max(y1, cy1)
			ix2 = min(x2, cx2)
			iy2 = min(y2, cy2)
			if (ix2 - ix1) < 18 or (iy2 - iy1) < 18:
				continue
			# Require >= 65% of the robot box to remain inside the crop
			orig_area = max(1, (x2 - x1) * (y2 - y1))
			if ((ix2 - ix1) * (iy2 - iy1)) / float(orig_area) < 0.65:
				continue
			bx1 = ix1 - cx1
			by1 = iy1 - cy1
			bx2 = ix2 - cx1
			by2 = iy2 - cy1
			w_ref = float(cx2 - cx1)
			h_ref = float(cy2 - cy1)
		else:
			bx1, by1, bx2, by2 = x1, y1, x2, y2
			w_ref = float(img_w)
			h_ref = float(img_h)

		cx = min(1.0, max(0.0, ((bx1 + bx2) * 0.5) / w_ref))
		cy = min(1.0, max(0.0, ((by1 + by2) * 0.5) / h_ref))
		bw = min(1.0, max(0.0, (bx2 - bx1) / w_ref))
		bh = min(1.0, max(0.0, (by2 - by1) / h_ref))
		if bw > 0.005 and bh > 0.005:
			lines.append(f"0 {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
	return lines


def make_zoom_crop_around_box(
	box: Tuple[int, int, int, int],
	img_w: int,
	img_h: int,
	rng: np.random.Generator,
) -> Tuple[int, int, int, int]:
	"""
	Generates a sub-table crop centered near `box` so the robot's apparent size is
	1.3x-2.2x larger than in single-table/full views, helping generalization to bigger robots.
	"""
	x1, y1, x2, y2 = box
	bw = max(32, x2 - x1)
	bh = max(32, y2 - y1)
	scale_mult = float(rng.uniform(2.8, 4.4))
	crop_size = int(min(340, max(200, max(bw, bh) * scale_mult)))
	cx = (x1 + x2) // 2 + int(rng.integers(-crop_size // 6, crop_size // 6 + 1))
	cy = (y1 + y2) // 2 + int(rng.integers(-crop_size // 6, crop_size // 6 + 1))

	rx1 = max(0, min(img_w - crop_size, cx - crop_size // 2))
	ry1 = max(0, min(img_h - crop_size, cy - crop_size // 2))
	rx2 = min(img_w, rx1 + crop_size)
	ry2 = min(img_h, ry1 + crop_size)
	return (rx1, ry1, rx2, ry2)


def clear_legacy_dataset(dataset_dir: Path) -> None:
	"""Removes legacy image and label files in train/, valid/, and _preview/ while preserving .gitkeep."""
	for split in ("train", "valid"):
		for sub in ("images", "labels"):
			folder = dataset_dir / split / sub
			folder.mkdir(parents=True, exist_ok=True)
			for item in folder.iterdir():
				if item.is_file() and item.name != ".gitkeep":
					item.unlink()
	preview_dir = dataset_dir / "_preview"
	if preview_dir.exists():
		for item in preview_dir.iterdir():
			if item.is_file():
				item.unlink()


def save_sample_pair(
	img: np.ndarray,
	label_lines: List[str],
	stem: str,
	split_dir: Path,
	encode_params: List[int],
) -> None:
	"""Writes an image `.jpg` and its corresponding YOLO `.txt` label file."""
	img_path = split_dir / "images" / f"{stem}.jpg"
	lbl_path = split_dir / "labels" / f"{stem}.txt"
	cv2.imwrite(str(img_path), img, encode_params)
	lbl_path.write_text("\n".join(label_lines) + ("\n" if label_lines else ""), encoding="utf-8")


def write_data_yaml(dataset_dir: Path) -> Path:
	"""Writes a self-contained YOLO data.yaml inside `dataset_dir`."""
	yaml_path = dataset_dir / "data.yaml"
	yaml_path.write_text(
		"train: train/images\n"
		"val: valid/images\n\n"
		"nc: 1\n"
		"names: ['lego_robot']\n",
		encoding="utf-8",
	)
	return yaml_path


def render_preview_collage(
	samples: Sequence[Tuple[str, np.ndarray, List[str]]],
	out_path: Path,
	cols: int = 3,
	cell_w: int = 480,
	cell_h: int = 320,
) -> None:
	"""Draws bounding boxes on sampled images and saves a contact-sheet collage."""
	if not samples:
		return
	cells: List[np.ndarray] = []
	for stem, img, labels in samples:
		vis = img.copy()
		ih, iw = vis.shape[:2]
		for line in labels:
			parts = line.split()
			if len(parts) >= 5:
				cx, cy, bw, bh = map(float, parts[1:5])
				bx1 = int((cx - bw * 0.5) * iw)
				by1 = int((cy - bh * 0.5) * ih)
				bx2 = int((cx + bw * 0.5) * iw)
				by2 = int((cy + bh * 0.5) * ih)
				cv2.rectangle(vis, (bx1, by1), (bx2, by2), (0, 255, 0), 3)
		# Letterbox inside cell so crop aspect ratio is preserved cleanly
		scale = min(cell_w / float(iw), cell_h / float(ih))
		nw, nh = max(1, int(iw * scale)), max(1, int(ih * scale))
		resized = cv2.resize(vis, (nw, nh))
		canvas = np.full((cell_h, cell_w, 3), 24, dtype=np.uint8)
		ox = (cell_w - nw) // 2
		oy = (cell_h - nh) // 2
		canvas[oy:oy + nh, ox:ox + nw] = resized
		tag = f"{stem} ({len(labels)} box)" if labels else f"{stem} (NEG)"
		cv2.putText(canvas, tag[:44], (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 255), 2)
		cells.append(canvas)

	while len(cells) % cols != 0:
		cells.append(np.full((cell_h, cell_w, 3), 24, dtype=np.uint8))
	rows = [np.hstack(cells[i:i + cols]) for i in range(0, len(cells), cols)]
	out_path.parent.mkdir(parents=True, exist_ok=True)
	cv2.imwrite(str(out_path), np.vstack(rows))


def assign_frame_split(
	vstem: str,
	frame_idx: int,
	fallback_valid_stems: set,
) -> Optional[str]:
	"""
	Determines 'train', 'valid', or None (buffer gap) using video-level splitting
	(plus contiguous temporal block + buffer gap for `videobombe`).
	"""
	if vstem in TEMPORAL_SPLIT_VIDEOS:
		train_end, valid_start = TEMPORAL_SPLIT_VIDEOS[vstem]
		if frame_idx < train_end:
			return "train"
		if frame_idx >= valid_start:
			return "valid"
		return None
	if VALID_VIDEO_STEMS:
		return "valid" if vstem in VALID_VIDEO_STEMS else "train"
	return "valid" if vstem in fallback_valid_stems else "train"


def build_auto_labeled_dataset(
	video_paths: List[str],
	dataset_dir: str = DEFAULT_DATASET_DIR,
	frame_interval: int = DEFAULT_AUTO_LABEL_INTERVAL,
	jpeg_quality: int = DEFAULT_JPEG_QUALITY,
	include_zooms: bool = True,
) -> Dict[str, int]:
	"""
	Extracts frames across all videos in `video_paths`, builds a video-level train/valid
	split without frame-modulo leakage, generates full + single-table + 1.3x-2.2x zoomed
	positive samples plus verified hard negatives, and writes preview collages.
	"""
	if not video_paths:
		raise FileNotFoundError("No .mp4 video files found to build dataset.")

	ds_path = Path(dataset_dir)
	clear_legacy_dataset(ds_path)

	med_dark, med_bright, _, shifts = build_rig_backgrounds(video_paths)
	h_ref, w_ref = med_dark.shape[:2]
	encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), int(max(50, min(100, jpeg_quality)))]
	rng = np.random.default_rng(42)

	# Fallback video holdouts if running on non-default video filenames
	stems = [Path(vp).stem for vp in video_paths]
	has_known_valid = any(s in VALID_VIDEO_STEMS or s in TEMPORAL_SPLIT_VIDEOS for s in stems)
	fallback_valid_stems = set(stems[-max(1, len(stems) // 5):]) if not has_known_valid else set()

	split_pos: Dict[str, List[Tuple[str, np.ndarray, List[str]]]] = {"train": [], "valid": []}
	split_zoom: Dict[str, List[Tuple[str, np.ndarray, List[str]]]] = {"train": [], "valid": []}
	split_priority_neg: Dict[str, List[Tuple[str, np.ndarray, List[str]]]] = {"train": [], "valid": []}
	split_neg: Dict[str, List[Tuple[str, np.ndarray, List[str]]]] = {"train": [], "valid": []}

	for vpath in video_paths:
		vstem = Path(vpath).stem
		dx, dy = shifts.get(vpath, (0, 0))
		if dx == 0 and dy == 0:
			v_dark, v_bright = med_dark, med_bright
		else:
			v_dark, v_bright = build_shifted_video_backgrounds(vpath, dx=dx, dy=dy)

		table_mask = build_playable_table_mask(h_ref, w_ref, dx=dx, dy=dy)
		lx1, ly1, lx2, ly2 = shift_rect(LEFT_TABLE_CROP, dx, dy, w_ref, h_ref)
		rx1, ry1, rx2, ry2 = shift_rect(RIGHT_TABLE_CROP, dx, dy, w_ref, h_ref)
		is_bin_video = vstem in BIN_LEFT_TOP_VIDEOS
		vid_interval = max(10, frame_interval // 2) if is_bin_video else frame_interval

		cap = cv2.VideoCapture(vpath)
		if not cap.isOpened():
			print(f"[WARN] Could not open {vpath}, skipping.", file=sys.stderr)
			continue

		fidx = 0
		vid_pos = 0
		vid_neg = 0
		vid_boxes = 0

		while True:
			ret = cap.grab()
			if not ret:
				break
			if fidx % vid_interval == 0:
				split_name = assign_frame_split(vstem, fidx, fallback_valid_stems)
				if split_name is not None:
					ok, frame = cap.retrieve()
					if ok and frame is not None:
						boxes, fg_skin_px, max_left_fg_area, max_right_fg_area = detect_lego_robots_in_frame(
							frame=frame,
							bg_dark=v_dark,
							bg_bright=v_bright,
							table_mask=table_mask,
							dx=dx,
							dy=dy,
							exclude_left_top_bins=is_bin_video,
						)
						base_name = f"{vstem}_f{fidx:06d}"
						left_boxes = [b for b in boxes if ((b[0] + b[2]) * 0.5) < (660 + dx)]
						right_boxes = [b for b in boxes if ((b[0] + b[2]) * 0.5) >= (660 + dx)]

						if boxes:
							vid_pos += 1
							vid_boxes += len(boxes)
							full_labels = format_yolo_labels(boxes, w_ref, h_ref, crop_rect=None)
							if full_labels:
								split_pos[split_name].append((f"{base_name}_full", frame, full_labels))

							left_labels = format_yolo_labels(boxes, w_ref, h_ref, crop_rect=(lx1, ly1, lx2, ly2))
							if left_labels:
								split_pos[split_name].append((f"{base_name}_left", frame[ly1:ly2, lx1:lx2].copy(), left_labels))
							elif not left_boxes and max_left_fg_area < 280.0:
								# Verified robot-free left table; prioritize frames with hands/arms
								target_neg_list = split_priority_neg[split_name] if fg_skin_px >= 120 else split_neg[split_name]
								target_neg_list.append((f"{base_name}_left_neg", frame[ly1:ly2, lx1:lx2].copy(), []))
							if is_bin_video:
								# Top-left half crop containing spare-parts bins + organizer tray + sorting hands
								by_end = min(ly2, 380 + dy)
								split_priority_neg[split_name].append((f"{base_name}_bins_neg", frame[ly1:by_end, lx1:lx2].copy(), []))

							right_labels = format_yolo_labels(boxes, w_ref, h_ref, crop_rect=(rx1, ry1, rx2, ry2))
							if right_labels:
								split_pos[split_name].append((f"{base_name}_right", frame[ry1:ry2, rx1:rx2].copy(), right_labels))
							elif not right_boxes and max_right_fg_area < 280.0:
								target_neg_list = split_priority_neg[split_name] if fg_skin_px >= 120 else split_neg[split_name]
								target_neg_list.append((f"{base_name}_right_neg", frame[ry1:ry2, rx1:rx2].copy(), []))

							# Multi-scale zoomed sub-table crops (train only) so bigger robots are well-represented
							if include_zooms and split_name == "train" and vid_pos % 2 == 0:
								target_box = boxes[int(rng.integers(0, len(boxes)))]
								zx1, zy1, zx2, zy2 = make_zoom_crop_around_box(target_box, w_ref, h_ref, rng)
								zoom_labels = format_yolo_labels(boxes, w_ref, h_ref, crop_rect=(zx1, zy1, zx2, zy2))
								if zoom_labels:
									split_zoom["train"].append((f"{base_name}_zoom", frame[zy1:zy2, zx1:zx2].copy(), zoom_labels))
						else:
							# Only accept verified clean empty frames/crops (computed before person removal)
							if max_left_fg_area < 280.0 and max_right_fg_area < 280.0:
								vid_neg += 1
								target_neg_list = split_priority_neg[split_name] if fg_skin_px >= 120 else split_neg[split_name]
								target_neg_list.append((f"{base_name}_neg_full", frame, []))
							if max_right_fg_area < 280.0 and (fg_skin_px >= 120 or fidx % (vid_interval * 2) == 0):
								target_neg_list = split_priority_neg[split_name] if fg_skin_px >= 120 else split_neg[split_name]
								target_neg_list.append((f"{base_name}_neg_right", frame[ry1:ry2, rx1:rx2].copy(), []))
							if is_bin_video:
								by_end = min(ly2, 380 + dy)
								split_priority_neg[split_name].append((f"{base_name}_bins_neg", frame[ly1:by_end, lx1:lx2].copy(), []))
							elif max_left_fg_area < 280.0 and fg_skin_px >= 120:
								split_priority_neg[split_name].append((f"{base_name}_neg_left", frame[ly1:ly2, lx1:lx2].copy(), []))

			fidx += 1

		cap.release()
		print(
			f"[AUTO-LABEL] {Path(vpath).name}: positive_frames={vid_pos}, "
			f"verified_neg_frames={vid_neg}, robot_boxes={vid_boxes}"
		)

	stats: Dict[str, int] = {
		"train_images": 0,
		"train_positive": 0,
		"train_zoom": 0,
		"train_negative": 0,
		"train_boxes": 0,
		"valid_images": 0,
		"valid_positive": 0,
		"valid_negative": 0,
		"valid_boxes": 0,
	}

	preview_dir = ds_path / "_preview"
	for split_name in ("train", "valid"):
		pos_list = split_pos[split_name]
		zoom_list = split_zoom[split_name]
		prio_list = split_priority_neg[split_name]
		neg_list = split_neg[split_name]

		# Cap negatives at ~18% of split size, keeping all priority hard negatives (bins + hands) first
		pos_total = len(pos_list) + len(zoom_list)
		target_neg = max(1, int(round(pos_total * (0.18 / 0.82))))
		if len(prio_list) >= target_neg:
			step = len(prio_list) / float(target_neg)
			selected_negs = [prio_list[int(i * step)] for i in range(target_neg)]
		else:
			rem = target_neg - len(prio_list)
			if len(neg_list) > rem:
				step = len(neg_list) / float(rem)
				extra_negs = [neg_list[int(i * step)] for i in range(rem)]
			else:
				extra_negs = neg_list
			selected_negs = prio_list + extra_negs

		split_dir = ds_path / split_name
		for stem, img, labels in pos_list:
			save_sample_pair(img, labels, stem, split_dir, encode_params)
			stats[f"{split_name}_images"] += 1
			stats[f"{split_name}_positive"] += 1
			stats[f"{split_name}_boxes"] += len(labels)

		for stem, img, labels in zoom_list:
			save_sample_pair(img, labels, stem, split_dir, encode_params)
			stats[f"{split_name}_images"] += 1
			stats[f"{split_name}_positive"] += 1
			stats[f"{split_name}_zoom"] += 1
			stats[f"{split_name}_boxes"] += len(labels)

		for stem, img, labels in selected_negs:
			save_sample_pair(img, labels, stem, split_dir, encode_params)
			stats[f"{split_name}_images"] += 1
			stats[f"{split_name}_negative"] += 1

		# Save visual preview collages for verification
		def pick_evenly(items, k=9):
			if len(items) <= k:
				return items
			idxs = np.linspace(0, len(items) - 1, num=k, dtype=int)
			return [items[int(i)] for i in idxs]

		render_preview_collage(pick_evenly(pos_list, 9), preview_dir / f"{split_name}_pos.jpg")
		render_preview_collage(pick_evenly(selected_negs, 9), preview_dir / f"{split_name}_neg.jpg")
		if zoom_list:
			render_preview_collage(pick_evenly(zoom_list, 9), preview_dir / f"{split_name}_zoom.jpg")

	write_data_yaml(ds_path)

	total_imgs = stats["train_images"] + stats["valid_images"]
	total_neg = stats["train_negative"] + stats["valid_negative"]
	neg_pct = (total_neg / float(max(1, total_imgs))) * 100.0

	print("\n" + "=" * 68)
	print("[SUCCESS] Video-Level Multi-Scale LEGO Robot Dataset Built!")
	print(
		f"  Train split : {stats['train_images']} images "
		f"({stats['train_positive']} pos incl. {stats['train_zoom']} zoom, "
		f"{stats['train_negative']} neg, {stats['train_boxes']} robot boxes)"
	)
	print(
		f"  Valid split : {stats['valid_images']} images "
		f"({stats['valid_positive']} pos, {stats['valid_negative']} neg, {stats['valid_boxes']} robot boxes)"
	)
	print(f"  Total       : {total_imgs} images ({neg_pct:.1f}% verified hard-negative frames)")
	print(f"  Previews    : {preview_dir.resolve()}")
	print("=" * 68)
	return stats


def parse_args():
	parser = argparse.ArgumentParser(
		description="Extract frames and optionally auto-label FLL LEGO robot videos for YOLO training."
	)
	parser.add_argument(
		"--video",
		"-v",
		type=str,
		default=DEFAULT_VIDEO_PATH,
		help=f"Path to a single input .mp4 video file (default: {DEFAULT_VIDEO_PATH})",
	)
	parser.add_argument(
		"--video-dir",
		type=str,
		default=None,
		help="Directory containing .mp4 videos for batch extraction / auto-labeling (e.g., videos)",
	)
	parser.add_argument(
		"--auto-label",
		action="store_true",
		help="Automatically detect & label LEGO robots into train/ and valid/",
	)
	parser.add_argument(
		"--dataset-dir",
		type=str,
		default=DEFAULT_DATASET_DIR,
		help=f"Root dataset directory for --auto-label (default: {DEFAULT_DATASET_DIR})",
	)
	parser.add_argument(
		"--no-zoom",
		action="store_true",
		help="Disable 1.3x-2.2x multi-scale zoomed training crops.",
	)
	parser.add_argument(
		"--output",
		"-o",
		type=str,
		default=DEFAULT_OUTPUT_DIR,
		help=f"Directory to save raw extracted frames when not using --auto-label (default: {DEFAULT_OUTPUT_DIR})",
	)
	parser.add_argument(
		"--interval",
		"-i",
		type=int,
		default=None,
		help=f"Save every Nth frame (default: {DEFAULT_AUTO_LABEL_INTERVAL} with --auto-label, else {DEFAULT_FRAME_INTERVAL})",
	)
	parser.add_argument(
		"--prefix",
		type=str,
		default="fll_frame",
		help="Filename prefix for saved JPG images in single-video mode (default: fll_frame)",
	)
	parser.add_argument(
		"--quality",
		type=int,
		default=DEFAULT_JPEG_QUALITY,
		help=f"JPEG quality 50..100 (default: {DEFAULT_JPEG_QUALITY})",
	)
	return parser.parse_args()


if __name__ == "__main__":
	args = parse_args()
	try:
		if args.auto_label:
			interval = args.interval if args.interval is not None else DEFAULT_AUTO_LABEL_INTERVAL
			vdir = args.video_dir if args.video_dir is not None else (
				DEFAULT_VIDEO_DIR if os.path.isdir(DEFAULT_VIDEO_DIR) else None
			)
			if vdir is not None and os.path.isdir(vdir):
				videos = sorted(glob.glob(os.path.join(vdir, "*.mp4")))
			else:
				resolved = find_default_video(args.video)
				videos = [resolved] if os.path.isfile(resolved) else []
			build_auto_labeled_dataset(
				video_paths=videos,
				dataset_dir=args.dataset_dir,
				frame_interval=interval,
				jpeg_quality=args.quality,
				include_zooms=not args.no_zoom,
			)
		elif args.video_dir is not None:
			interval = args.interval if args.interval is not None else DEFAULT_FRAME_INTERVAL
			videos = sorted(glob.glob(os.path.join(args.video_dir, "*.mp4")))
			if not videos:
				raise FileNotFoundError(f"No .mp4 files found in directory '{args.video_dir}'.")
			total_saved = 0
			for vpath in videos:
				vstem = Path(vpath).stem
				total_saved += extract_frames(
					video_path=vpath,
					output_dir=args.output,
					frame_interval=interval,
					prefix=vstem,
					jpeg_quality=args.quality,
				)
			print(f"[SUCCESS] Batch extracted {total_saved} total frames from {len(videos)} videos.")
		else:
			interval = args.interval if args.interval is not None else DEFAULT_FRAME_INTERVAL
			resolved_video = find_default_video(args.video)
			extract_frames(
				video_path=resolved_video,
				output_dir=args.output,
				frame_interval=interval,
				prefix=args.prefix,
				jpeg_quality=args.quality,
			)
	except Exception as exc:
		print(f"[ERROR] {exc}", file=sys.stderr)
		sys.exit(1)
