#!/usr/bin/env bash
# Self-test for the Local Agent Kit. No network. Run: bash tests/run-tests.sh
# Verifies templates, syntax, recall, a full global install, and that no server/EdgeLab traces leak.
set -uo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  FAIL %s\n' "$1"; }

echo "== 1. Templates present =="
for f in global/CLAUDE.md.template global/claude-block.md global/rules.md.template \
         global/settings.json global/TOOLS.md.template \
         CLAUDE.md.template settings.json.template \
         core/USER.md.template core/rules.md.template \
         core/MEMORY.md.template core/LEARNINGS.md.template core/warm/decisions.md.template \
         core/hot/recent.md.template core/hot/handoff.md.template tools/TOOLS.md.template \
         project/CLAUDE.md.template project/settings.json project/LEARNINGS.md.template \
         projects/CLAUDE.md.template; do
  [ -f "$KIT/templates/$f" ] && ok "$f" || bad "missing template $f"
done

echo "== 2. settings templates are valid JSON =="
for j in global/settings.json project/settings.json settings.json.template; do
  python3 -c "import json,sys;json.load(open(sys.argv[1]))" "$KIT/templates/$j" 2>/dev/null \
    && ok "valid JSON $j" || bad "invalid $j"
done

echo "== 3. Syntax: node + bash =="
for m in "$KIT"/hooks/*.mjs "$KIT"/scripts/*.mjs; do
  node --check "$m" 2>/dev/null && ok "node $(basename "$m")" || bad "node --check $(basename "$m")"
done
for s in "$KIT"/hooks/*.sh "$KIT"/scripts/*.sh "$KIT"/bin/agent-kit "$KIT"/install.sh "$KIT"/cron/install-cron.sh; do
  bash -n "$s" 2>/dev/null && ok "bash -n $(basename "$s")" || bad "bash -n $(basename "$s")"
done

echo "== 4. Recall: hit + no-match =="
RT="$(mktemp -d)"; mkdir -p "$RT/.claude/core/warm" "$RT/.claude/core/hot"
printf '# MEMORY\n\n## Widget decision\nWe standardized on gizmo widgets.\n' > "$RT/.claude/core/MEMORY.md"
OUT="$(echo '{"prompt":"what did we decide about widgets and gizmos?"}' | CLAUDE_PROJECT_DIR="$RT" node "$KIT/hooks/local-recall.mjs")"
echo "$OUT" | grep -q 'Widget decision' && ok "recall hit" || bad "recall did not surface the note"
EMPTY="$(echo '{"prompt":"zzz qqq"}' | CLAUDE_PROJECT_DIR="$RT" node "$KIT/hooks/local-recall.mjs")"
[ -z "$EMPTY" ] && ok "no-match empty" || bad "no-match should be empty"
# The project hook command from the template must exit 0 quietly when node is not on PATH.
RECALL_CMD="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1]));
print(d["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"])' "$KIT/templates/project/settings.json")"
NONODE_OUT="$(echo '{"prompt":"widgets"}' | PATH="$RT/empty-bin" CLAUDE_PROJECT_DIR="$RT" /bin/sh -c "$RECALL_CMD" 2>&1)"
NONODE_RC=$?
[ "$NONODE_RC" -eq 0 ] && [ -z "$NONODE_OUT" ] && ok "recall hook without node exits 0 quietly" \
  || bad "recall hook without node: rc=$NONODE_RC out=$NONODE_OUT"
rm -rf "$RT"

echo "== 5. Global install produces a valid layer =="
TH="$(cd "$(mktemp -d)" && pwd -P)"  # macOS: /var is a symlink to /private/var
HOME="$TH" bash "$KIT/install.sh" --yes --name Tester --no-superpowers >/dev/null 2>&1 \
  && ok "installer exits 0" || bad "installer failed"
G="$TH/.claude"
A="$G/agent-kit"
[ -f "$A/core/USER.md" ] && [ -f "$A/core/rules.md" ] && ok "global core installed" \
  || bad "global core missing"
if grep -rq '{{' "$A/core" "$A/tools" 2>/dev/null; then bad "unfilled placeholders remain"; else ok "no unfilled placeholders"; fi
python3 -c "import json,sys;json.load(open(sys.argv[1]))" "$G/settings.json" 2>/dev/null \
  && ok "global settings.json valid" || bad "global settings.json invalid"
grep -q 'agent-kit/hooks/block-dangerous.sh' "$G/settings.json" \
  && ok "guard hook registered" || bad "guard hook not registered"
grep -q '@~/.claude/agent-kit/core/rules.md' "$G/CLAUDE.md" \
  && ok "global CLAUDE.md imports the kit" || bad "global CLAUDE.md lacks imports"
[ -f "$A/hooks/local-recall.mjs" ] && ok "recall hook installed" || bad "recall hook missing"
for h in project-memory.sh write-handoff.sh log-commands.sh precompact-backup.sh local-recall.mjs; do
  grep -q "agent-kit/hooks/$h" "$G/settings.json" \
    && ok "global settings register $h" || bad "global settings lack $h"
done
[ -x "$A/hooks/project-memory.sh" ] && ok "project memory hook executable" \
  || bad "project memory hook not executable"
# The recall command must match the project template byte for byte, so old `new` projects dedupe.
python3 - "$KIT/templates/project/settings.json" "$G/settings.json" <<'EOF' \
  && ok "project and global hook commands identical" || bad "project/global hook commands differ"
import json, sys
def cmds(path):
    d = json.load(open(path))
    return {h["command"] for ev in d.get("hooks", {}).values() for m in ev for h in m["hooks"]}
sys.exit(0 if cmds(sys.argv[1]) <= cmds(sys.argv[2]) else 1)
EOF
[ -x "$A/scripts/rotate-warm.sh" ] && ok "rotation script executable" || bad "rotation script not executable"
[ -f "$A/scripts/memory-files.py" ] && ok "memory helper installed" || bad "memory helper missing"
[ ! -e "$A/scripts/tests" ] && ok "tests not installed" || bad "tests leaked into the payload"
python3 - "$A/core/USER.md" <<'PY2' && ok "every USER.md heading has a slot or a default" || bad "USER.md heading is empty"
import re, sys
parts = re.split(r"^## ", open(sys.argv[1]).read(), flags=re.M)[1:]
sys.exit(0 if parts and all("<!-- onboard:" in s or "\n- " in s for s in parts) else 1)
PY2
grep -q '^## Git' "$A/core/rules.md" && grep -q '^## Code style' "$A/core/rules.md" \
  && ok "global rules carry git + code style" || bad "global rules miss git/code style"
[ -f "$G/rules/python.md" ] && [ -f "$G/rules/bash.md" ] && [ -f "$G/rules/typescript.md" ] \
  && ok "language rules installed" || bad "language rules missing"
[ -f "$G/skills/research-deep/SKILL.md" ] && ok "bundled sub-skills flattened" \
  || bad "deep-research sub-skills not discoverable"
OS="$G/skills/onboard/onboard_slots.py"
[ -f "$G/skills/onboard/SKILL.md" ] && [ -f "$OS" ] && ok "onboard skill installed" || bad "onboard skill missing"
N="$(python3 "$OS" list --root "$A" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')"
[ "$N" = "5" ] && ok "onboard lists 5 slots" || bad "onboard lists $N slots, expected 5"
echo "- Test profile line" | python3 "$OS" fill core/USER.md#profile --root "$A" \
  && grep -q 'Test profile line' "$A/core/USER.md" && ok "onboard fill writes the answer" \
  || bad "onboard fill failed"
N2="$(python3 "$OS" list --root "$A" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')"
[ "$N2" = "4" ] && ok "filled slot is closed" || bad "after fill $N2 slots, expected 4"
RC=0; printf 'key sk-%s\n' "abcdefghijklmnopqrstuvwxyz0123" \
  | python3 "$OS" fill tools/TOOLS.md#services --root "$A" 2>/dev/null || RC=$?
[ "$RC" = "3" ] && ! grep -q 'abcdefghijklmnop' "$A/tools/TOOLS.md" \
  && ok "onboard refuses a key" || bad "onboard accepted a key (rc=$RC)"
PJ="$TH/some project"; mkdir -p "$PJ"
OUT="$(cd "$PJ" && HOME="$TH" python3 "$OS" list 2>"$TH/onboard.err")"
N3="$(printf '%s' "$OUT" | python3 -c 'import json,sys;print(len(json.load(sys.stdin)))')"
[ "$N3" = "4" ] && grep -qF "profile: $A" "$TH/onboard.err" && [ ! -e "$PJ/.claude" ] \
  && ok "onboard from a project folder edits the global profile" \
  || bad "onboard from a project folder: $N3 slots, $(cat "$TH/onboard.err")"
(cd "$PJ" && echo "- Global link line" | HOME="$TH" python3 "$OS" fill core/USER.md#links \
  2>/dev/null) && grep -q 'Global link line' "$A/core/USER.md" && [ ! -e "$PJ/.claude" ] \
  && ok "onboard fill from a project folder writes the global profile" \
  || bad "onboard fill from a project folder did not reach the global profile"
LW="$TH/legacy ws"; mkdir -p "$LW/.claude/core" "$LW/sub dir"
printf '# USER\n\n## Goals\n\n<!-- onboard: Legacy goals? -->\n' > "$LW/.claude/core/USER.md"
(cd "$LW/sub dir" && echo "- Legacy goal" | HOME="$TH" python3 "$OS" fill core/USER.md#goals \
  2>"$TH/legacy.err") && grep -q 'Legacy goal' "$LW/.claude/core/USER.md" \
  && ! grep -q 'Legacy goal' "$A/core/USER.md" && grep -qF "profile: $LW/.claude" "$TH/legacy.err" \
  && ok "a legacy workspace above the folder wins" || bad "legacy precedence: $(cat "$TH/legacy.err")"
(cd "$LW/sub dir" && echo "- Forced goal" | HOME="$TH" python3 "$OS" fill core/USER.md#goals \
  --global 2>"$TH/global.err") && grep -q 'Forced goal' "$A/core/USER.md" \
  && ! grep -q 'Forced goal' "$LW/.claude/core/USER.md" && grep -qF "profile: $A" "$TH/global.err" \
  && [ ! -e "$LW/sub dir/.claude" ] && ok "--global edits the global profile" \
  || bad "--global: $(cat "$TH/global.err")"
[ -f "$G/skills/new-project/SKILL.md" ] && ok "new-project skill installed" \
  || bad "new-project skill missing"
RS="$G/skills/quick-reminders/scripts/reminders.sh"
(cd "$PJ" && HOME="$TH" CLAUDE_PROJECT_DIR="$PJ" bash "$RS" add "test reminder" >/dev/null) \
  && grep -q 'test reminder' "$A/core/reminders.md" && [ ! -e "$PJ/.claude" ] \
  && ok "reminders go to the global layer" || bad "reminders wrote into the project"
RC=0; HOME="$TH" bash "$RS" done 1 >/dev/null 2>&1 || RC=$?
RC2=0; HOME="$TH" bash "$RS" done '1;d' >/dev/null 2>&1 || RC2=$?
[ "$RC" = "1" ] && [ "$RC2" = "1" ] && grep -q '^# Reminders' "$A/core/reminders.md" \
  && ok "reminders done refuses a non-reminder line" || bad "reminders done rc=$RC/$RC2"
HOME="$TH" bash "$KIT/install.sh" --yes --name Tester --no-superpowers >/dev/null 2>&1 \
  && grep -q 'Test profile line' "$A/core/USER.md" && ok "rerun keeps the onboarded profile" \
  || bad "rerun lost the onboarded profile"
rm -rf "$TH"

echo "== 6. No server / EdgeLab traces =="
if grep -rniE 'telegram|gateway|systemd|g-?brain|swarm|dashi|qwwiwi|edgelab|:8768|:1933|167\.172' \
     "$KIT" --include='*.md' --include='*.sh' --include='*.mjs' --include='*.json' 2>/dev/null \
   | grep -vE '/tests/run-tests.sh|/ONBOARDING.md|/NOTICE.md|/skills/deep-research/|/skills/skill-creator/|no server|without any server|REDACTED' \
   | grep -q .; then
  bad "server/EdgeLab term leaked (see grep above)"
  grep -rniE 'telegram|gateway|systemd|g-?brain|swarm|dashi|qwwiwi|edgelab|:8768|:1933|167\.172' \
     "$KIT" --include='*.md' --include='*.sh' --include='*.mjs' --include='*.json' 2>/dev/null \
   | grep -vE '/tests/run-tests.sh|/ONBOARDING.md|/NOTICE.md|/skills/deep-research/|/skills/skill-creator/|no server|without any server|REDACTED' | head
else
  ok "clean"
fi

if grep -rliI 'openviking' "$KIT" --exclude-dir=.git --exclude=run-tests.sh | grep -q .; then
  bad "OpenViking is still referenced"
else
  ok "no OpenViking references"
fi

echo "== 7. Python unit + install tests =="
if python3 -m unittest discover -s "$KIT/scripts/tests" -q >/dev/null 2>&1; then
  ok "python tests (memory scripts, kit-config, installer)"
else
  bad "python tests (run: python3 -m unittest discover -s scripts/tests)"
fi

echo
echo "== $PASS passed, $FAIL failed =="
[ "$FAIL" -eq 0 ]
