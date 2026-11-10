"""Tests for scripts/memory-files.py and the hooks that wrap it.

Hooks are exercised through bash in a workspace whose path contains spaces,
so the same suite proves portability on Linux and macOS (bash 3.2).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
HELPER = KIT / "scripts" / "memory-files.py"
HOOKS = KIT / "hooks"
ENTRY_LIMIT = 10
OLD_SECONDS = 10 * 3600


def run_helper(*args: str, stdin: str = "") -> subprocess.CompletedProcess:
    """Run memory-files.py and capture output."""
    return subprocess.run(
        [sys.executable, str(HELPER), *args],
        input=stdin, capture_output=True, text=True, check=False,
    )


class WorkspaceCase(unittest.TestCase):
    """Base: a project dir with spaces and Unicode in its path."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="kit test "))
        self.project = self.root / "мой проект"
        self.ws = self.project / ".claude"
        self.hot = self.ws / "core" / "hot"
        self.hot.mkdir(parents=True)
        # Hooks resolve the helper via ../scripts, as in the kit home layout.
        kit = self.root / "kit"
        (kit / "hooks").mkdir(parents=True)
        (kit / "scripts").mkdir()
        for hook in ("write-handoff.sh", "precompact-backup.sh", "log-commands.sh"):
            shutil.copy(HOOKS / hook, kit / "hooks" / hook)
        shutil.copy(HELPER, kit / "scripts" / "memory-files.py")
        self.kit = kit

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def run_hook(self, name: str, stdin: str = "", **env: str) -> subprocess.CompletedProcess:
        """Run a hook with CLAUDE_PROJECT_DIR set to the test project."""
        full_env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project), **env)
        return subprocess.run(
            ["bash", str(self.kit / "hooks" / name)],
            input=stdin, capture_output=True, text=True, env=full_env, check=False,
        )


