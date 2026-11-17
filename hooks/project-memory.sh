#!/usr/bin/env bash
# Hook: SessionStart -- automatic project memory for the folder the session opened in.
#
# First session in a folder: creates .claude/core (decisions, handoff, journal, archive),
# a .claude/.gitignore that keeps it out of git, and registers the folder for upkeep.
# Every session: prints the folder's decisions and handoff, which Claude Code adds to
# the context. CLAUDE.md is never touched. Skipped for /, the home folder and ~/.claude.
# Logic lives in scripts/project-scaffold.py (auto). Best-effort: always exits 0.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCAFFOLD="$HOOK_DIR/../scripts/project-scaffold.py"

[ -f "$SCAFFOLD" ] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

python3 "$SCAFFOLD" auto "${CLAUDE_PROJECT_DIR:-$PWD}" </dev/null 2>/dev/null || true
exit 0
