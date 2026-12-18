#!/usr/bin/env python3
"""Check the configured DeepSeek models against the live API.

    python scripts/check_deepseek.py            # offline config validation
    DEEPSEEK_API_KEY=... python scripts/check_deepseek.py --live
    DEEPSEEK_API_KEY=... python scripts/check_deepseek.py --live --probe

--live compares configs/deepseek.yaml `models:` keys with GET /models and
warns about models that disappeared or were added. --probe sends two tiny
requests to verify thinking-off JSON mode and vision capability.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from forge3d.llm.deepseek import DeepSeekClient  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="query the DeepSeek API (needs DEEPSEEK_API_KEY)")
    parser.add_argument("--probe", action="store_true", help="send minimal JSON-mode / reasoning probes")
    parser.add_argument("--image", type=Path, help="optional image for a vision probe")
    args = parser.parse_args()

    config = yaml.safe_load((ROOT / "configs" / "deepseek.yaml").read_text(encoding="utf-8"))
    configured = list((config.get("models") or {}).keys())
    api = config.get("api") or {}
    print(f"configured models: {configured}")
    print(f"default: {api.get('default_model')}  fallback: {api.get('fallback_model')}")
    for name, meta in (config.get("models") or {}).items():
        print(
            f"  {name}: family={meta.get('family')} vision={meta.get('vision')} "
            f"context={meta.get('context_tokens')} max_output={meta.get('max_output_tokens')} "
            f"efforts={meta.get('efforts')}"
        )
    if not args.live:
        print("offline mode: set --live and DEEPSEEK_API_KEY to compare with the live API")
        return 0

    if not os.environ.get("DEEPSEEK_API_KEY"):
        print("DEEPSEEK_API_KEY is not set", file=sys.stderr)
        return 2
    client = DeepSeekClient.from_config(config)
    try:
        caps = client.capabilities()
    except Exception as exc:
        print(f"GET /models failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    live_ids = [item.get("id") for item in (caps.get("data") or [])]
    print(f"live models: {live_ids}")
    missing = [name for name in configured if name not in live_ids]
    extra = [name for name in live_ids if name not in configured]
    if missing:
        print(f"WARNING: configured models not returned by /models: {missing}")
    if extra:
        print(f"NOTE: new models on the API not yet configured: {extra}")
        print("      update configs/deepseek.yaml and re-run `forge3d models probe`")
    if args.probe:
        body = {
            "model": api.get("default_model", "deepseek-flash"),
            "messages": [{"role": "user", "content": 'Reply with JSON {"ok": true}'}],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 20,
        }
        import httpx

        response = httpx.post(
            f"{client.base_url}/chat/completions",
            headers=client._headers(),
            json=body,
            timeout=30.0,
        )
        print(f"thinking-off JSON probe: HTTP {response.status_code} {response.text[:200]}")
        if response.status_code >= 400:
            return 1
        if args.image:
            result = client.vision_json(
                args.image,
                prompt='Reply with JSON {"visible": true}',
                policy=__import__("forge3d.reasoning.policy", fromlist=["ReasoningPolicy"]).ReasoningPolicy.from_config(config),
            )
            print(f"vision probe: {json.dumps(result, ensure_ascii=False)[:200]}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
