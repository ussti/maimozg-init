"""Tests for scripts/kit-config.py: settings merge, marker blocks, owned file installs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List

KIT = Path(__file__).resolve().parents[2]
HELPER = KIT / "scripts" / "kit-config.py"
REFUSED = 1
BEGIN, END = "<!-- agent-kit:begin -->", "<!-- agent-kit:end -->"


def handler(command: str, timeout: int = 5) -> Dict[str, Any]:
    return {"type": "command", "command": command, "timeout": timeout}


def fragment(*commands: str, deny: List[str] = (), env: Dict[str, str] = None) -> Dict[str, Any]:
    """A kit fragment: each command as a Bash PreToolUse handler."""
    body: Dict[str, Any] = {
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler(c) for c in commands]}]},
    }
    if deny:
        body["permissions"] = {"deny": list(deny)}
    if env:
        body["env"] = env
    return body


class KitCase(unittest.TestCase):
    """Fresh temp dir with spaces and Unicode for each test."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="kit cfg мой "))
        self.settings = self.root / "settings.json"
        self.frag = self.root / "fragment.json"
        self.manifest = self.root / "agent-kit" / "manifest.json"

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def run_helper(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HELPER), *args],
                              capture_output=True, text=True, check=False)

    def merge(self, frag: Dict[str, Any]) -> subprocess.CompletedProcess:
        self.frag.write_text(json.dumps(frag), encoding="utf-8")
        return self.run_helper("merge-settings", str(self.settings), str(self.frag),
                               "--manifest", str(self.manifest))

    def load(self) -> Dict[str, Any]:
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def backups(self, target: Path) -> List[Path]:
        return sorted(target.parent.glob(f"{target.name}.bak-agent-kit-*"))

    def bash_commands(self) -> List[str]:
        groups = self.load().get("hooks", {}).get("PreToolUse", [])
        return [h["command"] for g in groups if g.get("matcher") == "Bash" for h in g["hooks"]]


