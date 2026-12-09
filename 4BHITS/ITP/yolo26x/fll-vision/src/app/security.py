from collections import defaultdict, deque
import hashlib
import hmac
import logging
import os
import secrets
import socket
import threading
import time
from typing import Dict, List, Optional

from fastapi import Depends, HTTPException, Request, Response, status

logger = logging.getLogger("fll-vision.security")

SESSION_COOKIE_NAME = "fll_session"
PBKDF2_ITERATIONS = 260_000
MAX_LOGIN_ATTEMPTS = 5
RATE_LIMIT_WINDOW_SEC = 300.0
DEFAULT_SESSION_TTL_HOURS = 12.0


def hash_password_pbkdf2(password: str, salt: Optional[str] = None, iterations: int = PBKDF2_ITERATIONS) -> str:
	"""Create a salted PBKDF2-HMAC-SHA256 password hash string."""
	actual_salt = salt or secrets.token_hex(16)
	dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), actual_salt.encode("utf-8"), iterations)
	return f"pbkdf2_sha256${iterations}${actual_salt}${dk.hex()}"


def verify_password_pbkdf2(password: str, encoded_hash: str) -> bool:
	"""Constant-time verification against a pbkdf2_sha256$iters$salt$hex hash."""
	try:
		algo, iter_str, salt, expected_hex = encoded_hash.split("$", 3)
		if algo != "pbkdf2_sha256":
			return False
		iterations = int(iter_str)
		dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
		return hmac.compare_digest(dk.hex(), expected_hex)
	except Exception:
		return False


class PasswordAuthManager:
	"""Manages Control Studio password verification from .env or generated startup secret."""

	def __init__(self):
		self._encoded_hash: str = ""
		self.generated_password: Optional[str] = None
		self.reload_from_env()

	def reload_from_env(self) -> None:
		env_hash = os.environ.get("CONTROL_PASSWORD_HASH", "").strip()
		env_plain = os.environ.get("CONTROL_PASSWORD", "").strip()

		if env_hash and env_hash.startswith("pbkdf2_sha256$"):
			self._encoded_hash = env_hash
			self.generated_password = None
		elif env_plain:
			self._encoded_hash = hash_password_pbkdf2(env_plain)
			self.generated_password = None
		else:
			generated = secrets.token_urlsafe(12)
			self._encoded_hash = hash_password_pbkdf2(generated)
			self.generated_password = generated
			print(
				"\n" + "=" * 68 + "\n"
				"  [SECURITY] CONTROL_PASSWORD is not set in .env.\n"
				f"  [SECURITY] Temporary Control Studio password: {generated}\n"
				"  [SECURITY] Set CONTROL_PASSWORD in .env to keep a fixed password.\n"
				+ "=" * 68,
				flush=True,
			)
			logger.warning("CONTROL_PASSWORD not configured; generated temporary startup password.")

	def verify(self, password: str) -> bool:
		if not isinstance(password, str) or not password:
			return False
		return verify_password_pbkdf2(password, self._encoded_hash)


class LoginRateLimiter:
	"""Sliding-window per-IP rate limiter for login attempts."""

	def __init__(self, max_attempts: int = MAX_LOGIN_ATTEMPTS, window_sec: float = RATE_LIMIT_WINDOW_SEC):
		self.max_attempts = max_attempts
		self.window_sec = window_sec
		self._attempts: Dict[str, deque] = defaultdict(deque)
		self._lock = threading.Lock()

	def _prune(self, dq: deque, now: float) -> None:
		cutoff = now - self.window_sec
		while dq and dq[0] < cutoff:
			dq.popleft()

	def check(self, client_ip: str) -> Optional[int]:
		"""Returns retry-after seconds if blocked, else None."""
		now = time.monotonic()
		with self._lock:
			dq = self._attempts[client_ip]
			self._prune(dq, now)
			if len(dq) >= self.max_attempts:
				retry_after = max(1, int(round(self.window_sec - (now - dq[0]))))
				return retry_after
		return None

	def record_failure(self, client_ip: str) -> None:
		now = time.monotonic()
		with self._lock:
			dq = self._attempts[client_ip]
			self._prune(dq, now)
			dq.append(now)

	def reset(self, client_ip: str) -> None:
		with self._lock:
			self._attempts.pop(client_ip, None)


