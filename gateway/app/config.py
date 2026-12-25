import json
import os
from pathlib import Path
from typing import List, Optional
from dotenv import load_dotenv

load_dotenv()


def _load_version_metadata(base_file: Optional[Path] = None) -> dict:
    """Reads version.json from Docker (/app/version.json) or local repo root."""
    resolved = (base_file or Path(__file__)).resolve()
    candidates = [
        resolved.parents[1] / "version.json",  # Docker: /app/app/config.py -> /app/version.json
        resolved.parents[2] / "version.json",  # Local:  gateway/app/config.py -> version.json
    ]
    for version_file in candidates:
        try:
            if version_file.exists():
                return json.loads(version_file.read_text(encoding="utf-8"))
        except Exception:
            continue
    return {}


_VERSION_META = _load_version_metadata()


class Settings:
    # Application & Environment Metadata
    APP_VERSION: str = os.getenv("APP_VERSION") or _VERSION_META.get("version", "v0.0.0")
    APP_BUILD: str = os.getenv("APP_BUILD") or _VERSION_META.get("build", "unknown")
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "production")

    # Security & Passcode / Session Auth (fail-closed: no hardcoded demo defaults)
    APP_PASSCODE: str = os.getenv("APP_PASSCODE", "")
    SESSION_EXPIRY_HOURS: int = int(os.getenv("SESSION_EXPIRY_HOURS", "6"))
    SESSION_SECRET_KEY: str = os.getenv("SESSION_SECRET_KEY", os.getenv("APP_PASSCODE", ""))
    
    # Gemini AI Configuration
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    DEFAULT_GEMINI_MODEL: str = os.getenv("DEFAULT_GEMINI_MODEL", "gemini-3.5-flash-lite")
    
    TIER1_FAST_WORKER_MODEL: str = os.getenv("TIER1_FAST_WORKER_MODEL", "gemini-3.5-flash-lite")
    TIER2_STRATEGIC_MODEL: str = os.getenv("TIER2_STRATEGIC_MODEL", "gemini-3.7-flash")
    TIER2_FALLBACK_MODEL: str = os.getenv("TIER2_FALLBACK_MODEL", "gemini-3.6-flash")
    
    # Model Candidate Hierarchy & Available Models
    AVAILABLE_MODELS: List[dict] = [
        {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash-Lite", "badge": "FAST (Default)"},
        {"id": "gemini-3.7-flash", "name": "Gemini 3.7 Flash", "badge": "STRATEGIC (CoT)"},
        {"id": "gemini-3.6-flash", "name": "Gemini 3.6 Flash", "badge": "LOW LATENCY"},
        {"id": "gemini-flash-latest", "name": "Gemini Flash Latest", "badge": "FALLBACK"}
    ]
    
    # Options Microstructure Engine Configuration (Consolidated In-Process)
    GEXDEX_API_URL: str = os.getenv("GEXDEX_API_URL", "http://localhost:8000")
    GEXDEX_API_KEY: str = os.getenv("GEXDEX_API_KEY", "")

    # IBKR Gateway Socket Configuration (Live + Frozen Options Chain)
    IBKR_GATEWAY_HOST: str = os.getenv("IBKR_GATEWAY_HOST", "")
    IBKR_GATEWAY_PORT: int = int(os.getenv("IBKR_GATEWAY_PORT", "4001"))
    IBKR_CLIENT_ID: int = int(os.getenv("IBKR_CLIENT_ID", "42"))
    IBKR_CONNECT_TIMEOUT: float = float(os.getenv("IBKR_CONNECT_TIMEOUT", "5.0"))
    
    # Public Cloudflare / Ingress Base URL (for client-accessible images)
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "")
    
    # Context & Memory
    MAX_SLIDING_WINDOW_MESSAGES: int = int(os.getenv("MAX_SLIDING_WINDOW_MESSAGES", "12"))
    
    # CORS (explicit whitelist; never combine "*" with allow_credentials=True)
    ALLOWED_ORIGINS: List[str] = [
        origin.strip()
        for origin in os.getenv(
            "ALLOWED_ORIGINS",
            "http://localhost:8095,http://localhost:8096,http://127.0.0.1:8095,http://127.0.0.1:8096",
        ).split(",")
        if origin.strip()
    ]

    def validate_required_settings(self) -> None:
        """Fail fast on startup if security-critical settings are missing or unsafe."""
        if "*" in self.ALLOWED_ORIGINS:
            raise RuntimeError("ALLOWED_ORIGINS must not contain '*' when allow_credentials=True.")
        if self.ENVIRONMENT.lower() == "test":
            return
        missing = []
        if not self.APP_PASSCODE or not self.APP_PASSCODE.strip():
            missing.append("APP_PASSCODE")
        if not self.SESSION_SECRET_KEY or not self.SESSION_SECRET_KEY.strip():
            missing.append("SESSION_SECRET_KEY")
        if missing:
            raise RuntimeError(
                f"Missing required security environment variables: {', '.join(missing)}"
            )

settings = Settings()
