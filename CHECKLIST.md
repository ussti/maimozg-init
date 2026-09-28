# Checklist — from clone to a working agent

Do these in order. Steps 1–4 are the whole setup; 5–7 are optional polish. Prefer pasting over typing?
The two prompts in `PROMPTS.md` do steps 2 and 3 for you.

## 1. Prepare your Mac (once)

Starting from a clean Mac? Install the basics first (skip any you already have). A modern terminal
like [Warp](https://warp.dev) is nice but optional — the built-in Terminal works.

- [ ] **Homebrew** (package manager):
      `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"`
- [ ] **Node + Git**: `brew install node git`
      (Node runs the memory engine; Git syncs your agents to GitHub)

Install **Claude Code** — the terminal agent, NOT Claude Desktop:

- [ ] `curl -fsSL https://claude.ai/install.sh | bash`  (or `npm install -g @anthropic-ai/claude-code`)
- [ ] `claude` → on first run, log in **by subscription** (Pro/Max) — not an API key
- [ ] `/model opus`

Install **Superpowers** (planning / TDD / debugging / review skills):

- [ ] `claude plugin marketplace add obra/superpowers`
- [ ] `claude plugin install superpowers@superpowers-dev`

## 2. Form your global rules (once)

Your global `~/.claude/CLAUDE.md` applies to **every** project on the machine — form it once, from who
you are. This is a real step, not just an installer side effect.

- [ ] Use **Prompt 1** in `PROMPTS.md` — it asks your name, timezone, language, role, and communication
      style, then writes `~/.claude/CLAUDE.md` from `templates/global-CLAUDE.md.template`
- [ ] Or edit `~/.claude/CLAUDE.md` by hand (the installer drops a basic one if none exists — personalize it)

## 3. Run the installer (creates the agent)

- [ ] `git clone <this-repo> local-agent-kit && cd local-agent-kit`
- [ ] `bash install.sh` — or use **Prompt 2** in `PROMPTS.md`
- [ ] Answer the prompts: agent name, role, your name, timezone, language, model
- [ ] Say **yes** to installing local memory cron (recommended)

The installer creates the agent at `~/agents/<name>/` (or the path you chose) and leaves your global
rules (step 2) untouched.

## 4. Fill in your data

- [ ] Start it: `cd <agent> && claude`
- [ ] Type `/onboard` — it asks one question at a time (profile, goals, style, services) and
      writes the answers into USER.md, CLAUDE.md, rules.md and TOOLS.md (this is what makes the
      agent *yours*). Skip anything; re-run `/onboard` later to answer the rest

> **Each agent is its own project.** Open the specific agent folder (`~/agents/<name>`), NOT the parent
> `~/agents`. If you open the parent, Claude Code loads no agent identity — it's just a folder of
> folders. In the desktop app, File → Open the exact agent folder.

## 5. Optional — add-ons (the installer now walks you through these)

At the end of `install.sh` you're asked about **OpenViking semantic recall**, the **Brave**
web-search plugin, and reminded of the **skill keys** below. You can also do any of them later.

Add only the keys you'll use; each skill works without its key (it just stays inert):

- [ ] `GROQ_API_KEY` — voice transcription (https://console.groq.com/keys, free)
- [ ] `BRAVE_SEARCH_API_KEY` — web-search backend for deep-research (https://api.search.brave.com, free tier)
- [ ] `GOOGLE_ACCESS_TOKEN` — Google Workspace read (`gcloud auth print-access-token`)
- [ ] `JINA_API_KEY` — higher rate limit for markdown-new (optional)

Put keys in your shell profile or a per-project `.envrc` (direnv). **Never commit them.**

## 6. Optional — extra skills

- [ ] Brave web-search plugin: `/plugin marketplace add brave/brave-search-skills`
- [ ] Browse https://skills.sh or use the `skill-finder` skill for more (prefer official + permissive)

## 7. Verify it remembers

- [ ] Send the agent a message, end the session
- [ ] Check `<agent>/.claude/core/hot/recent.md` — your turn is logged
- [ ] Check `<agent>/.claude/core/hot/handoff.md` — updated on session end
- [ ] `crontab -l` shows 4 `local-agent-kit` jobs

Done. Your agent has identity, memory, self-learning, and skills — all local.