class MergeSettingsTests(KitCase):
    """Kit registrations merge in, upgrade cleanly, and never touch operator content."""

    def check(self, frag: Dict[str, Any]) -> subprocess.CompletedProcess:
        self.frag.write_text(json.dumps(frag), encoding="utf-8")
        return self.run_helper("merge-settings", str(self.settings), str(self.frag),
                               "--manifest", str(self.manifest), "--check")

    def test_check_writes_nothing(self) -> None:
        result = self.check(fragment("$HOME/.claude/agent-kit/hooks/a.sh"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.settings.exists())
        self.assertFalse(self.manifest.exists())

    def test_check_refuses_broken_settings(self) -> None:
        for bad in ("{ broken", "[]", '{"hooks": []}'):
            self.settings.write_text(bad, encoding="utf-8")
            result = self.check(fragment("$HOME/.claude/agent-kit/hooks/a.sh"))
            self.assertEqual(result.returncode, REFUSED, bad)
            self.assertEqual(self.settings.read_text(), bad)

    def test_fresh_settings_created(self) -> None:
        result = self.merge(fragment("$HOME/.claude/agent-kit/hooks/a.sh"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.bash_commands(), ["$HOME/.claude/agent-kit/hooks/a.sh"])
        self.assertEqual(self.backups(self.settings), [])
        owned = json.loads(self.manifest.read_text())["settings"]
        self.assertEqual(len(next(iter(owned.values()))["hooks"]), 1)

    def test_preserves_unrelated_settings_and_handlers(self) -> None:
        mine = {
            "model": "opus", "statusLine": {"type": "command", "command": "x"},
            "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler("my-guard.sh", 9)]}],
                      "Stop": [{"hooks": [handler("notify.sh")]}]},
        }
        self.settings.write_text(json.dumps(mine), encoding="utf-8")
        self.merge(fragment("kit.sh"))
        data = self.load()
        self.assertEqual(data["model"], "opus")
        self.assertEqual(data["statusLine"], mine["statusLine"])
        self.assertEqual(data["hooks"]["Stop"], mine["hooks"]["Stop"])
        self.assertEqual(self.bash_commands(), ["my-guard.sh", "kit.sh"])
        self.assertEqual(len(self.backups(self.settings)), 1)

    def test_rerun_is_stable(self) -> None:
        self.merge(fragment("kit.sh", deny=["Bash(sudo *)"], env={"K": "1"}))
        first = self.settings.read_bytes()
        result = self.merge(fragment("kit.sh", deny=["Bash(sudo *)"], env={"K": "1"}))
        self.assertIn("unchanged", result.stdout)
        self.assertEqual(self.settings.read_bytes(), first)
        self.assertEqual(self.backups(self.settings), [])

    def test_changed_command_replaces_old_owned_handler(self) -> None:
        self.settings.write_text(json.dumps(
            {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler("mine.sh")]}]}}))
        self.merge(fragment("old-kit.sh"))
        self.merge(fragment("new-kit.sh"))
        self.assertEqual(self.bash_commands(), ["mine.sh", "new-kit.sh"])

    def test_rerun_keeps_position_after_operator_addition(self) -> None:
        self.merge(fragment("kit.sh"))
        data = self.load()
        data["hooks"]["PreToolUse"][0]["hooks"].append(handler("later.sh"))
        self.settings.write_text(json.dumps(data, indent=2) + "\n")
        result = self.merge(fragment("kit.sh"))
        self.assertIn("unchanged", result.stdout)
        self.assertEqual(self.bash_commands(), ["kit.sh", "later.sh"])

    def test_operator_empty_group_survives(self) -> None:
        self.settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": []}]}}))
        self.merge(fragment("kit.sh"))
        self.merge({"hooks": {}})
        self.assertEqual(self.load()["hooks"], {"Stop": [{"hooks": []}]})

    def test_deleted_kit_handler_is_restored(self) -> None:
        self.merge(fragment("kit.sh"))
        self.settings.write_text("{}")
        self.merge(fragment("kit.sh"))
        self.assertEqual(self.bash_commands(), ["kit.sh"])

    def test_dropped_handler_prunes_empty_group(self) -> None:
        self.merge(fragment("kit.sh"))
        self.merge({"hooks": {}})
        self.assertNotIn("hooks", self.load())

    def test_operator_identical_handler_is_not_claimed(self) -> None:
        self.settings.write_text(json.dumps(
            {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [handler("same.sh")]}]}}))
        self.merge(fragment("same.sh"))
        self.merge({"hooks": {}})
        self.assertEqual(self.bash_commands(), ["same.sh"])

    def test_other_handler_fields_distinguish_registrations(self) -> None:
        self.merge(fragment("kit.sh"))
        frag = fragment()
        frag["hooks"]["PreToolUse"][0]["hooks"] = [handler("kit.sh", timeout=30)]
        self.merge(frag)
        groups = self.load()["hooks"]["PreToolUse"]
        self.assertEqual([h["timeout"] for g in groups for h in g["hooks"]], [30])

    def test_permissions_union_and_retraction(self) -> None:
        self.settings.write_text(json.dumps({"permissions": {"deny": ["Bash(mine)"],
                                                              "allow": ["Read(*)"]}}))
        self.merge(fragment(deny=["Bash(mine)", "Bash(kit-a)", "Bash(kit-b)"]))
        self.assertEqual(self.load()["permissions"]["deny"],
                         ["Bash(mine)", "Bash(kit-a)", "Bash(kit-b)"])
        self.merge(fragment(deny=["Bash(kit-b)"]))
        perms = self.load()["permissions"]
        self.assertEqual(perms["deny"], ["Bash(mine)", "Bash(kit-b)"])
        self.assertEqual(perms["allow"], ["Read(*)"])

    def test_operator_env_value_wins_and_kit_env_retracts(self) -> None:
        self.settings.write_text(json.dumps({"env": {"MINE": "x", "SHARED": "operator"}}))
        self.merge(fragment(env={"SHARED": "kit", "KIT_ONLY": "1"}))
        self.assertEqual(self.load()["env"], {"MINE": "x", "SHARED": "operator", "KIT_ONLY": "1"})
        self.merge(fragment())
        self.assertEqual(self.load()["env"], {"MINE": "x", "SHARED": "operator"})

    def test_kit_env_value_upgrades(self) -> None:
        self.merge(fragment(env={"K": "1"}))
        self.merge(fragment(env={"K": "2"}))
        self.assertEqual(self.load()["env"], {"K": "2"})

    def test_operator_edited_kit_env_is_released(self) -> None:
        self.merge(fragment(env={"K": "1"}))
        data = self.load()
        data["env"]["K"] = "operator"
        self.settings.write_text(json.dumps(data))
        self.merge(fragment(env={"K": "2"}))
        self.assertEqual(self.load()["env"], {"K": "operator"})
        self.merge(fragment())
        self.assertEqual(self.load()["env"], {"K": "operator"})

    def test_nonstandard_json_constant_refused(self) -> None:
        self.settings.write_text('{"x": NaN}', encoding="utf-8")
        self.assertEqual(self.merge(fragment("kit.sh")).returncode, REFUSED)
        self.assertEqual(self.settings.read_text(), '{"x": NaN}')

    def test_malformed_settings_untouched(self) -> None:
        for text in ("{not json", "[]", json.dumps({"hooks": []}),
                     json.dumps({"hooks": {"Stop": {}}}), json.dumps({"permissions": {"deny": "x"}})):
            with self.subTest(text=text):
                self.settings.write_text(text, encoding="utf-8")
                result = self.merge(fragment("kit.sh"))
                self.assertEqual(result.returncode, REFUSED)
                self.assertIn("refused", result.stderr)
                self.assertEqual(self.settings.read_text(encoding="utf-8"), text)
                self.assertEqual(self.backups(self.settings), [])

    def test_malformed_manifest_refuses(self) -> None:
        self.manifest.parent.mkdir(parents=True)
        self.manifest.write_text("{oops")
        self.assertEqual(self.merge(fragment("kit.sh")).returncode, REFUSED)
        self.assertFalse(self.settings.exists())

    def test_symlinked_settings_written_through(self) -> None:
        real = self.root / "dotfiles" / "settings.json"
        real.parent.mkdir()
        real.write_text("{}")
        self.settings.symlink_to(real)
        self.merge(fragment("kit.sh"))
        self.assertTrue(self.settings.is_symlink())
        self.assertIn("kit.sh", real.read_text())

    def test_mode_preserved(self) -> None:
        self.settings.write_text("{}")
        os.chmod(self.settings, 0o600)
        self.merge(fragment("kit.sh"))
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)