class SessionManager:
	"""HMAC-signed server-side session store with CSRF tokens and revocation."""

	def __init__(self):
		raw_secret = os.environ.get("SESSION_SECRET", "").strip()
		self._secret = raw_secret.encode("utf-8") if raw_secret else secrets.token_bytes(32)
		try:
			ttl_hours = float(os.environ.get("SESSION_TTL_HOURS", str(DEFAULT_SESSION_TTL_HOURS)))
		except ValueError:
			ttl_hours = DEFAULT_SESSION_TTL_HOURS
		self.ttl_seconds = max(300, int(ttl_hours * 3600))
		self._sessions: Dict[str, dict] = {}
		self._lock = threading.Lock()

	def _sign(self, sid: str) -> str:
		return hmac.new(self._secret, sid.encode("utf-8"), hashlib.sha256).hexdigest()

	def create_session(self) -> tuple[str, str]:
		"""Creates a new session and returns (signed_cookie_value, csrf_token)."""
		sid = secrets.token_urlsafe(24)
		csrf_token = secrets.token_urlsafe(24)
		expires_at = time.time() + self.ttl_seconds
		with self._lock:
			self._cleanup_locked()
			self._sessions[sid] = {
				"csrf_token": csrf_token,
				"expires_at": expires_at,
			}
		return f"{sid}.{self._sign(sid)}", csrf_token

	def _cleanup_locked(self) -> None:
		now = time.time()
		expired = [k for k, v in self._sessions.items() if v["expires_at"] <= now]
		for k in expired:
			self._sessions.pop(k, None)

	def validate_cookie(self, cookie_val: Optional[str]) -> Optional[dict]:
		if not cookie_val or "." not in cookie_val:
			return None
		sid, sig = cookie_val.rsplit(".", 1)
		expected_sig = self._sign(sid)
		if not hmac.compare_digest(sig, expected_sig):
			return None
		with self._lock:
			session = self._sessions.get(sid)
			if not session:
				return None
			if session["expires_at"] <= time.time():
				self._sessions.pop(sid, None)
				return None
			return {"sid": sid, "csrf_token": session["csrf_token"], "expires_at": session["expires_at"]}

	def revoke_cookie(self, cookie_val: Optional[str]) -> None:
		if not cookie_val or "." not in cookie_val:
			return
		sid, sig = cookie_val.rsplit(".", 1)
		if hmac.compare_digest(sig, self._sign(sid)):
			with self._lock:
				self._sessions.pop(sid, None)


def get_client_ip(request: Request) -> str:
	forwarded = request.headers.get("x-forwarded-for")
	if forwarded:
		return forwarded.split(",")[0].strip()
	if request.client and request.client.host:
		return request.client.host
	return "unknown"


def _detect_lan_ip() -> Optional[str]:
	try:
		with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
			s.connect(("8.8.8.8", 80))
			return s.getsockname()[0]
	except Exception:
		return None


def get_allowed_origins() -> List[str]:
	"""Returns an explicit CORS origin allowlist (never wildcard '*')."""
	frontend_port = os.environ.get("FRONTEND_PORT", "3000").strip() or "3000"
	backend_port = os.environ.get("BACKEND_PORT", "8002").strip() or "8002"
	origins = {
		f"http://localhost:{frontend_port}",
		f"http://127.0.0.1:{frontend_port}",
		f"http://localhost:{backend_port}",
		f"http://127.0.0.1:{backend_port}",
	}
	lan_ip = _detect_lan_ip()
	if lan_ip:
		origins.add(f"http://{lan_ip}:{frontend_port}")
		origins.add(f"http://{lan_ip}:{backend_port}")

	host_ip = os.environ.get("HOST_IP", "").strip()
	if host_ip:
		origins.add(f"http://{host_ip}:{frontend_port}")
		origins.add(f"http://{host_ip}:{backend_port}")

	extra = os.environ.get("ALLOWED_ORIGINS", "")
	for item in extra.split(","):
		cleaned = item.strip().rstrip("/")
		if cleaned and cleaned != "*":
			origins.add(cleaned)
	return sorted(origins)


def is_cookie_secure(request: Request) -> bool:
	env_flag = os.environ.get("COOKIE_SECURE", "").strip().lower()
	if env_flag in ("1", "true", "yes"):
		return True
	proto = request.headers.get("x-forwarded-proto", request.url.scheme)
	return str(proto).lower() == "https"


def set_session_cookie(response: Response, cookie_val: str, request: Request, max_age: int) -> None:
	response.set_cookie(
		key=SESSION_COOKIE_NAME,
		value=cookie_val,
		max_age=max_age,
		httponly=True,
		samesite="lax",
		secure=is_cookie_secure(request),
		path="/",
	)


def clear_session_cookie(response: Response, request: Request) -> None:
	response.delete_cookie(
		key=SESSION_COOKIE_NAME,
		httponly=True,
		samesite="lax",
		secure=is_cookie_secure(request),
		path="/",
	)


auth_manager = PasswordAuthManager()
session_manager = SessionManager()
rate_limiter = LoginRateLimiter()


def require_auth(request: Request) -> dict:
	cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
	session = session_manager.validate_cookie(cookie_val)
	if session is None:
		raise HTTPException(
			status_code=status.HTTP_401_UNAUTHORIZED,
			detail="Authentication required",
		)
	return session


def require_auth_csrf(request: Request, session: dict = Depends(require_auth)) -> dict:
	csrf_header = request.headers.get("x-csrf-token", "")
	if not csrf_header or not hmac.compare_digest(csrf_header, session["csrf_token"]):
		raise HTTPException(
			status_code=status.HTTP_403_FORBIDDEN,
			detail="Invalid or missing CSRF token",
		)
	return session


async def security_headers_middleware(request: Request, call_next):
	response = await call_next(request)
	response.headers.setdefault(
		"Content-Security-Policy",
		"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
		"connect-src 'self' ws: wss:; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
	)
	response.headers.setdefault("X-Content-Type-Options", "nosniff")
	response.headers.setdefault("X-Frame-Options", "DENY")
	response.headers.setdefault("Referrer-Policy", "no-referrer")
	response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
	return response
