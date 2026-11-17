# Local Agent Kit

A working Claude Code setup on your own machine: your profile and rules in every session, memory
per project that survives `/compact`, lessons from your corrections, and a curated skill set.
No server, no database, no hosting. It works the same in the terminal (`claude`) and in the Code
tab of the Claude desktop app.

You install it once. After that every project you open gets the same profile and rules, and any
project you choose gets its own memory with one command.

---

## How it is laid out

| Layer | Where | What it holds |
|-------|-------|---------------|
| **Global** | `~/.claude/agent-kit/` | your profile, rules, shared lessons, hooks, the `agent-kit` command |
| **Project** | `<project>/.claude/core/` | this project's decisions, recent sessions, archive, lessons |

The global layer is imported from `~/.claude/CLAUDE.md`, so it loads in every session in any folder.
Every folder you open gets its own project memory automatically, kept out of git; the home folder never does.

---

## Quickstart

**1. Claude Code** (once per machine): install it and log in. See [CHECKLIST.md](CHECKLIST.md).

**2. The kit**

```bash
git clone <this-repo-url> local-agent-kit
cd local-agent-kit
bash install.sh
```

It asks four things (your name, how to address you, timezone, language) and installs the global
layer. Your existing `~/.claude/CLAUDE.md` and `settings.json` are kept: the kit adds a marked block
and its hooks next to what is there. Re-running it upgrades the kit and keeps your edits.

It also offers a projects folder (`--projects-dir DIR`; with `--yes` only when the flag is given).
The folder gets one `CLAUDE.md` with your work directions, folder map and saving rules; Claude Code
loads it for every project inside, between the global and the project instructions.

**3. Your profile.** Open `claude` in any folder and type `/onboard`. It asks one question at a time
and writes the answers into the global profile.

**4. A project.** In a project folder say "new project" to the agent, or run:

```bash
"$HOME/.claude/agent-kit/bin/agent-kit" new .
```

If the folder already has your own `CLAUDE.md`, the command refuses and explains; add `--adopt`
to add the kit block next to your text. The next session opened in that folder has its memory.

To type plain `agent-kit`, add `$HOME/.claude/agent-kit/bin` to your PATH (see
[CHECKLIST.md](CHECKLIST.md)); otherwise use the full path as above.

**5. Upkeep.** `agent-kit maintain` tidies the memory of every registered project in seconds,
with no model calls. The installer asks what time to run it daily (default 13:00): pick a time the
computer is usually on, because a sleeping computer skips the run. Change it later with
`agent-kit cron install --at HH:MM`.

---

## Requirements

- macOS or Linux (bash 3.2+ is enough, so the stock macOS shell works)
- Python 3.8+
- Node.js 18+ for memory recall and the learnings engine (without it both are skipped, the rest works)
- Claude Code with a Claude subscription

Details and known limits: [docs/compatibility.md](docs/compatibility.md).

---

## Where to go next

- **[CHECKLIST.md](CHECKLIST.md)** — from a clean Mac to a working setup, step by step.
- **[ARCHITECTURE.md](ARCHITECTURE.md)** — how the layers, memory, recall and learning work.
- **[docs/compatibility.md](docs/compatibility.md)** — platforms, versions, worktrees, cron on macOS.
- **[ONBOARDING.md](ONBOARDING.md)** — for whoever hands this kit out.
- **`examples/assistant/`** — filled profile and memory files, to see the finished shape.

Licensed MIT (see `LICENSE`); bundled skills keep their own licenses (see `NOTICE.md`).
