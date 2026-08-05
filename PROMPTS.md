# Setup prompts

The whole setup is two prompts you paste into a Claude Code session **started in this kit folder**
(`cd <this-kit> && claude`), in order. Prompt 1 forms your global rules; Prompt 2 builds an agent.

**Prereqs first** (once per machine, in a terminal — not prompts):

```bash
npm install -g @anthropic-ai/claude-code
claude            # log in, then: /model opus, then /exit
claude plugin marketplace add obra/superpowers
claude plugin install superpowers@superpowers-dev
```

---

## Prompt 1 — form your global rules (`~/.claude/CLAUDE.md`)

Your global rules apply to every project on the machine. Form them once.

```text
Set up my global Claude Code rules at ~/.claude/CLAUDE.md, using templates/global-CLAUDE.md.template
as the base. First ask me: my name, timezone, language, what I do (role + mission), and how I want you
to communicate with me. Then write ~/.claude/CLAUDE.md filled with my answers, keeping the template's
safety / zones / skills sections. If a global file already exists, show it to me and ask before
overwriting. Do not touch anything else.
```

## Prompt 2 — create a workspace agent

Run once per agent you want (developer, brand, personal, …).

```text
Set up a workspace agent from this kit, following WORKSPACE-SETUP.md. First ask me: agent name, role
(one line), character/tone, and whether I write code. Then run install.sh non-interactively with my
answers (BASE = my home + /agents, cron = Y, OpenViking = n, Brave = n). The installer sets up the
workspace agent only — it will not touch my global rules. Run the WORKSPACE-SETUP Step-3 verification
and show me the results. Leave core/USER.md for me to fill.
```

## Prompt 3 (optional) — mirror an existing agent

If you want the new agent to be a copy of a real one (its identity + skills), give the agent the
source and ask it to localize per WORKSPACE-SETUP.md — stripping any server / inter-agent parts
(swarm, shared brain) and keeping the loaded context clean.

---

## Order

1. Prereqs (terminal)
2. **Prompt 1** — global rules (once)
3. **Prompt 2** — one agent (repeat per agent)
4. Fill each agent's `core/USER.md`, then `cd <agent> && claude`

Presets and per-agent parameters live in `WORKSPACE-SETUP.md`.
