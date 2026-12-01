"""End-to-end tests for install.sh: the global layer in a temporary HOME."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional

KIT = Path(__file__).resolve().parents[2]
INSTALL = KIT / "install.sh"
ONBOARD = "skills/onboard/onboard_slots.py"
BEGIN = "<!-- agent-kit:begin -->"
SKILLS = sorted(p.parent.name for p in (KIT / "skills").glob("*/SKILL.md")) + sorted(
    p.parent.name for p in (KIT / "skills").glob("*/*/SKILL.md"))


def snapshot(root: Path) -> Dict[str, str]:
    """Relative path -> sha256 of every regular file under root."""
    out: Dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            out[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


class InstallCase(unittest.TestCase):
    """Fresh HOME (with a space and Unicode in the path) per test."""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="kit home мой "))
        self.claude = self.home / ".claude"
        self.ak = self.claude / "agent-kit"

    def tearDown(self) -> None:
        shutil.rmtree(self.home, ignore_errors=True)

    def env(self, **extra: str) -> Dict[str, str]:
        """Test env: no real claude binary is ever reached."""
        base = dict(os.environ, HOME=str(self.home), TMPDIR=str(self.home),
                    AGENT_KIT_CLAUDE=str(self.home / "no-claude"))
        base.update(extra)
        return base

    def install(self, *args: str, ok: bool = True,
                env: Optional[Dict[str, str]] = None) -> subprocess.CompletedProcess:
        env = env or self.env()
        result = subprocess.run(
            ["bash", str(INSTALL), "--yes", "--name", "Анна", "--timezone", "Asia/Makassar",
             "--language", "Russian", *args],
            capture_output=True, text=True, check=False, env=env, stdin=subprocess.DEVNULL,
        )
        if ok:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def settings(self) -> dict:
        return json.loads((self.claude / "settings.json").read_text(encoding="utf-8"))

    def commands(self) -> List[str]:
        return [h["command"] for groups in self.settings().get("hooks", {}).values()
                for g in groups for h in g.get("hooks", [])]


class FreshInstallTests(InstallCase):
    """A clean HOME gets a complete, valid global layer."""

    def test_layout(self) -> None:
        self.install()
        for rel in ("core/USER.md", "core/rules.md", "core/LEARNINGS.md",
                    "core/learnings/episodes.jsonl", "tools/TOOLS.md", "VERSION",
                    "manifest.json", "hooks/block-dangerous.sh", "scripts/policy-hooks.py",
                    "scripts/kit-config.py", "scripts/memory-files.py",
                    "scripts/project-scaffold.py", "scripts/maintain.py",
                    "templates/project/CLAUDE.md.template",
                    "templates/project/settings.json", "templates/project/LEARNINGS.md.template",
                    "templates/core/MEMORY.md.template",
                    "templates/core/warm/decisions.md.template",
                    "templates/core/hot/handoff.md.template",
                    "templates/core/hot/recent.md.template", "bin/agent-kit"):
            self.assertTrue((self.ak / rel).is_file(), rel)
        self.assertEqual((self.ak / "VERSION").read_text(), (KIT / "VERSION").read_text())
        for name in SKILLS:
            self.assertTrue((self.claude / "skills" / name / "SKILL.md").is_file(), name)
        self.assertIn("research-deep", SKILLS)
        self.assertFalse((self.claude / "skills" / "deep-research").exists())
        self.assertTrue((self.claude / "skills" / "research-deep" / "LICENSE").is_file())
        for lang in ("bash", "python", "typescript"):
            self.assertTrue((self.claude / "rules" / f"{lang}.md").is_file())

    def test_no_test_files_or_placeholders(self) -> None:
        self.install()
        self.assertFalse((self.ak / "scripts" / "tests").exists())
        self.assertEqual(list(self.ak.rglob("*.test.mjs")), [])
        for path in list((self.ak / "core").rglob("*.md")) + [self.ak / "tools" / "TOOLS.md"]:
            self.assertNotIn("{{", path.read_text(encoding="utf-8"), path.name)
        user = (self.ak / "core" / "USER.md").read_text(encoding="utf-8")
        self.assertIn("**Name:** Анна", user)
        self.assertIn("Asia/Makassar", user)

    def test_hooks_executable_and_registered(self) -> None:
        self.install()
        for hook in ("block-dangerous.sh", "protect-files.sh", "correction-detector.sh"):
            self.assertTrue(os.access(self.ak / "hooks" / hook, os.X_OK), hook)
        self.assertTrue(os.access(self.ak / "bin" / "agent-kit", os.X_OK))
        cmds = self.commands()
        self.assertIn('"$HOME/.claude/agent-kit/hooks/block-dangerous.sh"', cmds)
        self.assertIn('"$HOME/.claude/agent-kit/hooks/protect-files.sh"', cmds)
        self.assertIn('"$HOME/.claude/agent-kit/hooks/correction-detector.sh"', cmds)
        self.assertNotIn("env", self.settings())

    def test_registered_correction_detector_runs_through_shell(self) -> None:
        """Outside a kit project the lesson goes to the global journal."""
        self.install()
        cmd = next(c for c in self.commands() if "correction-detector" in c)
        env = dict(os.environ, HOME=str(self.home))
        env.pop("CLAUDE_PROJECT_DIR", None)
        result = subprocess.run(["bash", "-c", cmd], input=json.dumps({"prompt": "wrong"}),
                                text=True, capture_output=True, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.ak / "core" / "LEARNINGS.md"), result.stdout)

    def test_registered_hook_blocks_through_shell(self) -> None:
        """The command string as Claude Code runs it, with a HOME containing spaces."""
        self.install()
        cmd = next(c for c in self.commands() if "block-dangerous" in c)
        payload = json.dumps({"tool_input": {"command": "rm -rf /tmp/x"}})
        result = subprocess.run(["bash", "-c", cmd], input=payload, text=True,
                                capture_output=True, env=dict(os.environ, HOME=str(self.home)))
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_global_claude_md_imports(self) -> None:
        self.install()
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn(BEGIN, text)
        for rel in ("USER.md", "rules.md", "LEARNINGS.md"):
            self.assertIn(f"@~/.claude/agent-kit/core/{rel}", text)

    def test_onboard_finds_global_slots(self) -> None:
        self.install()
        helper = self.claude / ONBOARD
        listed = subprocess.run([sys.executable, str(helper), "list", "--root", str(self.ak)],
                                capture_output=True, text=True, check=True)
        self.assertEqual(len(json.loads(listed.stdout)), 5)

    def test_non_tty_without_yes_uses_defaults(self) -> None:
        env = self.env(USER="tester")
        result = subprocess.run(["bash", str(INSTALL)], capture_output=True, text=True,
                                env=env, stdin=subprocess.DEVNULL, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("**Name:** tester", (self.ak / "core" / "USER.md").read_text())

    def test_unknown_option_refused(self) -> None:
        result = self.install("--bogus", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ak.exists())


class RerunTests(InstallCase):
    """Re-running changes nothing; operator content always survives."""

    def test_rerun_is_byte_stable(self) -> None:
        self.install()
        before = snapshot(self.claude)
        self.install()
        self.assertEqual(snapshot(self.claude), before)

    def test_existing_global_files_preserved(self) -> None:
        self.claude.mkdir(parents=True)
        (self.claude / "CLAUDE.md").write_text("# Mine\nkeep this\n", encoding="utf-8")
        (self.claude / "settings.json").write_text(json.dumps({
            "model": "opus", "env": {"X": "1"},
            "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "mine.sh"}]}]},
        }), encoding="utf-8")
        (self.claude / "rules").mkdir()
        (self.claude / "rules" / "python.md").write_text("my python rules")
        self.install()
        text = (self.claude / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mine\nkeep this\n"))
        self.assertIn(BEGIN, text)
        data = self.settings()
        self.assertEqual(data["model"], "opus")
        self.assertEqual(data["env"], {"X": "1"})
        self.assertIn("mine.sh", self.commands())
        self.assertEqual((self.claude / "rules" / "python.md").read_text(), "my python rules")

    def test_foreign_skill_kept_whole(self) -> None:
        mine = self.claude / "skills" / "gws"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("my own gws skill")
        result = self.install()
        self.assertIn("foreign", result.stdout)
        self.assertEqual(sorted(p.name for p in mine.iterdir()), ["SKILL.md"])
        self.assertEqual((mine / "SKILL.md").read_text(), "my own gws skill")

    def test_onboarded_profile_survives_rerun(self) -> None:
        self.install()
        user = self.ak / "core" / "USER.md"
        user.write_text(user.read_text(encoding="utf-8") + "\nmy answers\n", encoding="utf-8")
        learnings = self.ak / "core" / "LEARNINGS.md"
        learnings.write_text("lessons", encoding="utf-8")
        result = self.install("--name", "Other")
        self.assertIn("modified", result.stdout)
        self.assertIn("my answers", user.read_text(encoding="utf-8"))
        self.assertEqual(learnings.read_text(), "lessons")

    def test_broken_settings_not_activated(self) -> None:
        self.claude.mkdir(parents=True)
        (self.claude / "settings.json").write_text("{ broken", encoding="utf-8")
        result = self.install(ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.claude / "settings.json").read_text(), "{ broken")
        self.assertFalse(self.ak.exists())
        self.assertFalse((self.claude / "skills").exists())
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_broken_markers_not_activated(self) -> None:
        self.claude.mkdir(parents=True)
        bad = f"# Mine\n{BEGIN}\nno end marker\n"
        (self.claude / "CLAUDE.md").write_text(bad, encoding="utf-8")
        result = self.install(ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.claude / "CLAUDE.md").read_text(encoding="utf-8"), bad)
        self.assertFalse(self.ak.exists())
        self.assertFalse((self.claude / "settings.json").exists())
        self.assertFalse((self.claude / "skills").exists())

    def test_edited_version_kept(self) -> None:
        self.install()
        (self.ak / "VERSION").write_text("mine\n")
        self.install()
        self.assertEqual((self.ak / "VERSION").read_text(), "mine\n")


FAKE_CLAUDE = """#!/bin/sh
# Test double: logs every call; FAKE_CLAUDE_LIST is the plugin list output.
echo "$*" >> "$FAKE_CLAUDE_LOG"
case "$1 $2" in
  "plugin list") printf '%s\\n' "${FAKE_CLAUDE_LIST:-}" ;;
  "plugin install") [ -z "${FAKE_CLAUDE_FAIL:-}" ] || exit 1 ;;
