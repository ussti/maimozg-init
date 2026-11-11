#!/usr/bin/env bash
# UserPromptSubmit hook: detects an operator correction in the prompt and reminds the
# agent to capture the lesson. Lessons default to the current project's journal
# (.claude/core/LEARNINGS.md); the global journal is reached only by an explicit
# promotion the operator agrees to, so client names and project details never leak
# into every other project. Outside a kit project the lesson is proposed and goes to
# the global journal only after the operator agrees.
# Needs python3 only (no jq). Never blocks: always exits 0.
set -uo pipefail

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HELPER="$HOOK_DIR/../scripts/memory-files.py"
GLOBAL_LEARNINGS="$HOME/.claude/agent-kit/core/LEARNINGS.md"
PROJECT_CORE="${CLAUDE_PROJECT_DIR:-}/.claude/core"
PROJECT_LEARNINGS="$PROJECT_CORE/LEARNINGS.md"

command -v python3 >/dev/null 2>&1 || exit 0
[ -f "$HELPER" ] || exit 0
PROMPT="$(python3 "$HELPER" hook-field prompt 2>/dev/null)"
[ -z "$PROMPT" ] && exit 0

# Russian-first, voice-tolerant correction signals.
PATTERN='неправильно|не ?верно|не так|ты ошиб|ошибся|ошибка|я же сказал|я (уже )?сказал|не туда|перепутал|это не то|опять|сколько раз|запомни|запиши урок|исправь|почему ты|не надо было|так нельзя|wrong|that'"'"'s not'

printf '%s' "$PROMPT" | grep -qiE "$PATTERN" || exit 0

ROW='Date | Trigger (what you did) | Lesson (the rule that prevents a repeat) | Applied to'

# A kit project: its .claude and .claude/core are real directories. The journal itself may
# be missing in a project scaffolded before journals existed -- the agent creates it, and
# the lesson still stays in the project.
if [ -n "${CLAUDE_PROJECT_DIR:-}" ] && [ -d "$PROJECT_CORE" ] && [ ! -L "$PROJECT_CORE" ] \
  && [ ! -L "${CLAUDE_PROJECT_DIR}/.claude" ] && [ ! -L "$PROJECT_LEARNINGS" ]; then
  MISSING=""
  [ -f "$PROJECT_LEARNINGS" ] || MISSING=" (create it with a table header if missing)"
  cat <<MSG
[correction-detector] the operator appears to be correcting you. Before anything else, capture
the lesson as a new table row in this project's journal: $PROJECT_LEARNINGS$MISSING
Columns: $ROW. Then fix the issue raised.
Promotion: a lesson that holds for every project and names no client, person, path or project
detail may also go to the global journal $GLOBAL_LEARNINGS -- only after the operator agrees.
MSG
else
  cat <<MSG
[correction-detector] the operator appears to be correcting you. Fix the issue raised, then
propose the lesson as one general row (columns: $ROW; no client, person, path or project
detail). Write it to the global journal $GLOBAL_LEARNINGS only after the operator agrees:
that journal is loaded into every project.
MSG
fi
exit 0
