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
SECRETS_DIR="$HOME/.config/agent-kit/$AGENT_NAME"   # keys folder; the kit never reads keys
export SECRETS_DIR AGENT_NAME AGENT_ROLE ROLE_DESCRIPTION CHARACTER OPERATOR_NAME OPERATOR_ADDRESS TIMEZONE LANGUAGE PRIMARY_MODEL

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
         "$CLAUDE_DIR"/agents "$CLAUDE_DIR"/logs/activity "$CLAUDE_DIR"/backups "$CLAUDE_DIR"/core/archive
printf '# Subagents\n\nDrop custom subagent definitions here as `<name>.md` (YAML frontmatter: name, description, tools).\nClaude Code discovers them for the Agent tool. Empty by default.\n' > "$CLAUDE_DIR/agents/README.md"

# identity + memory templates (.template suffix stripped)
cp "$T/CLAUDE.md.template"               "$CLAUDE_DIR/CLAUDE.md"
cp "$T/settings.json.template"           "$CLAUDE_DIR/settings.json"
cp "$T/core/USER.md.template"            "$CLAUDE_DIR/core/USER.md"
cp "$T/core/rules.md.template"           "$CLAUDE_DIR/core/rules.md"
cp "$T/core/MEMORY.md.template"          "$CLAUDE_DIR/core/MEMORY.md"
cp "$T/core/LEARNINGS.md.template"       "$CLAUDE_DIR/core/LEARNINGS.md"
cp "$T/core/warm/decisions.md.template"  "$CLAUDE_DIR/core/warm/decisions.md"
cp "$T/core/hot/recent.md.template"      "$CLAUDE_DIR/core/hot/recent.md"
cp "$T/core/hot/handoff.md.template"     "$CLAUDE_DIR/core/hot/handoff.md"
cp "$T/tools/TOOLS.md.template"          "$CLAUDE_DIR/tools/TOOLS.md"
: > "$CLAUDE_DIR/core/learnings/episodes.jsonl"
( umask 077; mkdir -p "$SECRETS_DIR" )

