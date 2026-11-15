#!/usr/bin/env python3
"""Memory maintenance over every registered project, and its opt-in schedule.

Subcommands (reached through `agent-kit`):
    maintain [--only PATH] [--dry-run]
        For each project in ~/.claude/agent-kit/projects.json run, in order:
        rotate-warm, trim-hot, compress-warm, memory-rotate (AGENT_WS=<project>/.claude).
        A missing or non-kit project is skipped, one failing project does not stop the
        rest, and a second run while one is in progress exits at once. Legacy agent
        workspaces are never touched: only registered projects are processed.
        Also warns when the global LEARNINGS.md (loaded in every session) grows large.
    cron install [--at HH:MM] [--dry-run] | cron remove | cron show
        One daily crontab line running `agent-kit maintain`, inside a tagged block.
        Other crontab lines, including legacy per-agent blocks, are kept as they are.
        PATH for the job is resolved at install time (cron runs with a minimal one).

Exit codes: 0 = done, 1 = some project failed or the request was refused.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

OK = 0
FAILED = 1
STEPS = ("rotate-warm.sh", "trim-hot.sh", "compress-warm.sh", "memory-rotate.sh")
STEP_TIMEOUT_SECONDS = 300  # AGENT_KIT_STEP_TIMEOUT overrides (tests)
KILL_WAIT_SECONDS = 5
LEARNINGS_WARN_BYTES = 8192
CRON_TAG = "# local-agent-kit:global"
CRON_DEFAULT_AT = "13:00"  # daytime: cron skips runs while the computer sleeps
NO_CRONTAB = re.compile(r"no crontab", re.IGNORECASE)
UNSAFE_CRON_CHARS = ('"', "%", "\n", "\\", "$", "`")
SCRIPTS = Path(__file__).resolve().parent


class Refused(Exception):
    """A request maintain will not act on; nothing was changed."""


def kit_home() -> Path:
    """The installed global layer."""
    return Path.home() / ".claude" / "agent-kit"


def scaffold() -> ModuleType:
    """project-scaffold.py, for the one registry reader."""
    spec = importlib.util.spec_from_file_location("project_scaffold",
                                                  SCRIPTS / "project-scaffold.py")
    if spec is None or spec.loader is None:
        raise Refused("project-scaffold.py missing; re-run install.sh")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve their module by name
    spec.loader.exec_module(module)
    return module


def real_dir(path: Path) -> bool:
    """A directory that is not a symlink."""
    return path.is_dir() and not path.is_symlink()


# ------------------------------------------------------------------ maintain


@dataclass
class Outcome:
    """Result for one project."""

    project: str
    status: str  # ok | failed | skipped
    detail: str = ""


def step_timeout() -> int:
    """Seconds one step may run."""
    try:
        return max(1, int(os.environ.get("AGENT_KIT_STEP_TIMEOUT", STEP_TIMEOUT_SECONDS)))
    except ValueError:
        return STEP_TIMEOUT_SECONDS


def run_step(script: Path, env: Dict[str, str]) -> Tuple[int, str]:
    """Run one step in its own process group; on timeout kill the whole group.

    A timeout that killed only bash would leave its children writing memory files and
    holding the stderr pipe open.
    """
    proc = subprocess.Popen(["bash", str(script)], env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)
    try:
        _, stderr = proc.communicate(timeout=step_timeout())
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            proc.communicate(timeout=KILL_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            pass
        raise
    return proc.returncode, stderr


def maintain_project(project: Path, dry_run: bool) -> Outcome:
    """Run the four memory steps for one project; stop at its first failing step."""
    workspace = project / ".claude"
    if not project.is_dir():
        return Outcome(str(project), "skipped", "missing")
    if not real_dir(workspace) or not real_dir(workspace / "core"):
        return Outcome(str(project), "skipped", "no .claude/core (not a kit project)")
    if dry_run:
        return Outcome(str(project), "ok", "would run " + ", ".join(STEPS))
    env = dict(os.environ, AGENT_WS=str(workspace), HANDOFF_STALE_HOURS="0")
    for step in STEPS:
        script = SCRIPTS / step
        try:
            code, stderr = run_step(script, env)
        except subprocess.TimeoutExpired:
            return Outcome(str(project), "failed", f"{step} timed out")
        except OSError as exc:
            return Outcome(str(project), "failed", f"{step}: {exc}")
        if code != 0:
            tail = (stderr.strip().splitlines() or [""])[-1][:200]
            return Outcome(str(project), "failed", f"{step} exit {code} {tail}")
    return Outcome(str(project), "ok")


def learnings_warning(home: Path) -> Optional[str]:
    """A note when the global journal, loaded into every session, grows large."""
    journal = home / "core" / "LEARNINGS.md"
    try:
        size = journal.stat().st_size
    except OSError:
        return None
    if size <= LEARNINGS_WARN_BYTES:
        return None
    return (f"warning: global {journal} is {size // 1024} KB and is loaded into every "
            "session; merge or drop rows that no longer apply")


def cmd_maintain(only: Optional[str], dry_run: bool) -> int:
    """Body of `agent-kit maintain`."""
    home = kit_home()
    home.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(str(home / ".maintain.lock"),
                      os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("agent-kit maintain: another run is in progress; nothing to do")
            return OK
        projects = scaffold().load_registry(home / "projects.json")
        if only is not None:
            wanted = str(Path(only).expanduser().resolve())
            projects = [p for p in projects if p == wanted]
            if not projects:
                raise Refused(f"{wanted} is not registered; run: agent-kit new {wanted}")
        failed = 0
        seen = set()
        for raw in projects:
            if raw in seen:
                continue
            seen.add(raw)
            outcome = maintain_project(Path(raw), dry_run)
            failed += outcome.status == "failed"
            detail = f" -- {outcome.detail}" if outcome.detail else ""
            print(f"{outcome.status:8} {outcome.project}{detail}")
        warning = learnings_warning(home)
        if warning:
            print(warning)
        print(f"maintain: {len(seen)} project(s), {failed} failed")
        return FAILED if failed else OK
    finally:
        os.close(lock_fd)


# ---------------------------------------------------------------------- cron


def read_crontab() -> str:
    """The current crontab; empty if the user has none. Any other error refuses."""
    if shutil.which("crontab") is None:
        raise Refused("crontab not found on PATH; run `agent-kit maintain` by hand")
    result = subprocess.run(["crontab", "-l"], capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return result.stdout
    if NO_CRONTAB.search(result.stderr):
        return ""
    raise Refused(f"crontab -l failed: {result.stderr.strip()}; crontab left unchanged")


@contextmanager
def cron_lock() -> Iterator[None]:
    """Serialize crontab read-modify-write between concurrent `agent-kit cron` runs."""
    home = kit_home()
    home.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(home / ".cron.lock"),
                 os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused("another `agent-kit cron` change is in progress; "
                          "crontab left unchanged") from None
        yield
    finally:
        os.close(fd)


def write_crontab(text: str, expected: str) -> None:
    """Replace the crontab with text, unless it changed since it was read as expected."""
    if read_crontab() != expected:
        raise Refused("crontab changed while editing; crontab left unchanged, run again")
    result = subprocess.run(["crontab", "-"], input=text, capture_output=True, text=True,
                            check=False)
    if result.returncode != 0:
        raise Refused(f"crontab - failed: {result.stderr.strip()}")


def without_block(text: str) -> str:
    """text minus this kit's tagged block (exact-line match), other lines untouched."""
    kept, skipping = [], False
    for line in text.splitlines():
        if line == f"{CRON_TAG} START":
            if skipping:
                raise Refused("crontab has a nested kit START marker; fix it by hand "
                              "(crontab -e), crontab left unchanged")
            skipping = True
            continue
        if line == f"{CRON_TAG} END":
            if not skipping:
                raise Refused("crontab has a kit END marker without START; fix it by hand "
                              "(crontab -e), crontab left unchanged")
            skipping = False
            continue
        if not skipping:
            kept.append(line)
    if skipping:
        raise Refused("crontab has a kit START marker without END; fix it by hand "
                      "(crontab -e), crontab left unchanged")
    while kept and not kept[-1].strip():
        kept.pop()
    return "\n".join(kept) + ("\n" if kept else "")


