"""
2_train_model.py
----------------
Fine-tunes a YOLO26 object detection model on the single "robot" class using
`dataset_v2/data.yaml` (or `dataset/data.yaml` / `--data`).

Automatically adapts defaults to hardware VRAM:
- Local 8 GB GPUs (e.g. RTX 4060 Laptop): `yolo26n.pt`, `imgsz=640`, `batch=16`, `workers=4`
  (or `--preset local-8gb-s` for `yolo26s.pt @ 640`, `--preset local-8gb-m` for `yolo26m.pt @ 960`).
- High-VRAM GPUs (>16 GB, e.g. DGX Spark): `yolo26x.pt`, `imgsz=1280`, `batch=32`, `workers=8`.

After training, best weights are copied to `./best.pt` and `./models/best.pt`,
exported to `./best.onnx` and `./models/best.onnx`, and optionally exported to
TensorRT FP16 `.engine` if `tensorrt` is installed.

Usage:
    python 2_train_model.py --data dataset_v2/data.yaml --epochs 80
    python 2_train_model.py --preset dgx --data dataset_v2/data.yaml
"""

import argparse
import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Optional, Tuple
import torch
from ultralytics import YOLO

DEFAULT_DATA_YAML = "dataset_v2/data.yaml"
DEFAULT_EPOCHS = 80
DEFAULT_DEVICE = "auto"


def resolve_data_yaml(data_yaml: str) -> Path:
	"""Resolves `data.yaml` across explicit path, `dataset_v2/`, and `dataset/`."""
	cand = Path(data_yaml)
	if cand.is_file():
		return cand.resolve()
	for fallback in (Path("dataset_v2") / data_yaml, Path("dataset") / data_yaml, Path("dataset_v2/data.yaml"), Path("dataset/data.yaml")):
		if fallback.is_file():
			return fallback.resolve()
	raise FileNotFoundError(
		f"Dataset configuration file not found at '{cand.resolve()}'.\n"
		f"Run `python 1_extract_frames.py --video-dir videos --auto-label --dataset-dir dataset_v2` first."
	)


def resolve_training_device(device: str = DEFAULT_DEVICE) -> Tuple[str, float]:
	"""Validates or auto-detects acceleration device and returns `(device_str, vram_gb)`."""
	dev_lower = str(device).strip().lower()
	if dev_lower in ("auto", "default", ""):
		if torch.cuda.is_available():
			dev_lower = "cuda:0"
		elif hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
			dev_lower = "mps"
		else:
			dev_lower = "cpu"

	if dev_lower.startswith("cuda"):
		if not torch.cuda.is_available():
			print("[WARN] CUDA requested but not available in current PyTorch build. Falling back to CPU.")
			return "cpu", 0.0
		gpu_name = torch.cuda.get_device_name(0)
		vram_gb = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
		print(f"[GPU] Using {dev_lower} -> {gpu_name} ({vram_gb:.1f} GB VRAM, CUDA {torch.version.cuda})")
		return dev_lower, vram_gb
	elif dev_lower == "mps":
		if not (hasattr(torch.backends, "mps") and torch.backends.mps.is_available()):
			print("[WARN] Apple MPS requested but not available. Falling back to CPU.")
			return "cpu", 0.0
		print("[ACCEL] Using Apple Silicon Metal Performance Shaders (MPS).")
		return "mps", 0.0
	else:
		print("[INFO] Training on CPU (training may take longer without dedicated GPU acceleration).")
		return "cpu", 0.0


