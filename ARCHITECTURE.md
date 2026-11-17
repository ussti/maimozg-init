# Architecture

How the kit works and why it is all local. It covers every folder the installer and
`agent-kit new` create and every mechanism the agent relies on.

The idea underneath: **memory lives in files, not in the chat.** `/compact` erases the
conversation, while markdown files persist and load into every new session.

---

## 1. Two layers: global and project

| Layer | Where | Holds | Loads in |
|-------|-------|-------|----------|
| **Global** | `~/.claude/agent-kit/` | your profile, rules, shared lessons, hooks, scripts, the `agent-kit` command | every session, any folder |
| **Projects folder** (optional) | `<projects folder>/CLAUDE.md` | work directions, folder map, saving rules | sessions in any project inside that folder |
| **Project** | `<project>/.claude/core/` | this project's decisions, recent sessions, archive, lessons | sessions opened in that project |

The global layer is wired through a marked block in `~/.claude/CLAUDE.md`:

```
<!-- agent-kit:begin -->
## Agent kit
Global layer of the Local Agent Kit. Edit the files themselves, not these lines.
@~/.claude/agent-kit/core/USER.md
@~/.claude/agent-kit/core/rules.md
@~/.claude/agent-kit/core/LEARNINGS.md
<!-- agent-kit:end -->
```

Your own text in `~/.claude/CLAUDE.md` stays outside the block; re-running `install.sh` rewrites only
the block. Language conventions go to `~/.claude/rules/{bash,python,typescript}.md`, only where you
have none.

Every folder gets project memory automatically. The global SessionStart hook
`hooks/project-memory.sh` runs `project-scaffold.py auto`: on the first session in a folder it creates
`.claude/core/` plus a `.claude/.gitignore` that ignores itself and all memory (zero git footprint),
registers the folder, and on every session prints the project's decisions and handoff into context
(capped under the 10,000-char hook limit, newest tails kept). It never touches the folder's
`CLAUDE.md` or root `.gitignore`. Skipped: `/`, the home folder and its ancestors, `~/.claude` and
everything under it, a symlinked `.claude` or `core`, and machines without the global layer.

`agent-kit new` stays the explicit path: it also adds a marked block (`agent-kit-project`) to the
project's `CLAUDE.md` that imports decisions and handoff, writes `.claude/settings.local.json` and
the root `.gitignore` entries. For such projects the SessionStart hook does not inject a second copy.

**What counts as a kit project:** `.claude` and `.claude/core` are both real directories (not
symlinks). Memory hooks write only there, and never into the home folder.

---

## 2. Project memory

| Layer | File | Loads automatically? | Purpose |
|-------|------|----------------------|---------|
| **WARM** | `core/warm/decisions.md` | yes (import) | this project's decisions, last ~14 days |
| **HOT** | `core/hot/handoff.md` | yes (import) | the last ~10 session entries |
| **COLD** | `core/MEMORY.md`, `core/LEARNINGS.md`, `core/archive/` | no, read on demand or by recall | long-term archive and lessons |

`core/hot/recent.md` is the full running journal. It is never imported, only the compact
`handoff.md` is, which keeps the starting context small.

Profile and rules are global, so they load once for every project instead of being copied into each.
Decisions are per project: what was decided for one client does not appear in another.

`hot/`, `settings.local.json`, `logs/` and `backups/` are added to the project's `.gitignore`. The
session journal stays on your machine; decisions, MEMORY and lessons can be committed with the
project if you want them shared.

---

## 3. Hooks

| Scope | Event | Hook | What it does |
|-------|-------|------|--------------|
| global (`~/.claude/settings.json`) | PreToolUse | `block-dangerous.sh` | blocks destructive shell commands |
| global | PreToolUse | `protect-files.sh` | keeps the agent out of secret files |
| global | UserPromptSubmit | `correction-detector.sh` | spots corrections, asks the agent to record the lesson |
| project (`.claude/settings.local.json`) | UserPromptSubmit | `local-recall.mjs` | surfaces matching cold memory |
| project | PostToolUse (Bash) | `log-commands.sh` | logs commands to `.claude/logs/` |
| project | PreCompact | `precompact-backup.sh` | saves the transcript to `.claude/backups/` before `/compact` |
| project | Stop | `write-handoff.sh` | appends the turn to `hot/recent.md`, rebuilds `handoff.md` |

