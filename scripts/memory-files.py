#!/usr/bin/env python3
"""Portable file helpers for the kit's memory hooks and scripts.

Replaces GNU-only shell pipelines (sort -z, tail -z, find -printf, xargs -r,
stat -c, jq) so the same hooks run on Linux and macOS (bash 3.2, BSD tools).
Standard library only; Python 3.8+.

Subcommands:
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
import json
import os
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

HANDOFF_LIMIT = 10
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
        if args.command == "handoff":
            return cmd_handoff(args.hot_dir, args.limit)
        if args.command == "precompact":
            return cmd_precompact(args.workspace, args.backup_dir, args.keep)
        if args.command == "prune":
            print(prune(args.directory, args.suffix, args.keep))
            return 0
        if args.command == "mtime":
            return cmd_mtime(args.path)
        return cmd_hook_field(args.dotted, args.default)
    except Exception as exc:  # noqa: BLE001 -- best-effort hook contract
        warn(f"{args.command} failed: {exc.__class__.__name__}: {exc}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
