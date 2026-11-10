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


if __name__ == "__main__":
    unittest.main()
