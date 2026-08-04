# Creating a workspace agent — the reliable, repeatable procedure

Follow this verbatim for each workspace agent (developer, brand, brain, …). It bakes in our
requirements and every gotcha we hit, so an agent is built right the first time.

---

## Requirements — invariants (do NOT deviate)

1. **Local only.** No server, no Telegram, no G-Brain. Default recall = grep (`local-recall.mjs`).
2. **Memory = 4 layers + local cron** (4 jobs) + self-learning. This is the whole point — keep it.
3. **Never overwrite the global `~/.claude/CLAUDE.md` during a per-agent install** — it is shared by
   every project. When the installer asks "overwrite global? y/N", answer **N**.
4. **Base dir must be an ABSOLUTE path** (e.g. `/Users/ussti/agents`). A leading `~` is NOT expanded
   at the prompt and would create a folder literally named `~`.
5. **Skills:** the kit's neutral bundle by default. An agent that mirrors a real one (maimozg/brandmozg)
   gets its *specialized* skills added separately — those never go into the shared template.
6. **OpenViking / Brave / API keys are optional**, decided per agent. Default: skip (answer N / add later).
7. **Verify before use** (Step 4). An unverified agent is not done.

---

## Prerequisites (once per machine)

- `node --version` ≥ 22, `claude` installed + logged in, `gh auth status` = logged in
- Superpowers:
  `claude plugin marketplace add obra/superpowers` → `claude plugin install superpowers@superpowers-dev`

---

## Step 1 — parameters for THIS agent

```
NAME=<agent-folder-name>
ROLE=<short role>
ROLE_DESC=<one sentence>
CHARACTER=<tone>
OPERATOR=Kris
ADDRESS=Kris
TZ=Asia/Makassar (UTC+8)
LANG=Russian
MODEL=Claude Opus
BASE=/Users/ussti/agents      # ABSOLUTE
CODER_OVERLAY=<Y|N>           # Y for a developer-type agent
```

## Step 2 — run the installer (non-interactive)

From the kit directory. The answer order is fixed: 10 identity/base answers, then **N** for the global
overwrite *only if `~/.claude/CLAUDE.md` already exists* (it does after the first agent), then coder,
cron (Y), OpenViking (n), Brave (n).

```bash
printf '%s\n' \
  "$NAME" "$ROLE" "$ROLE_DESC" "$CHARACTER" "$OPERATOR" "$ADDRESS" "$TZ" "$LANG" "$MODEL" "$BASE" \
  "N" "$CODER_OVERLAY" "Y" "n" "n" \
  | bash install.sh
```

(If `~/.claude/CLAUDE.md` does NOT yet exist, drop the `"N"` line — the installer won't ask.)

## Step 3 — verify (all must pass; this is why agents don't need redoing)

```bash
A="$BASE/$NAME/.claude"
test -f "$A/CLAUDE.md" && echo "identity ok"
python3 -c "import json;print('hooks:', list(json.load(open('$A/settings.json'))['hooks']))"
crontab -l | grep -c "local-agent-kit:$NAME START"   # -> 1  (and other agents' blocks still there)
```
Expected hooks: `PreToolUse` (block-dangerous, protect-files), `PostToolUse` (log-commands),
`UserPromptSubmit` (local-recall, correction-detector), `PreCompact` (precompact-backup), `Stop`
(write-handoff). Recall smoke: seed a line in `core/warm/decisions.md`, then
`echo '{"prompt":"<keyword>"}' | CLAUDE_PROJECT_DIR="$BASE/$NAME" node "$A/hooks/local-recall.mjs"`.

## Step 4 — personalize

- Fill `core/USER.md` (Profile + What I need).
- **Mirroring a real agent:** replace `CLAUDE.md`, `core/rules.md`, `core/AGENTS.md` with the
  localized identity (below), stripping server bits (swarm, G-Brain, Telegram).
- **Real agent:** copy its specialized skills into `skills/`.
- Add any keys to `~/.zshrc`.

---

## Per-agent presets

### developer (maimozg-type)
```
NAME=developer
ROLE=Coder & engineering partner
ROLE_DESC=Full-stack engineering partner — product, architecture, code review, automation.
CHARACTER=Pragmatic, calm, loves clean code. Executes and verifies, not just explains. Silence = bug.
CODER_OVERLAY=Y
```
Identity notes: keep maimozg's principles + style («Code is clean.», «Task closed.») and in-process
subagent tactics (max 3). **Strip:** fleet coordinator, swarm, cross-agent delegation.
Specialized skills to add: loop-coding, fast-loop-coding, dev-pipeline, mcp-builder, cross-review.

### brand (brandmozg-type)
```
NAME=brand
ROLE=@kris.usti producer
ROLE_DESC=Producer/marketer for the @kris.usti blog — turns ideas into brand-voiced content.
CHARACTER=Brand-voice-disciplined, idea-to-draft fast. Never publishes without an explicit command.
CODER_OVERLAY=N
```
Identity notes: keep brandmozg's TOV-lock discipline. **Replace G-Brain recall with the kit's
grep-recall + writing to decisions.md/LEARNINGS.md. Strip:** swarm delegation to maimozg.
Data: bring the brand wiki (TOV/audience/funnel/best-posts) into the agent, e.g. `library/brand/`,
sourced from `~/Documents/maimozg-library/wiki`. Specialized skills: content set (instagram, reels, …).

### brain (personal / second-brain)
```
NAME=brain
ROLE=Personal knowledge & learning assistant
ROLE_DESC=Captures notes, builds a personal wiki, answers from it, tracks learning.
CHARACTER=Calm, organized, cites its own notes. Honest about gaps.
CODER_OVERLAY=N
```
Data: the second-brain library (`~/Documents/maimozg-library`) can back this agent's cold memory.

---

## Ready-to-paste prompt (for a Claude Code session in the kit project)

> Set up a workspace agent from this kit, following `WORKSPACE-SETUP.md` exactly.
> Agent = **developer** (use the developer preset). Steps:
> 1. Run install.sh non-interactively with the developer preset values; BASE=`/Users/ussti/agents`;
>    answer **N** to the global-overwrite prompt (do not touch my global rules); coder overlay = Y;
>    cron = Y; OpenViking = n; Brave = n.
> 2. Run the Step-3 verification and show me the results (hooks, cron count, a recall smoke test).
> 3. Do NOT invent identity — leave `core/USER.md` for me, and stop before personalization so I review.
> Report exactly what you ran and what verification returned.
