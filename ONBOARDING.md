# Onboarding (for the distributor)

You hand this repo to people; they install it once and get a working local Claude Code setup. This
page is for **you**: how it fits together, what to tell people, how to keep it current.

## What it is / isn't

- **Is:** a global layer (profile, rules, shared lessons, hooks, skills) plus memory for any project
  the user chooses. Everything stays on the user's own machine. Works in the terminal and in the
  Code tab of the desktop app.
- **Isn't:** a server, a chat bot, a plugin, a multi-agent swarm, or anything that needs hosting. No
  tokens to hand out, no private catalog.

## The pieces

| Piece | Where | What it does |
|-------|-------|--------------|
| Global layer | `~/.claude/agent-kit/` + a block in `~/.claude/CLAUDE.md` | profile, rules and promoted lessons in every session |
| Project memory | `<project>/.claude/core/` | created on first session; decisions, handoff, archive, lessons |
| `agent-kit` | `~/.claude/agent-kit/bin/agent-kit` | `new`, `list`, `maintain`, `cron` |
| Recall | `hooks/local-recall.mjs` | greps the current project's cold memory per prompt |
| Lessons | `hooks/correction-detector.sh` | a correction becomes a project lesson; global only by promotion |
| Upkeep | `scripts/*` via `agent-kit maintain` | keeps memory compact, no LLM |
| Skills | `~/.claude/skills/` | onboard, new-project, reminders, research, voice, Google |

Details: [ARCHITECTURE.md](ARCHITECTURE.md).

## What a user does

1. Install Claude Code and log in with a subscription (once per machine).
2. `git clone <repo> && cd local-agent-kit && bash install.sh` → four questions. The existing
   `~/.claude/CLAUDE.md` and `settings.json` are kept.
3. `/onboard` in any folder: one question at a time, answers go to the global profile.
4. Open the session in a project folder: memory starts by itself there. `agent-kit new .` is
   optional, to add the import block to the project's `CLAUDE.md` and name it.

`CHECKLIST.md` is their copy of this.

## What to tell people up front

1. **Recall is keyword-based, not semantic.** Decisions and handoff load in full; only the
   cold-archive lookup matches words.
2. **Memory is per project and automatic.** Any folder opened in a session gets its own memory,
   kept out of git. The home folder never does. The desktop app must be opened on the project
   folder itself, not a parent.
3. **One project's memory never shows up in another.** Shared lessons move to the global layer only
   when the user agrees.

## Support FAQ

- **"It doesn't remember this project."** Check `.claude/core/` exists in that exact folder
  (`agent-kit list`), and that the session was started there, not in a parent folder. In a git
  worktree there is no handoff: see [docs/compatibility.md](docs/compatibility.md).
- **"It added a block to my CLAUDE.md."** Expected: one marked block, the user's text stays. Re-running
  the installer or `agent-kit new` rewrites only the block.
- **"Recall didn't find X."** It matches words. Keep canonical keywords in `MEMORY.md`; the agent can
  always read a file in full.
- **"A skill says it needs a key."** Expected: key-gated skills stay inert and print what to set.
- **"Memory is getting big."** Run `agent-kit maintain`, or check `crontab -l` has the `agent-kit`
  line. On macOS a sleeping Mac skips cron runs.

## Keeping the kit current

- Users upgrade by pulling the repo and re-running `bash install.sh`; it keeps their profile and
  edits.
- Bundled skills (`deep-research`, `skill-creator`) are pinned copies; refresh them from upstream when
  you want (sources in `NOTICE.md`).
- `templates/`, `hooks/` (including the new `project-memory.sh`), `scripts/`, `skills/onboard` and `cron/install-cron.sh` are also synced
  into `tg-agent-init`; see [docs/downstream-port.md](docs/downstream-port.md) before renaming them.
- Run `bash tests/run-tests.sh` and the Python tests after any change; CI runs both on Linux and
  macOS.
