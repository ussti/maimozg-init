#!/usr/bin/env python3
"""Installation ownership and safe writes for the agent kit.

Every file the kit touches outside its own payload goes through this helper,
so reinstalling and upgrading never clobber the operator's own content.

Subcommands:
    merge-settings SETTINGS FRAGMENT --manifest M [--check]
        Merge kit hooks / permissions / env from FRAGMENT into SETTINGS.
        Handlers the kit added last time (recorded in M) are removed first,
        so a changed command never leaves an obsolete hook behind. Unrelated
        settings and handlers are preserved byte-for-byte in meaning.
    marker-block FILE CONTENT_FILE [--name agent-kit] [--check]
        Insert or replace one marked block in FILE. Markers sit on their own
        lines. Duplicate, reversed or unpaired markers -> error, no write.
    --check on either: validate the inputs exactly as a real run would and
        write nothing, so an installer can refuse before it touches anything.
    install-file SRC DST --manifest M
        Copy a kit file. Missing -> copy. Unchanged since the kit wrote it ->
        upgrade. Edited by the operator -> keep and report "modified".
        Present but never written by the kit -> keep and report "foreign".
    install-tree SRC DST --manifest M [--unit]
        install-file for every regular file under SRC (symlinks skipped).
        --unit: DST is one skill; if it exists, holds no kit-recorded file and
        differs from SRC, it belongs to someone else and is left whole.
    render SRC OUT [--var NAME=value ...]
        Fill {{NAME}} placeholders literally. A placeholder left without a
        value -> refused, OUT not written.

Exit codes: 0 = done (including "nothing to change"), 1 = refused (malformed
input, conflicting markers); on 1 nothing is written. Every changed file gets
a collision-safe backup next to it before it is replaced; writes are atomic.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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


def merge_settings(settings_path: Path, fragment_path: Path, manifest_path: Path,
                   check: bool = False) -> int:
    """Body of merge-settings. check=True only validates the inputs, writes nothing."""
    fragment = load_json_object(fragment_path, missing_ok=False)
    check_shape(fragment, fragment_path.name)
    if check:
        check_shape(load_json_object(settings_path, missing_ok=True), settings_path.name)
        if manifest_path.exists():
            Manifest.load(manifest_path)
        print(f"settings {settings_path.name}: ok")
        return OK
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


def marker_block(target: Path, content_file: Path, name: str, check: bool = False) -> int:
    """Body of marker-block. check=True only validates the markers, writes nothing."""
    body = content_file.read_text(encoding="utf-8")
    raw = target.read_bytes() if target.exists() else b""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refused(f"{target.name} is not UTF-8; left untouched") from exc
    new = replace_block(text, body, name)
    if check:
        print(f"{target.name}: block '{name}' ok")
        return OK
    if new == text:
        print(f"{target.name}: block '{name}' unchanged")
        return OK
    saved = atomic_write(target, new.encode("utf-8"), backup=bool(raw))
    note = f", backup {saved.name}" if saved else ""
    print(f"{target.name}: block '{name}' written{note}")
    return OK


# --------------------------------------------------------------- install-file


STATUSES = ("new", "upgraded", "same", "modified", "foreign")
OWNED_STATUSES = ("new", "upgraded", "same")


def install_one(src: Path, dst: Path, manifest: Manifest) -> str:
    """Install one file under an already held manifest lock; return its status."""
    data = src.read_bytes()
    digest = sha256(data)
    mode = (src.stat().st_mode & 0o777) | 0o600
    recorded = manifest.files.get(key_for(dst))
    if dst.is_symlink() or (dst.exists() and not dst.is_file()):
        return "foreign"
    if not dst.exists():
        atomic_write(dst, data, backup=False)
        os.chmod(str(dst), mode)
        status = "new"
    else:
        current = sha256(dst.read_bytes())
        if current == digest:
            status = "same"
        elif recorded is None:
            return "foreign"
        elif current == recorded:
            atomic_write(dst, data)
            os.chmod(str(dst), mode)
            status = "upgraded"
        else:
            return "modified"
    manifest.files[key_for(dst)] = digest
    return status


def install_file(src: Path, dst: Path, manifest_path: Path) -> int:
    """Body of install-file. Prints one status word: new|upgraded|same|modified|foreign."""
    with manifest_lock(manifest_path):
        manifest = Manifest.load(manifest_path)
        status = install_one(src, dst, manifest)
        if status in OWNED_STATUSES:
            manifest.save()
    print(f"{status} {dst}")
    return OK


# --------------------------------------------------------------- install-tree


def tree_files(src: Path) -> List[Path]:
    """Regular files under src, relative and sorted; symlinks are skipped."""
    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(str(src)):
        base = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not (base / d).is_symlink())
        for name in sorted(filenames):
            path = base / name
            if path.is_file() and not path.is_symlink():
                out.append(path.relative_to(src))
    return out


def crosses_symlink(root: Path, rel: Path) -> bool:
    """True when root or a directory between root and root/rel is a symlink."""
    probe = root
    if probe.is_symlink():
        return True
    for part in rel.parts[:-1]:
        probe = probe / part
        if probe.is_symlink():
            return True
    return False


def unit_entries(root: Path) -> List[Path]:
    """Every non-directory entry under root, symlinks included, relative and sorted."""
    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(str(root)):
        base = Path(dirpath)
        links = [d for d in dirnames if (base / d).is_symlink()]
        dirnames[:] = [d for d in dirnames if d not in links]
        out.extend((base / name).relative_to(root) for name in filenames + links)
    return sorted(out)


def foreign_unit(src: Path, dst: Path, rels: List[Path], manifest: Manifest) -> bool:
    """A present unit the kit never wrote is someone else's.

    The one exception is an exact copy of the kit unit (same file set, same bytes),
    e.g. left by an interrupted install: adopting it overwrites nothing of theirs.
    """
    if dst.is_symlink() or (dst.exists() and not dst.is_dir()):
        return True
    if not dst.exists():
        return False
    if any(key_for(dst / rel) in manifest.files for rel in rels):
        return False
    if unit_entries(dst) != sorted(rels):
        return True
    for rel in rels:
        target = dst / rel
        if crosses_symlink(dst, rel) or not target.is_file() or target.is_symlink():
            return True
        if sha256(target.read_bytes()) != sha256((src / rel).read_bytes()):
            return True
    return False


def install_tree(src: Path, dst: Path, manifest_path: Path, unit: bool) -> int:
    """Body of install-tree: install every file of src under dst.

    With unit=True the directory is one skill: when it already exists, was never
    written by the kit and differs from the kit copy, it is left whole.
    """
    if not src.is_dir():
        raise Refused(f"{src.name} is not a directory")
    rels = tree_files(src)
    counts = {status: 0 for status in STATUSES}
    with manifest_lock(manifest_path):
        manifest = Manifest.load(manifest_path)
        if unit and foreign_unit(src, dst, rels, manifest):
            print(f"foreign {dst} (kept whole)")
            return OK
        for rel in rels:
            target = dst / rel
            status = "foreign" if crosses_symlink(dst, rel) else install_one(src / rel, target,
                                                                             manifest)
            counts[status] += 1
            if status in ("modified", "foreign"):
                print(f"{status} {target}")
        manifest.save()
    summary = ", ".join(f"{status} {counts[status]}" for status in STATUSES)
    print(f"tree {dst}: {summary}")
    return OK


# --------------------------------------------------------------------- render

PLACEHOLDER = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")
VAR_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def parse_vars(pairs: List[str]) -> Dict[str, str]:
    """Turn NAME=value pairs into a dict; refuse malformed names."""
    out: Dict[str, str] = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not VAR_NAME.match(name):
            raise Refused(f"bad --var '{name}': expected NAME=value with an upper-case NAME")
        if PLACEHOLDER.search(value):
            raise Refused(f"--var {name} value contains a placeholder")
        out[name] = value
    return out


def render(src: Path, out: Path, pairs: List[str]) -> int:
    """Body of render: fill {{NAME}} placeholders literally; leftovers refuse."""
    values = parse_vars(pairs)
    text = src.read_text(encoding="utf-8")
    result = PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), text)
    left = sorted(set(PLACEHOLDER.findall(result)))
    if left:
        raise Refused(f"{src.name}: no value for {', '.join(left)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result, encoding="utf-8")
    os.chmod(str(out), (src.stat().st_mode & 0o777) | 0o600)
    return OK


def enable_plugin(settings_path: Path, plugin: str, repo: str) -> int:
    """Body of enable-plugin: declare a plugin so Claude Code fetches it on next start.

    Prints one word: enabled (written now), present (the plugin, from any marketplace,
    is already enabled), disabled (the operator turned it off; left as is).
    """
    name, _, marketplace = plugin.partition("@")
    if not name or not marketplace:
        raise Refused(f"plugin must be name@marketplace, got {plugin!r}")
    settings = load_json_object(settings_path, missing_ok=True)
    enabled = settings.get("enabledPlugins", {})
    known = settings.get("extraKnownMarketplaces", {})
    if not isinstance(enabled, dict):
        raise Refused(f"{settings_path.name}: 'enabledPlugins' is not an object")
    if not isinstance(known, dict):
        raise Refused(f"{settings_path.name}: 'extraKnownMarketplaces' is not an object")
    states = [v for k, v in enabled.items() if k.partition("@")[0] == name]
    if any(v is True for v in states):
        print("present")
        return OK
    if states:
        print("disabled")
        return OK
    enabled[plugin] = True
    settings["enabledPlugins"] = enabled
    if marketplace not in known:
        known[marketplace] = {"source": {"source": "github", "repo": repo}}
        settings["extraKnownMarketplaces"] = known
    text = json.dumps(settings, indent=2, ensure_ascii=False) + "\n"
    atomic_write(settings_path, text.encode("utf-8"))
    print("enabled")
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
    merge.add_argument("--check", action="store_true")
    block = sub.add_parser("marker-block")
    block.add_argument("file", type=Path)
    block.add_argument("content_file", type=Path)
    block.add_argument("--name", default="agent-kit")
    block.add_argument("--check", action="store_true")
    inst = sub.add_parser("install-file")
    inst.add_argument("src", type=Path)
    inst.add_argument("dst", type=Path)
    inst.add_argument("--manifest", type=Path, required=True)
    tree = sub.add_parser("install-tree")
    tree.add_argument("src", type=Path)
    tree.add_argument("dst", type=Path)
    tree.add_argument("--manifest", type=Path, required=True)
    tree.add_argument("--unit", action="store_true")
    rend = sub.add_parser("render")
    rend.add_argument("src", type=Path)
    rend.add_argument("out", type=Path)
    rend.add_argument("--var", action="append", default=[])
    plug = sub.add_parser("enable-plugin")
    plug.add_argument("settings", type=Path)
    plug.add_argument("plugin")
    plug.add_argument("--marketplace-repo", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Dispatch; Refused -> exit 1 with a one-line reason on stderr."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "merge-settings":
            return merge_settings(args.settings, args.fragment, args.manifest, args.check)
        if args.command == "marker-block":
            return marker_block(args.file, args.content_file, args.name, args.check)
        if args.command == "install-tree":
            return install_tree(args.src, args.dst, args.manifest, args.unit)
        if args.command == "render":
            return render(args.src, args.out, args.var)
        if args.command == "enable-plugin":
            return enable_plugin(args.settings, args.plugin, args.marketplace_repo)
        return install_file(args.src, args.dst, args.manifest)
    except Refused as exc:
        sys.stderr.write(f"kit-config: refused: {exc}\n")
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
