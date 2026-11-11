#!/usr/bin/env python3
"""Portable file helpers for the kit's memory hooks and scripts.

Replaces GNU-only shell pipelines (sort -z, tail -z, find -printf, xargs -r,
stat -c, jq) so the same hooks run on Linux and macOS (bash 3.2, BSD tools).
Standard library only; Python 3.8+.

Subcommands:
    record <hot_dir> [--keep N]
        Read a Stop hook payload on stdin, append the last exchange to recent.md.
    handoff <hot_dir> [--limit N]
        Merge core/hot/recent*.md entries into handoff.md (last N, redacted).
    precompact [--workspace DIR] [--backup-dir DIR] [--keep N]
        Read a PreCompact hook payload on stdin, back up the transcript.
    prune <dir> <suffix> <keep>
        Delete the oldest files ending in <suffix> beyond <keep> newest.
    mtime <file>
        Print the file's mtime as integer epoch seconds (0 if missing).
    hook-field <dotted.path> [default]
        Print one string field from a hook JSON payload read on stdin.

Best-effort contract: memory subcommands never raise to the caller. Errors go
to stderr and the exit code is 0, so a hook can never block Claude Code.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, List, Optional, Sequence, Tuple

HANDOFF_LIMIT = 10
RECENT_KEEP = 200
TEXT_MAX = 500
SESSION_TAG_LEN = 8
LOCK_NAME = ".memory.lock"
LOCK_WAIT_SECONDS = 3.0
LOCK_POLL_SECONDS = 0.05
RECENT_PREAMBLE = (
    "# Hot memory -- rolling journal\n\n"
    "_One entry per answered prompt, times in UTC. Written by the Stop hook._\n"
)
BACKUP_KEEP = 60
ENTRY_PREFIX = "### "
SKIP_SUFFIXES = (".pre-trim",)
SKIP_MARKERS = (".bak_",)
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
NAME_MAX = 80
PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

# Same patterns and order as the former sed list. Order matters: the generic
# sk- rule must not swallow sk-ant- keys (the "ant-" dash stops it early).
REDACTIONS = (
    (re.compile(r"[0-9]{8,12}:[A-Za-z0-9_-]{30,}"), "***REDACTED-TELEGRAM-TOKEN***"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "***REDACTED-AWS-KEY***"),
    (re.compile(r"sk-[A-Za-z0-9]{32,}"), "***REDACTED-OPENAI-KEY***"),
    (re.compile(r"sk-ant-[A-Za-z0-9_-]{40,}"), "***REDACTED-ANTHROPIC-KEY***"),
    (re.compile(r"ghp_[A-Za-z0-9]{36}"), "***REDACTED-GITHUB-PAT***"),
    (re.compile(r"gho_[A-Za-z0-9]{36}"), "***REDACTED-GITHUB-OAUTH***"),
    (re.compile(r"xox[bpars]-[A-Za-z0-9-]{20,}"), "***REDACTED-SLACK-TOKEN***"),
    (re.compile(r"(apify_api_)[A-Za-z0-9]{30,}"), r"\1***REDACTED***"),
    (re.compile(r"(BEGIN [A-Z ]*PRIVATE KEY)[^-]*"), r"\1***REDACTED-PRIVATE-KEY***"),
)


@dataclass(frozen=True)
class Entry:
    """One "### " block from a recent*.md journal."""

    header: str
    text: str


def warn(message: str) -> None:
    """Report a non-fatal problem on stderr."""
    sys.stderr.write(f"memory-files: {message}\n")


def utc_stamp(compact: bool = False) -> str:
    """Return the current UTC time as an ISO-8601 string."""
    fmt = "%Y%m%dT%H%M%SZ" if compact else "%Y-%m-%dT%H:%M:%SZ"
    return datetime.now(timezone.utc).strftime(fmt)


def redact(text: str) -> str:
    """Mask well-known secret shapes. A guardrail, not a sanitizer."""
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def atomic_write(path: Path, content: str, mode: Optional[int] = None) -> None:
    """Write content via a same-directory temp file and rename."""
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def recent_files(hot_dir: Path) -> List[Path]:
    """List journal files to merge: recent.md first, then recent-*.md by name."""
    candidates = [hot_dir / "recent.md"] + sorted(hot_dir.glob("recent-*.md"))
    result: List[Path] = []
    for path in candidates:
        name = path.name
        if name.startswith(".") or name.endswith(SKIP_SUFFIXES):
            continue
        if any(marker in name for marker in SKIP_MARKERS):
            continue
        if path.is_file() and os.access(path, os.R_OK):
            result.append(path)
    return result


def parse_entries(text: str) -> List[Entry]:
    """Split a journal into entries. Lines before the first header are dropped."""
    entries: List[Entry] = []
    header: Optional[str] = None
    lines: List[str] = []
    for line in text.splitlines():
        if line.startswith(ENTRY_PREFIX):
            if header is not None:
                entries.append(Entry(header, "\n".join(lines).rstrip()))
            header = line
            lines = [line]
        elif header is not None:
            lines.append(line)
    if header is not None:
        entries.append(Entry(header, "\n".join(lines).rstrip()))
    return entries


def merge_entries(groups: Iterable[Sequence[Entry]], limit: int) -> List[Entry]:
    """Dedupe identical entries, sort by header (stable on ties), keep last N."""
    seen = set()
    unique: List[Entry] = []
    for group in groups:
        for entry in group:
            if entry.text in seen:
                continue
            seen.add(entry.text)
            unique.append(entry)
    # Stable sort on the header only: ties keep journal order (recent.md first,
    # then recent-*.md by name), which is deterministic and keeps the newest
    # writes of one journal together at the cut-off.
    unique.sort(key=lambda entry: entry.header)
    return unique[-limit:] if limit > 0 else []


class LockBusy(Exception):
    """Another writer held the journal lock past LOCK_WAIT_SECONDS."""


def owned_hot_dir(hot_dir: Path) -> bool:
    """True if hot_dir and its .claude/core parents are real directories, not symlinks.

    A symlinked .claude, core or hot would redirect journal and handoff writes outside
    the project. A swap after this check is out of scope: the project tree is the
    operator's own.
    """
    chain = [hot_dir, hot_dir.parent, hot_dir.parent.parent]
    return all(part.is_dir() and not part.is_symlink() for part in chain)


@contextmanager
def hot_lock(hot_dir: Path) -> Iterator[None]:
    """Serialize journal writers of one project (concurrent hooks, parallel sessions).

    Never waits forever: a Stop hook must not stall. Raises LockBusy after
    LOCK_WAIT_SECONDS; callers treat that as a skipped write.
    """
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(hot_dir / LOCK_NAME, flags, PRIVATE_FILE_MODE)
    try:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LockBusy(str(hot_dir)) from None
                time.sleep(LOCK_POLL_SECONDS)
        yield
    finally:
        os.close(fd)


def clip(text: str, limit: int) -> str:
    """One redacted line of at most limit characters."""
    flat = " ".join(text.split())
    flat = redact(flat)
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def block_text(content: object) -> Tuple[str, bool]:
    """Text of a message content and whether it is a real (non tool-result) message."""
    if isinstance(content, str):
        return content, True
    if not isinstance(content, list):
        return "", False
    texts: List[str] = []
    real = False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            return "", False
        if block.get("type") == "text":
            texts.append(str(block.get("text") or ""))
            real = True
    return "\n".join(texts), real


def last_exchange(transcript: Path) -> Tuple[str, str]:
    """Last operator prompt and the last assistant text after it."""
    prompt, reply = "", ""
    with transcript.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict) or item.get("isSidechain") or item.get("isMeta"):
                continue
            message = item.get("message")
            if not isinstance(message, dict):
                continue
            text, real = block_text(message.get("content"))
            role = message.get("role") or item.get("type")
            if role == "user" and real and text.strip():
                prompt, reply = text, ""
            elif role == "assistant" and text.strip():
                reply = text
    return prompt, reply


def preamble_of(text: str) -> str:
    """Everything before the first entry header (the whole text when there is none)."""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if line.startswith(ENTRY_PREFIX):
            return "".join(lines[:index])
    return text


def cmd_record(hot_dir: Path, keep: int) -> int:
    """Append the exchange named by a Stop payload to recent.md, bounded to keep entries."""
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    if not isinstance(payload, dict) or not owned_hot_dir(hot_dir):
        return 0
    prompt, reply = "", ""
    transcript = Path(str(payload.get("transcript_path") or ""))
    if str(transcript) and transcript.is_file():
        prompt, reply = last_exchange(transcript)
    reply = str(payload.get("last_assistant_message") or "") or reply
    if not prompt.strip() and not reply.strip():
        return 0
    session = safe_part(payload.get("session_id"), "session")[:SESSION_TAG_LEN]
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    body = f"**Operator:** {clip(prompt, TEXT_MAX)}\n**Agent:** {clip(reply, TEXT_MAX)}"
    path = hot_dir / "recent.md"
    with hot_lock(hot_dir):
        if path.is_symlink():
            return 0
        text = path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""
        entries = parse_entries(text)
        if entries and entries[-1].text.split("\n", 1)[-1] == body:
            return 0
        preamble = preamble_of(text)
        preamble = preamble.rstrip() + "\n" if preamble.strip() else RECENT_PREAMBLE
        kept = entries[-(keep - 1):] if keep > 1 else []
        kept.append(Entry(f"{ENTRY_PREFIX}{stamp} [{session}]",
                          f"{ENTRY_PREFIX}{stamp} [{session}]\n{body}"))
        content = preamble + "\n" + "\n\n".join(entry.text for entry in kept) + "\n"
        atomic_write(path, content)
    return 0


def cmd_handoff(hot_dir: Path, limit: int) -> int:
    """Regenerate handoff.md from the journals; leave it untouched if none."""
    files = recent_files(hot_dir)
    groups = []
    for path in files:
        try:
            groups.append(parse_entries(path.read_text(encoding="utf-8", errors="replace")))
        except OSError as exc:
            warn(f"skip {path.name}: {exc}")
    entries = merge_entries(groups, limit)
    if not entries:
        return 0
    sources = " ".join(path.name for path in files)
    body = redact("\n\n".join(entry.text for entry in entries))
    content = (
        f"# handoff.md -- Last {limit} entries (auto-generated)\n\n"
        f"_Merged from: {sources} -- multi-file merge. Auto-regenerated on Stop hook._\n"
        f"_Last update: {utc_stamp()}_\n"
        "_@included into CLAUDE.md context._\n\n"
        "---\n\n"
        f"{body}\n"
    )
    atomic_write(hot_dir / "handoff.md", content)
    return 0


def prune(directory: Path, suffix: str, keep: int) -> int:
    """Delete the oldest regular files with suffix beyond keep. Returns count."""
    files = []
    for path in directory.iterdir():
        if path.name.endswith(suffix) and path.is_file() and not path.is_symlink():
            files.append((path.stat().st_mtime, path.name, path))
    files.sort()
    excess = files[: max(len(files) - keep, 0)]
    for _, _, path in excess:
        path.unlink()
    return len(excess)


def safe_part(value: object, fallback: str) -> str:
    """Make a payload value safe to embed in a filename."""
    text = SAFE_NAME.sub("_", str(value or "")).strip("._")[:NAME_MAX]
    return text or fallback


def create_exclusive(directory: Path, stem: str, suffix: str) -> Tuple[Path, int]:
    """Atomically create a new private file: stem.suffix, stem-1.suffix, ...

    O_EXCL makes allocation race-free between concurrent hooks and refuses to
    follow a pre-planted (even dangling) symlink. Returns (path, open fd).
    """
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    counter = 0
    while True:
        name = f"{stem}{suffix}" if counter == 0 else f"{stem}-{counter}{suffix}"
        candidate = directory / name
        try:
            return candidate, os.open(candidate, flags, PRIVATE_FILE_MODE)
        except FileExistsError:
            counter += 1


def append_log(log_file: Path, message: str) -> None:
    """Append one timestamped line; logging failures are ignored."""
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(f"[{utc_stamp()}] {message}\n")
    except OSError:
        pass


def cmd_precompact(workspace: Path, backup_dir: Optional[Path], keep: int) -> int:
    """Copy the transcript named in the PreCompact payload to private storage."""
    log_file = workspace / "logs" / "precompact-backup.log"
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        append_log(log_file, "skip: payload is not JSON")
        return 0
    if not isinstance(payload, dict):
        append_log(log_file, "skip: payload is not an object")
        return 0
    transcript = Path(str(payload.get("transcript_path") or ""))
    if not str(transcript) or not transcript.is_file():
        append_log(log_file, "skip: transcript_path missing or not a file")
        return 0
    target_dir = backup_dir or workspace / "backups" / "transcripts"
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(target_dir, PRIVATE_DIR_MODE)
        trigger = safe_part(payload.get("trigger"), "unknown")
        session = safe_part(payload.get("session_id"), "unknown")
        stem = f"{trigger}-{session}-{utc_stamp(compact=True)}"
        dest, fd = create_exclusive(target_dir, stem, ".jsonl")
        with os.fdopen(fd, "wb") as out, transcript.open("rb") as src:
            shutil.copyfileobj(src, out)
        append_log(log_file, f"ok: {trigger} size={dest.stat().st_size}B -> {dest.name}")
        removed = prune(target_dir, ".jsonl", keep)
        if removed:
            append_log(log_file, f"retention: pruned {removed} old transcript(s)")
    except OSError as exc:
        append_log(log_file, f"fail: {exc.__class__.__name__}: {exc.strerror or exc}")
    return 0


def cmd_mtime(path: Path) -> int:
    """Print integer mtime, or 0 when the file cannot be stat'ed."""
    try:
        print(int(path.stat().st_mtime))
    except OSError:
        print(0)
    return 0


