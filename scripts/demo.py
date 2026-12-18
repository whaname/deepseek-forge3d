#!/usr/bin/env python3
"""Run the five reference pipelines end-to-end on CPU with the mock backend.

    PYTHONPATH=src python scripts/demo.py [--out runs/demo]

No GPU, no API key. Prints each run's status, QA score and output paths.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from forge3d.config import Settings  # noqa: E402
from forge3d.executor import Executor  # noqa: E402
from forge3d.planner import Planner  # noqa: E402
from forge3d.reasoning.policy import ReasoningPolicy  # noqa: E402
from forge3d.registry import Registry  # noqa: E402
from forge3d.router import IntentRouter  # noqa: E402

DEMOS = [
    ("硬表面/CAD", "做一个80x40x6mm的铝合金支架，带四个安装孔，公差0.1mm"),
    ("人脸", "做一个有表情的数字人头像，ARKit 52 blendshapes"),
    ("人体", "帮我生成一个全身人物模型，站立姿势，需要绑定骨骼"),
    ("通用物体", "做一个陶瓷杯子玩具"),
    ("场景", "帮我搭建一个客厅场景，包含沙发和茶几"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "runs" / "demo"), help="runs directory")
    args = parser.parse_args()
    settings = Settings.load(ROOT)
    registry = Registry.load(settings)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    for label, prompt in DEMOS:
        policy = ReasoningPolicy.from_config(registry.deepseek)
        intent = IntentRouter().route(prompt, policy=policy, allow_llm=False)
        job = Planner(registry).plan(intent, policy)
        executor = Executor(registry, settings, allow_llm=False, runs_dir=out)
        result = executor.run(job)
        score = f"{result.report.score:.3f}" if result.report else "n/a"
        print(f"[{label}] {result.status} · QA {score} · {result.run_dir}")
        print(f"    scene: {result.scene_dir}")
        print(f"    glb:   {result.mesh_path}")
        failed += 0 if result.ok else 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
