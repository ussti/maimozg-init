"""Memory scope: the recent.md writer, project-bounded recall, the correction detector.

Covers step 8 of the projects rebuild: a project sees only its own memory, recall output
is bounded, lessons default to the project and reach the global journal only on an
explicit promotion, and handoff.md has a real producer.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

KIT = Path(__file__).resolve().parents[2]
HELPER = KIT / "scripts" / "memory-files.py"
HOOKS = KIT / "hooks"
NODE = shutil.which("node")
RECALL_CONTEXT_MAX = 4000
PARALLEL_WRITERS = 8
LOCK_BUSY_MAX_SECONDS = 15


def transcript_lines(prompt: str, reply: str) -> List[Dict[str, object]]:
    """A Claude Code transcript: prompt, tool call, tool result, final text."""
    return [
        {"type": "user", "message": {"role": "user", "content": "old prompt"}},
        {"type": "assistant", "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "old reply"}]}},
        {"type": "user", "message": {"role": "user", "content": prompt}},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "a.txt"}]}},
        {"type": "assistant", "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": reply}]}},
    ]


class ScopeCase(unittest.TestCase):
    """A temp root holding a kit home, two projects and a HOME."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="kit scope ü "))
        self.home = self.root / "home"
        self.ak = self.home / ".claude" / "agent-kit"
        (self.ak / "hooks").mkdir(parents=True)
        (self.ak / "scripts").mkdir()
        (self.ak / "core").mkdir()
        for hook in ("write-handoff.sh", "local-recall.mjs", "correction-detector.sh"):
            shutil.copy(HOOKS / hook, self.ak / "hooks" / hook)
        shutil.copy(HELPER, self.ak / "scripts" / "memory-files.py")
        (self.ak / "core" / "LEARNINGS.md").write_text("# LEARNINGS\n", encoding="utf-8")
        self.alpha = self.make_project("alpha app")
        self.beta = self.make_project("beta app")

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def make_project(self, name: str) -> Path:
        project = self.root / name
        for sub in ("core/hot", "core/warm", "core/archive"):
            (project / ".claude" / sub).mkdir(parents=True)
        return project

    def core(self, project: Path) -> Path:
        return project / ".claude" / "core"

    def run_hook(self, name: str, payload: object, project: Optional[Path],
                 path: Optional[str] = None) -> subprocess.CompletedProcess:
        env = dict(os.environ, HOME=str(self.home))
        env.pop("CLAUDE_PROJECT_DIR", None)
        if project is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project)
        if path is not None:
            env["PATH"] = path
        hook = self.ak / "hooks" / name
        cmd = [NODE or "node", str(hook)] if name.endswith(".mjs") else ["bash", str(hook)]
        stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=env,
                              check=False)


