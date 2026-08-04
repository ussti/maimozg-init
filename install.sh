#!/usr/bin/env bash
# Local Agent Kit — installer.
# Scaffolds ONE local Claude Code agent from the templates: global rules + identity +
# 4-layer memory + hooks + rotation scripts + skills. No server, no chat bridge, no tokens.
# Interactive; re-runnable (existing agent folder is backed up, not clobbered).
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$KIT_DIR/templates"

ask() { local p="$1" d="$2" v; read -r -p "$p [$d]: " v || true; printf '%s' "${v:-$d}"; }
yes_no() { local p="$1" d="$2" v; read -r -p "$p [$d]: " v || true; printf '%s' "${v:-$d}"; }

echo "== Local Agent Kit installer =="
AGENT_NAME="$(ask 'Agent name (folder)' 'assistant')"
AGENT_ROLE="$(ask 'Agent role (short)' 'Personal assistant')"
ROLE_DESCRIPTION="$(ask 'Role description' 'Personal assistant, strategist and coach.')"
CHARACTER="$(ask 'Character / tone' 'Direct, concrete, no flattery.')"
OPERATOR_NAME="$(ask 'Your name' 'Kris')"
OPERATOR_ADDRESS="$(ask 'How should the agent address you' "$OPERATOR_NAME")"
TIMEZONE="$(ask 'Timezone' 'UTC')"
LANGUAGE="$(ask 'Language' 'English')"
PRIMARY_MODEL="$(ask 'Primary model' 'Claude Opus')"
BASE_DIR="$(ask 'Where to create the agent' "$HOME/agents")"
export AGENT_NAME AGENT_ROLE ROLE_DESCRIPTION CHARACTER OPERATOR_NAME OPERATOR_ADDRESS TIMEZONE LANGUAGE PRIMARY_MODEL

TARGET="$BASE_DIR/$AGENT_NAME"
CLAUDE_DIR="$TARGET/.claude"
if [ -e "$TARGET" ]; then
  BK="$TARGET.bak_$(date +%Y%m%d_%H%M%S)"
  echo "  '$TARGET' exists → backing up to $BK"
  mv "$TARGET" "$BK"
fi

echo "-- scaffolding $CLAUDE_DIR"
mkdir -p "$CLAUDE_DIR"/core/warm "$CLAUDE_DIR"/core/hot "$CLAUDE_DIR"/core/learnings \
         "$CLAUDE_DIR"/tools "$CLAUDE_DIR"/hooks "$CLAUDE_DIR"/scripts "$CLAUDE_DIR"/skills \
         "$CLAUDE_DIR"/logs/activity "$CLAUDE_DIR"/backups "$CLAUDE_DIR"/core/archive

# identity + memory templates (.template suffix stripped)
cp "$T/CLAUDE.md.template"               "$CLAUDE_DIR/CLAUDE.md"
cp "$T/settings.json.template"           "$CLAUDE_DIR/settings.json"
cp "$T/core/USER.md.template"            "$CLAUDE_DIR/core/USER.md"
cp "$T/core/rules.md.template"           "$CLAUDE_DIR/core/rules.md"
cp "$T/core/AGENTS.md.template"          "$CLAUDE_DIR/core/AGENTS.md"
cp "$T/core/MEMORY.md.template"          "$CLAUDE_DIR/core/MEMORY.md"
cp "$T/core/LEARNINGS.md.template"       "$CLAUDE_DIR/core/LEARNINGS.md"
cp "$T/core/warm/decisions.md.template"  "$CLAUDE_DIR/core/warm/decisions.md"
cp "$T/core/hot/recent.md.template"      "$CLAUDE_DIR/core/hot/recent.md"
cp "$T/core/hot/handoff.md.template"     "$CLAUDE_DIR/core/hot/handoff.md"
cp "$T/tools/TOOLS.md.template"          "$CLAUDE_DIR/tools/TOOLS.md"
: > "$CLAUDE_DIR/core/learnings/episodes.jsonl"

