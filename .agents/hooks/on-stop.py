#!/usr/bin/env python3
"""Diff-gated Stop hook for Thunder-Art.

Runs ESLint and Vitest only when files under thunder-web/src/ have local
changes and the turn ended normally without an active continuation loop.
"""

from __future__ import annotations

import json
import subprocess
import sys

STOP_JSON = '{"decision": "stop"}'
CHECKS: tuple[tuple[str, list[str], int], ...] = (
    ("lint", ["npm", "--prefix", "thunder-web", "run", "lint"], 30),
    ("test", ["npm", "--prefix", "thunder-web", "run", "test"], 45),
)
MAX_REASON_CHARS = 2000
MAX_OUTPUT_LINES = 25


def _emit_stop() -> None:
    print(STOP_JSON)


def _emit_continue(reason: str) -> None:
    print(json.dumps({"decision": "continue", "reason": reason}))


def _tail_output(stdout: str, stderr: str) -> str:
    combined = f"{stdout}\n{stderr}"
    lines = [line for line in combined.splitlines() if line.strip()]
    return "\n".join(lines[-MAX_OUTPUT_LINES:])[-MAX_REASON_CHARS:]


def _resolve_repo_root(payload: dict) -> str | None:
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd.strip():
        return cwd
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str):
        return workspaces[0]
    return None


def _has_src_changes(repo_root: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--", "thunder-web/src"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and bool(proc.stdout.strip())


def _run_checks(repo_root: str) -> str | None:
    for label, cmd, timeout in CHECKS:
        try:
            proc = subprocess.run(
                cmd,
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return f"Stop verification `{label}` failed to run: {exc}"
        if proc.returncode != 0:
            tail = _tail_output(proc.stdout, proc.stderr)
            return f"Stop verification `{label}` failed with changes in thunder-web/src/.\n{tail}"
    return None


def _parse_payload() -> dict | None:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return None
        payload = json.loads(raw)
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def main() -> None:
    payload = _parse_payload()
    if payload is None:
        _emit_stop()
        return

    if payload.get("terminationReason") != "NO_TOOL_CALL" or payload.get("continuationActive"):
        _emit_stop()
        return

    repo_root = _resolve_repo_root(payload)
    if not repo_root or not _has_src_changes(repo_root):
        _emit_stop()
        return

    failure = _run_checks(repo_root)
    if failure:
        _emit_continue(failure)
        return
    _emit_stop()


if __name__ == "__main__":
    main()
