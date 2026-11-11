#!/usr/bin/env bash
# quick-reminders — local reminder list. No key, no network.
set -euo pipefail

# Reminders are the operator's, not a project's: they live in the global layer, so the list
# is the same from any folder and no .claude/core is ever created inside a random project.
STORE="${REMINDERS_FILE:-$HOME/.claude/agent-kit/core/reminders.md}"
mkdir -p "$(dirname "$STORE")"
[ -f "$STORE" ] || printf '# Reminders\n\n' > "$STORE"

cmd="${1:-list}"; shift || true
case "$cmd" in
  add)
    [ "$#" -gt 0 ] || { echo "usage: reminders.sh add <text>" >&2; exit 1; }
    printf -- '- [ ] %s (added %s)\n' "$*" "$(date +%Y-%m-%d)" >> "$STORE"
    echo "added: $*"
    ;;
  list)
    grep -nE '^- \[ \] ' "$STORE" || echo "(no open reminders)"
    ;;
  done)
    n="${1:-}"
    case "$n" in
      ''|*[!0-9]*) echo "usage: reminders.sh done <line-number>" >&2; exit 1 ;;
    esac
    sed -n "${n}p" "$STORE" | grep -qE '^- \[ \] ' \
      || { echo "line $n is not an open reminder; see: reminders.sh list" >&2; exit 1; }
    sed -i.bak "${n}s/\[ \]/[x]/" "$STORE" && rm -f "$STORE.bak"
    echo "completed line $n"
    ;;
  *)
    echo "usage: reminders.sh {add <text>|list|done <line-number>}" >&2; exit 1
    ;;
esac
