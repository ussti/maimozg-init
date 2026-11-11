"""End-to-end tests for `agent-kit new` / `agent-kit list` on an installed global layer."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List

KIT = Path(__file__).resolve().parents[2]
INSTALL = KIT / "install.sh"
BEGIN = "<!-- agent-kit-project:begin -->"
HOOK_SCRIPTS = ("log-commands.sh", "local-recall.mjs", "precompact-backup.sh",
                "write-handoff.sh")


def snapshot(root: Path) -> Dict[str, str]:
    """Relative path -> sha256 of every regular file under root."""
    out: Dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


class ScaffoldCase(unittest.TestCase):
    """One installed HOME per class; a fresh project folder per test."""

    home: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.home = Path(tempfile.mkdtemp(prefix="kit home мой "))
        env = dict(os.environ, HOME=str(cls.home), TMPDIR=str(cls.home))
        subprocess.run(["bash", str(INSTALL), "--yes", "--name", "Анна"], check=True,
                       capture_output=True, env=env, stdin=subprocess.DEVNULL)
        cls.ak = cls.home / ".claude" / "agent-kit"
        cls.cli = cls.ak / "bin" / "agent-kit"

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.home, ignore_errors=True)

    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="proj 'q' ü ", dir=str(self.home)))
        self.project = self.work / "my app"
        self.project.mkdir()
        self.registry = self.ak / "projects.json"
        self.registry_before = self.registry.read_bytes() if self.registry.exists() else None

    def tearDown(self) -> None:
        shutil.rmtree(self.work, ignore_errors=True)

    def run_cli(self, *args: str, ok: bool = True,
                home: Path = None) -> subprocess.CompletedProcess:
        env = dict(os.environ, HOME=str(home or self.home))
        result = subprocess.run([str(self.cli), *args], capture_output=True, text=True,
                                env=env, check=False, stdin=subprocess.DEVNULL)
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def projects(self) -> List[str]:
        return json.loads(self.registry.read_text(encoding="utf-8"))["projects"]

    def settings(self) -> dict:
        path = self.project / ".claude" / "settings.local.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def commands(self) -> List[str]:
        return [h["command"] for groups in self.settings()["hooks"].values()
                for g in groups for h in g["hooks"]]

    def assert_registry_unchanged(self) -> None:
        now = self.registry.read_bytes() if self.registry.exists() else None
        self.assertEqual(now, self.registry_before)


class NewProjectTests(ScaffoldCase):
    """A plain folder becomes a kit project."""

    def test_fresh_project(self) -> None:
        self.run_cli("new", str(self.project))
        claude = self.project / ".claude"
        for rel in ("core/MEMORY.md", "core/LEARNINGS.md", "core/warm/decisions.md",
                    "core/hot/recent.md", "core/hot/handoff.md"):
            self.assertTrue((claude / rel).is_file(), rel)
        self.assertIn("this project", (claude / "core/LEARNINGS.md").read_text(encoding="utf-8"))
        for rel in ("core/archive", "logs", "backups"):
            self.assertTrue((claude / rel).is_dir(), rel)
        text = (self.project / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# my app\n"))
        self.assertIn(BEGIN, text)
        self.assertIn("@.claude/core/warm/decisions.md", text)
        self.assertIn("@.claude/core/hot/handoff.md", text)
        self.assertEqual(list(self.project.glob("*.bak-agent-kit-*")), [])
        cmds = self.commands()
        self.assertEqual(len(cmds), 4)
        for script in HOOK_SCRIPTS:
            self.assertTrue(any(f"$HOME/.claude/agent-kit/hooks/{script}" in c for c in cmds))
        self.assertNotIn(str(self.home), json.dumps(self.settings()))
        ignore = (self.project / ".gitignore").read_text(encoding="utf-8").splitlines()
        for line in (".claude/settings.local.json", ".claude/logs/", ".claude/core/hot/"):
            self.assertIn(line, ignore)
        self.assertIn(str(self.project.resolve()), self.projects())
        for path in claude.rglob("*.md"):
            self.assertNotIn("{{", path.read_text(encoding="utf-8"), path.name)

    def test_name_option(self) -> None:
        self.run_cli("new", str(self.project), "--name", "Проект")
        text = (self.project / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Проект\n"))

    def test_default_path_is_cwd(self) -> None:
        env = dict(os.environ, HOME=str(self.home))
        subprocess.run([str(self.cli), "new"], cwd=str(self.project), env=env, check=True,
                       capture_output=True)
        self.assertTrue((self.project / ".claude" / "core" / "MEMORY.md").is_file())

    def test_rerun_is_byte_stable(self) -> None:
        self.run_cli("new", str(self.project))
        before = snapshot(self.project)
        registry = self.registry.read_bytes()
        result = self.run_cli("new", str(self.project))
        self.assertIn("already registered", result.stdout)
        self.assertEqual(snapshot(self.project), before)
        self.assertEqual(self.registry.read_bytes(), registry)

    def test_memory_edits_survive_rerun(self) -> None:
        self.run_cli("new", str(self.project))
        decisions = self.project / ".claude" / "core" / "warm" / "decisions.md"
        decisions.write_text("## my decision\n", encoding="utf-8")
        self.run_cli("new", str(self.project))
        self.assertEqual(decisions.read_text(encoding="utf-8"), "## my decision\n")

    def test_existing_gitignore_kept(self) -> None:
        ignore = self.project / ".gitignore"
        ignore.write_text("node_modules\n.claude/logs/", encoding="utf-8")
        self.run_cli("new", str(self.project))
        self.run_cli("new", str(self.project))
        lines = ignore.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[:2], ["node_modules", ".claude/logs/"])
        self.assertEqual(lines.count(".claude/logs/"), 1)
        self.assertEqual(lines.count(".claude/settings.local.json"), 1)

    def test_existing_local_settings_merged(self) -> None:
        (self.project / ".claude").mkdir()
        local = self.project / ".claude" / "settings.local.json"
        local.write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}}), encoding="utf-8")
        self.run_cli("new", str(self.project))
        data = self.settings()
        self.assertEqual(data["permissions"], {"allow": ["Bash(ls)"]})
        self.assertEqual(len(self.commands()), 4)

    def test_list_shows_project(self) -> None:
        self.run_cli("new", str(self.project))
        listed = self.run_cli("list").stdout.splitlines()
        self.assertIn(str(self.project.resolve()), listed)

    def test_log_hook_runs_through_shell(self) -> None:
        self.run_cli("new", str(self.project))
        cmd = next(c for c in self.commands() if "log-commands" in c)
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo hi"}})
        env = dict(os.environ, HOME=str(self.home), CLAUDE_PROJECT_DIR=str(self.project))
        result = subprocess.run(["bash", "-c", cmd], input=payload, text=True,
                                capture_output=True, env=env, cwd=str(self.project))
        self.assertEqual(result.returncode, 0, result.stderr)
        logs = list((self.project / ".claude" / "logs").rglob("*"))
        self.assertTrue(any(p.is_file() and "echo hi" in p.read_text(errors="replace")
                            for p in logs), logs)


class AdoptTests(ScaffoldCase):
    """An existing CLAUDE.md is refused by default and kept on --adopt."""

    def test_existing_root_refused_without_adopt(self) -> None:
        mine = self.project / "CLAUDE.md"
        mine.write_text("# Mine\n", encoding="utf-8")
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("--adopt", result.stderr)
        self.assertEqual(mine.read_text(encoding="utf-8"), "# Mine\n")
        self.assertFalse((self.project / ".claude").exists())
        self.assertFalse((self.project / ".gitignore").exists())
        self.assert_registry_unchanged()

    def test_existing_alt_refused_without_adopt(self) -> None:
        (self.project / ".claude").mkdir()
        mine = self.project / ".claude" / "CLAUDE.md"
        mine.write_text("# Mine\n", encoding="utf-8")
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(sorted(p.name for p in (self.project / ".claude").iterdir()),
                         ["CLAUDE.md"])
        self.assert_registry_unchanged()

    def test_adopt_root(self) -> None:
        mine = self.project / "CLAUDE.md"
        mine.write_text("# Mine\nkeep this\n", encoding="utf-8")
        (self.project / ".claude").mkdir()
        shared = self.project / ".claude" / "settings.json"
        shared.write_text('{"model": "opus"}\n', encoding="utf-8")
        self.run_cli("new", str(self.project), "--adopt")
        text = mine.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mine\nkeep this\n"))
        self.assertIn("@.claude/core/warm/decisions.md", text)
        self.assertEqual(shared.read_text(encoding="utf-8"), '{"model": "opus"}\n')
        self.assertTrue((self.project / ".claude" / "core" / "MEMORY.md").is_file())
        before = snapshot(self.project)
        self.run_cli("new", str(self.project))  # kit-managed now: no --adopt needed
        self.assertEqual(snapshot(self.project), before)

    def test_adopt_alt(self) -> None:
        (self.project / ".claude").mkdir()
        mine = self.project / ".claude" / "CLAUDE.md"
        mine.write_text("# Mine\n", encoding="utf-8")
        self.run_cli("new", str(self.project), "--adopt")
        text = mine.read_text(encoding="utf-8")
        self.assertIn("@core/warm/decisions.md", text)
        self.assertIn("@core/hot/handoff.md", text)
        self.assertNotIn("@.claude/", text)
        self.assertFalse((self.project / "CLAUDE.md").exists())

    def test_adopt_bad_markers_refused(self) -> None:
        mine = self.project / "CLAUDE.md"
        bad = f"# Mine\n{BEGIN}\nno end\n"
        mine.write_text(bad, encoding="utf-8")
        result = self.run_cli("new", str(self.project), "--adopt", ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(mine.read_text(encoding="utf-8"), bad)
        self.assertFalse((self.project / ".claude").exists())
        self.assert_registry_unchanged()


class RefusalTests(ScaffoldCase):
    """Bad input is refused before anything is written."""

    def test_broken_local_settings_refused(self) -> None:
        (self.project / ".claude").mkdir()
        local = self.project / ".claude" / "settings.local.json"
        local.write_text("{ broken", encoding="utf-8")
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(local.read_text(encoding="utf-8"), "{ broken")
        self.assertFalse((self.project / "CLAUDE.md").exists())
        self.assertFalse((self.project / ".claude" / "core").exists())
        self.assert_registry_unchanged()

    def test_file_path_refused(self) -> None:
        target = self.work / "a file"
        target.write_text("x", encoding="utf-8")
        result = self.run_cli("new", str(target), ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(target.read_text(encoding="utf-8"), "x")
        self.assert_registry_unchanged()

    def test_newline_path_refused(self) -> None:
        result = self.run_cli("new", str(self.work / "bad\nname"), ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.work / "bad\nname").exists())
        self.assert_registry_unchanged()

    def test_symlinked_claude_md_refused(self) -> None:
        real = self.work / "elsewhere.md"
        real.write_text("# elsewhere\n", encoding="utf-8")
        (self.project / "CLAUDE.md").symlink_to(real)
        result = self.run_cli("new", str(self.project), "--adopt", ok=False)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(real.read_text(encoding="utf-8"), "# elsewhere\n")
        self.assert_registry_unchanged()

    def assert_untouched(self, before: Dict[str, str]) -> None:
        self.assertEqual(snapshot(self.project), before)
        self.assertFalse((self.project / "CLAUDE.md").exists())
        self.assert_registry_unchanged()

    def test_symlinked_claude_dir_refused(self) -> None:
        outside = self.work / "outside"
        outside.mkdir()
        (self.project / ".claude").symlink_to(outside, target_is_directory=True)
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        self.assert_untouched({})

    def test_symlinked_core_dir_refused(self) -> None:
        outside = self.work / "outside"
        outside.mkdir()
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "core").symlink_to(outside, target_is_directory=True)
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(sorted(p.name for p in (self.project / ".claude").iterdir()),
                         ["core"])
        self.assert_registry_unchanged()

    def test_symlinked_gitignore_refused(self) -> None:
        operator = self.work / "operator-file"
        operator.write_text("mine\n", encoding="utf-8")
        (self.project / ".gitignore").symlink_to(operator)
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(operator.read_text(encoding="utf-8"), "mine\n")
        self.assertFalse((self.project / ".claude").exists())
        self.assert_registry_unchanged()

    def test_non_utf8_gitignore_refused(self) -> None:
        (self.project / ".gitignore").write_bytes(b"\xff\xfe bad\n")
        before = snapshot(self.project)
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assert_untouched(before)

    def test_file_where_folder_belongs_refused(self) -> None:
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "logs").write_text("x", encoding="utf-8")
        before = snapshot(self.project)
        result = self.run_cli("new", str(self.project), ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assert_untouched(before)
        self.assertFalse((self.project / ".claude" / "core").exists())

    def test_marker_in_name_refused(self) -> None:
        result = self.run_cli("new", str(self.project), "--name", BEGIN, ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])
        self.assert_registry_unchanged()

    def test_newline_in_name_refused(self) -> None:
        result = self.run_cli("new", str(self.project), "--name", "a\nb", ok=False)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_missing_global_layer_refused(self) -> None:
        empty = Path(tempfile.mkdtemp(dir=str(self.work)))
        result = self.run_cli("new", str(self.project), ok=False, home=empty)
        self.assertEqual(result.returncode, 1)
        self.assertIn("install.sh", result.stderr)
        self.assertFalse((self.project / ".claude").exists())


if __name__ == "__main__":
    unittest.main()
