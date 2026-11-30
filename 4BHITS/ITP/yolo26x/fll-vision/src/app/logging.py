import logging
import os
import sys


def setup_logging():
	"""
	Configures root logger for console output.
	Defaults to WARNING so only warnings and errors are printed unless LOG_LEVEL is overridden.
	"""
	level_name = os.environ.get("LOG_LEVEL", "WARNING").strip().upper()
	level = getattr(logging, level_name, logging.WARNING)

	logger = logging.getLogger()
	logger.setLevel(level)

	if logger.hasHandlers():
		logger.handlers.clear()

	ch = logging.StreamHandler(sys.stdout)
	ch.setLevel(level)

	formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
	ch.setFormatter(formatter)

	logger.addHandler(ch)

	for noisy in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "websockets"):
		logging.getLogger(noisy).setLevel(level)

	return logger
