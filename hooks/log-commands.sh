#!/usr/bin/env bash
# Hook: PostToolUse Bash -- append every command to the activity log.
# Portable (no jq, no GNU date -I). Best-effort: always exits 0.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$HOOK_DIR/../scripts/memory-files.py"
PROJECT="${CLAUDE_PROJECT_DIR:-$PWD}"
# Only a folder with project memory; never the home folder, whose .claude is the global layer.
[ -d "$PROJECT/.claude/core" ] || exit 0
[ "$(cd "$PROJECT" 2>/dev/null && pwd -P)" != "$(cd "$HOME" && pwd -P)" ] || exit 0
LOG="$PROJECT/.claude/logs/activity/command-log.txt"

[ -f "$HELPER" ] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

cmd=$(python3 "$HELPER" hook-field tool_input.command "" 2>/dev/null) || exit 0
mkdir -p "$(dirname "$LOG")" 2>/dev/null || exit 0
printf "%s %s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$cmd" >> "$LOG" 2>/dev/null || true
exit 0
