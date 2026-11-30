from dataclasses import dataclass
import math
from typing import Optional
import numpy as np

from .config import (
	LAST_POS_HOLD_SEC,
	PAN_DEADZONE_RATIO,
	PAN_SPEED,
	PREDICT_LEAD_SEC,
	PREDICT_MAX_LEAD_RATIO,
	PREDICT_MIN_SPEED_RATIO,
	ROBOT_ZOOM_ASPECT,
	ROBOT_ZOOM_H_MAX,
	ROBOT_ZOOM_W,
	TARGET_SMOOTH_SPEED,
	VEL_DAMP_RATE,
	ZOOM_SPEED,
)


@dataclass
class CameraState:
	cam_x: float
	cam_y: float
	win_w: float
	win_h: float
	pred_x: float
	pred_y: float
	vx: float
	vy: float
	mode: str  # "idle" | "tracking" | "holding"
	is_animating: bool


class PredictiveCameraTracker:
	"""
	2D constant-velocity Kalman filter + bounded velocity look-ahead + fluid-head
	virtual camera controller.

	- While a robot is actively driving, predicts inter-detection positions at 60 FPS
	  and shifts the camera aim point slightly ahead of the velocity vector so motion
	  looks natural and smooth for spectators.
	- When the robot stops or is temporarily occluded, damps velocity cleanly to zero
	  and holds focus on the last known position for `hold_sec` (default 15s) before
	  smoothly zooming back out to the full table.
	"""

	def __init__(
		self,
		hold_sec: float = LAST_POS_HOLD_SEC,
		lead_sec: float = PREDICT_LEAD_SEC,
		max_lead_ratio: float = PREDICT_MAX_LEAD_RATIO,
		min_speed_ratio: float = PREDICT_MIN_SPEED_RATIO,
		vel_damp_rate: float = VEL_DAMP_RATE,
		zoom_w_ratio: float = ROBOT_ZOOM_W,
		zoom_aspect: float = ROBOT_ZOOM_ASPECT,
		zoom_h_max_ratio: float = ROBOT_ZOOM_H_MAX,
		preserve_frame_aspect: bool = False,
	):
		self.hold_sec = float(hold_sec)
		self.lead_sec = float(lead_sec)
		self.max_lead_ratio = float(max_lead_ratio)
		self.min_speed_ratio = float(min_speed_ratio)
		self.vel_damp_rate = float(vel_damp_rate)
		self.zoom_w_ratio = float(zoom_w_ratio)
		self.zoom_aspect = float(zoom_aspect)
		self.zoom_h_max_ratio = float(zoom_h_max_ratio)
		self.preserve_frame_aspect = bool(preserve_frame_aspect)

		# Kalman filter state [x, y, vx, vy]
		self._x: Optional[np.ndarray] = None
		self._P: Optional[np.ndarray] = None

		self._last_det_time: Optional[float] = None
		self._anchor_tx: Optional[float] = None
		self._anchor_ty: Optional[float] = None
		self._smooth_tx: Optional[float] = None
		self._smooth_ty: Optional[float] = None
		self._cam_x: Optional[float] = None
		self._cam_y: Optional[float] = None
		self._cur_win_w: Optional[float] = None
		self._cur_win_h: Optional[float] = None
		self._frame_w: int = 0
		self._frame_h: int = 0

	def reset(self, frame_w: Optional[int] = None, frame_h: Optional[int] = None) -> None:
		self._x = None
		self._P = None
		self._last_det_time = None
		if frame_w is not None and frame_h is not None and frame_w > 0 and frame_h > 0:
			self._frame_w = int(frame_w)
			self._frame_h = int(frame_h)
			cx = frame_w * 0.5
			cy = frame_h * 0.5
			self._anchor_tx = cx
			self._anchor_ty = cy
			self._smooth_tx = cx
			self._smooth_ty = cy
			self._cam_x = cx
			self._cam_y = cy
			self._cur_win_w = float(frame_w)
			self._cur_win_h = float(frame_h)
		else:
			self._anchor_tx = None
			self._anchor_ty = None
			self._smooth_tx = None
			self._smooth_ty = None
			self._cam_x = None
			self._cam_y = None
			self._cur_win_w = None
			self._cur_win_h = None

	def _ensure_initialized(self, frame_w: int, frame_h: int) -> None:
		if self._cam_x is None or self._cur_win_w is None or self._frame_w != frame_w or self._frame_h != frame_h:
			# Preserve relative camera state on first init; reset cleanly if frame size changed drastically
			if self._cam_x is None or self._frame_w == 0 or self._frame_h == 0:
				self.reset(frame_w, frame_h)
			else:
				sx = frame_w / float(max(1, self._frame_w))
				sy = frame_h / float(max(1, self._frame_h))
				self._frame_w = frame_w
				self._frame_h = frame_h
				self._cam_x *= sx
				self._cam_y *= sy
				self._smooth_tx *= sx
				self._smooth_ty *= sy
				self._anchor_tx *= sx
				self._anchor_ty *= sy
				self._cur_win_w *= sx
				self._cur_win_h *= sy
				if self._x is not None:
					self._x[0] *= sx
					self._x[1] *= sy
					self._x[2] *= sx
					self._x[3] *= sy

	def _compute_target_zoom(self, frame_w: int, frame_h: int) -> tuple[float, float]:
		target_win_w = float(max(64.0, min(float(frame_w), frame_w * self.zoom_w_ratio)))
		if self.preserve_frame_aspect:
			aspect = frame_h / float(max(1, frame_w))
			target_win_h = float(max(64.0, min(float(frame_h), target_win_w * aspect)))
		else:
			desired_h = min(frame_h * self.zoom_h_max_ratio, target_win_w * self.zoom_aspect)
			target_win_h = float(max(64.0, min(float(frame_h), desired_h)))
		return target_win_w, target_win_h

	def _kalman_predict(self, dt: float, frame_w: int, frame_h: int, damp_velocity: bool) -> None:
		if self._x is None or self._P is None:
			return
		d = math.exp(-self.vel_damp_rate * dt) if damp_velocity else 1.0
		F = np.array(
			[
				[1.0, 0.0, dt, 0.0],
				[0.0, 1.0, 0.0, dt],
				[0.0, 0.0, d, 0.0],
				[0.0, 0.0, 0.0, d],
			],
			dtype=np.float64,
		)
		# Acceleration spectral density scales with table size
		sigma_a = max(40.0, 1.15 * max(frame_w, frame_h))
		q = sigma_a * sigma_a
		dt2 = dt * dt
		dt3 = dt2 * dt * 0.5
		dt4 = dt2 * dt2 * 0.25
		Q = q * np.array(
			[
				[dt4, 0.0, dt3, 0.0],
				[0.0, dt4, 0.0, dt3],
				[dt3, 0.0, dt2, 0.0],
				[0.0, dt3, 0.0, dt2],
			],
			dtype=np.float64,
		)
		self._x = F @ self._x
		self._x[0] = float(max(0.0, min(float(frame_w), self._x[0])))
		self._x[1] = float(max(0.0, min(float(frame_h), self._x[1])))
		self._P = F @ self._P @ F.T + Q

	def observe(self, cx: float, cy: float, frame_w: int, frame_h: int, now: float) -> None:
		"""Feed a new robot center detection into the Kalman filter."""
		self._ensure_initialized(frame_w, frame_h)
		raw_tx = float(max(0.0, min(float(frame_w), cx)))
		raw_ty = float(max(0.0, min(float(frame_h), cy)))

		# Deadzone suppresses tiny stationary bounding-box jitter
		deadzone_px = max(4.0, min(frame_w, frame_h) * PAN_DEADZONE_RATIO)
		if self._anchor_tx is None or math.hypot(raw_tx - self._anchor_tx, raw_ty - self._anchor_ty) > deadzone_px:
			self._anchor_tx, self._anchor_ty = raw_tx, raw_ty

		meas_x, meas_y = float(self._anchor_tx), float(self._anchor_ty)

		if self._x is None or self._P is None:
			self._x = np.array([meas_x, meas_y, 0.0, 0.0], dtype=np.float64)
			self._P = np.diag([100.0, 100.0, 1600.0, 1600.0]).astype(np.float64)
			self._last_det_time = float(now)
			return

		# Teleport / pickup guard: snap cleanly without inducing a velocity spike
		jump = math.hypot(meas_x - float(self._x[0]), meas_y - float(self._x[1]))
		if jump > max(frame_w, frame_h) * 0.35:
			self._x = np.array([meas_x, meas_y, 0.0, 0.0], dtype=np.float64)
			self._P = np.diag([100.0, 100.0, 1600.0, 1600.0]).astype(np.float64)
			self._last_det_time = float(now)
			return

		H = np.array([[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]], dtype=np.float64)
		sigma_r = max(4.0, min(frame_w, frame_h) * 0.012)
		R = np.diag([sigma_r * sigma_r, sigma_r * sigma_r]).astype(np.float64)
		z = np.array([meas_x, meas_y], dtype=np.float64)

		y_res = z - (H @ self._x)
		S = H @ self._P @ H.T + R
		K = self._P @ H.T @ np.linalg.inv(S)
		self._x = self._x + (K @ y_res)
		I = np.eye(4, dtype=np.float64)
		self._P = (I - K @ H) @ self._P

		# Clamp extreme velocities to plausible physical speed (< 2.5 table lengths/sec)
		max_v = max(frame_w, frame_h) * 2.5
		speed = math.hypot(float(self._x[2]), float(self._x[3]))
		if speed > max_v > 0.0:
			scale = max_v / speed
			self._x[2] *= scale
			self._x[3] *= scale

		self._last_det_time = float(now)

	def step(self, frame_w: int, frame_h: int, dt: float, now: float) -> CameraState:
		"""Advance Kalman prediction and fluid-head pan/zoom for one render tick."""
		self._ensure_initialized(frame_w, frame_h)
		dt = max(0.001, min(0.1, float(dt)))

		age = (now - self._last_det_time) if self._last_det_time is not None else float("inf")
		has_lock = self._x is not None and age <= self.hold_sec

		if has_lock:
			is_actively_detected = age <= 0.35
			self._kalman_predict(dt, frame_w, frame_h, damp_velocity=not is_actively_detected)

			kf_x = float(self._x[0])
			kf_y = float(self._x[1])
			vx = float(self._x[2])
			vy = float(self._x[3])

			target_win_w, target_win_h = self._compute_target_zoom(frame_w, frame_h)

			speed = math.hypot(vx, vy)
			min_speed = max(frame_w, frame_h) * self.min_speed_ratio
			if is_actively_detected and speed > min_speed and self.lead_sec > 0.0:
				# Smooth ramp from 0 at min_speed to 1 at 2*min_speed
				ramp = min(1.0, (speed - min_speed) / max(1.0, min_speed))
				lead_x = vx * self.lead_sec * ramp
				lead_y = vy * self.lead_sec * ramp
				max_lead = min(target_win_w, target_win_h) * self.max_lead_ratio
				lead_mag = math.hypot(lead_x, lead_y)
				if lead_mag > max_lead > 0.0:
					scale = max_lead / lead_mag
					lead_x *= scale
					lead_y *= scale
				mode = "tracking"
			else:
				lead_x = 0.0
				lead_y = 0.0
				mode = "tracking" if is_actively_detected else "holding"

			pred_x = float(max(0.0, min(float(frame_w), kf_x + lead_x)))
			pred_y = float(max(0.0, min(float(frame_h), kf_y + lead_y)))
			target_tx, target_ty = pred_x, pred_y
		else:
			# Absent longer than hold_sec (or reset): smoothly return to full table view
			if self._x is not None and age > self.hold_sec:
				self._x = None
				self._P = None
			mode = "idle"
			target_tx = frame_w * 0.5
			target_ty = frame_h * 0.5
			pred_x = target_tx
			pred_y = target_ty
			vx = 0.0
			vy = 0.0
			target_win_w = float(frame_w)
			target_win_h = float(frame_h)

		# Stage 1: Smooth target trajectory at 60 Hz
		t_alpha = 1.0 - math.exp(-TARGET_SMOOTH_SPEED * dt)
		self._smooth_tx += (target_tx - self._smooth_tx) * t_alpha
		self._smooth_ty += (target_ty - self._smooth_ty) * t_alpha

		# Stage 2: Fluid-head camera pan & optical zoom
		pan_alpha = 1.0 - math.exp(-PAN_SPEED * dt)
		zoom_alpha = 1.0 - math.exp(-ZOOM_SPEED * dt)
		self._cam_x += (self._smooth_tx - self._cam_x) * pan_alpha
		self._cam_y += (self._smooth_ty - self._cam_y) * pan_alpha
		self._cur_win_w += (target_win_w - self._cur_win_w) * zoom_alpha
		self._cur_win_h += (target_win_h - self._cur_win_h) * zoom_alpha

		is_animating = (
			abs(self._smooth_tx - self._cam_x) > 0.4
			or abs(self._smooth_ty - self._cam_y) > 0.4
			or abs(target_win_w - self._cur_win_w) > 0.6
			or abs(target_win_h - self._cur_win_h) > 0.6
		)

		return CameraState(
			cam_x=self._cam_x,
			cam_y=self._cam_y,
			win_w=self._cur_win_w,
			win_h=self._cur_win_h,
			pred_x=pred_x,
			pred_y=pred_y,
			vx=vx,
			vy=vy,
			mode=mode,
			is_animating=is_animating,
		)