class MarkerBlockTests(KitCase):
    """One strictly delimited block; everything around it is kept byte-for-byte."""

    def setUp(self) -> None:
        super().setUp()
        self.target = self.root / "CLAUDE.md"
        self.body = self.root / "block.md"

    def block(self, body: str, name: str = "agent-kit") -> subprocess.CompletedProcess:
        self.body.write_text(body, encoding="utf-8")
        return self.run_helper("marker-block", str(self.target), str(self.body), "--name", name)

    def text(self) -> str:
        return self.target.read_bytes().decode("utf-8")

    def check(self) -> subprocess.CompletedProcess:
        return self.run_helper("marker-block", str(self.target), str(self.body), "--check")

    def test_check_writes_nothing(self) -> None:
        self.body.write_text("@x\n", encoding="utf-8")
        self.assertEqual(self.check().returncode, 0)
        self.assertFalse(self.target.exists())
        self.target.write_text("# Mine\n", encoding="utf-8")
        self.assertEqual(self.check().returncode, 0)
        self.assertEqual(self.text(), "# Mine\n")

    def test_check_refuses_bad_markers(self) -> None:
        self.body.write_text("@x\n", encoding="utf-8")
        self.target.write_text(f"{BEGIN}\nno end\n", encoding="utf-8")
        self.assertEqual(self.check().returncode, REFUSED)
        self.assertEqual(self.text(), f"{BEGIN}\nno end\n")

    def test_missing_file_created(self) -> None:
        self.assertEqual(self.block("@~/.claude/a.md\n").returncode, 0)
        self.assertEqual(self.text(), f"{BEGIN}\n@~/.claude/a.md\n{END}\n")
        self.assertEqual(self.backups(self.target), [])

    def test_appended_after_operator_text(self) -> None:
        self.target.write_text("# Mine\nkeep me", encoding="utf-8")
        self.block("@x\n")
        self.assertEqual(self.text(), f"# Mine\nkeep me\n\n{BEGIN}\n@x\n{END}\n")
        self.assertEqual(len(self.backups(self.target)), 1)

    def test_replaced_in_place(self) -> None:
        self.target.write_text(f"top\n{BEGIN}\nold\n{END}\nbottom\n", encoding="utf-8")
        self.block("new 1\nnew 2\n")
        self.assertEqual(self.text(), f"top\n{BEGIN}\nnew 1\nnew 2\n{END}\nbottom\n")

    def test_idempotent(self) -> None:
        self.target.write_text("top\n", encoding="utf-8")
        self.block("@x\n")
        first = self.target.read_bytes()
        result = self.block("@x\n")
        self.assertIn("unchanged", result.stdout)
        self.assertEqual(self.target.read_bytes(), first)
        self.assertEqual(len(self.backups(self.target)), 1)

    def test_crlf_preserved(self) -> None:
        self.target.write_bytes(f"top\r\n{BEGIN}\r\nold\r\n{END}\r\nend\r\n".encode())
        self.block("a\nb\n")
        self.assertEqual(self.target.read_bytes(),
                         f"top\r\n{BEGIN}\r\na\r\nb\r\n{END}\r\nend\r\n".encode())

    def test_block_at_eof_without_newline(self) -> None:
        self.target.write_text(f"top\n{BEGIN}\nold\n{END}", encoding="utf-8")
        self.block("new\n")
        self.assertEqual(self.text(), f"top\n{BEGIN}\nnew\n{END}")

    def test_conflicting_markers_refused(self) -> None:
        cases = (
            f"{BEGIN}\na\n{END}\n{BEGIN}\nb\n{END}\n",
            f"{END}\na\n{BEGIN}\n",
            f"{BEGIN}\nunclosed\n",
            f"text {BEGIN} inline\n{END}\n",
        )
        for text in cases:
            with self.subTest(text=text):
                self.target.write_text(text, encoding="utf-8")
                result = self.block("new\n")
                self.assertEqual(result.returncode, REFUSED)
                self.assertEqual(self.text(), text)
                self.assertEqual(self.backups(self.target), [])

    def test_other_named_blocks_ignored(self) -> None:
        other = "<!-- project:begin -->\nx\n<!-- project:end -->\n"
        self.target.write_text(other, encoding="utf-8")
        self.block("@k\n")
        self.assertTrue(self.text().startswith(other))

    def test_marker_inside_content_refused(self) -> None:
        self.target.write_text("top\n", encoding="utf-8")
        self.assertEqual(self.block(f"a\n{BEGIN}\nb\n").returncode, REFUSED)
        self.assertEqual(self.text(), "top\n")

    def test_non_utf8_refused(self) -> None:
        self.target.write_bytes(b"\xff\xfe junk")
        self.assertEqual(self.block("x\n").returncode, REFUSED)
        self.assertEqual(self.target.read_bytes(), b"\xff\xfe junk")


