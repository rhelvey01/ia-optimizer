import json
import os
from pathlib import Path
from typing import Any, Optional


def _coerce_value(value: str) -> Any:
    if value is None:
        return None

    raw = value.strip()
    if raw == "":
        return ""

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    if raw.lower() in {"true", "false"}:
        return raw.lower() == "true"

    try:
        return int(raw)
    except ValueError:
        pass

    try:
        return float(raw)
    except ValueError:
        return raw


def _resolve_settings_file(path: Optional[str] = None) -> Optional[Path]:
    if path:
        return Path(path).expanduser().resolve()

    override = os.getenv("UX_AGENT_SETTINGS_FILE")
    if override:
        return Path(override).expanduser().resolve()

    default_path = Path(__file__).resolve().parent / "settings.json"
    if default_path.exists():
        return default_path

    return None


def load_settings(path: Optional[str] = None) -> dict[str, Any]:
    settings_path = _resolve_settings_file(path)
    if settings_path is None or not settings_path.exists():
        return {}

    try:
        with settings_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (json.JSONDecodeError, OSError):
        return {}

    if isinstance(data, dict):
        return data

    return {}


def get_setting(key: str, default: Any = None, env_var: Optional[str] = None, path: Optional[str] = None) -> Any:
    if env_var:
        env_value = os.getenv(env_var)
        if env_value is not None and env_value != "":
            return _coerce_value(env_value)

    settings = load_settings(path=path)
    current: Any = settings
    for part in key.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default

    return current if current is not None else default