esac
exit 0
"""

FAKE_CRONTAB = """#!/bin/sh
case "$1" in
  -l) if [ -f "$FAKE_CRONTAB_FILE" ]; then cat "$FAKE_CRONTAB_FILE";
      else echo "no crontab for tester" >&2; exit 1; fi ;;
  -) cat > "$FAKE_CRONTAB_FILE" ;;
esac
"""


class AfterLayerTests(InstallCase):
    """Superpowers and the upkeep schedule: best effort, never fail the install."""

    def setUp(self) -> None:
        super().setUp()
        self.bin = self.home / "fakebin"
        self.bin.mkdir()
        for name, body in (("claude", FAKE_CLAUDE), ("crontab", FAKE_CRONTAB)):
            (self.bin / name).write_text(body, encoding="utf-8")
            (self.bin / name).chmod(0o755)
        self.log = self.home / "claude.log"
        self.cron = self.home / "crontab.txt"

    def fake_env(self, **extra: str) -> Dict[str, str]:
        return self.env(AGENT_KIT_CLAUDE=str(self.bin / "claude"), FAKE_CLAUDE_LOG=str(self.log),
                        FAKE_CRONTAB_FILE=str(self.cron),
                        PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", **extra)

    def calls(self) -> List[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    SP = "superpowers@superpowers-marketplace"

    def test_superpowers_installed(self) -> None:
        result = self.install(env=self.fake_env())
        self.assertIn("plugin marketplace add obra/superpowers-marketplace", self.calls())
        self.assertIn(f"plugin install {self.SP}", self.calls())
        self.assertIn("Superpowers: installed", result.stdout)
        self.assertIs(self.settings()["enabledPlugins"][self.SP], True)

    def test_superpowers_already_present(self) -> None:
        result = self.install(env=self.fake_env(FAKE_CLAUDE_LIST="superpowers@claude-plugins-official"))
        self.assertFalse([c for c in self.calls() if c.startswith("plugin install")])
        self.assertIn("Superpowers: already installed", result.stdout)
        self.assertNotIn("enabledPlugins", self.settings())

    def test_superpowers_failure_only_warns(self) -> None:
        result = self.install(env=self.fake_env(FAKE_CLAUDE_FAIL="1"))
        self.assertIn("Superpowers: enabled", result.stdout)
        self.assertIn(f"/plugin install {self.SP}", result.stdout)
        self.assertTrue((self.ak / "VERSION").exists())

    def test_no_claude_enables_in_settings(self) -> None:
        result = self.install()
        self.assertIn("Superpowers: enabled, Claude downloads it on next start", result.stdout)
        settings = self.settings()
        self.assertIs(settings["enabledPlugins"][self.SP], True)
        self.assertEqual(settings["extraKnownMarketplaces"]["superpowers-marketplace"]["source"],
                         {"source": "github", "repo": "obra/superpowers-marketplace"})
        self.assertIn("/plugin marketplace add obra/superpowers-marketplace", result.stdout)

    def test_operator_disabled_superpowers_is_kept(self) -> None:
        self.claude.mkdir(parents=True, exist_ok=True)
        (self.claude / "settings.json").write_text(json.dumps({"enabledPlugins": {self.SP: False}}))
        result = self.install(env=self.fake_env())
        self.assertIs(self.settings()["enabledPlugins"][self.SP], False)
        self.assertFalse([c for c in self.calls() if c.startswith("plugin install")])
        self.assertIn("Superpowers: off", result.stdout)

    def test_no_superpowers_flag(self) -> None:
        self.install("--no-superpowers", env=self.fake_env())
        self.assertEqual(self.calls(), [])
        self.assertNotIn("enabledPlugins", self.settings())

    def test_upkeep_scheduled_at_given_time(self) -> None:
        result = self.install("--upkeep-at", "13:30", env=self.fake_env())
        self.assertIn("30 13 * * *", self.cron.read_text())
        self.assertIn("Memory upkeep: daily at 13:30", result.stdout)

    def test_yes_without_time_schedules_nothing(self) -> None:
        result = self.install(env=self.fake_env())
        self.assertFalse(self.cron.exists())
        self.assertIn("Memory upkeep: off", result.stdout)
        self.assertIn("cron install --at 13:00", result.stdout)

    def test_bad_time_refused_before_writing(self) -> None:
        result = self.install("--upkeep-at", "25:00", ok=False, env=self.fake_env())
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ak.exists())

    def test_time_and_no_upkeep_conflict(self) -> None:
        result = self.install("--upkeep-at", "13:00", "--no-upkeep", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ak.exists())

    def test_next_hints_drop_new_project(self) -> None:
        result = self.install()
        self.assertNotIn("agent-kit new", result.stdout)
        self.assertIn("/onboard", result.stdout)


class ProjectsFolderTests(InstallCase):
    """--projects-dir creates the parent folder whose CLAUDE.md every project inherits."""

    def folder(self) -> Path:
        return self.home / "Проекты"

    def test_folder_and_instructions_created(self) -> None:
        result = self.install("--projects-dir", str(self.folder()))
        md = self.folder() / "CLAUDE.md"
        self.assertTrue(md.is_file())
        text = md.read_text(encoding="utf-8")
        self.assertNotIn("{{", text)
        for heading in ("## Work directions", "## Folder map", "## Saving materials"):
            self.assertIn(heading, text)
        self.assertIn(f"Projects folder: {self.folder()}", result.stdout)

    def test_not_created_without_flag(self) -> None:
        result = self.install()
        self.assertFalse(self.folder().exists())
        self.assertFalse((self.home / "Projects").exists())
        self.assertIn("Projects folder: off", result.stdout)

    def test_edited_instructions_survive_rerun(self) -> None:
        self.install("--projects-dir", str(self.folder()))
        md = self.folder() / "CLAUDE.md"
        md.write_text("# My directions\n", encoding="utf-8")
        self.install("--projects-dir", str(self.folder()))
        self.assertEqual(md.read_text(encoding="utf-8"), "# My directions\n")

    def test_existing_foreign_file_kept(self) -> None:
        self.folder().mkdir()
        md = self.folder() / "CLAUDE.md"
        md.write_text("mine\n", encoding="utf-8")
        self.install("--projects-dir", str(self.folder()))
        self.assertEqual(md.read_text(encoding="utf-8"), "mine\n")

    def test_home_refused_before_writing(self) -> None:
        result = self.install("--projects-dir", str(self.home), ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ak.exists())
        self.assertFalse((self.home / "CLAUDE.md").exists())

    def test_relative_path_refused(self) -> None:
        result = self.install("--projects-dir", "Проекты", ok=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.ak.exists())

    def test_project_template_has_verification(self) -> None:
        self.install()
        text = (self.ak / "templates/project/CLAUDE.md.template").read_text(encoding="utf-8")
        self.assertIn("## Verification", text)


if __name__ == "__main__":
    unittest.main()
