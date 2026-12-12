import json
import re
from pathlib import Path
from typing import Any
from .config import settings

ROOT = Path(settings.data_dir).resolve()
USERS = ROOT / "users"


def ensure() -> None:
    USERS.mkdir(parents=True, exist_ok=True)


def safe(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", value)


def user_dir(user_id: str) -> Path:
    path = USERS / safe(user_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def read(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def users_file() -> Path:
    ensure()
    return ROOT / "users.json"


def agent_dir(user_id: str, agent_id: str) -> Path:
    path = user_dir(user_id) / "agents" / safe(agent_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_dir(user_id: str, session_id: str) -> Path:
    path = user_dir(user_id) / "sessions" / safe(session_id)
    path.mkdir(parents=True, exist_ok=True)
    return path
