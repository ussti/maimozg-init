#!/usr/bin/env python3
"""agent-kit: start a project from the kit structure.

Commands:
    new [PATH] [--name NAME] [--adopt]
        Give PATH (default: current directory) per-project memory:
        .claude/core/{MEMORY.md, warm/decisions.md, hot/recent.md, hot/handoff.md, archive/},
        a marked import block in the project's CLAUDE.md, the memory hooks in
        .claude/settings.local.json (machine-local, never committed) and .gitignore lines
        for local memory and logs. Then the project is registered for maintenance.
        A CLAUDE.md the kit did not create (root or .claude/) is refused unless --adopt:
        adopt keeps it and only adds the import block. Re-running changes nothing.
    list
        Registered projects, one per line; a missing one is marked.

Exit codes: 0 = done, 1 = refused (nothing written, registry unchanged).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, List, Optional

OK = 0
REFUSED = 1
ROOT = Path(__file__).resolve().parents[1]
KC = ROOT / "scripts" / "kit-config.py"
TEMPLATES = ROOT / "templates"
BLOCK_NAME = "agent-kit-project"
REGISTRY_VERSION = 1
MEMORY_FILES = {
    "core/MEMORY.md": "core/MEMORY.md.template",
    "core/LEARNINGS.md": "project/LEARNINGS.md.template",
    "core/warm/decisions.md": "core/warm/decisions.md.template",
    "core/hot/recent.md": "core/hot/recent.md.template",
    "core/hot/handoff.md": "core/hot/handoff.md.template",
}
EMPTY_DIRS = ("core/archive", "logs", "backups")
GITIGNORE_HEADER = "# agent-kit: local memory, logs and machine settings"
GITIGNORE_LINES = (
    ".claude/settings.local.json",
    ".claude/logs/",
    ".claude/backups/",
    ".claude/core/hot/",
    "*.bak-agent-kit-*",
)


class Refused(Exception):
    """Input the scaffold will not act on; nothing has been written."""


def kit_home() -> Path:
    """The installed global layer."""
    return Path.home() / ".claude" / "agent-kit"


# ------------------------------------------------------------------ registry


@contextmanager
def registry_lock(path: Path) -> Iterator[None]:
    """Serialize concurrent writers of the registry."""
    lock = path.with_name(path.name + ".lock")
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


def load_registry(path: Path) -> List[str]:
    """Registered project paths; a missing registry is empty, a broken one refused."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise Refused(f"registry {path} is not valid JSON; fix or remove it") from exc
    projects = raw.get("projects") if isinstance(raw, dict) else None
    if not isinstance(projects, list) or not all(isinstance(p, str) for p in projects):
        raise Refused(f"registry {path} has no list of project paths; fix or remove it")
    return projects


def register(path: Path, project: Path) -> bool:
    """Add project to the registry atomically. True if it was not there yet."""
    with registry_lock(path):
        projects = load_registry(path)
        if str(project) in projects:
            return False
        projects.append(str(project))
        body = json.dumps({"version": REGISTRY_VERSION, "projects": projects},
                          indent=2, ensure_ascii=False) + "\n"
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, str(path))
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    return True


# ------------------------------------------------------------------- project


@dataclass
class Plan:
    """What `new` will do to one project, decided before anything is written."""

    project: Path
    name: str
    instructions: Path
    create_instructions: bool
    block: str


def canonical(raw: str) -> Path:
    """Absolute, symlink-free project path; newlines would break the registry."""
    if "\n" in raw or "\r" in raw:
        raise Refused("project path contains a newline")
    path = Path(raw).expanduser()
    path = Path(os.path.realpath(str(path)))
    if path.exists() and not path.is_dir():
        raise Refused(f"{path} exists and is not a directory")
    return path


def has_block(path: Path) -> bool:
    """The file carries the kit's project block."""
    if not path.is_file():
        return False
    return f"<!-- {BLOCK_NAME}:begin -->" in path.read_text(encoding="utf-8", errors="replace")


def block_body(core: str) -> str:
    """Import lines; core is the memory folder relative to the instructions file."""
    return (
        "## Project memory\n"
        "Kept by the agent kit. Edit the files themselves, not these lines.\n"
        f"@{core}/warm/decisions.md\n"
        f"@{core}/hot/handoff.md\n"
    )


def make_plan(project: Path, name: Optional[str], adopt: bool) -> Plan:
    """Pick the instructions file; refuse someone else's CLAUDE.md without --adopt."""
    root_md = project / "CLAUDE.md"
    alt_md = project / ".claude" / "CLAUDE.md"
    for candidate in (root_md, alt_md):
        if candidate.is_symlink() or (candidate.exists() and not candidate.is_file()):
            raise Refused(f"{candidate} is not a regular file; left untouched")
    owned = [p for p in (root_md, alt_md) if has_block(p)]
    present = [p for p in (root_md, alt_md) if p.exists()]
    if owned:
        target = owned[0]
    elif present:
        if not adopt:
            raise Refused(f"{present[0]} already exists; run again with --adopt to keep it "
                          "and add only the project memory")
        target = present[0]
    else:
        target = root_md
    title = name or project.name
    if "\n" in title or "\r" in title:
        raise Refused("project name contains a newline")
    core = ".claude/core" if target == root_md else "core"
    return Plan(project, title, target, not target.exists(), block_body(core))


