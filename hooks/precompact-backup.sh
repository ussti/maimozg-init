#!/usr/bin/env bash
# Hook: PreCompact -- copy the transcript to private storage before compaction.
#
# Input: PreCompact JSON on stdin (session_id, transcript_path, trigger).
# Output: $BACKUP_DIR/<trigger>-<session>-<utc>.jsonl, mode 600, dir 700.
# Retention: newest 60 files. Logic lives in scripts/memory-files.py.
# Best-effort: never blocks compaction, always exits 0.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$HOOK_DIR/../scripts/memory-files.py"
PROJECT="${CLAUDE_PROJECT_DIR:-$PWD}"
# Only a folder with project memory; never the home folder, whose .claude is the global layer.
[ -d "$PROJECT/.claude/core" ] || exit 0
[ "$(cd "$PROJECT" 2>/dev/null && pwd -P)" != "$(cd "$HOME" && pwd -P)" ] || exit 0
WORKSPACE="$PROJECT/.claude"

[ -f "$HELPER" ] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0

ARGS=(precompact --workspace "$WORKSPACE")
if [ -n "${BACKUP_DIR:-}" ]; then
  ARGS+=(--backup-dir "$BACKUP_DIR")
fi
python3 "$HELPER" "${ARGS[@]}" || true
exit 0