class InstallFileTests(KitCase):
    """Kit files upgrade when untouched and are kept when the operator edited them."""

    def setUp(self) -> None:
        super().setUp()
        self.src = self.root / "kit" / "skill.md"
        self.src.parent.mkdir()
        self.dst = self.root / "home" / "skills" / "skill.md"

    def install(self, content: str) -> str:
        self.src.write_text(content, encoding="utf-8")
        result = self.run_helper("install-file", str(self.src), str(self.dst),
                                 "--manifest", str(self.manifest))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.split()[0]

    def test_lifecycle(self) -> None:
        self.assertEqual(self.install("v1"), "new")
        self.assertEqual(self.install("v1"), "same")
        self.assertEqual(self.install("v2"), "upgraded")
        self.assertEqual(self.dst.read_text(), "v2")
        saved = self.backups(self.dst)
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(), "v1")
        self.dst.write_text("operator edit")
        self.assertEqual(self.install("v3"), "modified")
        self.assertEqual(self.dst.read_text(), "operator edit")

    def test_foreign_file_kept(self) -> None:
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("someone else's skill")
        self.assertEqual(self.install("kit"), "foreign")
        self.assertEqual(self.dst.read_text(), "someone else's skill")

    def test_identical_foreign_file_adopted(self) -> None:
        self.dst.parent.mkdir(parents=True)
        self.dst.write_text("v1")
        self.assertEqual(self.install("v1"), "same")
        self.assertEqual(self.install("v2"), "upgraded")

    def test_symlink_not_followed(self) -> None:
        outside = self.root / "outside.md"
        outside.write_text("keep")
        self.dst.parent.mkdir(parents=True)
        self.dst.symlink_to(outside)
        self.assertEqual(self.install("kit"), "foreign")
        self.assertEqual(outside.read_text(), "keep")

    def test_executable_bit_kept(self) -> None:
        self.src.write_text("#!/bin/sh\n")
        os.chmod(self.src, 0o755)
        self.run_helper("install-file", str(self.src), str(self.dst), "--manifest", str(self.manifest))
        self.assertTrue(os.access(self.dst, os.X_OK))