def kc(*args: str) -> str:
    """Run kit-config; its refusal becomes ours."""
    result = subprocess.run([sys.executable, str(KC), *args],
                            capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise Refused(result.stderr.strip() or f"kit-config {args[0]} failed")
    return result.stdout.strip()


def render_instructions(plan: Plan) -> str:
    """Project CLAUDE.md from the template."""
    template = (TEMPLATES / "project" / "CLAUDE.md.template").read_text(encoding="utf-8")
    return template.replace("{{PROJECT_NAME}}", plan.name)


def check_destinations(project: Path) -> None:
    """Every path the scaffold writes must be absent or of the right kind, never a symlink.

    A symlinked .claude, core/ or .gitignore would carry the writes outside the project;
    a file where a folder belongs would fail halfway. Both are refused before any write.
    """
    claude = project / ".claude"
    dirs = {claude, claude / "core", claude / "core" / "warm", claude / "core" / "hot"}
    dirs.update(claude / rel for rel in EMPTY_DIRS)
    files = {claude / rel for rel in MEMORY_FILES}
    files.update((claude / "settings.local.json", project / ".gitignore"))
    for path in sorted(dirs | files):
        if path.is_symlink():
            raise Refused(f"{path} is a symlink; the kit writes only inside the project")
        if not path.exists():
            continue
        if path in dirs and not path.is_dir():
            raise Refused(f"{path} exists and is not a directory")
        if path in files and not path.is_file():
            raise Refused(f"{path} exists and is not a regular file")
    ignore = project / ".gitignore"
    if ignore.exists():
        try:
            ignore.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise Refused(f"{ignore} is not UTF-8; left untouched") from exc


def update_gitignore(project: Path) -> int:
    """Append the kit's ignore lines that are missing. Returns how many were added."""
    path = project / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    present = {line.strip() for line in text.splitlines()}
    missing = [line for line in GITIGNORE_LINES if line not in present]
    if not missing:
        return 0
    chunk = "" if not text or text.endswith("\n") else "\n"
    chunk += ("\n" if text else "") + GITIGNORE_HEADER + "\n" + "\n".join(missing) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(chunk)
    return len(missing)


def cmd_new(raw_path: str, name: Optional[str], adopt: bool) -> int:
    """Body of `agent-kit new`."""
    home = kit_home()
    if not (home / "VERSION").is_file():
        raise Refused(f"the global layer is not installed in {home}; run install.sh first")
    project = canonical(raw_path)
    plan = make_plan(project, name, adopt)
    registry = home / "projects.json"
    manifest = home / "manifest.json"
    settings = project / ".claude" / "settings.local.json"
    fragment = TEMPLATES / "project" / "settings.json"

    with tempfile.TemporaryDirectory() as tmp:
        block_file = Path(tmp) / "block.md"
        block_file.write_text(plan.block, encoding="utf-8")
        # Preflight: every refusal happens before the first write to the project.
        load_registry(registry)
        check_destinations(project)
        if plan.create_instructions:
            # Built in the temp dir: no backup for a brand-new file, and a name that
            # breaks the markers is refused here rather than after memory is written.
            fresh = Path(tmp) / "CLAUDE.md"
            fresh.write_text(render_instructions(plan), encoding="utf-8")
            block_out = kc("marker-block", str(fresh), str(block_file), "--name", BLOCK_NAME)
        else:
            kc("marker-block", str(plan.instructions), str(block_file),
               "--name", BLOCK_NAME, "--check")
        kc("merge-settings", str(settings), str(fragment), "--manifest", str(manifest),
           "--check")

        claude = project / ".claude"
        created = []
        for rel in EMPTY_DIRS:
            (claude / rel).mkdir(parents=True, exist_ok=True)
        for rel, template in MEMORY_FILES.items():
            target = claude / rel
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((TEMPLATES / template).read_bytes())
                created.append(rel)
        if plan.create_instructions:
            plan.instructions.parent.mkdir(parents=True, exist_ok=True)
            plan.instructions.write_bytes(fresh.read_bytes())
            created.append(str(plan.instructions.relative_to(project)))
        else:
            block_out = kc("marker-block", str(plan.instructions), str(block_file),
                           "--name", BLOCK_NAME)
        settings_out = kc("merge-settings", str(settings), str(fragment),
                          "--manifest", str(manifest))
    ignored = update_gitignore(project)
    added = register(registry, project)

    print(f"project {project}")
    print(f"  created: {', '.join(created) if created else 'nothing (already set up)'}")
    print(f"  {block_out}")
    print(f"  {settings_out}")
    print(f"  .gitignore: +{ignored} lines")
    print(f"  registry: {'added' if added else 'already registered'}")
    return OK


def cmd_list() -> int:
    """Body of `agent-kit list`."""
    for raw in load_registry(kit_home() / "projects.json"):
        mark = "" if Path(raw).is_dir() else "  (missing)"
        print(f"{raw}{mark}")
    return OK


def build_parser() -> argparse.ArgumentParser:
    """CLI definition."""
    parser = argparse.ArgumentParser(prog="agent-kit", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="set up project memory in a folder")
    new.add_argument("path", nargs="?", default=".")
    new.add_argument("--name")
    new.add_argument("--adopt", action="store_true",
                     help="keep an existing CLAUDE.md and add only the memory block")
    sub.add_parser("list", help="registered projects")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "new":
            return cmd_new(args.path, args.name, args.adopt)
        return cmd_list()
    except Refused as exc:
        print(f"agent-kit: refused: {exc}", file=sys.stderr)
        return REFUSED


if __name__ == "__main__":
    sys.exit(main())
