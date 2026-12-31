#!/usr/bin/env python3
"""Optional Claude Code Stop hook for Shiki.

Runs fast `git diff --check` and `git diff --cached --check` when inside a Git
worktree and blocks stopping once if whitespace or conflict-marker errors exist.
Honors `stop_hook_active` to avoid infinite stop-hook loops.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

MAX_DETAILS_CHARS = 800


def _run_git(cwd: str, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except (FileNotFoundError, OSError):
        return None


def run_stop_check(payload: dict) -> dict | None:
    if payload.get("stop_hook_active"):
        return None

    cwd = payload.get("cwd") or os.getcwd()
    if not isinstance(cwd, str) or not Path(cwd).is_dir():
        return None

    inside = _run_git(cwd, "rev-parse", "--is-inside-work-tree")
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        return None

    issues: list[str] = []
    for args in (("diff", "--check"), ("diff", "--cached", "--check")):
        proc = _run_git(cwd, *args)
        if proc is None:
            return None
        if proc.returncode != 0:
            text = (proc.stdout or proc.stderr or "").strip()
            label = f"git {' '.join(args)}"
            issues.append(f"{label}:\n{text}" if text else f"{label} exited {proc.returncode}")

    if not issues:
        return None

    details = "\n".join(issues)
    if len(details) > MAX_DETAILS_CHARS:
        details = details[:MAX_DETAILS_CHARS] + "\n... (truncated)"
    return {
        "decision": "block",
        "reason": f"git diff --check found whitespace or conflict-marker issues. Fix them before stopping:\n{details}",
    }


def main() -> int:
    raw = sys.stdin.read()
    payload: dict = {}
    if raw.strip():
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(f"shiki stop_check warning: invalid JSON input ({exc})", file=sys.stderr)
            return 0
        if not isinstance(parsed, dict):
            print("shiki stop_check warning: expected JSON object input", file=sys.stderr)
            return 0
        payload = parsed

    result = run_stop_check(payload)
    if result is not None:
        print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
