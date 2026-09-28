# Onboarding (for the distributor)

You hand this repo to people; they run one command and get a working local Claude Code agent. This
page is for **you** — how it fits together, what to tell people, and how to keep it current.

## What it is / isn't

- **Is:** a from-zero setup for ONE local agent — global rules, identity, 4-layer memory, self-learning,
  curated skills. Everything on the user's own machine.
- **Isn't:** a server, a Telegram bot, a multi-agent swarm, or anything that needs hosting. No tokens
  to hand out. No dependency on any private catalog.

## The pieces

| Layer | Where | What it does |
|-------|-------|--------------|
| Global rules | `~/.claude/CLAUDE.md` | one baseline for every project (language, tz, safety, style) |
| Identity | `<agent>/.claude/CLAUDE.md` + `core/{USER,rules}.md` | who the agent is, who the user is |
| Memory | `core/{warm,hot}`, `MEMORY.md`, `LEARNINGS.md` | survives `/compact`; auto-loads the top layers |
| Recall | `hooks/local-recall.mjs` | greps the cold archive on each prompt (no server) |
| Upkeep | `scripts/*` + local cron | keeps memory compact (deterministic, no LLM) |
| Self-learning | `correction-detector` + `learnings-engine.mjs` | corrections become rules |
| Skills | `skills/` + plugins | optional add-ons from neutral/official sources |

## What a user does (3 steps)

1. Install Claude Code + Superpowers (once).
2. `git clone <repo> && cd local-agent-kit && bash install.sh` → answer prompts. The installer ends
   with an **optional add-ons** step (OpenViking semantic recall, Brave web-search, skill keys) so the
   user reaches a complete setup in one pass — nothing important is left only in the checklist.
3. Run `cd <agent> && claude` and type `/onboard`: one question at a time, the answers land in
   `core/USER.md`, the style lines of `CLAUDE.md` / `rules.md` and `tools/TOOLS.md`.

`CHECKLIST.md` is their copy of this. `ARCHITECTURE.md` explains the how/why.

## Two honest deviations from the "canonical" server setup

Tell people this up front so expectations are right:

1. **Recall is keyword-based (grep), not semantic.** The always-loaded memory (identity/warm/hot) is
   unaffected; only the cold-archive lookup is lexical. For a solo local agent this is enough. Users
   who want semantic recall can enable the optional OpenViking module (`optional/openviking/`).
2. **CLI, not a chat bridge.** They talk to the agent via `claude`, not Telegram.

## Support FAQ

- **"Recall didn't find X."** It matches words, not meaning. Keep canonical keywords in `MEMORY.md`;
  the agent can always read a file in full.
- **"A skill says it needs a key."** Expected — key-gated skills stay inert without their key and
  print what to set. Nothing else breaks.
- **"Memory is getting big."** Confirm cron is installed (`crontab -l` shows 4 `local-agent-kit` jobs),
  or run a rotation script by hand.
- **"Can I run two agents?"** Yes — each is independent (its own folder, its own memory). They don't
  share state or talk to each other.

## Keeping the kit current

- It's a GitHub **template repo** — users click "Use this template" or clone.
- Bundled skills (`deep-research`, `skill-creator`) are pinned copies; refresh them from upstream when
  you want (see `NOTICE.md` for sources). Plugin skills (superpowers, Brave) update themselves.
- Run `bash tests/run-tests.sh` after any change — 44 checks cover templates, syntax, recall, a full
  install, and that no server traces leak in.