def resolve_preset_defaults(
	preset: str,
	resolved_device: str,
	vram_gb: float,
	model_arg: Optional[str],
	imgsz_arg: Optional[int],
	batch_arg: Optional[int],
	workers_arg: Optional[int],
) -> Tuple[str, int, int, int]:
	"""Resolves `(base_weights, imgsz, batch, workers)` from preset/VRAM and CLI overrides."""
	preset_norm = preset.strip().lower()
	if preset_norm == "auto":
		if resolved_device.startswith("cuda") and vram_gb >= 16.0:
			preset_norm = "dgx"
		elif resolved_device.startswith("cuda"):
			preset_norm = "local-8gb"
		else:
			preset_norm = "cpu"

	if preset_norm == "dgx":
		def_model, def_imgsz, def_batch, def_workers = "yolo26x.pt", 1280, 32, 8
	elif preset_norm == "local-8gb-m":
		def_model, def_imgsz, def_batch, def_workers = "yolo26m.pt", 960, 4, 4
	elif preset_norm == "local-8gb-s":
		def_model, def_imgsz, def_batch, def_workers = "yolo26s.pt", 640, 8, 4
	elif preset_norm == "local-8gb":
		def_model, def_imgsz, def_batch, def_workers = "yolo26n.pt", 640, 16, 4
	else:
		def_model, def_imgsz, def_batch, def_workers = "yolo26n.pt", 640, 8, 0

	return (
		model_arg if model_arg is not None else def_model,
		imgsz_arg if imgsz_arg is not None else def_imgsz,
		batch_arg if batch_arg is not None else def_batch,
		workers_arg if workers_arg is not None else def_workers,
	)


def export_onnx_model(
	weights_path: Path,
	imgsz: int = 640,
	copy_to_deploy: bool = True,
) -> Path:
	"""
	Exports trained `.pt` weights to ONNX `.onnx` (opset 17). When `copy_to_deploy`
	is True, copies it to `./best.onnx` and `./models/best.onnx`.
	"""
	weights_path = Path(weights_path).resolve()
	if not weights_path.is_file():
		raise FileNotFoundError(f"Cannot export ONNX model: weights not found at '{weights_path}'.")

	has_onnxslim = importlib.util.find_spec("onnxslim") is not None
	print(f"[INFO] Exporting ONNX model from {weights_path} (imgsz={imgsz}, simplify={has_onnxslim})...")
	model = YOLO(str(weights_path))
	exported = model.export(format="onnx", imgsz=imgsz, opset=17, simplify=has_onnxslim)
	exported_path = Path(exported).resolve() if exported else weights_path.with_suffix(".onnx")
	if not exported_path.is_file():
		candidate = weights_path.with_suffix(".onnx")
		if candidate.is_file():
			exported_path = candidate.resolve()
		else:
			raise FileNotFoundError(f"ONNX export finished, but model file was not found at '{exported_path}'.")

	print(f"[ONNX] Exported model: {exported_path}")
	if not copy_to_deploy:
		return exported_path

	root_onnx = Path("best.onnx").resolve()
	models_dir = Path("models")
	models_dir.mkdir(parents=True, exist_ok=True)
	models_onnx = (models_dir / "best.onnx").resolve()

	if exported_path != root_onnx:
		shutil.copy2(exported_path, root_onnx)
	if exported_path != models_onnx:
		shutil.copy2(exported_path, models_onnx)

	print(f"[ONNX] Copied to root: {root_onnx}")
	print(f"[ONNX] Copied to dir : {models_onnx}")
	return models_onnx


def export_tensorrt_engine(
	weights_path: Path,
	imgsz: int = 960,
	device: str = "cuda:0",
) -> Optional[Path]:
	"""
	Exports trained `.pt` weights to an FP16 TensorRT `.engine` when `tensorrt` is
	installed, and copies it to `./best.engine` and `./models/best.engine`.
	Returns None cleanly if `tensorrt` is not installed.
	"""
	if importlib.util.find_spec("tensorrt") is None:
		print("[INFO] TensorRT (`tensorrt`) is not installed; skipping `.engine` export (ONNX export remains ready).")
		return None

	weights_path = Path(weights_path).resolve()
	if not weights_path.is_file():
		raise FileNotFoundError(f"Cannot export TensorRT engine: weights not found at '{weights_path}'.")

	print(f"[INFO] Exporting TensorRT FP16 engine from {weights_path} (imgsz={imgsz}, device={device})...")
	model = YOLO(str(weights_path))
	exported = model.export(format="engine", half=True, imgsz=imgsz, device=device)
	exported_path = Path(exported).resolve() if exported else weights_path.with_suffix(".engine")
	if not exported_path.is_file():
		candidate = weights_path.with_suffix(".engine")
		if candidate.is_file():
			exported_path = candidate.resolve()
		else:
			raise FileNotFoundError(f"TensorRT export finished, but engine file was not found at '{exported_path}'.")

	root_engine = Path("best.engine").resolve()
	models_dir = Path("models")
	models_dir.mkdir(parents=True, exist_ok=True)
	models_engine = (models_dir / "best.engine").resolve()

	if exported_path != root_engine:
		shutil.copy2(exported_path, root_engine)
	if exported_path != models_engine:
		shutil.copy2(exported_path, models_engine)

	print(f"[ENGINE] Exported engine: {exported_path}")
	print(f"[ENGINE] Copied to root : {root_engine}")
	print(f"[ENGINE] Copied to dir  : {models_engine}")
	return root_engine


