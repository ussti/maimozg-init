#!/usr/bin/env python3
"""Guardrail checks for the PreToolUse hooks (protect-files, block-dangerous).

These are guardrails against accidents, NOT a security boundary: a determined
command can always be spelled in a way no pattern list anticipates. Pair them
with permissions.deny rules in settings.json.

Subcommands (hook JSON payload on stdin):
    protect-file   Exit 2 if tool_input names a sensitive file.
    block-command  Exit 2 if tool_input.command matches a dangerous pattern.

Exit codes follow Claude Code hooks: 0 = allow, 2 = block (stderr is shown to
the model). A malformed payload is allowed (exit 0) with a stderr note: the
hook must never wedge the session. Messages never echo the full command, so a
secret typed into a command is not repeated back.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import PurePath
from typing import Iterable, List, Optional, Sequence

ALLOW = 0
BLOCK = 2
PATH_KEYS = ("file_path", "path", "notebook_path")

PROTECTED_DIRS = frozenset({".git", "secrets"})
PROTECTED_NAMES = frozenset({"package-lock.json", "yarn.lock"})
PROTECTED_SUFFIXES = (".pem", ".key")
ENV_TEMPLATES = frozenset({".env.example", ".env.sample", ".env.template"})

# Command boundary: start of string, a shell separator, subshell opener or quote
# (so `bash -c 'rm ...'` is seen; prose after -m/--message is blanked first).
BOUNDARY = r"(?:^|[\s;&|()`{}'\"])"
# Optional directory prefix on an executable: /bin/rm, ./node_modules/.bin/x.
PREFIX = r"(?:[^\s;&|()`{}'\"]*/)?"
# Quoted free text after a message flag is prose, not a command: blank it.
MESSAGE_ARG = re.compile(
    r"(\s(?:-m|--message|--body|--title)(?:\s+|=))('[^']*'|\"(?:[^\"\\]|\\.)*\")"
)


@dataclass(frozen=True)
class Rule:
    """A named dangerous-command pattern."""

    name: str
    pattern: "re.Pattern[str]"


def rule(name: str, regex: str) -> Rule:
    """Compile a case-insensitive rule."""
    return Rule(name, re.compile(regex, re.IGNORECASE))


COMMAND_RULES = (
    rule("git reset --hard", BOUNDARY + PREFIX + r"git\s[^;&|]*?\breset\s[^;&|]*--hard\b"),
    rule("git push --force",
         BOUNDARY + PREFIX
         + r"git\s[^;&|]*?\bpush\b[^;&|]*\s(?:--force\S*|-[a-z]*f[a-z]*|\+\S+)(?=\s|$)"),
    rule("DROP TABLE", r"\bdrop\s+table\b"),
    rule("DROP DATABASE", r"\bdrop\s+database\b"),
    rule("download piped to a shell",
         r"\b(?:curl|wget)\b[^;&]*\|\s*(?:sudo\s+)?" + PREFIX + r"(?:env\s+)?"
         + PREFIX + r"(?:ba|z|da|k)?sh\b"),
    rule("gws gmail send", BOUNDARY + r"gws\s+gmail\s+send\b"),
    rule("gws drive delete", BOUNDARY + r"gws\s+drive\s+(?:delete|trash|rm)\b"),
    rule("gws calendar delete", BOUNDARY + r"gws\s+calendar\s+delete\b"),
)

RM_CALL = re.compile(BOUNDARY + r"(?:sudo\s+)?" + PREFIX + r"rm((?:\s+-\S*)+)", re.IGNORECASE)


def read_payload() -> Optional[dict]:
    """Parse the hook payload; None when it is not a JSON object."""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def tool_input(payload: dict) -> dict:
    """Return payload.tool_input as a dict (empty if absent or malformed)."""
    value = payload.get("tool_input")
    return value if isinstance(value, dict) else {}


def is_recursive_force_rm(command: str) -> bool:
    """True for rm with both recursive and force flags, in any spelling."""
    for match in RM_CALL.finditer(command):
        flags = match.group(1).split()
        letters = "".join(flag[1:] for flag in flags if not flag.startswith("--"))
        longs = {flag for flag in flags if flag.startswith("--")}
        recursive = "r" in letters.lower() or "--recursive" in longs
        force = "f" in letters or "--force" in longs
        if recursive and force:
            return True
    return False


def dangerous_rule(command: str) -> Optional[str]:
    """Return the name of the first rule the command matches, if any."""
    text = MESSAGE_ARG.sub(lambda m: m.group(1) + "MSG", " ".join(command.split()))
    if is_recursive_force_rm(text):
        return "rm -rf"
    for item in COMMAND_RULES:
        if item.pattern.search(text):
            return item.name
    return None


def protected_reason(raw_path: str) -> Optional[str]:
    """Return why a path is protected, or None. Works on any path spelling."""
    if not raw_path:
        return None
    parts = [part.lower() for part in PurePath(raw_path.replace("\\", "/")).parts]
    if not parts:
        return None
    name = parts[-1]
    for directory in parts[:-1]:
        if directory in PROTECTED_DIRS:
            return f"inside {directory}/"
    if name.startswith(".env") and name not in ENV_TEMPLATES:
        return "environment file"
    if name in PROTECTED_NAMES:
        return "lock file"
    if name.endswith(PROTECTED_SUFFIXES):
        return "key material"
    return None


def candidate_paths(data: dict) -> Iterable[str]:
    """Yield every string path field in tool_input."""
    for key in PATH_KEYS:
        value = data.get(key)
        if isinstance(value, str) and value:
            yield value


def cmd_protect_file() -> int:
    """Hook body for protect-files.sh."""
    payload = read_payload()
    if payload is None:
        sys.stderr.write("protect-files: payload is not a JSON object, allowing\n")
        return ALLOW
    for path in candidate_paths(tool_input(payload)):
        reason = protected_reason(path)
        if reason:
            sys.stderr.write(
                f"BLOCKED: '{PurePath(path).name}' is a protected file ({reason}). "
                "Explain why this edit is needed and ask the operator.\n"
            )
            return BLOCK
    return ALLOW


def cmd_block_command() -> int:
    """Hook body for block-dangerous.sh."""
    payload = read_payload()
    if payload is None:
        sys.stderr.write("block-dangerous: payload is not a JSON object, allowing\n")
        return ALLOW
    command = tool_input(payload).get("command")
    if not isinstance(command, str):
        return ALLOW
    name = dangerous_rule(command)
    if name:
        sys.stderr.write(
            f"BLOCKED: the command matches the dangerous pattern '{name}'. "
            "Suggest a safer alternative or ask the operator.\n"
        )
        return BLOCK
    return ALLOW


COMMANDS = {"protect-file": cmd_protect_file, "block-command": cmd_block_command}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Dispatch by subcommand name."""
    args: List[str] = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1 or args[0] not in COMMANDS:
        sys.stderr.write(f"usage: policy-hooks.py {{{'|'.join(COMMANDS)}}}\n")
        return ALLOW
    return COMMANDS[args[0]]()


if __name__ == "__main__":
    sys.exit(main())
