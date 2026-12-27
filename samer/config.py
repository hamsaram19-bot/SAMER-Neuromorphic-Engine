"""Validated environment configuration. Secrets are never logged or serialized."""
from dataclasses import dataclass
import os

ALLOWED_ASSETS = ("BTC", "ETH", "SOL", "XAU", "TRX")

@dataclass(frozen=True)
class Settings:
    state_path: str
    mode: str
    live_trading_enabled: bool
    api_key: str | None
    api_secret: str | None
    max_memory_mib: int

    @classmethod
    def from_env(cls) -> "Settings":
        mode = os.getenv("SAMER_MODE", "paper").strip().lower()
        if mode not in {"paper", "live"}:
            raise ValueError("SAMER_MODE must be 'paper' or 'live'")
        try:
            memory = int(os.getenv("SAMER_MAX_MEMORY_MIB", "500"))
        except ValueError as exc:
            raise ValueError("SAMER_MAX_MEMORY_MIB must be an integer") from exc
        if not 64 <= memory <= 500:
            raise ValueError("SAMER_MAX_MEMORY_MIB must be between 64 and 500")
        enabled = os.getenv("SAMER_LIVE_TRADING_ENABLED", "false").strip().lower() == "true"
        return cls(os.getenv("SAMER_STATE_PATH", "./state.json"), mode, enabled,
                   os.getenv("TOOBIT_API_KEY") or None, os.getenv("TOOBIT_API_SECRET") or None, memory)

    def live_prerequisites_present(self) -> bool:
        return bool(self.api_key and self.api_secret)
