#!/usr/bin/env python3
"""Refresh upstream pins from GitHub.

Usage:
    python scripts/pin_backends.py                 # print current pins + live snapshot
    python scripts/pin_backends.py --write         # rewrite `commit:` pins in configs/backends.yaml
    python scripts/pin_backends.py --write --check # exit 1 if any pin changed (CI drift check)
    python scripts/pin_backends.py --offline       # validate file structure only

Uses GITHUB_TOKEN when present. Writes docs/upstream_snapshot.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "backends.yaml"
SNAPSHOT = ROOT / "docs" / "upstream_snapshot.json"


def _get(url: str) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "forge3d-pin-backends",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def load_blocks() -> list[dict]:
    text = CONFIG.read_text(encoding="utf-8")
    lines = text.splitlines()
    blocks: list[dict] = []
    current: dict | None = None
    in_backends = False
    for index, line in enumerate(lines):
        if re.match(r"^backends:\s*$", line):
            in_backends = True
            continue
        if not in_backends:
            continue
        match = re.match(r"^  ([a-zA-Z0-9_]+):\s*$", line)
        if match:
            current = {"id": match.group(1), "line": index, "upstream": None, "commit": None}
            blocks.append(current)
            continue
        if current is not None:
            up = re.match(r'^\s+upstream:\s*"?([^"#]+?)"?\s*$', line)
            if up and up.group(1).strip() not in {"null", "~"}:
                current["upstream"] = up.group(1).strip()
            com = re.match(r'^\s+commit:\s*"?([0-9a-f]{7,40})"?\s*$', line)
            if com:
                current["commit"] = com.group(1)
                current["commit_line"] = index
    return blocks


def fetch_live(upstream: str) -> dict:
    repo = _get(f"https://api.github.com/repos/{upstream}")
    branch = repo.get("default_branch") or "main"
    commit = _get(f"https://api.github.com/repos/{upstream}/commits/{branch}")
    license_info = repo.get("license") or {}
    return {
        "upstream": upstream,
        "stars": repo.get("stargazers_count"),
        "default_branch": branch,
        "head_commit": (commit.get("sha") or ""),
        "head_date": ((commit.get("commit") or {}).get("committer") or {}).get("date"),
        "spdx": license_info.get("spdx_id"),
        "archived": repo.get("archived", False),
        "pushed_at": repo.get("pushed_at"),
    }


def rewrite_pins(updates: dict[str, str]) -> bool:
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    changed = False
    for block in load_blocks():
        new = updates.get(block["id"])
        if not new or not block.get("commit_line"):
            continue
        idx = block["commit_line"]
        old_line = lines[idx]
        new_line = re.sub(r'commit:\s*"[0-9a-f]+"', f'commit: "{new}"', old_line)
        if new_line != old_line:
            lines[idx] = new_line
            changed = True
    if changed:
        CONFIG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true", help="rewrite pinned commits to live HEAD")
    parser.add_argument("--check", action="store_true", help="exit 1 when pins differ from live HEAD")
    parser.add_argument("--offline", action="store_true", help="only validate config structure")
    parser.add_argument("--sleep", type=float, default=0.4, help="delay between GitHub calls (unauthenticated rate limit)")
    args = parser.parse_args()

    blocks = load_blocks()
    if not blocks:
        print("No backends found in configs/backends.yaml", file=sys.stderr)
        return 2
    if args.offline:
        pinned = [b for b in blocks if b["upstream"] and b["commit"]]
        missing = [b["id"] for b in blocks if b["upstream"] and not b["commit"]]
        print(f"{len(blocks)} backends, {len(pinned)} pinned with upstream commit, {len(missing)} missing pins: {missing}")
        return 0

    snapshot: dict[str, dict] = {}
    drift = False
    for block in blocks:
        upstream = block["upstream"]
        if not upstream:
            snapshot[block["id"]] = {"upstream": None, "commit": block["commit"]}
            continue
        try:
            live = fetch_live(upstream)
        except urllib.error.HTTPError as exc:
            print(f"! {block['id']}: GitHub API {exc.code} for {upstream}")
            snapshot[block["id"]] = {"upstream": upstream, "error": str(exc)}
            continue
        except Exception as exc:  # network failure
            print(f"! {block['id']}: {type(exc).__name__}: {exc}")
            snapshot[block["id"]] = {"upstream": upstream, "error": str(exc)}
            continue
        live["pinned_commit"] = block["commit"]
        live["pin_current"] = (block["commit"] or "").startswith(live["head_commit"][: len(block["commit"] or "x")]) or block["commit"] == live["head_commit"]
        snapshot[block["id"]] = live
        marker = "ok" if live["pin_current"] else "DRIFT"
        if not live["pin_current"]:
            drift = True
        print(
            f"{block['id']:<18} {marker:<5} pinned={str(block['commit'])[:7]:<8} head={live['head_commit'][:7]} "
            f"stars={live['stars']} spdx={live['spdx']} archived={live['archived']}"
        )
        if args.write and not live["pin_current"]:
            rewrite_pins({block["id"]: live["head_commit"]})
        time.sleep(max(0.0, args.sleep))

    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT.write_text(
        json.dumps({"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "backends": snapshot}, indent=2),
        encoding="utf-8",
    )
    print(f"snapshot written to {SNAPSHOT.relative_to(ROOT)}")
    if args.check and drift:
        print("pins drifted from upstream HEAD; run with --write to update", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