class RenderTests(KitCase):
    """Placeholders are filled literally; a leftover placeholder refuses."""

    def render(self, text: str, *pairs: str) -> subprocess.CompletedProcess:
        src = self.root / "in.md.template"
        src.write_text(text, encoding="utf-8")
        args = ["render", str(src), str(self.root / "out" / "in.md")]
        for pair in pairs:
            args += ["--var", pair]
        return self.run_helper(*args)

    def out(self) -> str:
        return (self.root / "out" / "in.md").read_text(encoding="utf-8")

    def test_values_filled_literally(self) -> None:
        result = self.render("# {{NAME}} in {{TZ}}\n", "NAME=Анна & $HOME \\1", "TZ=Asia/Makassar")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.out(), "# Анна & $HOME \\1 in Asia/Makassar\n")

    def test_value_may_contain_equals(self) -> None:
        self.assertEqual(self.render("{{A}}", "A=x=y").returncode, 0)
        self.assertEqual(self.out(), "x=y")

    def test_unfilled_placeholder_refused(self) -> None:
        result = self.render("{{NAME}} {{MISSING}}", "NAME=a")
        self.assertEqual(result.returncode, REFUSED)
        self.assertIn("MISSING", result.stderr)
        self.assertFalse((self.root / "out" / "in.md").exists())

    def test_value_with_placeholder_refused(self) -> None:
        self.assertEqual(self.render("{{A}}", "A={{B}}").returncode, REFUSED)

    def test_bad_var_refused(self) -> None:
        self.assertEqual(self.render("x", "novalue").returncode, REFUSED)
        self.assertEqual(self.render("x", "lower=1").returncode, REFUSED)

    def test_mode_copied(self) -> None:
        src = self.root / "run.sh"
        src.write_text("#!/bin/sh\n")
        os.chmod(src, 0o755)
        out = self.root / "run-out.sh"
        self.assertEqual(self.run_helper("render", str(src), str(out)).returncode, 0)
        self.assertTrue(os.access(out, os.X_OK))


