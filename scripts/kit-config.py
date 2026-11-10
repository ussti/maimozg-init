#!/usr/bin/env python3
"""Installation ownership and safe writes for the agent kit.

Every file the kit touches outside its own payload goes through this helper,
so reinstalling and upgrading never clobber the operator's own content.

Subcommands:
    merge-settings SETTINGS FRAGMENT --manifest M
        Merge kit hooks / permissions / env from FRAGMENT into SETTINGS.
        Handlers the kit added last time (recorded in M) are removed first,
        so a changed command never leaves an obsolete hook behind. Unrelated
        settings and handlers are preserved byte-for-byte in meaning.
    marker-block FILE CONTENT_FILE [--name agent-kit]
        Insert or replace one marked block in FILE. Markers sit on their own
        lines. Duplicate, reversed or unpaired markers -> error, no write.
    install-file SRC DST --manifest M
        Copy a kit file. Missing -> copy. Unchanged since the kit wrote it ->
        upgrade. Edited by the operator -> keep and report "modified".
        Present but never written by the kit -> keep and report "foreign".

Exit codes: 0 = done (including "nothing to change"), 1 = refused (malformed
input, conflicting markers); on 1 nothing is written. Every changed file gets
a collision-safe backup next to it before it is replaced; writes are atomic.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

OK = 0
REFUSED = 1
MANIFEST_VERSION = 1
BACKUP_TAG = "bak-agent-kit"
MAX_BACKUP_SUFFIX = 1000
PERMISSION_KEYS = ("allow", "deny", "ask")


class Refused(Exception):
    """Input the helper will not act on; nothing has been written."""


# ---------------------------------------------------------------- safe writes


def backup_path(target: Path) -> Path:
    """Create (exclusively) and return a fresh backup path next to target."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(MAX_BACKUP_SUFFIX):
        suffix = "" if n == 0 else f"-{n}"
        candidate = target.with_name(f"{target.name}.{BACKUP_TAG}-{stamp}{suffix}")
        try:
            fd = os.open(str(candidate), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        os.close(fd)
        return candidate
    raise Refused(f"no free backup name for {target.name}")


def atomic_write(target: Path, data: bytes, backup: bool = True) -> Optional[Path]:
    """Replace target with data atomically; back up the old bytes first.

    Returns the backup path, or None when nothing was backed up. Keeps the
    existing file mode. A symlink target is written through to its referent.
    """
    real = Path(os.path.realpath(str(target)))
    real.parent.mkdir(parents=True, exist_ok=True)
    saved: Optional[Path] = None
    mode = 0o644
    if real.exists():
        mode = real.stat().st_mode & 0o777
        if backup:
            saved = backup_path(real)
            saved.write_bytes(real.read_bytes())
    fd, tmp = tempfile.mkstemp(prefix=f".{real.name}.", dir=str(real.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, str(real))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return saved


def sha256(data: bytes) -> str:
    """Hex digest of data."""
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------- manifest


@dataclass
class Manifest:
    """Records what the kit owns: file hashes and settings registrations."""

    path: Path
    files: Dict[str, str] = field(default_factory=dict)
    settings: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        """Read the manifest; a missing file is an empty manifest."""
        if not path.exists():
            return cls(path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise Refused(f"manifest {path.name} is not valid JSON") from exc
        if not isinstance(raw, dict):
            raise Refused(f"manifest {path.name} is not a JSON object")
        files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
        settings = raw.get("settings") if isinstance(raw.get("settings"), dict) else {}
        return cls(path, dict(files), dict(settings))

    def save(self) -> None:
        """Write the manifest atomically (no backup: it is kit-owned)."""
        body = {"version": MANIFEST_VERSION, "files": self.files, "settings": self.settings}
        text = json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        atomic_write(self.path, text.encode("utf-8"), backup=False)


@contextmanager
def manifest_lock(manifest_path: Path) -> Iterator[None]:
    """Serialize concurrent installers on the same manifest."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    lock = manifest_path.with_name(manifest_path.name + ".lock")
    fd = os.open(str(lock), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        try:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX)
        except ImportError:  # not POSIX: run unlocked
            pass
        yield
    finally:
        os.close(fd)


def key_for(path: Path) -> str:
    """Canonical manifest key for a path."""
    return os.path.realpath(str(path))


# ------------------------------------------------------------ settings merge


def reject_constant(name: str) -> Any:
    """json parse_constant hook: NaN and Infinity are not JSON."""
    raise ValueError(f"non-standard constant {name}")


def load_json_object(path: Path, missing_ok: bool) -> Dict[str, Any]:
    """Load a JSON object or raise Refused."""
    if not path.exists():
        if missing_ok:
            return {}
        raise Refused(f"{path.name} not found")
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return {}
    try:
        data = json.loads(text, parse_constant=reject_constant)
    except ValueError as exc:
        raise Refused(f"{path.name} is not valid JSON; left untouched") from exc
    if not isinstance(data, dict):
        raise Refused(f"{path.name} is not a JSON object; left untouched")
    return data


def check_shape(data: Dict[str, Any], name: str) -> None:
    """Refuse settings whose hooks / permissions / env have the wrong types."""
    hooks = data.get("hooks", {})
    if not isinstance(hooks, dict):
        raise Refused(f"{name}: 'hooks' is not an object")
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise Refused(f"{name}: hooks.{event} is not a list")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks", []), list):
                raise Refused(f"{name}: hooks.{event} has a malformed group")
    perms = data.get("permissions", {})
    if not isinstance(perms, dict):
        raise Refused(f"{name}: 'permissions' is not an object")
    for key in PERMISSION_KEYS:
        if not isinstance(perms.get(key, []), list):
            raise Refused(f"{name}: permissions.{key} is not a list")
    if not isinstance(data.get("env", {}), dict):
        raise Refused(f"{name}: 'env' is not an object")


Registration = Tuple[str, Optional[str], Dict[str, Any]]


def registrations(fragment: Dict[str, Any]) -> List[Registration]:
    """Flatten fragment hooks into (event, matcher, handler) triples."""
    out: List[Registration] = []
    for event, groups in fragment.get("hooks", {}).items():
        for group in groups:
            for handler in group.get("hooks", []):
                out.append((event, group.get("matcher"), handler))
    return out


def remove_owned(settings: Dict[str, Any], owned: List[Dict[str, Any]]) -> int:
    """Drop handlers the kit registered earlier; prune emptied groups."""
    hooks = settings.get("hooks", {})
    removed = 0
    emptied: List[int] = []
    for entry in owned:
        event, matcher, handler = entry.get("event"), entry.get("matcher"), entry.get("handler")
        for group in hooks.get(event, []):
            if group.get("matcher") != matcher:
                continue
            handlers = group.get("hooks", [])
            if handler in handlers:
                handlers.remove(handler)
                removed += 1
                if not handlers:
                    emptied.append(id(group))
                break
    for event in list(hooks):  # prune only groups this call emptied
        hooks[event] = [g for g in hooks[event] if id(g) not in emptied]
        if not hooks[event]:
            del hooks[event]
    if "hooks" in settings and not settings["hooks"]:
        del settings["hooks"]
    return removed


def add_registration(settings: Dict[str, Any], reg: Registration) -> bool:
    """Add one handler unless an identical one exists. True when added."""
    event, matcher, handler = reg
    groups = settings.setdefault("hooks", {}).setdefault(event, [])
    for group in groups:
        if group.get("matcher") == matcher and handler in group.get("hooks", []):
            return False
    for group in groups:
        if group.get("matcher") == matcher:
            group.setdefault("hooks", []).append(handler)
            return True
    group: Dict[str, Any] = {} if matcher is None else {"matcher": matcher}
    group["hooks"] = [handler]
    groups.append(group)
    return True


def merge_settings(settings_path: Path, fragment_path: Path, manifest_path: Path) -> int:
    """Body of merge-settings."""
    fragment = load_json_object(fragment_path, missing_ok=False)
    check_shape(fragment, fragment_path.name)
    with manifest_lock(manifest_path):
        manifest = Manifest.load(manifest_path)
        settings = load_json_object(settings_path, missing_ok=True)
        check_shape(settings, settings_path.name)
        before = json.dumps(settings, sort_keys=True)
        record = manifest.settings.get(key_for(settings_path), {})

        previous = list(record.get("hooks", []))
        wanted = [{"event": e, "matcher": m, "handler": h} for e, m, h in registrations(fragment)]
        # Retract only what the kit no longer ships: kept handlers stay in place.
        removed = remove_owned(settings, [entry for entry in previous if entry not in wanted])
        owned_hooks = []
        added = 0
        for entry in wanted:
            reg = (entry["event"], entry["matcher"], entry["handler"])
            if add_registration(settings, reg):
                added += 1
                owned_hooks.append(entry)
            elif entry in previous:
                owned_hooks.append(entry)

        owned_perms = merge_permissions(settings, fragment, record.get("permissions", {}))
        prior_env = record.get("env")
        owned_env = merge_env(settings, fragment,
                              prior_env if isinstance(prior_env, dict) else {})

        changed = json.dumps(settings, sort_keys=True) != before
        saved = None
        if changed:
            text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
            saved = atomic_write(settings_path, text.encode("utf-8"))
        manifest.settings[key_for(settings_path)] = {
            "hooks": owned_hooks, "permissions": owned_perms, "env": owned_env,
        }
        manifest.save()
    status = "changed" if changed else "unchanged"
    note = f", backup {saved.name}" if saved else ""
    print(f"settings {status}: +{added} -{removed} hooks{note}")
    return OK


def merge_permissions(settings: Dict[str, Any], fragment: Dict[str, Any],
                      owned: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """Union permission rules; retract rules the kit added and no longer ships."""
    wanted = fragment.get("permissions", {})
    perms = settings.get("permissions", {})
    result: Dict[str, List[str]] = {}
    for key in PERMISSION_KEYS:
        rules = list(perms.get(key, []))
        new = list(wanted.get(key, []))
        previous = list(owned.get(key, []))
        rules = [r for r in rules if not (r in previous and r not in new)]
        mine = [r for r in previous if r in new]
        for rule in new:
            if rule not in rules:
                rules.append(rule)
                mine.append(rule)
        if rules:
            settings.setdefault("permissions", {})[key] = rules
        elif key in perms:
            del perms[key]
        if mine:
            result[key] = mine
    if "permissions" in settings and not settings["permissions"]:
        del settings["permissions"]
    return result


def merge_env(settings: Dict[str, Any], fragment: Dict[str, Any],
              owned: Dict[str, Any]) -> Dict[str, Any]:
    """Merge kit env keys; an operator value always wins.

    owned maps each kit key to the value the kit last wrote. A key whose current
    value still equals that value is the kit's: it is updated or retracted. A
    key the operator changed is released and never touched again.
    """
    env = settings.get("env", {})
    wanted = fragment.get("env", {})
    mine: Dict[str, Any] = {}
    for key, installed in owned.items():
        if key in env and env[key] != installed:
            continue  # the operator changed it: theirs now
        if key not in wanted:
            env.pop(key, None)
        else:
            env[key] = wanted[key]
            mine[key] = wanted[key]
    for key, value in wanted.items():
        if key not in mine and key not in owned and key not in env:
            env[key] = value
            mine[key] = value
    if env:
        settings["env"] = env
    elif "env" in settings:
        del settings["env"]
    return mine


# --------------------------------------------------------------- marker block


def marker_lines(name: str) -> Tuple[str, str]:
    """Begin / end marker text for a block name."""
    return f"<!-- {name}:begin -->", f"<!-- {name}:end -->"


def replace_block(text: str, body: str, name: str) -> str:
    """Return text with the named block inserted or replaced (pure function)."""
    begin, end = marker_lines(name)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    stripped = [line.rstrip("\r\n") for line in lines]
    begins = [i for i, line in enumerate(stripped) if line.strip() == begin]
    ends = [i for i, line in enumerate(stripped) if line.strip() == end]
    stray = [i for i, line in enumerate(stripped)
             if (begin in line or end in line) and i not in begins and i not in ends]
    if stray:
        raise Refused(f"marker for '{name}' shares a line with other text (line {stray[0] + 1})")
    if len(begins) > 1 or len(ends) > 1:
        raise Refused(f"duplicate '{name}' markers")
    if len(begins) != len(ends):
        raise Refused(f"unpaired '{name}' marker")
    body_lines = [line.rstrip("\r") for line in body.rstrip("\r\n").split("\n")] if body.strip() else []
    if any(begin in line or end in line for line in body_lines):
        raise Refused(f"block content contains a '{name}' marker")
    block = [begin] + body_lines + [end]
    block_text = "".join(line + newline for line in block)
    if not begins:
        if not text:
            return block_text
        sep = "" if text.endswith(("\n", "\r\n")) else newline
        return text + sep + newline + block_text
    start, stop = begins[0], ends[0]
    if stop < start:
        raise Refused(f"'{name}' end marker comes before begin marker")
    tail = "".join(lines[stop + 1:])
    last = lines[stop]
    if not last.endswith(("\n", "\r")):  # block was the last line, no newline after it
        block_text = block_text[: -len(newline)]
    return "".join(lines[:start]) + block_text + tail


def marker_block(target: Path, content_file: Path, name: str) -> int:
    """Body of marker-block."""
    body = content_file.read_text(encoding="utf-8")
    raw = target.read_bytes() if target.exists() else b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refused(f"{target.name} is not UTF-8; left untouched") from exc
    new = replace_block(text, body, name)
    if new == text:
        print(f"{target.name}: block '{name}' unchanged")
        return OK
    saved = atomic_write(target, new.encode("utf-8"), backup=bool(raw))
    note = f", backup {saved.name}" if saved else ""
    print(f"{target.name}: block '{name}' written{note}")
    return OK


# --------------------------------------------------------------- install-file


def install_file(src: Path, dst: Path, manifest_path: Path) -> int:
    """Body of install-file. Prints one status word: new|upgraded|same|modified|foreign."""
    data = src.read_bytes()
    digest = sha256(data)
    with manifest_lock(manifest_path):
        manifest = Manifest.load(manifest_path)
        key = key_for(dst)
        recorded = manifest.files.get(key)
        if dst.is_symlink() or (dst.exists() and not dst.is_file()):
            status = "foreign"
        elif not dst.exists():
            atomic_write(dst, data, backup=False)
            os.chmod(str(dst), (src.stat().st_mode & 0o777) | 0o600)
            status = "new"
        else:
            current = sha256(dst.read_bytes())
            if current == digest:
                status = "same"
            elif recorded is None:
                status = "foreign"
            elif current == recorded:
                atomic_write(dst, data)
                os.chmod(str(dst), (src.stat().st_mode & 0o777) | 0o600)
                status = "upgraded"
            else:
                status = "modified"
        if status in ("new", "upgraded", "same"):
            manifest.files[key] = digest
            manifest.save()
    print(f"{status} {dst}")
    return OK


# ----------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    """CLI definition."""
    parser = argparse.ArgumentParser(prog="kit-config.py")
    sub = parser.add_subparsers(dest="command", required=True)
    merge = sub.add_parser("merge-settings")
    merge.add_argument("settings", type=Path)
    merge.add_argument("fragment", type=Path)
    merge.add_argument("--manifest", type=Path, required=True)
    block = sub.add_parser("marker-block")
    block.add_argument("file", type=Path)
    block.add_argument("content_file", type=Path)
    block.add_argument("--name", default="agent-kit")
    inst = sub.add_parser("install-file")
    inst.add_argument("src", type=Path)
    inst.add_argument("dst", type=Path)
    inst.add_argument("--manifest", type=Path, required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Dispatch; Refused -> exit 1 with a one-line reason on stderr."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "merge-settings":
            return merge_settings(args.settings, args.fragment, args.manifest)
        if args.command == "marker-block":
            return marker_block(args.file, args.content_file, args.name)
        return install_file(args.src, args.dst, args.manifest)
    except Refused as exc:
        sys.stderr.write(f"kit-config: refused: {exc}\n")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
