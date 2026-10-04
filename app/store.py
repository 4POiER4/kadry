"""Два независимых отчёта: опубликованный сотрудникам и внутренний для кадров."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data"))
_FILES = {
    "public": DATA_DIR / "latest.json",
    "private": DATA_DIR / "private_latest.json",
}
_lock = threading.Lock()
_latest: dict[str, dict[str, Any] | None] = {scope: None for scope in _FILES}


def _load() -> None:
    for scope, path in _FILES.items():
        try:
            if path.exists():
                _latest[scope] = json.loads(path.read_text("utf-8"))
        except Exception:
            _latest[scope] = None


def get_latest() -> dict[str, Any] | None:
    return _latest["public"]


def get_private_latest() -> dict[str, Any] | None:
    return _latest["private"]


def _set(scope: str, payload: dict[str, Any]) -> None:
    with _lock:
        _latest[scope] = payload
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            path = _FILES[scope]
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
            tmp.replace(path)
        except Exception:
            pass


def set_latest(payload: dict[str, Any]) -> None:
    _set("public", payload)


def set_private_latest(payload: dict[str, Any]) -> None:
    _set("private", payload)


def _clear(scope: str) -> None:
    with _lock:
        _latest[scope] = None
        try:
            _FILES[scope].unlink(missing_ok=True)
        except Exception:
            pass


def clear() -> None:
    _clear("public")


def clear_private() -> None:
    _clear("private")


_load()