def train_robot_detector(
	data_yaml: str = DEFAULT_DATA_YAML,
	base_weights: Optional[str] = None,
	epochs: int = DEFAULT_EPOCHS,
	patience: int = 20,
	imgsz: Optional[int] = None,
	batch: Optional[int] = None,
	workers: Optional[int] = None,
	preset: str = "auto",
	device: str = DEFAULT_DEVICE,
	project: str = "runs/detect",
	name: Optional[str] = None,
	export_artifacts: bool = True,
	stage_only: bool = False,
) -> Path:
	"""
	Loads the selected YOLO26 base model and fine-tunes it with balanced color,
	rotation, scale, and mosaic augmentations so robots of any size, color, or
	shape are detected reliably with high confidence and real-time speed.
	"""
	data_path = resolve_data_yaml(data_yaml)
	resolved_device, vram_gb = resolve_training_device(device)
	resolved_model, resolved_imgsz, resolved_batch, resolved_workers = resolve_preset_defaults(
		preset=preset,
		resolved_device=resolved_device,
		vram_gb=vram_gb,
		model_arg=base_weights,
		imgsz_arg=imgsz,
		batch_arg=batch,
		workers_arg=workers,
	)
	run_name = name or f"fll_robot_{Path(resolved_model).stem}"

	print(
		f"[INFO] Training config: model={resolved_model}, imgsz={resolved_imgsz}, "
		f"batch={resolved_batch} (nbs=64), workers={resolved_workers}, epochs={epochs}, patience={patience}, data={data_path}"
	)
	model = YOLO(resolved_model)

	results = model.train(
		data=str(data_path),
		epochs=epochs,
		patience=patience,
		imgsz=resolved_imgsz,
		batch=resolved_batch,
		nbs=64,
		device=resolved_device,
		project=project,
		name=run_name,
		exist_ok=True,
		pretrained=True,
		single_cls=True,
		amp=resolved_device.startswith("cuda"),
		# Balanced overhead color, orientation, and scale invariance without underfitting
		mosaic=0.8,
		close_mosaic=15,
		hsv_h=0.15,
		hsv_s=0.5,
		hsv_v=0.4,
		degrees=180.0,
		scale=0.5,
		translate=0.1,
		fliplr=0.5,
		flipud=0.5,
		erasing=0.0,
		workers=resolved_workers,
		verbose=True,
	)

	save_dir = Path(getattr(results, "save_dir", Path(project) / run_name))
	best_weights = save_dir / "weights" / "best.pt"

	if not best_weights.is_file():
		raise FileNotFoundError(f"Training completed, but best.pt was not found at '{best_weights}'.")

	print(f"\n[SUCCESS] Training finished!")
	print(f"[WEIGHTS] Run weights   : {best_weights.resolve()}")

	if stage_only:
		target_weights = best_weights.resolve()
	else:
		root_best = Path("best.pt").resolve()
		models_dir = Path("models")
		models_dir.mkdir(parents=True, exist_ok=True)
		models_best = (models_dir / "best.pt").resolve()
		shutil.copy2(best_weights, root_best)
		shutil.copy2(best_weights, models_best)
		print(f"[WEIGHTS] Copied to root: {root_best}")
		print(f"[WEIGHTS] Copied to dir : {models_best}")
		target_weights = root_best

	if export_artifacts:
		try:
			export_onnx_model(target_weights, imgsz=resolved_imgsz, copy_to_deploy=not stage_only)
		except Exception as exc:
			print(f"[WARN] ONNX export skipped/failed ({exc}).")

		if not stage_only and resolved_device.startswith("cuda"):
			try:
				export_tensorrt_engine(target_weights, imgsz=resolved_imgsz, device=resolved_device)
			except Exception as exc:
				print(f"[WARN] TensorRT export skipped/failed ({exc}).")

	print("[NEXT STEP] Run live tracking with: python 3_live_tracking.py")
	return target_weights


