import os
from typing import List
from dotenv import load_dotenv

load_dotenv()

class Settings:
    # Application & Environment Metadata
    APP_VERSION: str = os.getenv("APP_VERSION", "v1.3.1")
    APP_BUILD: str = os.getenv("APP_BUILD", "2026-12-04-03")
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "production")

    # Security & Passcode / Session Auth
    APP_PASSCODE: str = os.getenv("APP_PASSCODE", "RichQuantDemo")
    SESSION_EXPIRY_HOURS: int = int(os.getenv("SESSION_EXPIRY_HOURS", "6"))
    SESSION_SECRET_KEY: str = os.getenv("SESSION_SECRET_KEY", os.getenv("APP_PASSCODE", "RichQuantDemo"))
    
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
    GEXDEX_API_KEY: str = os.getenv("GEXDEX_API_KEY", "YOUR_SECRET_API_KEY_HERE")

    # IBKR Gateway Socket Configuration (Live + Frozen Options Chain)
    IBKR_GATEWAY_HOST: str = os.getenv("IBKR_GATEWAY_HOST", "192.168.1.68")
    IBKR_GATEWAY_PORT: int = int(os.getenv("IBKR_GATEWAY_PORT", "4001"))
    IBKR_CLIENT_ID: int = int(os.getenv("IBKR_CLIENT_ID", "42"))
    IBKR_CONNECT_TIMEOUT: float = float(os.getenv("IBKR_CONNECT_TIMEOUT", "5.0"))
    
    # Public Cloudflare / Ingress Base URL (for client-accessible images)
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "")
    
    # Context & Memory
    MAX_SLIDING_WINDOW_MESSAGES: int = int(os.getenv("MAX_SLIDING_WINDOW_MESSAGES", "12"))
    
    # CORS
    ALLOWED_ORIGINS: List[str] = ["*"]

settings = Settings()