def cmd_hook_field(dotted: str, default: str) -> int:
    """Print a string field from stdin JSON; default on any problem."""
    try:
        value: object = json.loads(sys.stdin.read() or "{}")
        for key in dotted.split("."):
            value = value.get(key) if isinstance(value, dict) else None
    except ValueError:
        value = None
    if value is None or isinstance(value, (dict, list)):
        value = default
    sys.stdout.write(str(value))
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser."""
    parser = argparse.ArgumentParser(prog="memory-files.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    record = sub.add_parser("record")
    record.add_argument("hot_dir", type=Path)
    record.add_argument("--keep", type=int, default=RECENT_KEEP)

    handoff = sub.add_parser("handoff")
    handoff.add_argument("hot_dir", type=Path)
    handoff.add_argument("--limit", type=int, default=HANDOFF_LIMIT)

    precompact = sub.add_parser("precompact")
    precompact.add_argument("--workspace", type=Path, required=True)
    precompact.add_argument("--backup-dir", type=Path, default=None)
    precompact.add_argument("--keep", type=int, default=BACKUP_KEEP)

    prune_cmd = sub.add_parser("prune")
    prune_cmd.add_argument("directory", type=Path)
    prune_cmd.add_argument("suffix")
    prune_cmd.add_argument("keep", type=int)

    mtime = sub.add_parser("mtime")
    mtime.add_argument("path", type=Path)

    field = sub.add_parser("hook-field")
    field.add_argument("dotted")
    field.add_argument("default", nargs="?", default="")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Dispatch a subcommand. Memory subcommands always exit 0."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "record":
            return cmd_record(args.hot_dir, args.keep)
        if args.command == "handoff":
            if not owned_hot_dir(args.hot_dir):
                return 0
            with hot_lock(args.hot_dir):
                return cmd_handoff(args.hot_dir, args.limit)
        if args.command == "precompact":
            return cmd_precompact(args.workspace, args.backup_dir, args.keep)
        if args.command == "prune":
            print(prune(args.directory, args.suffix, args.keep))
            return 0
        if args.command == "mtime":
            return cmd_mtime(args.path)
        return cmd_hook_field(args.dotted, args.default)
    except LockBusy as exc:
        warn(f"{args.command} skipped: journal lock busy ({exc})")
        return 0
    except Exception as exc:  # noqa: BLE001 -- best-effort hook contract
        warn(f"{args.command} failed: {exc.__class__.__name__}: {exc}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