def job_path() -> str:
    """PATH for the cron job: where python3, bash and node live now, then the system."""
    dirs: List[str] = []
    for tool in ("python3", "bash", "node", "crontab"):
        found = shutil.which(tool)
        if found:
            parent = str(Path(found).parent)
            if parent not in dirs:
                dirs.append(parent)
    for system in ("/usr/bin", "/bin"):
        if system not in dirs:
            dirs.append(system)
    return ":".join(dirs)


def cron_block(at: str) -> str:
    """The tagged block with one daily maintain line."""
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", at)
    if not match:
        raise Refused(f"--at {at!r} is not HH:MM")
    hour, minute = int(match.group(1)), int(match.group(2))
    home = kit_home()
    command = home / "bin" / "agent-kit"
    log = home / "logs" / "maintain.log"
    path = job_path()
    for value in (str(command), str(log), path):
        if any(ch in value for ch in UNSAFE_CRON_CHARS):
            raise Refused(f"path {value!r} has characters cron cannot run safely")
    line = (f'{minute} {hour} * * * PATH="{path}" "{command}" maintain '
            f'>> "{log}" 2>&1')
    return f"{CRON_TAG} START\n{line}\n{CRON_TAG} END\n"


def cmd_cron(action: str, at: str, dry_run: bool) -> int:
    """Body of `agent-kit cron install|remove|show`."""
    if action == "show":
        current = read_crontab()
        inside = [line for line in current.splitlines() if line.startswith(CRON_TAG)]
        print(current if inside else "agent-kit: no maintenance job installed", end="")
        if not inside:
            print()
        return OK
    with cron_lock():
        current = read_crontab()
        rest = without_block(current)
        if action == "remove":
            if rest == current:
                print("agent-kit: no maintenance job installed; nothing removed")
                return OK
            if not dry_run:
                write_crontab(rest, current)
            print("agent-kit: maintenance job removed" + (" (dry run)" if dry_run else ""))
            return OK
        block = cron_block(at)
        new = (rest + "\n" if rest else "") + block
        if dry_run:
            print("# would install into crontab:")
            print(block, end="")
            return OK
        (kit_home() / "logs").mkdir(parents=True, exist_ok=True)
        write_crontab(new, current)
        print(f"agent-kit: daily maintenance at {at} installed. Check: crontab -l")
        return OK


# ----------------------------------------------------------------------- cli


def build_parser() -> argparse.ArgumentParser:
    """CLI definition."""
    parser = argparse.ArgumentParser(prog="agent-kit", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("maintain", help="memory maintenance for registered projects")
    run.add_argument("--only", metavar="PATH", help="one registered project")
    run.add_argument("--dry-run", action="store_true")
    cron = sub.add_parser("cron", help="opt-in daily schedule for maintain")
    cron.add_argument("action", choices=("install", "remove", "show"))
    cron.add_argument("--at", default=CRON_DEFAULT_AT, metavar="HH:MM")
    cron.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entry point."""
    args = build_parser().parse_args(argv)
    try:
        if args.command == "maintain":
            return cmd_maintain(args.only, args.dry_run)
        return cmd_cron(args.action, args.at, args.dry_run)
    except Exception as exc:  # noqa: BLE001 -- Refused, broken registry, OS errors
        reason = exc if isinstance(exc, Refused) else f"{exc.__class__.__name__}: {exc}"
        print(f"agent-kit: refused: {reason}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
