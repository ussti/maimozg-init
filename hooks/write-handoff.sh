#!/usr/bin/env bash
# Hook: Stop -- record the answered prompt into core/hot/recent.md, then regenerate
# core/hot/handoff.md from every core/hot/recent*.md.
#
# Recording, merge, dedupe, sort, last-10, locking and secret redaction live in
# scripts/memory-files.py (portable: Linux + macOS, no GNU sort/tail -z).
# Best-effort: never blocks Claude Code, always exits 0.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$HOOK_DIR/../scripts/memory-files.py"
HOT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}/.claude/core/hot"

[ -d "$HOT_DIR" ] || exit 0
[ -f "$HELPER" ] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

python3 "$HELPER" record "$HOT_DIR" || true
python3 "$HELPER" handoff "$HOT_DIR" </dev/null || true
exit 0