`install.sh` merges the global hooks into your existing `settings.json` without touching your other
entries. Every hook exits 0 on any error, so a broken hook never breaks a turn.

---

## 4. Recall

The warm and hot layers load on their own; the cold layer does not. `local-recall.mjs` reads your
prompt, takes its salient words, greps the current project's cold memory (`hot/recent.md`,
`MEMORY.md`, `LEARNINGS.md`, `archive/`), scores matches by overlap and recency and injects the top
few as context.

It reads only `$CLAUDE_PROJECT_DIR/.claude/core`, so another project's memory never surfaces. It is
plain filesystem and string matching: no database, no embeddings, no network. The limit: it matches
words, not meaning. Keep canonical keywords in `MEMORY.md`; the agent can always read a file in full.

---

## 5. Lessons from corrections

When you correct the agent ("no", "that's wrong", "I already told you"), `correction-detector.sh`
asks it to record the lesson. Inside a kit project the lesson goes to that project's
`core/LEARNINGS.md`.

A lesson reaches the global `~/.claude/agent-kit/core/LEARNINGS.md` only by promotion: it must hold
for every project, name no client, person, path or project detail, and you must agree. The global
journal loads everywhere, so this keeps project details from leaking into other projects.

`scripts/learnings-engine.mjs` scores lessons by recency, frequency and impact and archives stale
ones. It works on the global journal by default; `LEARNINGS_FILE` points it at a project's journal.

---

## 6. Upkeep

Memory grows without upkeep. `agent-kit maintain` runs four deterministic scripts (no LLM) over every
registered project:

| Script | What it does |
|--------|--------------|
| `rotate-warm.sh` | moves decisions older than ~14 days to `MEMORY.md` |
| `trim-hot.sh` | trims `hot/recent.md` and `handoff.md` by size, marks a stale handoff |
| `compress-warm.sh` | compresses `decisions.md` when it grows past a threshold |
| `memory-rotate.sh` | archives cold memory past a threshold, keeping the `MEMORY.md` index |

Projects are registered in `~/.claude/agent-kit/projects.json` by `agent-kit new`; `agent-kit list`
shows them. `agent-kit cron install` adds one tagged crontab line that runs `maintain` daily (the installer asks for the time,
default 13:00). Skip
it and memory still works, it just grows.

---

## 7. Skills

Skills install to `~/.claude/skills/<name>`, so they work from any folder. `onboard` edits the global
profile; `new-project` runs `agent-kit new` for the current folder and asks before adopting an
existing `CLAUDE.md`; `quick-reminders` keeps its state in the global layer. Key-gated skills
(voice, search, Google) stay inert until their key is set.

---

## Folder map

```
~/.claude/
  CLAUDE.md                   your text + the agent-kit import block
  settings.json               your settings + the global hooks
  rules/{bash,python,typescript}.md
  skills/<name>/              kit skills
  agent-kit/
    VERSION
    projects.json             registered projects
    bin/agent-kit             new | list | maintain | cron
    core/USER.md              your profile
    core/rules.md             boundaries and style
    core/LEARNINGS.md         promoted lessons (all projects)
    core/learnings/episodes.jsonl
    tools/TOOLS.md            tools reference, read on demand
    hooks/  scripts/  templates/

~/.config/agent-kit/          private (0700): skill keys

<project>/
  CLAUDE.md                   your text + the agent-kit-project import block
  .claude/
    settings.local.json       project hooks (gitignored)
    core/
      MEMORY.md               cold index
      LEARNINGS.md            this project's lessons
      warm/decisions.md       imported
      hot/handoff.md          imported (gitignored)
      hot/recent.md           full journal (gitignored)
      archive/
    logs/  backups/           gitignored
```

Platform limits (worktrees, cron on macOS): [docs/compatibility.md](docs/compatibility.md).
