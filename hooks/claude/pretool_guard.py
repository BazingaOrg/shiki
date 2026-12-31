#!/usr/bin/env python3
"""Optional Claude Code PreToolUse guardrail for Shiki.

Blocks common accidental force-pushes and edits to USER.md or secret/key files.
This is a local convenience guardrail, NOT an OS sandbox or access-control boundary.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

SEPARATOR_CHARS = frozenset("();|&\n")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
WRAPPER_VALUE_FLAGS = {
    "env": {"-u", "-C", "-S"},
    "sudo": {"-u", "-g", "-C", "-p", "-r", "-t", "-h", "-U"},
    "command": set(),
}
GIT_VALUE_FLAGS = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
}
PUSH_VALUE_FLAGS = {"-o", "--push-option", "--repo", "--exec", "--receive-pack"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ALLOWED_ENV_TEMPLATES = {".env.example", ".env.sample", ".env.template", ".env.dist"}
SECRET_EXTENSIONS = (".pem", ".key", ".p12", ".pfx")
SECRET_FILENAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "credentials.json"}


def _is_separator_token(tok: str) -> bool:
    # shlex with punctuation_chars merges adjacent runs such as `;\n`, `&&(` or `)\n`.
    return bool(tok) and all(ch in SEPARATOR_CHARS for ch in tok)


def _is_force_push_segment(tokens: list[str]) -> bool:
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        base = Path(tok).name
        if base in WRAPPER_VALUE_FLAGS:
            value_flags = WRAPPER_VALUE_FLAGS[base]
            idx += 1
            while idx < len(tokens):
                cur = tokens[idx]
                if cur == "--":
                    idx += 1
                    break
                if base == "command" and cur in {"-v", "-V"}:
                    return False
                if cur in value_flags:
                    idx += 2
                    continue
                if cur.startswith("-") or ENV_ASSIGN_RE.match(cur):
                    idx += 1
                    continue
                break
            continue
        break

    if idx >= len(tokens) or Path(tokens[idx]).name != "git":
        return False
    idx += 1

    # Skip git global flags before subcommand.
    while idx < len(tokens):
        cur = tokens[idx]
        if cur in GIT_VALUE_FLAGS:
            idx += 2
            continue
        if cur.startswith("--") and "=" in cur:
            idx += 1
            continue
        if cur.startswith("-") and cur != "--":
            idx += 1
            continue
        break

    if idx >= len(tokens) or tokens[idx] != "push":
        return False

    after_double_dash = False
    args = tokens[idx + 1 :]
    i = 0
    while i < len(args):
        arg = args[i]
        if not after_double_dash and arg == "--":
            after_double_dash = True
            i += 1
            continue
        if not after_double_dash:
            if arg in PUSH_VALUE_FLAGS:
                i += 2
                continue
            if arg.startswith("-o") and len(arg) > 2:
                i += 1
                continue
            if any(arg.startswith(flag + "=") for flag in ("--push-option", "--repo", "--exec", "--receive-pack")):
                i += 1
                continue
            if arg in {"--force", "--force-with-lease", "--force-if-includes"}:
                return True
            if arg.startswith("--force-with-lease="):
                return True
            if arg.startswith("-") and not arg.startswith("--") and "f" in arg[1:]:
                return True
        if arg.startswith("+"):
            return True
        i += 1
    return False


def _check_bash(command: str) -> str | None:
    if not command:
        return None
    normalized = command.replace("\r\n", "\n").replace("\r", "\n")
    lexer = shlex.shlex(normalized, posix=True, punctuation_chars="();<>|&;\n")
    lexer.whitespace_split = True
    # Keep newlines out of whitespace so multiline commands split into separate segments.
    lexer.whitespace = " \t"
    try:
        tokens = list(lexer)
    except ValueError:
        return None

    segment: list[str] = []
    for tok in tokens:
        if _is_separator_token(tok):
            if segment and _is_force_push_segment(segment):
                return "Blocked by shiki pretool_guard: force-push requires explicit user authorization."
            segment = []
        else:
            segment.append(tok)
    if segment and _is_force_push_segment(segment):
        return "Blocked by shiki pretool_guard: force-push requires explicit user authorization."
    return None


def _collect_paths(tool_input: dict) -> list[str]:
    paths: list[str] = []
    for key in ("file_path", "notebook_path", "path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            paths.append(value)
    edits = tool_input.get("edits")
    if isinstance(edits, list):
        for item in edits:
            if not isinstance(item, dict):
                continue
            for key in ("file_path", "path"):
                value = item.get(key)
                if isinstance(value, str) and value:
                    paths.append(value)
    return paths


def _check_edit_paths(tool_input: dict) -> str | None:
    for path in _collect_paths(tool_input):
        raw_name = Path(path).name
        name = raw_name.lower()
        if name == "user.md":
            return "Blocked by shiki pretool_guard: USER.md is user-owned and protected."
        if (
            name == ".env"
            or (name.startswith(".env.") and name not in ALLOWED_ENV_TEMPLATES)
            or name.endswith(SECRET_EXTENSIONS)
            or name in SECRET_FILENAMES
        ):
            return f"Blocked by shiki pretool_guard: refusing automated edit to secret/key file {raw_name}."
    return None


def evaluate(payload: dict) -> str | None:
    tool_name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    if tool_name == "Bash":
        command = tool_input.get("command")
        return _check_bash(command) if isinstance(command, str) else None
    if tool_name in EDIT_TOOLS:
        return _check_edit_paths(tool_input)
    return None


def main() -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"shiki pretool_guard warning: invalid JSON input ({exc})", file=sys.stderr)
        return 0
    if not isinstance(payload, dict):
        print("shiki pretool_guard warning: expected JSON object input", file=sys.stderr)
        return 0

    reason = evaluate(payload)
    if reason:
        print(reason, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
