#!/usr/bin/env python3
"""PreToolUse safety guard hook for Antigravity.

Outputs strict protojson to stdout:
  - {"decision": "deny"|"force_ask", "reason": "..."} when blocking/prompting
  - {} to allow without interference

Always exits 0 so malformed input or unexpected errors fail open cleanly.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from typing import Callable

END_OF_OPTIONS = "--"

READ_TOOLS = {
    "read_file",
    "view_file",
}

FILE_TOOLS = {
    "write_file",
    "edit_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
}

ALLOWED_ENV_NAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
}

SENSITIVE_PATH_SUFFIXES = (
    "/.aws/credentials",
    "/.netrc",
    "/.npmrc",
    "/id_rsa",
    "/id_ed25519",
    "/id_ecdsa",
    ".pem",
    ".key",
)

DANGEROUS_RM_TARGETS = {
    "/",
    "/*",
    "~",
    "~/*",
    "$HOME",
    "$HOME/*",
    "${HOME}",
    "${HOME}/*",
    ".",
    "..",
}

FORK_BOMB_RE = re.compile(r":\(\)\s*\{.*:\|:&\s*\}")
DEV_REDIRECT_RE = re.compile(r"(?:^|\D)>+\s*/dev/(?:sd|nvme|hd|vd|disk)[a-z0-9]*\b")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_]\w*=", re.ASCII)
COMMAND_WRAPPERS = {"sudo", "env", "command", "nohup", "nice"}
WRAPPER_VALUE_FLAGS = {
    "sudo": {"-u", "-g", "-C", "-h", "-p", "-r", "-t"},
    "nice": {"-n"},
}
GIT_GLOBAL_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
GIT_PUSH_FORCE_FLAGS = ("--force", "--force-with-lease", "--force-if-includes")
GIT_PUSH_FORCE_PREFIXES = ("--force-with-lease=", "--force-if-includes=")
SHELL_NAMES = {"sh", "bash", "dash", "zsh"}
FETCH_NAMES = {"curl", "wget"}


def _deny(reason: str) -> dict[str, str]:
    return {"decision": "deny", "reason": reason}


def _force_ask(reason: str) -> dict[str, str]:
    return {"decision": "force_ask", "reason": reason}


def _is_short_flag(arg: str) -> bool:
    return arg.startswith("-") and not arg.startswith(END_OF_OPTIONS) and arg != "-"


def _flags_before_end(args: list[str]) -> list[str]:
    if END_OF_OPTIONS in args:
        return args[: args.index(END_OF_OPTIONS)]
    return args


def _step_quote(
    cmd: str, i: int, in_single: bool, in_double: bool
) -> tuple[int, bool, bool, bool]:
    """Advance past a backslash escape or quote toggle.

    Returns (step_width, in_single, in_double, consumed_quote_or_escape).
    """
    ch = cmd[i]
    if ch == "\\" and not in_single and i + 1 < len(cmd):
        return 2, in_single, in_double, True
    if ch == "'" and not in_double:
        return 1, not in_single, in_double, True
    if ch == '"' and not in_single:
        return 1, in_single, not in_double, True
    return 1, in_single, in_double, False


def _match_separator(cmd: str, i: int) -> tuple[str, int]:
    two = cmd[i : i + 2]
    if two in ("&&", "||"):
        return two, 2
    ch = cmd[i]
    if ch in (";", "|", "\n"):
        return ch, 1
    return "", 0


def _append_segment(
    buf: list[str], prev_sep: str, segments: list[tuple[str, str]]
) -> None:
    seg = "".join(buf).strip()
    if seg:
        segments.append((seg, prev_sep))


def split_segments(cmd: str) -> list[tuple[str, str]]:
    """Split a shell command string into (segment, separator_before) pairs.

    Respects single quotes, double quotes, and backslash escapes so quoted
    operators do not split segments.
    """
    segments: list[tuple[str, str]] = []
    buf: list[str] = []
    prev_sep = ""
    in_single = False
    in_double = False
    i = 0

    while i < len(cmd):
        step, in_single, in_double, consumed = _step_quote(cmd, i, in_single, in_double)
        if consumed:
            buf.append(cmd[i : i + step])
            i += step
            continue

        sep, width = ("", 0) if (in_single or in_double) else _match_separator(cmd, i)
        if width:
            _append_segment(buf, prev_sep, segments)
            buf = []
            prev_sep = sep
            i += width
            continue

        buf.append(cmd[i])
        i += 1

    _append_segment(buf, prev_sep, segments)
    return segments


def strip_unquoted_redirection_check(cmd: str) -> bool:
    """Return True if cmd has an unquoted redirection to a raw block device."""
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0

    while i < len(cmd):
        step, in_single, in_double, consumed = _step_quote(cmd, i, in_single, in_double)
        if consumed or in_single or in_double:
            out.append(" ")
        else:
            out.append(cmd[i])
        i += step

    return bool(DEV_REDIRECT_RE.search("".join(out)))


def tokenize(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def _skip_wrapper_flags(tokens: list[str], i: int, base: str) -> int:
    value_flags = WRAPPER_VALUE_FLAGS.get(base, set())
    n = len(tokens)
    while i < n and tokens[i].startswith("-") and tokens[i] != END_OF_OPTIONS:
        flag = tokens[i]
        i += 1
        if flag in value_flags:
            i += 1
    if i < n and tokens[i] == END_OF_OPTIONS:
        i += 1
    return i


def unwrap_command(tokens: list[str]) -> list[str]:
    """Strip leading env assignments and wrappers like sudo/env/command."""
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if ENV_ASSIGN_RE.match(tok):
            i += 1
            continue
        base = os.path.basename(tok)
        if base in COMMAND_WRAPPERS:
            i = _skip_wrapper_flags(tokens, i + 1, base)
            continue
        break
    return tokens[i:]


def normalize_rm_target(target: str) -> str:
    t = target.strip()
    if t == "/":
        return "/"
    return t.rstrip("/") or "/"


def _apply_rm_flag(arg: str, recursive: bool, force: bool) -> tuple[bool, bool]:
    if arg == "--recursive":
        return True, force
    if arg == "--force":
        return recursive, True
    if _is_short_flag(arg):
        flags = arg[1:]
        return recursive or ("r" in flags or "R" in flags), force or ("f" in flags)
    return recursive, force


def _parse_rm_args(args: list[str]) -> tuple[bool, bool, list[str]]:
    recursive = False
    force = False
    targets: list[str] = []
    after_ddash = False

    for arg in args:
        if not after_ddash and arg == END_OF_OPTIONS:
            after_ddash = True
            continue
        if not after_ddash and arg.startswith("-") and arg != "-":
            recursive, force = _apply_rm_flag(arg, recursive, force)
            continue
        targets.append(arg)

    return recursive, force, targets


def check_rm(args: list[str]) -> dict[str, str] | None:
    recursive, force, targets = _parse_rm_args(args)
    if not (recursive and force):
        return None

    for raw in targets:
        if normalize_rm_target(raw) in DANGEROUS_RM_TARGETS or raw.strip() in DANGEROUS_RM_TARGETS:
            return _deny(f"Blocked destructive recursive delete targeting '{raw}'.")

    return _force_ask("Confirm recursive force delete (`rm -rf`).")


def _find_git_subcommand(args: list[str]) -> tuple[str, list[str]] | None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        i += 1
        if opt in GIT_GLOBAL_VALUE_FLAGS:
            i += 1
    if i >= len(args):
        return None
    return args[i], args[i + 1 :]


def _check_git_push(sub_args: list[str]) -> dict[str, str] | None:
    for arg in _flags_before_end(sub_args):
        is_long_force = arg in GIT_PUSH_FORCE_FLAGS or arg.startswith(GIT_PUSH_FORCE_PREFIXES)
        is_short_force = _is_short_flag(arg) and "f" in arg[1:]
        if is_long_force or is_short_force:
            return _force_ask(f"Confirm destructive git command (`git push {arg}`).")
    return None


def _check_git_reset(sub_args: list[str]) -> dict[str, str] | None:
    if "--hard" in sub_args:
        return _force_ask("Confirm destructive git command (`git reset --hard`).")
    return None


def _check_git_clean(sub_args: list[str]) -> dict[str, str] | None:
    for arg in _flags_before_end(sub_args):
        if arg == "--force" or (_is_short_flag(arg) and "f" in arg[1:]):
            return _force_ask(f"Confirm destructive git command (`git clean {arg}`).")
    return None


def _check_git_checkout(sub_args: list[str]) -> dict[str, str] | None:
    if END_OF_OPTIONS in sub_args and "." in sub_args[sub_args.index(END_OF_OPTIONS) + 1 :]:
        return _force_ask("Confirm discarding all working tree changes (`git checkout -- .`).")
    return None


def _check_git_restore(sub_args: list[str]) -> dict[str, str] | None:
    if "." in (a for a in sub_args if not a.startswith("-")):
        return _force_ask("Confirm discarding all working tree changes (`git restore .`).")
    return None


def _check_git_branch(sub_args: list[str]) -> dict[str, str] | None:
    if "-D" in _flags_before_end(sub_args):
        return _force_ask("Confirm force-deleting a git branch (`git branch -D`).")
    return None


def _check_git_stash(sub_args: list[str]) -> dict[str, str] | None:
    action = next((a for a in sub_args if not a.startswith("-")), "")
    if action in ("drop", "clear"):
        return _force_ask(f"Confirm discarding stashed changes (`git stash {action}`).")
    return None


GIT_CHECKERS: dict[str, Callable[[list[str]], dict[str, str] | None]] = {
    "push": _check_git_push,
    "reset": _check_git_reset,
    "clean": _check_git_clean,
    "checkout": _check_git_checkout,
    "restore": _check_git_restore,
    "branch": _check_git_branch,
    "stash": _check_git_stash,
}


def check_git(args: list[str]) -> dict[str, str] | None:
    parsed = _find_git_subcommand(args)
    if parsed is None:
        return None
    subcmd, sub_args = parsed
    checker = GIT_CHECKERS.get(subcmd)
    return checker(sub_args) if checker else None


def _check_chmod(args: list[str]) -> dict[str, str] | None:
    has_r = any(
        a == "--recursive" or (_is_short_flag(a) and "R" in a[1:]) for a in args
    )
    if has_r and "777" in args:
        return _force_ask("Confirm broad recursive permission change (`chmod -R 777`).")
    return None


def _check_gh(args: list[str]) -> dict[str, str] | None:
    pos = [a for a in args if not a.startswith("-")]
    if pos[:2] == ["pr", "merge"]:
        return _force_ask("Confirm merging a pull request (`gh pr merge`).")
    return None


def _check_npm(args: list[str]) -> dict[str, str] | None:
    action = next((a for a in args if not a.startswith("-")), "")
    if action == "publish":
        return _force_ask("Confirm publishing a package (`npm publish`).")
    return None


def _check_segment(exe: str, args: list[str]) -> dict[str, str] | None:
    if exe == "mkfs" or exe.startswith("mkfs."):
        return _deny(f"Blocked filesystem format command (`{exe}`).")
    if exe == "dd" and any(a.startswith("of=/dev/") for a in args):
        return _deny("Blocked raw device write with `dd of=/dev/...`.")
    if exe == "rm":
        return check_rm(args)
    if exe == "git":
        return check_git(args)
    if exe == "gh":
        return _check_gh(args)
    if exe == "npm":
        return _check_npm(args)
    if exe == "chmod":
        return _check_chmod(args)
    return None


def _evaluate_command_segments(cmd: str) -> dict[str, str] | None:
    pending_ask: dict[str, str] | None = None
    prev_was_fetch = False

    for seg, sep in split_segments(cmd):
        tokens = unwrap_command(tokenize(seg))
        if not tokens:
            prev_was_fetch = False
            continue

        exe = os.path.basename(tokens[0])
        if sep == "|" and prev_was_fetch and exe in SHELL_NAMES:
            return _deny(f"Blocked piping downloaded content directly into `{exe}`.")

        prev_was_fetch = exe in FETCH_NAMES
        verdict = _check_segment(exe, tokens[1:])
        if verdict and verdict["decision"] == "deny":
            return verdict
        pending_ask = pending_ask or verdict

    return pending_ask


def check_command(cmd: str) -> dict[str, str] | None:
    if not cmd or not isinstance(cmd, str):
        return None
    if FORK_BOMB_RE.search(cmd):
        return _deny("Blocked fork bomb command.")
    if strip_unquoted_redirection_check(cmd):
        return _deny("Blocked raw redirection to a block device under /dev/.")
    return _evaluate_command_segments(cmd)


def _sensitive_reason(norm: str, base: str, path: str) -> str | None:
    if (base == ".env" or base.startswith(".env.")) and base not in ALLOWED_ENV_NAMES:
        return f"sensitive environment file `{base}`"
    if "/.ssh/" in norm or norm.endswith("/.ssh"):
        return f"SSH configuration/key file `{path}`"
    if norm.endswith(SENSITIVE_PATH_SUFFIXES):
        return f"sensitive credential/key file `{path}`"
    return None


def _is_hook_config_path(norm: str) -> bool:
    return (
        "/.agents/hooks/" in norm
        or norm.startswith(".agents/hooks/")
        or norm.endswith("/.agents/hooks.json")
        or norm == ".agents/hooks.json"
    )


def check_file_path(path: str, is_read: bool = False) -> dict[str, str] | None:
    if not path or not isinstance(path, str):
        return None

    norm = os.path.normpath(path.replace("\\", "/")).replace("\\", "/")
    base = os.path.basename(norm)
    sensitive = _sensitive_reason(norm, base, path)
    if sensitive:
        if is_read:
            return _deny(f"Blocked reading {sensitive} so secrets do not enter the transcript.")
        return _force_ask(f"Confirm modifying {sensitive}.")

    if not is_read and _is_hook_config_path(norm):
        return _force_ask("Confirm modifying agent safety hook configuration/script.")
    return None


def _evaluate_tool_call(name: str, args: dict) -> dict[str, str] | None:
    if name == "run_command":
        return check_command(args.get("CommandLine") or args.get("command") or "")
    path = args.get("Path") or args.get("TargetFile") or args.get("path") or ""
    if name in READ_TOOLS:
        return check_file_path(path, is_read=True)
    if name in FILE_TOOLS:
        return check_file_path(path, is_read=False)
    return None


def main() -> None:
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            print("{}")
            return
        payload = json.loads(raw)
    except (OSError, ValueError):
        print("{}")
        return

    tool_call = payload.get("toolCall") if isinstance(payload, dict) else None
    if not isinstance(tool_call, dict):
        print("{}")
        return

    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        print("{}")
        return

    verdict = _evaluate_tool_call(tool_call.get("name", ""), args)
    print(json.dumps(verdict if verdict else {}))


if __name__ == "__main__":
    main()
