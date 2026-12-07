"""Environment configuration, path sandboxing, rate limiting, and safe .env updates."""

from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(ENV_PATH, override=False)

SENSITIVE_PATTERNS = (
    ".env",
    ".git/config",
    ".git\\config",
    "id_rsa",
    "id_ed25519",
    "oauth_creds",
    "credentials",
)
SHELL_META_RE = re.compile(r"[;&|`$><\n\r]")

ALLOWED_CONFIG_KEYS = {
    "CLOUD_VLM_BASE_URL",
    "CLOUD_VLM_API_KEY",
    "CLOUD_VLM_MODEL",
    "N8N_WEBHOOK_URL",
    "N8N_WEBHOOK_HMAC_SECRET",
    "ABDM_CLIENT_ID",
    "ABDM_CLIENT_SECRET",
    "ABDM_BASE_URL",
    "HL7_MLLP_HOST",
    "HL7_MLLP_PORT",
}


class SecurityViolationError(PermissionError):
    """Raised when an operation violates workspace sandboxing or rate limits."""


class WorkspaceSandbox:
    """Restricts file reads and writes strictly inside the project root."""

    def __init__(self, root: Path | str = PROJECT_ROOT) -> None:
        self.root = Path(root).resolve()

    def resolve_safe_path(self, target: str | Path) -> Path:
        candidate = Path(target)
        if not candidate.is_absolute():
            candidate = self.root / candidate
        resolved = candidate.resolve()

        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise SecurityViolationError(
                f"Path '{target}' escapes allowed project directory."
            ) from exc

        normalized = str(resolved).lower()
        for pattern in SENSITIVE_PATTERNS:
            if normalized.endswith(pattern) or f"/{pattern}" in normalized or f"\\{pattern}" in normalized:
                if not normalized.endswith(".env.example"):
                    raise SecurityViolationError(f"Blocked access to sensitive path '{resolved.name}'.")
        return resolved


class SlidingWindowRateLimiter:
    """Thread-safe in-memory rate limiter for upload/agent endpoints."""

    def __init__(self, max_requests: int = 60, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str = "default") -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            cutoff = now - self.window_seconds
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                raise SecurityViolationError(
                    f"Rate limit exceeded ({self.max_requests} requests per {self.window_seconds:.0f}s)."
                )
            q.append(now)


@dataclass(frozen=True)
class AppConfig:
    """Runtime integration settings read dynamically from environment + .env."""

    app_name: str = "RenalCare OS — Critical Care & Longitudinal Renal Prototype"
    app_version: str = "0.2.0-prototype"
    data_mode: str = os.getenv("DATA_MODE", "SIMULATED_DEMO")
    cloud_vlm_base_url: str = os.getenv("CLOUD_VLM_BASE_URL", "").strip()
    cloud_vlm_api_key: str = os.getenv("CLOUD_VLM_API_KEY", "").strip()
    cloud_vlm_model: str = os.getenv("CLOUD_VLM_MODEL", "Qwen/Qwen3-VL-8B-Instruct").strip()
    n8n_webhook_url: str = os.getenv("N8N_WEBHOOK_URL", "").strip()
    n8n_hmac_secret: str = os.getenv("N8N_WEBHOOK_HMAC_SECRET", "").strip()
    abdm_client_id: str = os.getenv("ABDM_CLIENT_ID", "").strip()
    abdm_client_secret: str = os.getenv("ABDM_CLIENT_SECRET", "").strip()
    abdm_base_url: str = os.getenv("ABDM_BASE_URL", "").strip()
    hl7_mllp_host: str = os.getenv("HL7_MLLP_HOST", "127.0.0.1").strip()
    hl7_mllp_port: int = int(os.getenv("HL7_MLLP_PORT", "2575") or "2575")
    allow_shell_tool: bool = os.getenv("ALLOW_SHELL_TOOL", "false").lower() == "true"

    @classmethod
    def load(cls) -> "AppConfig":
        """Reload configuration live from .env and process environment."""
        load_dotenv(ENV_PATH, override=False)
        return cls(
            data_mode=os.getenv("DATA_MODE", "SIMULATED_DEMO"),
            cloud_vlm_base_url=os.getenv("CLOUD_VLM_BASE_URL", "").strip(),
            cloud_vlm_api_key=os.getenv("CLOUD_VLM_API_KEY", "").strip(),
            cloud_vlm_model=os.getenv("CLOUD_VLM_MODEL", "Qwen/Qwen3-VL-8B-Instruct").strip(),
            n8n_webhook_url=os.getenv("N8N_WEBHOOK_URL", "").strip(),
            n8n_hmac_secret=os.getenv("N8N_WEBHOOK_HMAC_SECRET", "").strip(),
            abdm_client_id=os.getenv("ABDM_CLIENT_ID", "").strip(),
            abdm_client_secret=os.getenv("ABDM_CLIENT_SECRET", "").strip(),
            abdm_base_url=os.getenv("ABDM_BASE_URL", "").strip(),
            hl7_mllp_host=os.getenv("HL7_MLLP_HOST", "127.0.0.1").strip() or "127.0.0.1",
            hl7_mllp_port=int(os.getenv("HL7_MLLP_PORT", "2575") or "2575"),
            allow_shell_tool=os.getenv("ALLOW_SHELL_TOOL", "false").lower() == "true",
        )

    @property
    def is_cloud_vlm_configured(self) -> bool:
        return bool(self.cloud_vlm_base_url)

    @property
    def is_n8n_configured(self) -> bool:
        return bool(self.n8n_webhook_url)

    @property
    def is_abdm_configured(self) -> bool:
        return bool(self.abdm_client_id and self.abdm_base_url)


def save_env_settings(updates: dict[str, str]) -> list[str]:
    """Persist approved integration keys to gitignored .env and refresh os.environ."""
    existing: dict[str, str] = {}
    if ENV_PATH.exists():
        for k, v in dotenv_values(ENV_PATH).items():
            if k and v is not None:
                existing[k] = v

    applied_keys: list[str] = []
    for k, val in updates.items():
        if k not in ALLOWED_CONFIG_KEYS:
            raise ValueError(f"Unsupported configuration key '{k}'.")
        clean_val = str(val or "").replace("\x00", "").replace("\n", "").replace("\r", "").strip()
        if clean_val:
            existing[k] = clean_val
            os.environ[k] = clean_val
        else:
            existing.pop(k, None)
            os.environ.pop(k, None)
        applied_keys.append(k)

    lines = [
        "# Local integration configuration (gitignored, excluded from backups)",
        f"DATA_MODE={existing.get('DATA_MODE', 'SIMULATED_DEMO')}",
        "ALLOW_SHELL_TOOL=false",
    ]
    for k in sorted(ALLOWED_CONFIG_KEYS):
        if existing.get(k):
            lines.append(f"{k}={existing[k]}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return applied_keys


def validate_text_input(text: str, max_chars: int = 16000) -> str:
    """Strip null bytes and enforce text bounds without altering medical meaning."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Input text must be non-empty.")
    if len(text) > max_chars:
        raise ValueError(f"Input exceeds max length ({len(text)} > {max_chars} chars).")
    return text.replace("\x00", "").strip()
