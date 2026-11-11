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
         project/CLAUDE.md.template project/settings.json project/LEARNINGS.md.template; do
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
rm -rf "$RT"

echo "== 5. Global install produces a valid layer =="
TH="$(mktemp -d)"
HOME="$TH" bash "$KIT/install.sh" --yes --name Tester >/dev/null 2>&1 \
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
HOME="$TH" bash "$KIT/install.sh" --yes --name Tester >/dev/null 2>&1 \
  && grep -q 'Test profile line' "$A/core/USER.md" && ok "rerun keeps the onboarded profile" \
  || bad "rerun lost the onboarded profile"
rm -rf "$TH"

echo "== 6. No server / EdgeLab traces outside optional/ =="
if grep -rniE 'telegram|gateway|systemd|g-?brain|swarm|dashi|qwwiwi|edgelab|:8768|:1933|167\.172' \
     "$KIT" --include='*.md' --include='*.sh' --include='*.mjs' --include='*.json' 2>/dev/null \
   | grep -vE '/optional/|/tests/run-tests.sh|/ONBOARDING.md|/NOTICE.md|/WORKSPACE-SETUP.md|/PROMPTS.md|/skills/deep-research/|/skills/skill-creator/|no server|without any server|REDACTED' \
   | grep -q .; then
  bad "server/EdgeLab term leaked (see grep above)"
  grep -rniE 'telegram|gateway|systemd|g-?brain|swarm|dashi|qwwiwi|edgelab|:8768|:1933|167\.172' \
     "$KIT" --include='*.md' --include='*.sh' --include='*.mjs' --include='*.json' 2>/dev/null \
   | grep -vE '/optional/|/tests/run-tests.sh|/ONBOARDING.md|/NOTICE.md|/WORKSPACE-SETUP.md|/PROMPTS.md|/skills/deep-research/|/skills/skill-creator/|no server|without any server|REDACTED' | head
else
  ok "clean"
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
