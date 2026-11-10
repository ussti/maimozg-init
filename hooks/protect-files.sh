#!/usr/bin/env bash
# Hook: PreToolUse Edit|Write|MultiEdit|NotebookEdit -- block edits of sensitive files.
# A guardrail against accidents, not a security boundary. Logic and rules live in
# scripts/policy-hooks.py. Exit 2 blocks the tool call; anything else allows it.
# Without python3 the hook allows the call and says so on stderr.
set -euo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$HOOK_DIR/../scripts/policy-hooks.py"

if [ ! -f "$HELPER" ] || ! command -v python3 >/dev/null 2>&1; then
  echo "protect-files: python3 or policy-hooks.py missing, guardrail inactive" >&2
  exit 0
fi

rc=0
python3 "$HELPER" protect-file || rc=$?
[ "$rc" -eq 2 ] && exit 2
exit 0