class RecordTests(ScopeCase):
    """Stop hook: write-handoff.sh records the exchange, then rebuilds handoff.md."""

    def stop_payload(self, prompt: str, reply: str, **extra: object) -> Dict[str, object]:
        transcript = self.root / f"t-{abs(hash(prompt))}.jsonl"
        transcript.write_text(
            "".join(json.dumps(line) + "\n" for line in transcript_lines(prompt, reply)),
            encoding="utf-8")
        payload: Dict[str, object] = {"hook_event_name": "Stop", "session_id": "abcdef123456",
                                      "transcript_path": str(transcript)}
        payload.update(extra)
        return payload

    def recent(self) -> str:
        return (self.core(self.alpha) / "hot" / "recent.md").read_text(encoding="utf-8")

    def test_records_last_prompt_and_final_text(self) -> None:
        result = self.run_hook("write-handoff.sh",
                               self.stop_payload("deploy the landing", "Deployed, link sent."),
                               self.alpha)
        self.assertEqual(result.returncode, 0, result.stderr)
        recent = self.recent()
        self.assertIn("deploy the landing", recent)
        self.assertIn("Deployed, link sent.", recent)
        self.assertNotIn("old prompt", recent)
        self.assertRegex(recent, r"(?m)^### \d{4}-\d\d-\d\d \d\d:\d\dZ \[abcdef12\]$")
        handoff = (self.core(self.alpha) / "hot" / "handoff.md").read_text(encoding="utf-8")
        self.assertIn("deploy the landing", handoff)
        self.assertFalse((self.core(self.beta) / "hot" / "recent.md").exists())

    def test_last_assistant_message_wins_over_transcript(self) -> None:
        payload = self.stop_payload("p", "from transcript", last_assistant_message="from hook")
        self.run_hook("write-handoff.sh", payload, self.alpha)
        self.assertIn("from hook", self.recent())
        self.assertNotIn("from transcript", self.recent())

    def test_repeat_is_not_duplicated(self) -> None:
        payload = self.stop_payload("same", "same reply")
        self.run_hook("write-handoff.sh", payload, self.alpha)
        self.run_hook("write-handoff.sh", payload, self.alpha)
        self.assertEqual(self.recent().count("same reply"), 1)

    def test_keeps_preamble_and_bounds_entries(self) -> None:
        (self.core(self.alpha) / "hot" / "recent.md").write_text(
            "# Hot memory\n\n_note_\n", encoding="utf-8")
        for i in range(5):
            result = subprocess.run(
                [sys.executable, str(HELPER), "record", str(self.core(self.alpha) / "hot"),
                 "--keep", "3"],
                input=json.dumps(self.stop_payload(f"prompt {i}", f"reply {i}")),
                capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        recent = self.recent()
        self.assertTrue(recent.startswith("# Hot memory\n\n_note_\n"))
        self.assertEqual(recent.count("\n### "), 3)
        self.assertNotIn("prompt 1", recent)
        self.assertIn("prompt 4", recent)

    def test_redacts_and_clips(self) -> None:
        secret = "ghp_" + "a" * 36
        long_reply = "word " * 400
        self.run_hook("write-handoff.sh",
                      self.stop_payload(f"token {secret}\n### fake header", long_reply),
                      self.alpha)
        recent = self.recent()
        self.assertNotIn(secret, recent)
        self.assertEqual(recent.count("\n### "), 1)
        agent_line = [ln for ln in recent.splitlines() if ln.startswith("**Agent:**")][0]
        self.assertLess(len(agent_line), 700)

    def test_bad_input_is_a_noop(self) -> None:
        for payload in ("not json", {"transcript_path": str(self.root / "missing.jsonl")}, {}):
            result = self.run_hook("write-handoff.sh", payload, self.alpha)
            self.assertEqual(result.returncode, 0)
        self.assertFalse((self.core(self.alpha) / "hot" / "recent.md").exists())

    def test_symlinked_core_is_not_written_through(self) -> None:
        outside = self.root / "outside"
        (outside / "hot").mkdir(parents=True)
        victim = self.make_project("victim")
        shutil.rmtree(self.core(victim))
        self.core(victim).symlink_to(outside)
        result = self.run_hook("write-handoff.sh", self.stop_payload("leak", "leak"), victim)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(sorted(p.name for p in (outside / "hot").iterdir()), [])

    def test_busy_lock_skips_instead_of_hanging(self) -> None:
        hot = self.core(self.alpha) / "hot"
        with open(hot / ".memory.lock", "w", encoding="utf-8") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            started = time.monotonic()
            result = self.run_hook("write-handoff.sh", self.stop_payload("busy", "busy"),
                                   self.alpha)
            elapsed = time.monotonic() - started
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(elapsed, LOCK_BUSY_MAX_SECONDS)
        self.assertIn("lock busy", result.stderr)
        self.assertFalse((hot / "recent.md").exists())

    def test_concurrent_writers_lose_nothing(self) -> None:
        payloads = [self.stop_payload(f"parallel {i}", f"answer {i}")
                    for i in range(PARALLEL_WRITERS)]
        with ThreadPoolExecutor(max_workers=PARALLEL_WRITERS) as pool:
            results = list(pool.map(
                lambda p: self.run_hook("write-handoff.sh", p, self.alpha), payloads))
        self.assertTrue(all(r.returncode == 0 for r in results))
        recent = self.recent()
        for i in range(PARALLEL_WRITERS):
            self.assertIn(f"answer {i}", recent)


@unittest.skipIf(NODE is None, "node not installed")
class RecallTests(ScopeCase):
    """local-recall.mjs searches the current project's cold memory only."""

    def recall(self, prompt: str, project: Optional[Path]) -> str:
        result = self.run_hook("local-recall.mjs", {"prompt": prompt}, project)
        self.assertEqual(result.returncode, 0, result.stderr)
        if not result.stdout:
            return ""
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_sees_own_project_not_the_other(self) -> None:
        (self.core(self.alpha) / "MEMORY.md").write_text(
            "# MEMORY\n\n## Billing\nalpha uses stripe webhooks\n", encoding="utf-8")
        (self.core(self.beta) / "MEMORY.md").write_text(
            "# MEMORY\n\n## Billing\nbeta client secretplan webhooks\n", encoding="utf-8")
        context = self.recall("how do stripe webhooks work here", self.alpha)
        self.assertIn("alpha uses stripe", context)
        self.assertNotIn("beta client", context)

    def test_searches_project_learnings_journal_and_archive(self) -> None:
        core = self.core(self.alpha)
        (core / "LEARNINGS.md").write_text("# L\n\n## 2026-11-01\nmigrations need backups\n",
                                           encoding="utf-8")
        (core / "hot" / "recent.md").write_text(
            "# Hot\n\n### 2026-11-02 10:00Z [s]\n**Operator:** rename the invoices table\n",
            encoding="utf-8")
        (core / "archive" / "2026-10.md").write_text("# Arch\n\n## old\ninvoices were csv\n",
                                                     encoding="utf-8")
        context = self.recall("migrations invoices", self.alpha)
        self.assertIn("migrations need backups", context)
        self.assertIn("rename the invoices table", context)
        self.assertIn("invoices were csv", context)

    def test_skips_files_already_in_context(self) -> None:
        core = self.core(self.alpha)
        (core / "warm" / "decisions.md").write_text("# D\n\n## x\nkubernetes chosen\n",
                                                    encoding="utf-8")
        (core / "hot" / "handoff.md").write_text("# H\n\n### y\nkubernetes again\n",
                                                 encoding="utf-8")
        self.assertEqual(self.recall("kubernetes", self.alpha), "")

    def test_no_project_dir_means_no_recall(self) -> None:
        (self.ak / "core" / "MEMORY.md").write_text("# M\n\n## k\nglobalterm here\n",
                                                    encoding="utf-8")
        self.assertEqual(self.recall("globalterm", None), "")

    def test_project_without_memory_is_silent(self) -> None:
        bare = self.root / "bare"
        bare.mkdir()
        self.assertEqual(self.recall("anything useful", bare), "")

    def test_symlinked_file_is_skipped(self) -> None:
        (self.core(self.beta) / "MEMORY.md").write_text("# M\n\n## k\nleakterm beta\n",
                                                        encoding="utf-8")
        (self.core(self.alpha) / "MEMORY.md").symlink_to(self.core(self.beta) / "MEMORY.md")
        self.assertEqual(self.recall("leakterm", self.alpha), "")

    def test_symlinked_directories_are_skipped(self) -> None:
        (self.core(self.beta) / "MEMORY.md").write_text("# M\n\n## k\nleakdir beta\n",
                                                        encoding="utf-8")
        (self.core(self.beta) / "archive" / "a.md").write_text("# A\n\n## k\nleakarch\n",
                                                               encoding="utf-8")
        shutil.rmtree(self.core(self.alpha) / "archive")
        (self.core(self.alpha) / "archive").symlink_to(self.core(self.beta) / "archive")
        self.assertEqual(self.recall("leakarch", self.alpha), "")
        gamma = self.make_project("gamma")
        shutil.rmtree(self.core(gamma))
        self.core(gamma).symlink_to(self.core(self.beta))
        self.assertEqual(self.recall("leakdir", gamma), "")

    def test_output_is_bounded(self) -> None:
        sections = "".join(f"## s{i}\n" + "bounded " * 200 + "\n\n" for i in range(30))
        (self.core(self.alpha) / "MEMORY.md").write_text("# M\n\n" + sections,
                                                         encoding="utf-8")
        context = self.recall("bounded", self.alpha)
        self.assertTrue(context)
        self.assertLessEqual(len(context), RECALL_CONTEXT_MAX)


class CorrectionTests(ScopeCase):
    """correction-detector.sh: project journal by default, global only by promotion."""

    def no_jq_path(self) -> str:
        bin_dir = self.root / "bin"
        bin_dir.mkdir(exist_ok=True)
        for tool in ("bash", "python3", "grep", "cat", "dirname", "printf"):
            found = shutil.which(tool)
            if found and not (bin_dir / tool).exists():
                (bin_dir / tool).symlink_to(found)
        return str(bin_dir)

    def detect(self, prompt: str, project: Optional[Path]) -> str:
        result = self.run_hook("correction-detector.sh", {"prompt": prompt}, project,
                               path=self.no_jq_path())
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_points_at_project_journal_without_jq(self) -> None:
        (self.core(self.alpha) / "LEARNINGS.md").write_text("# L\n", encoding="utf-8")
        out = self.detect("нет, это неправильно, я же сказал", self.alpha)
        self.assertIn(str(self.core(self.alpha) / "LEARNINGS.md"), out)
        self.assertIn("agent-kit/core/LEARNINGS.md", out)
        self.assertIn("only after", out)

    def test_missing_project_journal_stays_in_project(self) -> None:
        out = self.detect("that's not what I asked, wrong", self.beta)
        self.assertIn(str(self.core(self.beta) / "LEARNINGS.md"), out)
        self.assertIn("create it", out)
        self.assertIn("only after", out)

    def test_outside_a_project_global_needs_agreement(self) -> None:
        bare = self.root / "bare dir"
        bare.mkdir()
        for project in (bare, None):
            out = self.detect("это неправильно", project)
            self.assertIn(str(self.ak / "core" / "LEARNINGS.md"), out)
            self.assertIn("only after the operator agrees", out)
            self.assertNotIn("Before anything else", out)

    def test_ordinary_prompt_is_silent(self) -> None:
        self.assertEqual(self.detect("add a dark theme", self.alpha), "")
        self.assertEqual(self.detect("", self.alpha), "")


if __name__ == "__main__":
    unittest.main()