# code: hooks, rotation scripts, skills (self-contained copies)
cp "$KIT_DIR"/hooks/*.sh "$KIT_DIR"/hooks/*.mjs "$CLAUDE_DIR/hooks/" 2>/dev/null || true
cp "$KIT_DIR"/scripts/*.sh "$KIT_DIR"/scripts/*.mjs "$KIT_DIR"/scripts/*.py "$CLAUDE_DIR/scripts/" 2>/dev/null || true
cp -R "$KIT_DIR"/skills/. "$CLAUDE_DIR/skills/"
chmod +x "$CLAUDE_DIR"/hooks/*.sh "$CLAUDE_DIR"/scripts/*.sh 2>/dev/null || true
find "$CLAUDE_DIR/skills" -name '*.sh' -exec chmod +x {} + 2>/dev/null || true

# fill placeholders (env-passed, safe escaping; third-party skills left untouched)
python3 - "$CLAUDE_DIR" <<'PY'
import os, sys
KEYS = ['AGENT_NAME','AGENT_ROLE','ROLE_DESCRIPTION','CHARACTER','OPERATOR_NAME',
        'OPERATOR_ADDRESS','TIMEZONE','LANGUAGE','PRIMARY_MODEL','SECRETS_DIR']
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

# global rules (~/.claude/CLAUDE.md) — this installer configures a WORKSPACE agent, not global.
# Global is written ONCE, only if absent; an existing global is never touched or even prompted for.
mkdir -p "$HOME/.claude"
GLOBAL="$HOME/.claude/CLAUDE.md"
if [ -f "$GLOBAL" ]; then
  echo "  global rules already exist ($GLOBAL) — left untouched (this sets up the workspace agent only)"
else
  cp "$T/global-CLAUDE.md.template" "$GLOBAL"
  python3 - "$GLOBAL" <<'PY'
import os, sys
KEYS = ['OPERATOR_NAME','TIMEZONE','LANGUAGE']
p = sys.argv[1]; t = open(p, encoding='utf-8').read()
for k in KEYS: t = t.replace('{{%s}}' % k, os.environ.get(k, ''))
open(p, 'w', encoding='utf-8').write(t)
PY
  echo "  wrote global rules → $GLOBAL (first-time; none existed)"
fi

# per-language rules: added when missing, an existing file is never overwritten
mkdir -p "$HOME/.claude/rules"
for f in bash python typescript; do
  if [ ! -f "$HOME/.claude/rules/$f.md" ]; then
    cp "$T/global-rules/$f.md" "$HOME/.claude/rules/"
    echo "  wrote language rules → ~/.claude/rules/$f.md"
  fi
done

# optional local cron
CRON="$(yes_no 'Install local memory-maintenance cron now? Y/n' 'Y')"
case "$CRON" in
  n|N|no) echo "  skipped cron (run cron/install-cron.sh later)";;
  *) bash "$KIT_DIR/cron/install-cron.sh" "$CLAUDE_DIR" || echo "  cron install skipped/failed — you can run it later";;
esac

# ---- optional add-ons (so onboarding reaches the finish, not just the checklist) ----
echo
echo "-- Optional add-ons (press enter to skip each; all can be added later) --"

OV="$(yes_no 'Enable OpenViking semantic recall? (advanced; needs a local OpenViking server) y/N' 'N')"
case "$OV" in
  y|Y|yes)
    cp "$KIT_DIR/optional/openviking/auto-recall.mjs" "$CLAUDE_DIR/hooks/"
    cp "$KIT_DIR/optional/openviking/ov-session-sync.sh" "$CLAUDE_DIR/scripts/"
    chmod +x "$CLAUDE_DIR/scripts/ov-session-sync.sh"
    python3 - "$CLAUDE_DIR/settings.json" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
ups = d.setdefault("hooks", {}).setdefault("UserPromptSubmit", [])
if not ups: ups.append({"hooks": []})
cmd = "node $CLAUDE_PROJECT_DIR/.claude/hooks/auto-recall.mjs"
existing = [h.get("command") for g in ups for h in g.get("hooks", [])]
if cmd not in existing:
    ups[0].setdefault("hooks", []).append({"type": "command", "command": cmd, "timeout": 10})
json.dump(d, open(p, "w"), indent=2)
PY
    echo "  OpenViking module wired (grep + semantic both run). To ACTIVATE it:"
    echo "    1) run OpenViking locally"
    echo "    2) set OPENVIKING_URL / OPENVIKING_KEY / OPENVIKING_ACCOUNT (env or $TARGET/.env)"
    echo "    3) add cron: 30 6 * * * AGENT_WS=\"$CLAUDE_DIR\" \"$CLAUDE_DIR/scripts/ov-session-sync.sh\" >> \"$CLAUDE_DIR/logs/memory-cron.log\" 2>&1"
    echo "  Until then it no-ops and the default grep recall keeps working."
    ;;
  *) echo "  OpenViking: skipped — default grep recall is active (enable later: optional/openviking/README.md)";;
esac

BRAVE="$(yes_no 'Show the Brave web-search plugin install commands? (optional deep-research backend) y/N' 'N')"
case "$BRAVE" in
  y|Y|yes)
    echo "  In your claude session:"
    echo "    /plugin marketplace add brave/brave-search-skills"
    echo "    /plugin install brave-search-skills@brave-search"
    echo "  then set a free BRAVE_SEARCH_API_KEY (https://api.search.brave.com)."
    ;;
esac

cat <<'KEYS'

-- Optional skill keys (add only what you'll use; each skill stays inert without its key) --
  GROQ_API_KEY          voice transcription    https://console.groq.com/keys (free)
  BRAVE_SEARCH_API_KEY  web-search backend      https://api.search.brave.com (free tier)
  GOOGLE_ACCESS_TOKEN   Google Workspace read   gcloud auth print-access-token
  JINA_API_KEY          higher markdown limit   https://jina.ai (optional)
Put them in your shell profile (~/.zshrc) or a per-project .envrc (direnv). Never commit them.
KEYS

echo
echo "== Done. Your agent lives at: $TARGET"
echo
echo "Next:"
echo "  1) Install Superpowers (once):"
echo "       claude → /plugin marketplace add obra/superpowers → /plugin install superpowers@superpowers-marketplace"
echo "  2) (optional) Web-search backend for deep-research:"
echo "       /plugin marketplace add brave/brave-search-skills   (needs a free BRAVE_SEARCH_API_KEY)"
echo "  3) Start:  cd \"$TARGET\" && claude   then type /onboard — it asks about you and fills the profile"
echo "  4) Optional skill keys — see CHECKLIST.md."