class HandoffTests(WorkspaceCase):
    """write-handoff.sh / `handoff` subcommand."""

    def entries(self, *stamps: str, body: str = "note") -> str:
        return "".join(f"### {s} [tg]\n**User:** {body} {s}\n\n" for s in stamps)

    def handoff_body(self) -> str:
        return (self.hot / "handoff.md").read_text(encoding="utf-8").split("---\n", 1)[1]

    def test_no_journals_leaves_handoff_untouched(self) -> None:
        (self.hot / "handoff.md").write_text("keep\n")
        result = self.run_hook("write-handoff.sh")
        self.assertEqual(result.returncode, 0)
        self.assertEqual((self.hot / "handoff.md").read_text(), "keep\n")

    def test_missing_hot_dir_exits_zero(self) -> None:
        shutil.rmtree(self.ws)
        self.assertEqual(self.run_hook("write-handoff.sh").returncode, 0)

    def test_headerless_journal_is_noop(self) -> None:
        (self.hot / "recent.md").write_text("# title only\n\nno entries\n")
        self.run_hook("write-handoff.sh")
        self.assertFalse((self.hot / "handoff.md").exists())

    def test_merge_sort_dedupe_and_limit(self) -> None:
        stamps = [f"2026-11-{day:02d} 10:00" for day in range(1, 13)]
        (self.hot / "recent.md").write_text("preamble\n" + self.entries(*stamps[::2]))
        # recent-plugin.md repeats one entry verbatim and adds the odd days.
        (self.hot / "recent-plugin.md").write_text(
            self.entries(stamps[0]) + self.entries(*stamps[1::2])
        )
        result = self.run_hook("write-handoff.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.handoff_body()
        headers = [line for line in body.splitlines() if line.startswith("### ")]
        self.assertEqual(len(headers), ENTRY_LIMIT)
        self.assertEqual(headers, sorted(headers))
        self.assertIn("2026-11-12", headers[-1])
        self.assertNotIn("preamble", body)
        self.assertIn("recent.md recent-plugin.md", (self.hot / "handoff.md").read_text())

    def test_tied_timestamps_keep_both_distinct_entries(self) -> None:
        stamp = "2026-11-10 09:00"
        (self.hot / "recent.md").write_text(self.entries(stamp, body="first"))
        (self.hot / "recent-plugin.md").write_text(self.entries(stamp, body="second"))
        self.run_hook("write-handoff.sh")
        body = self.handoff_body()
        self.assertIn("first", body)
        self.assertIn("second", body)
        self.assertLess(body.index("first"), body.index("second"))

    def test_skips_backup_and_tmp_files(self) -> None:
        (self.hot / "recent.md").write_text(self.entries("2026-11-10 09:00", body="live"))
        (self.hot / "recent-x.md.bak_20261110").write_text(self.entries("2026-11-11 09:00"))
        (self.hot / ".recent.md.tmp.1").write_text(self.entries("2026-11-12 09:00"))
        self.run_hook("write-handoff.sh")
        self.assertNotIn("2026-11-11", self.handoff_body())
        self.assertNotIn("2026-11-12", self.handoff_body())

    def test_redacts_secrets(self) -> None:
        token = "123456789:" + "A" * 35
        key = "sk-ant-" + "b" * 45
        (self.hot / "recent.md").write_text(
            f"### 2026-11-10 09:00\ntoken {token}\nkey {key}\n"
        )
        self.run_hook("write-handoff.sh")
        body = self.handoff_body()
        self.assertNotIn(token, body)
        self.assertNotIn(key, body)
        self.assertIn("REDACTED-TELEGRAM-TOKEN", body)
        self.assertIn("REDACTED-ANTHROPIC-KEY", body)

    def test_unwritable_dir_still_exits_zero(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root ignores permissions")
        (self.hot / "recent.md").write_text(self.entries("2026-11-10 09:00"))
        os.chmod(self.hot, 0o500)
        try:
            result = self.run_hook("write-handoff.sh")
        finally:
            os.chmod(self.hot, 0o700)
        self.assertEqual(result.returncode, 0)
        self.assertFalse((self.hot / "handoff.md").exists())


class PrecompactTests(WorkspaceCase):
    """precompact-backup.sh / `precompact` and `prune` subcommands."""

    def setUp(self) -> None:
        super().setUp()
        self.transcript = self.root / "session dir" / "t 1.jsonl"
        self.transcript.parent.mkdir()
        self.transcript.write_text('{"x": 1}\n')
        self.backups = self.ws / "backups" / "transcripts"

    def payload(self, **extra: str) -> str:
        data = {"transcript_path": str(self.transcript), "session_id": "s1", "trigger": "auto"}
        data.update(extra)
        return json.dumps(data)

    def test_copies_with_private_permissions(self) -> None:
        result = self.run_hook("precompact-backup.sh", self.payload())
        self.assertEqual(result.returncode, 0, result.stderr)
        files = list(self.backups.glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].name.startswith("auto-s1-"))
        self.assertEqual(files[0].read_text(), '{"x": 1}\n')
        self.assertEqual(files[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.backups.stat().st_mode & 0o777, 0o700)

    def test_same_second_runs_do_not_collide(self) -> None:
        for _ in range(3):
            self.run_hook("precompact-backup.sh", self.payload())
        self.assertEqual(len(list(self.backups.glob("*.jsonl"))), 3)

    def test_concurrent_backups_do_not_overwrite(self) -> None:
        procs = [
            subprocess.Popen(
                ["bash", str(self.kit / "hooks" / "precompact-backup.sh")],
                stdin=subprocess.PIPE, text=True,
                env=dict(os.environ, CLAUDE_PROJECT_DIR=str(self.project)),
            )
            for _ in range(8)
        ]
        for proc in procs:
            proc.communicate(self.payload())
        self.assertEqual(len(list(self.backups.glob("*.jsonl"))), 8)

    def test_planted_symlink_is_not_followed(self) -> None:
        self.backups.mkdir(parents=True)
        victim = self.root / "victim.txt"
        victim.write_text("keep")
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        for offset in (0, 1):
            later = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() + offset))
            for name in {stamp, later}:
                link = self.backups / f"auto-s1-{name}.jsonl"
                if not link.exists() and not link.is_symlink():
                    link.symlink_to(victim)
        self.run_hook("precompact-backup.sh", self.payload())
        self.assertEqual(victim.read_text(), "keep")
        regular = [p for p in self.backups.iterdir() if p.is_file() and not p.is_symlink()]
        self.assertEqual(len(regular), 1)

    def test_hostile_session_id_stays_inside_backup_dir(self) -> None:
        self.run_hook("precompact-backup.sh", self.payload(session_id="../../evil x"))
        files = list(self.backups.glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertNotIn("/", files[0].name.replace(str(self.backups), ""))
        self.assertFalse((self.ws / "evil x").exists())

    def test_malformed_payloads_exit_zero(self) -> None:
        for stdin in ("", "not json", "[1,2]", json.dumps({"transcript_path": "/nope"})):
            result = self.run_hook("precompact-backup.sh", stdin)
            self.assertEqual(result.returncode, 0, stdin)
        self.assertFalse(self.backups.exists())
        log = (self.ws / "logs" / "precompact-backup.log").read_text()
        self.assertIn("skip", log)

    def test_backup_dir_override(self) -> None:
        custom = self.root / "custom backups"
        self.run_hook("precompact-backup.sh", self.payload(), BACKUP_DIR=str(custom))
        self.assertEqual(len(list(custom.glob("*.jsonl"))), 1)

    def test_retention_prunes_oldest_with_spaces(self) -> None:
        self.backups.mkdir(parents=True)
        now = time.time()
        for index in range(5):
            path = self.backups / f"old file {index}.jsonl"
            path.write_text("x")
            os.utime(path, (now - 1000 + index, now - 1000 + index))
        (self.backups / "notes.txt").write_text("not a transcript")
        result = run_helper("prune", str(self.backups), ".jsonl", "2")
        self.assertEqual(result.stdout.strip(), "3")
        left = sorted(path.name for path in self.backups.iterdir())
        self.assertEqual(left, ["notes.txt", "old file 3.jsonl", "old file 4.jsonl"])


class SmallCommandTests(WorkspaceCase):
    """mtime, hook-field, log-commands.sh, trim-hot staleness."""

    def test_mtime(self) -> None:
        path = self.root / "f"
        path.write_text("x")
        os.utime(path, (1_700_000_000, 1_700_000_000))
        self.assertEqual(run_helper("mtime", str(path)).stdout.strip(), "1700000000")
        self.assertEqual(run_helper("mtime", str(self.root / "missing")).stdout.strip(), "0")

    def test_hook_field(self) -> None:
        payload = json.dumps({"tool_input": {"command": "ls -la"}})
        self.assertEqual(run_helper("hook-field", "tool_input.command", stdin=payload).stdout,
                         "ls -la")
        self.assertEqual(run_helper("hook-field", "tool_input.x", "d", stdin=payload).stdout, "d")
        self.assertEqual(run_helper("hook-field", "a.b", "d", stdin="garbage").stdout, "d")

    def test_log_commands(self) -> None:
        payload = json.dumps({"tool_input": {"command": "echo hi"}})
        self.assertEqual(self.run_hook("log-commands.sh", payload).returncode, 0)
        log = (self.ws / "logs" / "activity" / "command-log.txt").read_text()
        self.assertRegex(log, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ echo hi\n$")

    def run_trim(self) -> None:
        scripts = self.ws / "scripts"
        scripts.mkdir(exist_ok=True)
        for name in ("trim-hot.sh", "memory-files.py"):
            shutil.copy(KIT / "scripts" / name, scripts / name)
        env = dict(os.environ, AGENT_WS=str(self.ws))
        result = subprocess.run(["bash", str(scripts / "trim-hot.sh")],
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_trim_hot_keeps_fresh_handoff(self) -> None:
        handoff = self.hot / "handoff.md"
        handoff.write_text("### 2026-11-10 09:00\nfresh\n")
        self.run_trim()
        self.assertIn("fresh", handoff.read_text())

    def test_trim_hot_clears_stale_handoff(self) -> None:
        handoff = self.hot / "handoff.md"
        handoff.write_text("### 2026-11-10 09:00\nold\n")
        old = time.time() - OLD_SECONDS
        os.utime(handoff, (old, old))
        self.run_trim()
        self.assertIn("stale", handoff.read_text())


if __name__ == "__main__":
    unittest.main()
