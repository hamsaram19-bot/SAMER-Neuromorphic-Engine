"""Small, versioned, atomic JSON state persistence (standard library only)."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

STATE_VERSION = 1
_LOCK = threading.RLock()

def empty_state() -> dict[str, Any]:
    return {"schema_version": STATE_VERSION, "updated_at": None,
            "engine": {"status": "initialized", "kill_switch": True},
            "universe": {"allowed_assets": ["BTC", "ETH", "SOL", "XAU", "TRX"], "verified_contracts": []},
            "learning": {"weights": {}, "traces": {}, "updates": 0},
            "risk": {"daily_realized_pnl": 0.0, "drawdown_pct": 0.0, "aggregate_exposure": 0.0},
            "positions": {}, "orders": {}, "last_reconciliation": None}

class StateError(RuntimeError):
    pass

class StateStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> dict[str, Any]:
        with _LOCK:
            if not self.path.exists():
                state = empty_state()
                self.save(state)
                return state
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StateError("State file unreadable; new entries must remain disabled") from exc
            if not isinstance(data, dict) or data.get("schema_version") != STATE_VERSION:
                raise StateError("Unsupported or invalid state schema; migration required")
            required = {"engine", "universe", "learning", "risk", "positions", "orders"}
            if not required.issubset(data):
                raise StateError("State file is missing required sections")
            return data

    def save(self, state: dict[str, Any]) -> None:
        if state.get("schema_version") != STATE_VERSION:
            raise StateError("Refusing to save unsupported state schema")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        with _LOCK:
            fd, temp_name = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temp_name, self.path)
                try:
                    dir_fd = os.open(self.path.parent, os.O_RDONLY)
                    try: os.fsync(dir_fd)
                    finally: os.close(dir_fd)
                except OSError:
                    pass
            finally:
                if os.path.exists(temp_name): os.unlink(temp_name)