# code: hooks, rotation scripts, skills (self-contained copies)
cp "$KIT_DIR"/hooks/*.sh "$KIT_DIR"/hooks/*.mjs "$CLAUDE_DIR/hooks/" 2>/dev/null || true
cp "$KIT_DIR"/scripts/*.sh "$KIT_DIR"/scripts/*.mjs "$CLAUDE_DIR/scripts/" 2>/dev/null || true
cp -R "$KIT_DIR"/skills/. "$CLAUDE_DIR/skills/"
chmod +x "$CLAUDE_DIR"/hooks/*.sh "$CLAUDE_DIR"/scripts/*.sh 2>/dev/null || true
find "$CLAUDE_DIR/skills" -name '*.sh' -exec chmod +x {} + 2>/dev/null || true

# fill placeholders (env-passed, safe escaping; third-party skills left untouched)
python3 - "$CLAUDE_DIR" <<'PY'
import os, sys
KEYS = ['AGENT_NAME','AGENT_ROLE','ROLE_DESCRIPTION','CHARACTER','OPERATOR_NAME',
        'OPERATOR_ADDRESS','TIMEZONE','LANGUAGE','PRIMARY_MODEL']
repl = {'{{%s}}' % k: os.environ.get(k, '') for k in KEYS}
root = sys.argv[1]
for dp, _, files in os.walk(root):
    if os.sep + 'skills' + os.sep in dp + os.sep:
        continue
    for f in files:
        if not f.endswith(('.md', '.json')):
            continue
        p = os.path.join(dp, f)
        try:
            t = open(p, encoding='utf-8').read()
        except Exception:
            continue
        n = t
        for k, v in repl.items():
            n = n.replace(k, v)
        if n != t:
            open(p, 'w', encoding='utf-8').write(n)
PY

# global rules (~/.claude/CLAUDE.md)
mkdir -p "$HOME/.claude"
GLOBAL="$HOME/.claude/CLAUDE.md"
INSTALL_GLOBAL="y"
if [ -f "$GLOBAL" ]; then
  INSTALL_GLOBAL="$(yes_no "Global $GLOBAL exists — overwrite? (a backup is kept) y/N" 'N')"
fi
case "$INSTALL_GLOBAL" in
  y|Y|yes)
    [ -f "$GLOBAL" ] && cp "$GLOBAL" "$GLOBAL.bak_$(date +%Y%m%d_%H%M%S)"
    cp "$T/global-CLAUDE.md.template" "$GLOBAL"
    python3 - "$GLOBAL" <<'PY'
import os, sys
KEYS = ['OPERATOR_NAME','TIMEZONE','LANGUAGE']
p = sys.argv[1]; t = open(p, encoding='utf-8').read()
for k in KEYS: t = t.replace('{{%s}}' % k, os.environ.get(k, ''))
open(p, 'w', encoding='utf-8').write(t)
PY
    echo "  wrote global rules → $GLOBAL"
    ;;
  *) echo "  skipped global rules (left yours as-is)";;
esac

# optional coder overlay
CODER="$(yes_no 'Do you write code? install the coder overlay (language rules) y/N' 'N')"
case "$CODER" in
  y|Y|yes)
    mkdir -p "$HOME/.claude/rules"
    cp "$T/global-rules/bash.md" "$T/global-rules/python.md" "$T/global-rules/typescript.md" "$HOME/.claude/rules/"
    echo "  installed coder overlay → ~/.claude/rules/ (append coder-overlay.md into ~/.claude/CLAUDE.md if you want the coder principles)"
    ;;
esac

# optional local cron
CRON="$(yes_no 'Install local memory-maintenance cron now? Y/n' 'Y')"
case "$CRON" in
  n|N|no) echo "  skipped cron (run cron/install-cron.sh later)";;
  *) bash "$KIT_DIR/cron/install-cron.sh" "$CLAUDE_DIR" || echo "  cron install skipped/failed — you can run it later";;
esac

echo
echo "== Done. Your agent lives at: $TARGET"
echo
echo "Next:"
echo "  1) Install Superpowers (once):"
echo "       claude → /plugin marketplace add obra/superpowers → /plugin install superpowers@superpowers-marketplace"
echo "  2) (optional) Web-search backend for deep-research:"
echo "       /plugin marketplace add brave/brave-search-skills   (needs a free BRAVE_SEARCH_API_KEY)"
echo "  3) Fill in your details — see CHECKLIST.md (USER.md profile, optional skill keys)."
echo "  4) Start:  cd \"$TARGET\" && claude"
