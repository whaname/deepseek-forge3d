"""Small file-backed cache for plans and structured LLM answers.

Plans are pure functions of (intent, constraints, registry version). Caching
them is the cheapest way to stop the model from re-thinking the same request.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class JsonCache:
    def __init__(self, root: Path, ttl_s: int = 86400, enabled: bool = True) -> None:
        self.root = Path(root)
        self.ttl_s = ttl_s
        self.enabled = enabled
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(*parts: Any) -> str:
        payload = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if time.time() - float(payload.get("_cached_at", 0)) > self.ttl_s:
            path.unlink(missing_ok=True)
            return None
        value = payload.get("value")
        return value if isinstance(value, dict) else None

    def set(self, key: str, value: dict[str, Any]) -> None:
        if not self.enabled:
            return
        payload = {"_cached_at": time.time(), "value": value}
        self._path(key).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def clear(self) -> int:
        count = 0
        for path in self.root.glob("*.json"):
            path.unlink(missing_ok=True)
            count += 1
        return count
