"""Safe bootstrap/preflight. This script never submits orders."""
import json
from samer.config import Settings
from samer.state_store import StateStore, StateError

def main() -> int:
    try:
        settings = Settings.from_env()
        state = StateStore(settings.state_path).load()
    except (ValueError, StateError, OSError) as exc:
        print(json.dumps({"status": "BLOCKED", "reason": str(exc)}))
        return 2
    checks = {"state_readable": True, "state_schema_version": state["schema_version"],
              "allowed_assets": state["universe"]["allowed_assets"],
              "credentials_present": settings.live_prerequisites_present(),
              "live_trading_enabled_by_env": settings.live_trading_enabled,
              "mode": settings.mode, "live_order_submission_implemented": False,
              "live_execution_permitted": False}
    print(json.dumps({"status": "SAFE_BOOTSTRAP", "checks": checks}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