def parse_args():
	parser = argparse.ArgumentParser(
		description="Fine-tune YOLO26 on the single 'robot' class with 8 GB local or DGX presets."
	)
	parser.add_argument(
		"--data",
		"-d",
		type=str,
		default=DEFAULT_DATA_YAML,
		help=f"Path to data.yaml (default: {DEFAULT_DATA_YAML})",
	)
	parser.add_argument(
		"--preset",
		type=str,
		default="auto",
		choices=("auto", "local-8gb", "local-8gb-s", "local-8gb-m", "dgx", "cpu"),
		help="Hardware preset: auto (VRAM-aware), local-8gb (yolo26n@640 b16), local-8gb-s (yolo26s@640 b8), local-8gb-m (yolo26m@960 b4), dgx (yolo26x@1280 b32)",
	)
	parser.add_argument(
		"--model",
		"-m",
		type=str,
		default=None,
		help="Override base YOLO weights (e.g., yolo26n.pt, yolo26s.pt, yolo26m.pt, yolo26x.pt)",
	)
	parser.add_argument(
		"--epochs",
		"-e",
		type=int,
		default=DEFAULT_EPOCHS,
		help=f"Number of training epochs (default: {DEFAULT_EPOCHS})",
	)
	parser.add_argument(
		"--patience",
		type=int,
		default=20,
		help="Early stopping patience in epochs (default: 20)",
	)
	parser.add_argument(
		"--imgsz",
		type=int,
		default=None,
		help="Override training image resolution (preset default: 640 local, 1280 dgx)",
	)
	parser.add_argument(
		"--batch",
		"-b",
		type=int,
		default=None,
		help="Override batch size (preset default: 16 local-8gb, 8 local-8gb-s, 4 local-8gb-m, 32 dgx)",
	)
	parser.add_argument(
		"--workers",
		type=int,
		default=None,
		help="Override DataLoader worker count",
	)
	parser.add_argument(
		"--device",
		type=str,
		default=DEFAULT_DEVICE,
		help=f"Acceleration device: 'auto' (CUDA -> MPS -> CPU), 'cuda:0', 'mps', or 'cpu' (default: {DEFAULT_DEVICE})",
	)
	parser.add_argument(
		"--stage-only",
		action="store_true",
		help="Keep trained weights & ONNX staged under runs/ without overwriting ./best.pt or ./models/",
	)
	parser.add_argument(
		"--no-export",
		action="store_true",
		help="Skip automatic ONNX / TensorRT export after training.",
	)
	parser.add_argument(
		"--export-only",
		type=str,
		default=None,
		help="Path to a .pt weights file to export to TensorRT FP16 without training.",
	)
	parser.add_argument(
		"--export-onnx",
		type=str,
		default=None,
		help="Path to a .pt weights file to export to lightweight ONNX (.onnx) without training.",
	)
	return parser.parse_args()


if __name__ == "__main__":
	args = parse_args()
	try:
		if args.export_onnx:
			export_onnx_model(Path(args.export_onnx), imgsz=args.imgsz or 640)
		elif args.export_only:
			resolved_device, _ = resolve_training_device(args.device)
			if not resolved_device.startswith("cuda"):
				raise RuntimeError(
					f"TensorRT export requires a CUDA GPU, but resolved device is '{resolved_device}'."
				)
			if export_tensorrt_engine(Path(args.export_only), imgsz=args.imgsz or 640, device=resolved_device) is None:
				sys.exit(1)
		else:
			train_robot_detector(
				data_yaml=args.data,
				base_weights=args.model,
				epochs=args.epochs,
				patience=args.patience,
				imgsz=args.imgsz,
				batch=args.batch,
				workers=args.workers,
				preset=args.preset,
				device=args.device,
				export_artifacts=not args.no_export,
				stage_only=args.stage_only,
			)
	except Exception as exc:
		print(f"[ERROR] {exc}", file=sys.stderr)
		sys.exit(1)
