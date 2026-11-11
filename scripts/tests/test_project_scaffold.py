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


class AutoMemoryTests(ScaffoldCase):
    """SessionStart: every folder gets memory by itself, CLAUDE.md stays untouched."""

    def hook(self, folder: Path, home: Path = None) -> subprocess.CompletedProcess:
        """Run the installed SessionStart hook the way Claude Code does."""
        env = dict(os.environ, HOME=str(home or self.home), CLAUDE_PROJECT_DIR=str(folder))
        script = (home or self.home) / ".claude" / "agent-kit" / "hooks" / "project-memory.sh"
        result = subprocess.run([str(script)], capture_output=True, text=True, env=env,
                                cwd=str(folder), check=False,
                                input='{"hook_event_name":"SessionStart","source":"startup"}')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return result

    def test_first_session_creates_memory_and_injects_it(self) -> None:
        result = self.hook(self.project)
        claude = self.project / ".claude"
        for rel in ("core/MEMORY.md", "core/LEARNINGS.md", "core/warm/decisions.md",
                    "core/hot/recent.md", "core/hot/handoff.md"):
            self.assertTrue((claude / rel).is_file(), rel)
        self.assertFalse((self.project / "CLAUDE.md").exists())
        self.assertFalse((self.project / ".gitignore").exists())
        self.assertFalse((claude / "settings.local.json").exists())
        ignore = (claude / ".gitignore").read_text(encoding="utf-8").splitlines()
        for line in ("/.gitignore", "/core/", "/logs/", "/backups/"):
            self.assertIn(line, ignore)
        self.assertIn(str(self.project.resolve()), self.projects())
        self.assertIn("# Project memory (agent kit)", result.stdout)
        self.assertIn("## Last sessions", result.stdout)

    def test_existing_memory_is_injected_and_kept(self) -> None:
        self.hook(self.project)
        decisions = self.project / ".claude" / "core" / "warm" / "decisions.md"
        decisions.write_text("### 2026-11-11 [stack]\nWe use Astro.\n", encoding="utf-8")
        before = snapshot(self.project)
        registry = self.registry.read_bytes()
        result = self.hook(self.project)
        self.assertIn("We use Astro.", result.stdout)
        self.assertEqual(snapshot(self.project), before)
        self.assertEqual(self.registry.read_bytes(), registry)

    def test_user_claude_md_untouched(self) -> None:
        own = self.project / "CLAUDE.md"
        own.write_text("# mine\n", encoding="utf-8")
        self.hook(self.project)
        self.assertEqual(own.read_text(encoding="utf-8"), "# mine\n")
        self.assertTrue((self.project / ".claude" / "core" / "MEMORY.md").is_file())

    def test_new_project_is_not_injected_twice(self) -> None:
        self.run_cli("new", str(self.project))
        result = self.hook(self.project)
        self.assertEqual(result.stdout, "")

    def test_context_stays_under_hook_cap(self) -> None:
        self.hook(self.project)
        core = self.project / ".claude" / "core"
        (core / "warm" / "decisions.md").write_text("d" * 30000 + "LAST-DECISION",
                                                     encoding="utf-8")
        (core / "hot" / "handoff.md").write_text("h" * 30000 + "LAST-HANDOFF",
                                                 encoding="utf-8")
        out = self.hook(self.project).stdout
        self.assertLess(len(out), 10000)
        self.assertIn("LAST-DECISION", out)
        self.assertIn("LAST-HANDOFF", out)

    def test_home_and_global_folder_skipped(self) -> None:
        for folder in (self.home, self.home / ".claude", self.ak):
            before = snapshot(folder)
            result = self.hook(folder)
            self.assertEqual(result.stdout, "")
            self.assertEqual(snapshot(folder), before)
        self.assertFalse((self.home / ".claude" / "core").exists())
        self.assert_registry_unchanged()

    def test_symlinked_claude_skipped(self) -> None:
        target = self.work / "elsewhere"
        target.mkdir()
        (self.project / ".claude").symlink_to(target)
        result = self.hook(self.project)
        self.assertEqual(result.stdout, "")
        self.assertEqual(list(target.iterdir()), [])
        self.assert_registry_unchanged()

    def test_existing_claude_gitignore_gets_memory_rules(self) -> None:
        claude = self.project / ".claude"
        claude.mkdir()
        (claude / ".gitignore").write_text("my-cache/", encoding="utf-8")
        self.hook(self.project)
        rules = (claude / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertEqual(rules[0], "my-cache/")
        for rule in ("/core/", "/logs/", "/backups/", "/settings.local.json"):
            self.assertIn(rule, rules)
        self.assertNotIn("/.gitignore", rules)
        self.hook(self.project)
        self.assertEqual((claude / ".gitignore").read_text(encoding="utf-8").splitlines(), rules)

    def test_symlinked_memory_folder_not_read(self) -> None:
        self.hook(self.project)
        outside = self.work / "outside"
        outside.mkdir()
        (outside / "handoff.md").write_text("SECRET-OUTSIDE", encoding="utf-8")
        hot = self.project / ".claude" / "core" / "hot"
        for child in hot.iterdir():
            child.unlink()
        hot.rmdir()
        hot.symlink_to(outside)
        self.assertNotIn("SECRET-OUTSIDE", self.hook(self.project).stdout)

    def test_symlinked_claude_home_still_skipped(self) -> None:
        real = self.home / ".claude-real"
        (self.home / ".claude").rename(real)
        (self.home / ".claude").symlink_to(real)
        inside = real / "some-folder"
        inside.mkdir()

        def restore() -> None:
            # The kit home is shared by the class: put the real folder back.
            shutil.rmtree(inside, ignore_errors=True)
            (self.home / ".claude").unlink()
            real.rename(self.home / ".claude")
        self.addCleanup(restore)
        self.assertEqual(self.hook(inside).stdout, "")
        self.assertFalse((inside / ".claude").exists())

    def test_dangling_gitignore_symlink_refused(self) -> None:
        claude = self.project / ".claude"
        claude.mkdir()
        target = self.work / "nowhere" / "x"
        (claude / ".gitignore").symlink_to(target)
        self.assertEqual(self.hook(self.project).stdout, "")
        self.assertFalse(target.exists())
        self.assertFalse((claude / "core").exists())

    def test_without_global_layer_silent(self) -> None:
        empty = Path(tempfile.mkdtemp(dir=str(self.work)))
        script = self.ak / "hooks" / "project-memory.sh"
        env = dict(os.environ, HOME=str(empty), CLAUDE_PROJECT_DIR=str(self.project))
        result = subprocess.run([str(script)], capture_output=True, text=True, env=env,
                                check=False, stdin=subprocess.DEVNULL)
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertFalse((self.project / ".claude").exists())

    def test_stop_hook_records_in_auto_project(self) -> None:
        self.hook(self.project)
        env = dict(os.environ, HOME=str(self.home), CLAUDE_PROJECT_DIR=str(self.project))
        transcript = self.work / "t.jsonl"
        transcript.write_text("", encoding="utf-8")
        subprocess.run([str(self.ak / "hooks" / "write-handoff.sh")], env=env, check=True,
                       capture_output=True, cwd=str(self.project),
                       input=json.dumps({"session_id": "s1", "transcript_path": str(transcript),
                                         "last_assistant_message": "Разобрали план блога"}),
                       text=True)
        hot = self.project / ".claude" / "core" / "hot"
        self.assertIn("Разобрали план блога", (hot / "handoff.md").read_text(encoding="utf-8"))
        nxt = self.hook(self.project).stdout
        self.assertIn("Разобрали план блога", nxt)

    def test_session_hooks_do_not_write_into_home(self) -> None:
        env = dict(os.environ, HOME=str(self.home), CLAUDE_PROJECT_DIR=str(self.home))
        payload = json.dumps({"tool_input": {"command": "ls"}, "session_id": "s",
                              "transcript_path": "", "trigger": "manual"})
        before = snapshot(self.home / ".claude")
        for script in ("log-commands.sh", "write-handoff.sh", "precompact-backup.sh"):
            subprocess.run([str(self.ak / "hooks" / script)], env=env, check=True,
                           capture_output=True, cwd=str(self.home), input=payload, text=True)
        self.assertEqual(snapshot(self.home / ".claude"), before)


if __name__ == "__main__":
    unittest.main()
