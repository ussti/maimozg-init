# Checklist — from clone to a working agent

Do these in order. Steps 1–3 are the whole setup; 4–6 are optional polish.

## 1. Prerequisites (once per machine)

- [ ] `node --version` → 22 or newer
- [ ] `npm install -g @anthropic-ai/claude-code`
- [ ] `claude` → log in → `/model opus`
- [ ] Install Superpowers:
      `/plugin marketplace add obra/superpowers` then `/plugin install superpowers@superpowers-marketplace`

## 2. Run the installer

- [ ] `git clone <this-repo> local-agent-kit && cd local-agent-kit`
- [ ] `bash install.sh`
- [ ] Answer the prompts: agent name, role, your name, timezone, language, model
- [ ] Say **yes** to installing local memory cron (recommended)

The installer creates your global rules (`~/.claude/CLAUDE.md`) and the agent at
`~/agents/<name>/` (or the path you chose).

## 3. Fill in your data

- [ ] Open `<agent>/.claude/core/USER.md` — complete **Profile** and **What I need** (this is
      what makes the agent *yours*)
- [ ] Skim `<agent>/.claude/CLAUDE.md` — adjust role/character/principles if needed
- [ ] Start it: `cd <agent> && claude`

## 4. Optional — add-ons (the installer now walks you through these)

At the end of `install.sh` you're asked about **OpenViking semantic recall**, the **Brave**
web-search plugin, and reminded of the **skill keys** below. You can also do any of them later.

Add only the keys you'll use; each skill works without its key (it just stays inert):

- [ ] `GROQ_API_KEY` — voice transcription (https://console.groq.com/keys, free)
- [ ] `BRAVE_SEARCH_API_KEY` — web-search backend for deep-research (https://api.search.brave.com, free tier)
- [ ] `GOOGLE_ACCESS_TOKEN` — Google Workspace read (`gcloud auth print-access-token`)
- [ ] `JINA_API_KEY` — higher rate limit for markdown-new (optional)

Put keys in your shell profile or a per-project `.envrc` (direnv). **Never commit them.**

## 5. Optional — extra skills

- [ ] Brave web-search plugin: `/plugin marketplace add brave/brave-search-skills`
- [ ] Browse https://skills.sh or use the `skill-finder` skill for more (prefer official + permissive)

## 6. Verify it remembers

- [ ] Send the agent a message, end the session
- [ ] Check `<agent>/.claude/core/hot/recent.md` — your turn is logged
- [ ] Check `<agent>/.claude/core/hot/handoff.md` — updated on session end
- [ ] `crontab -l` shows 4 `local-agent-kit` jobs

Done. Your agent has identity, memory, self-learning, and skills — all local.
