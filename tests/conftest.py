from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from forge3d.config import Settings  # noqa: E402
from forge3d.registry import Registry  # noqa: E402


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        home=ROOT,
        configs=ROOT / "configs",
        runs=tmp_path / "runs",
        cache=tmp_path / "cache",
    )


@pytest.fixture()
def registry(settings: Settings) -> Registry:
    return Registry.load(settings)
