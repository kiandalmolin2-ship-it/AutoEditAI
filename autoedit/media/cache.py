"""Content-addressed analysis cache (JSON on disk)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

from ..config import data_dir


def file_key(path: str, extra: str = "") -> str:
    st = os.stat(path)
    h = hashlib.sha1(f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}|{extra}".encode()).hexdigest()
    return h[:20]


class Cache:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir() / "cache"
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, kind: str, key: str) -> Path:
        d = self.root / kind
        d.mkdir(exist_ok=True)
        return d / f"{key}.json"

    def get(self, kind: str, key: str) -> Any | None:
        p = self.path(kind, key)
        if p.exists():
            try:
                return json.loads(p.read_text("utf-8"))
            except (OSError, json.JSONDecodeError):
                p.unlink(missing_ok=True)
        return None

    def put(self, kind: str, key: str, value: Any) -> None:
        p = self.path(kind, key)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
        tmp.replace(p)

    def memo(self, kind: str, key: str, fn: Callable[[], Any]) -> Any:
        hit = self.get(kind, key)
        if hit is not None:
            return hit
        val = fn()
        self.put(kind, key, val)
        return val

    def clear(self) -> int:
        n = 0
        for p in self.root.rglob("*.json"):
            p.unlink()
            n += 1
        return n
