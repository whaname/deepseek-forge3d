"""Configuration discovery.

Forge3D is deliberately file-first: a checkout, a config directory, and a runs
directory are enough. No database, no daemon, no hidden state.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    home: Path
    configs: Path
    runs: Path
    cache: Path

    @classmethod
    def load(cls, home: str | Path | None = None) -> "Settings":
        raw_home = home or os.environ.get("FORGE3D_HOME") or Path.cwd()
        root = Path(raw_home).expanduser().resolve()

        # Prefer a checkout's configs/ directory, fall back to packaged configs.
        candidate = root / "configs"
        if not candidate.is_dir():
            candidate = Path(__file__).resolve().parents[2] / "configs"
        if not candidate.is_dir():
            raise FileNotFoundError(
                "configs/ not found. Run Forge3D from the repository root or set FORGE3D_HOME."
            )

        runs = Path(os.environ.get("FORGE3D_RUNS", root / "runs")).expanduser()
        cache = Path(os.environ.get("FORGE3D_CACHE", root / "cache")).expanduser()
        return cls(home=root, configs=candidate.resolve(), runs=runs, cache=cache)

    def ensure_dirs(self) -> None:
        self.runs.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)

    def config(self, name: str) -> Path:
        return self.configs / name
