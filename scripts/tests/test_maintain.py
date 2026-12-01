"""agent-kit maintain + agent-kit cron: registry-wide memory upkeep and its schedule.

Step 9 of the projects rebuild: minimal PATH, quoted paths, duplicates, a missing project,
one failing project, overlapping runs, and preserved unrelated and legacy cron entries.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Dict, List, Union

KIT = Path(__file__).resolve().parents[2]
OLD_DECISION_DATE = "2026-01-02"
ROTATE_TODAY = "2026-11-10"
OLD_MTIME = 1_700_000_000
LEARNINGS_BIG = 9000

FAKE_CRONTAB = """#!/bin/sh
# Test double: the crontab lives in $FAKE_CRONTAB_FILE.
if [ -n "${FAKE_CRONTAB_ERROR:-}" ]; then echo "crontab: $FAKE_CRONTAB_ERROR" >&2; exit 1; fi
case "$1" in
  -l) if [ -f "$FAKE_CRONTAB_FILE" ]; then cat "$FAKE_CRONTAB_FILE";
      else echo "no crontab for tester" >&2; exit 1; fi ;;
  -) cat > "$FAKE_CRONTAB_FILE" ;;
  *) exit 2 ;;
esac
"""

UNRELATED = "0 3 * * * /usr/local/bin/backup.sh\n"
LEGACY = ("# local-agent-kit:old-agent START\n"
          '30 4 * * * AGENT_WS="/x/old-agent/.claude" "/x/scripts/rotate-warm.sh"\n'
          "# local-agent-kit:old-agent END\n")


class MaintainCase(unittest.TestCase):
    """A HOME (with a space) holding an installed kit and projects."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="kit maintain ")).resolve()
        self.home = self.root / "home dir"
        self.ak = self.home / ".claude" / "agent-kit"
        (self.ak / "scripts").mkdir(parents=True)
        (self.ak / "bin").mkdir()
        (self.ak / "core").mkdir()
        for src in (KIT / "scripts").iterdir():
            if src.is_file() and not src.name.endswith(".test.mjs"):
                shutil.copy2(src, self.ak / "scripts" / src.name)
        shutil.copy2(KIT / "bin" / "agent-kit", self.ak / "bin" / "agent-kit")
        self.fakebin = self.root / "fakebin"
        self.fakebin.mkdir()
        crontab = self.fakebin / "crontab"
        crontab.write_text(FAKE_CRONTAB, encoding="utf-8")
        crontab.chmod(0o755)
        self.crontab_file = self.root / "crontab.txt"
        self.registry: List[str] = []

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def project(self, name: str, old_decision: bool = True) -> Path:
        project = self.root / name
        for sub in ("core/hot", "core/warm", "core/archive"):
            (project / ".claude" / sub).mkdir(parents=True)
        core = project / ".claude" / "core"
        decisions = f"# WARM\n\n## {ROTATE_TODAY} [fresh]\nkeep me\n"
        if old_decision:
            decisions += f"\n## {OLD_DECISION_DATE} [old]\nmove me\n"
        (core / "warm" / "decisions.md").write_text(decisions, encoding="utf-8")
        (core / "MEMORY.md").write_text("# MEMORY\n", encoding="utf-8")
        handoff = core / "hot" / "handoff.md"
        handoff.write_text("# handoff\n\n### 2026-01-01 00:00Z [s]\nlast work\n",
                           encoding="utf-8")
        os.utime(handoff, (OLD_MTIME, OLD_MTIME))
        return project

    def register(self, *paths: Union[Path, str]) -> None:
        self.registry.extend(str(p) for p in paths)
        (self.ak / "projects.json").write_text(
            json.dumps({"version": 1, "projects": self.registry}), encoding="utf-8")

    def env(self, **extra: str) -> Dict[str, str]:
        env = {"HOME": str(self.home), "PATH": f"{self.fakebin}:/usr/bin:/bin",
               "ROTATE_TODAY": ROTATE_TODAY, "FAKE_CRONTAB_FILE": str(self.crontab_file),
               "LANG": "C.UTF-8"}
        env.update(extra)
        return env

    def agent_kit(self, *args: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run(["bash", str(self.ak / "bin" / "agent-kit"), *args],
                              env=self.env(**extra), capture_output=True, text=True,
                              check=False, timeout=120)

    def decisions(self, project: Path) -> str:
        return (project / ".claude/core/warm/decisions.md").read_text(encoding="utf-8")


class MaintainTests(MaintainCase):
    """agent-kit maintain over the registry."""

    def test_runs_every_registered_project_and_skips_the_rest(self) -> None:
        alpha, beta = self.project("alpha app"), self.project("beta")
        bare = self.root / "bare"
        bare.mkdir()
        legacy = self.project("legacy agent")
        self.register(alpha, beta, alpha, self.root / "gone", bare)
        result = self.agent_kit("maintain")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for project in (alpha, beta):
            self.assertNotIn("move me", self.decisions(project))
            archived = (project / ".claude/core/archive/2026-01.md").read_text(encoding="utf-8")
            self.assertIn("move me", archived)
        self.assertIn("move me", self.decisions(legacy))
        self.assertEqual(result.stdout.count(str(alpha)), 1)
        self.assertIn("missing", result.stdout)
        self.assertIn("not a kit project", result.stdout)
        self.assertIn("4 project(s), 0 failed", result.stdout)

    def test_project_handoff_is_not_reset_as_stale(self) -> None:
        alpha = self.project("alpha")
        self.register(alpha)
        self.assertEqual(self.agent_kit("maintain").returncode, 0)
        handoff = (alpha / ".claude/core/hot/handoff.md").read_text(encoding="utf-8")
        self.assertIn("last work", handoff)

    def test_one_failing_project_does_not_stop_the_rest(self) -> None:
        broken, good = self.project("broken"), self.project("good")
        (broken / ".claude" / "logs").write_text("not a dir", encoding="utf-8")
        self.register(broken, good)
        result = self.agent_kit("maintain")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertRegex(result.stdout, r"failed\s+.*broken")
        self.assertNotIn("move me", self.decisions(good))
        self.assertIn("1 failed", result.stdout)

    def test_overlapping_run_exits_at_once(self) -> None:
        alpha = self.project("alpha")
        self.register(alpha)
        with open(self.ak / ".maintain.lock", "w", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            started = time.monotonic()
            result = self.agent_kit("maintain")
            elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0)
        self.assertIn("in progress", result.stdout)
        self.assertLess(elapsed, 10)
        self.assertIn("move me", self.decisions(alpha))

    def test_only_and_dry_run(self) -> None:
        alpha, beta = self.project("alpha"), self.project("beta")
        self.register(alpha, beta)
        dry = self.agent_kit("maintain", "--dry-run")
        self.assertEqual(dry.returncode, 0)
        self.assertIn("would run", dry.stdout)
        self.assertIn("move me", self.decisions(alpha))
        self.assertEqual(self.agent_kit("maintain", "--only", str(beta)).returncode, 0)
        self.assertIn("move me", self.decisions(alpha))
        self.assertNotIn("move me", self.decisions(beta))
        unknown = self.agent_kit("maintain", "--only", str(self.root / "nope"))
        self.assertEqual(unknown.returncode, 1)
        self.assertIn("not registered", unknown.stderr)

    def test_broken_registry_refuses(self) -> None:
        (self.ak / "projects.json").write_text("{broken", encoding="utf-8")
        result = self.agent_kit("maintain")
        self.assertEqual(result.returncode, 1)
        self.assertIn("not valid JSON", result.stderr)

    def test_timeout_kills_the_whole_step(self) -> None:
        alpha = self.project("alpha")
        self.register(alpha)
        marker = self.root / "late-write"
        (self.ak / "scripts" / "rotate-warm.sh").write_text(
            f'(sleep 3; echo late > "{marker}") &\nsleep 30\n', encoding="utf-8")
        started = time.monotonic()
        result = self.agent_kit("maintain", AGENT_KIT_STEP_TIMEOUT="1")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("timed out", result.stdout)
        time.sleep(4)
        self.assertFalse(marker.exists(), "a child of the timed-out step kept running")

    def test_warns_about_large_global_learnings(self) -> None:
        self.register()
        (self.ak / "core" / "LEARNINGS.md").write_text("x" * LEARNINGS_BIG, encoding="utf-8")
        self.assertIn("loaded into every session", self.agent_kit("maintain").stdout)


class CronTests(MaintainCase):
    """agent-kit cron: one tagged line, everything else preserved."""

    def crontab(self) -> str:
        return self.crontab_file.read_text(encoding="utf-8")

    def test_install_is_idempotent_and_preserves_other_entries(self) -> None:
        self.crontab_file.write_text(UNRELATED + "\n" + LEGACY, encoding="utf-8")
        for _ in range(2):
            result = self.agent_kit("cron", "install", "--at", "04:05")
            self.assertEqual(result.returncode, 0, result.stderr)
        text = self.crontab()
        self.assertIn(UNRELATED, text)
        self.assertIn(LEGACY, text)
        self.assertEqual(text.count("# local-agent-kit:global START"), 1)
        self.assertRegex(text, r'(?m)^5 4 \* \* \* PATH="[^"]+" "[^"]*home dir[^"]*" maintain')
        self.assertTrue((self.ak / "logs").is_dir())
        removed = self.agent_kit("cron", "remove")
        self.assertEqual(removed.returncode, 0)
        self.assertEqual(self.crontab(), UNRELATED + "\n" + LEGACY)

    def test_install_without_existing_crontab_and_show(self) -> None:
        self.assertIn("no maintenance job", self.agent_kit("cron", "show").stdout)
        self.assertEqual(self.agent_kit("cron", "install").returncode, 0)
        self.assertIn("maintain", self.agent_kit("cron", "show").stdout)

    def test_dry_run_and_bad_time_change_nothing(self) -> None:
        self.assertIn("would install", self.agent_kit("cron", "install", "--dry-run").stdout)
        self.assertFalse(self.crontab_file.exists())
        bad = self.agent_kit("cron", "install", "--at", "25:00")
        self.assertEqual(bad.returncode, 1)
        self.assertFalse(self.crontab_file.exists())

    def test_crontab_read_error_refuses_without_writing(self) -> None:
        self.crontab_file.write_text(UNRELATED, encoding="utf-8")
        result = self.agent_kit("cron", "install", FAKE_CRONTAB_ERROR="permission denied")
        self.assertEqual(result.returncode, 1)
        self.assertIn("left unchanged", result.stderr)
        self.assertEqual(self.crontab(), UNRELATED)

    def test_malformed_kit_markers_leave_crontab_unchanged(self) -> None:
        broken = [UNRELATED + "# local-agent-kit:global START\n0 1 * * * x\n" + LEGACY,
                  UNRELATED + "# local-agent-kit:global END\n" + LEGACY,
                  "# local-agent-kit:global START\n# local-agent-kit:global START\n"
                  "# local-agent-kit:global END\n" + UNRELATED]
        for text in broken:
            for action in ("install", "remove"):
                with self.subTest(text=text, action=action):
                    self.crontab_file.write_text(text, encoding="utf-8")
                    result = self.agent_kit("cron", action)
                    self.assertEqual(result.returncode, 1, result.stdout)
                    self.assertIn("left unchanged", result.stderr)
                    self.assertEqual(self.crontab(), text)

    def test_concurrent_cron_change_is_refused(self) -> None:
        self.crontab_file.write_text(UNRELATED, encoding="utf-8")
        with open(self.ak / ".cron.lock", "w", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            result = self.agent_kit("cron", "install")
        self.assertEqual(result.returncode, 1)
        self.assertIn("in progress", result.stderr)
        self.assertEqual(self.crontab(), UNRELATED)

    def test_installed_line_runs_with_a_bare_cron_environment(self) -> None:
        alpha = self.project("alpha")
        self.register(alpha)
        self.assertEqual(self.agent_kit("cron", "install").returncode, 0)
        line = next(l for l in self.crontab().splitlines() if " maintain " in l)
        command = line.split(" ", 5)[5]
        result = subprocess.run(["/bin/sh", "-c", command],
                                env={"HOME": str(self.home), "ROTATE_TODAY": ROTATE_TODAY},
                                capture_output=True, text=True, check=False, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        log = (self.ak / "logs" / "maintain.log").read_text(encoding="utf-8")
        self.assertIn("1 project(s), 0 failed", log)
        self.assertNotIn("move me", self.decisions(alpha))


if __name__ == "__main__":
    unittest.main()