class InstallTreeTests(KitCase):
    """A directory installs file by file; --unit keeps a foreign directory whole."""

    def setUp(self) -> None:
        super().setUp()
        self.src = self.root / "kit" / "skill"
        self.dst = self.root / "home" / "skills" / "skill"
        self.put(self.src, {"SKILL.md": "v1", "lib/run.sh": "#!/bin/sh\n"})

    @staticmethod
    def put(base: Path, files: Dict[str, str]) -> None:
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def tree(self, *extra: str) -> subprocess.CompletedProcess:
        result = self.run_helper("install-tree", str(self.src), str(self.dst),
                                 "--manifest", str(self.manifest), *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_fresh_tree_and_rerun(self) -> None:
        os.chmod(self.src / "lib" / "run.sh", 0o755)
        self.assertIn("new 2", self.tree("--unit").stdout)
        self.assertEqual((self.dst / "SKILL.md").read_text(), "v1")
        self.assertTrue(os.access(self.dst / "lib" / "run.sh", os.X_OK))
        self.assertIn("same 2", self.tree("--unit").stdout)

    def test_upgrade_and_operator_edit(self) -> None:
        self.tree("--unit")
        (self.dst / "lib" / "run.sh").write_text("mine")
        self.put(self.src, {"SKILL.md": "v2", "lib/run.sh": "#!/bin/sh\necho 2\n"})
        out = self.tree("--unit").stdout
        self.assertIn("upgraded 1", out)
        self.assertIn("modified 1", out)
        self.assertEqual((self.dst / "SKILL.md").read_text(), "v2")
        self.assertEqual((self.dst / "lib" / "run.sh").read_text(), "mine")

    def test_new_file_added_to_owned_unit(self) -> None:
        self.tree("--unit")
        self.put(self.src, {"extra.md": "x"})
        self.assertIn("new 1", self.tree("--unit").stdout)
        self.assertTrue((self.dst / "extra.md").exists())

    def test_foreign_unit_skipped_whole(self) -> None:
        self.put(self.dst, {"SKILL.md": "someone else's"})
        out = self.tree("--unit").stdout
        self.assertIn("foreign", out)
        self.assertFalse((self.dst / "lib").exists())
        self.assertEqual((self.dst / "SKILL.md").read_text(), "someone else's")

    def test_identical_unit_adopted(self) -> None:
        self.put(self.dst, {"SKILL.md": "v1", "lib/run.sh": "#!/bin/sh\n"})
        self.assertIn("same 2", self.tree("--unit").stdout)
        self.put(self.src, {"SKILL.md": "v2"})
        self.assertIn("upgraded 1", self.tree("--unit").stdout)

    def test_identical_files_plus_extra_is_foreign(self) -> None:
        """Kit files plus the operator's own note: never adopted, nothing overwritten."""
        self.put(self.dst, {"SKILL.md": "v1", "lib/run.sh": "#!/bin/sh\n", "my-notes.md": "n"})
        self.assertIn("foreign", self.tree("--unit").stdout)
        self.assertFalse(self.manifest.exists() and "SKILL.md" in self.manifest.read_text())
        self.put(self.src, {"SKILL.md": "v2"})
        self.assertIn("foreign", self.tree("--unit").stdout)
        self.assertEqual((self.dst / "SKILL.md").read_text(), "v1")

    def test_without_unit_files_merge_into_existing_dir(self) -> None:
        self.put(self.dst, {"other.md": "operator"})
        out = self.tree().stdout
        self.assertIn("new 2", out)
        self.assertEqual((self.dst / "other.md").read_text(), "operator")

    def test_symlinked_unit_is_foreign(self) -> None:
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.dst.parent.mkdir(parents=True)
        self.dst.symlink_to(elsewhere, target_is_directory=True)
        self.assertIn("foreign", self.tree("--unit").stdout)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_missing_source_refused(self) -> None:
        result = self.run_helper("install-tree", str(self.root / "nope"), str(self.dst),
                                 "--manifest", str(self.manifest))
        self.assertEqual(result.returncode, REFUSED)


class EnablePluginTests(KitCase):
    """A plugin is declared in settings so Claude Code fetches it on next start."""

    PLUGIN = "superpowers@superpowers-marketplace"
    REPO = "obra/superpowers-marketplace"

    def enable(self, initial: Any = None) -> subprocess.CompletedProcess:
        if initial is not None:
            self.settings.write_text(json.dumps(initial), encoding="utf-8")
        return self.run_helper("enable-plugin", str(self.settings), self.PLUGIN,
                               "--marketplace-repo", self.REPO)

    def test_fresh_settings_get_plugin_and_marketplace(self) -> None:
        result = self.enable()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "enabled")
        data = self.load()
        self.assertIs(data["enabledPlugins"][self.PLUGIN], True)
        self.assertEqual(data["extraKnownMarketplaces"]["superpowers-marketplace"],
                         {"source": {"source": "github", "repo": self.REPO}})

    def test_existing_keys_are_kept(self) -> None:
        result = self.enable({"model": "opus", "enabledPlugins": {"x@y": True}})
        self.assertEqual(result.stdout.strip(), "enabled")
        data = self.load()
        self.assertEqual(data["model"], "opus")
        self.assertIs(data["enabledPlugins"]["x@y"], True)

    def test_same_plugin_from_other_marketplace_is_present(self) -> None:
        before = {"enabledPlugins": {"superpowers@claude-plugins-official": True}}
        result = self.enable(before)
        self.assertEqual(result.stdout.strip(), "present")
        self.assertEqual(self.load(), before)

    def test_explicit_false_is_respected(self) -> None:
        before = {"enabledPlugins": {self.PLUGIN: False}}
        result = self.enable(before)
        self.assertEqual(result.stdout.strip(), "disabled")
        self.assertEqual(self.load(), before)

    def test_rerun_is_present(self) -> None:
        self.enable()
        self.assertEqual(self.enable().stdout.strip(), "present")

    def test_malformed_enabled_plugins_refused(self) -> None:
        result = self.enable({"enabledPlugins": ["superpowers"]})
        self.assertEqual(result.returncode, REFUSED)
        self.assertEqual(self.load(), {"enabledPlugins": ["superpowers"]})


if __name__ == "__main__":
    unittest.main()
