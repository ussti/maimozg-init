# Local Agent Kit

Stand up a **fully working Claude Code agent — from zero, entirely on your own machine.**
Global rules, a canonical identity, a 4-layer memory that survives `/compact`, self-learning from
your corrections, and a curated skill set. No server. No database. No hosting. Just Claude Code.

You clone this repo, run one installer, fill in who you are and what you need, and you have an agent
that remembers, improves, and works from the command line.

---

## What you get

- **A persistent memory system** — your agent remembers decisions, context, and lessons across
  sessions. Memory lives in plain markdown files, not in the chat that erases on `/compact`.
- **Global + project rules** — one set of rules for everything you do (`~/.claude/`), plus
  per-agent identity you personalize.
- **Self-learning** — when you correct the agent, it captures the lesson and promotes recurring ones
  into its own rules.
- **A curated skill set** — voice transcription, web research, Google Workspace, markdown, and more.
- **Automatic memory upkeep** — local scheduled jobs keep memory compact so your context stays lean.

Everything runs locally. Optional semantic recall (OpenViking) can be switched on later if you want
it, but the kit works fully without it.

---

## Quickstart (3 steps)

**1. Install Claude Code + Superpowers** (once per machine)

```bash
npm install -g @anthropic-ai/claude-code
```

Then open `claude`, log in, pick your model (`/model opus`), and install the Superpowers plugin.
Full first-time setup: see [ARCHITECTURE.md](ARCHITECTURE.md) and `CHECKLIST.md`.

**2. Clone this kit and run the installer**

```bash
git clone <this-repo-url> local-agent-kit
cd local-agent-kit
bash install.sh
```

The installer asks a few questions (agent name, role, your name, timezone, language) and scaffolds
your global rules plus a personalized agent workspace. No hosts, no tokens, no server.

**3. Start your agent**

```bash
cd <your-agent-folder>
claude
```

Your agent loads its identity and memory automatically. Talk to it. It remembers.

---

## Requirements

- macOS or Linux
- Node.js 22+ (`node --version`)
- An Anthropic subscription with Claude Code access
- (Optional) API keys for individual skills — the checklist walks you through them; skills degrade
  gracefully if a key is missing.

---

## Where to go next

- **[ARCHITECTURE.md](ARCHITECTURE.md)** — how the memory system, rules hierarchy, and recall work,
  and why it's all local.
- **`CHECKLIST.md`** — the fill-in-your-data checklist you complete after install.
- **`examples/assistant/`** — a complete, filled reference agent (a personal
  assistant-strategist-coach) so you can see the finished shape.
- **`PROMPTS.md`** — the two prompts to paste into Claude Code: form your global rules, then create an agent.
- **`WORKSPACE-SETUP.md`** — the exact, repeatable procedure to stand up a workspace agent with our
  requirements baked in (invariants, per-agent presets, verification). Use this for every agent.
- **`ONBOARDING.md`** — for whoever hands this kit out: how it fits together and how to support users.

Licensed MIT (see `LICENSE`); bundled skills keep their own licenses (see `NOTICE.md`).

---

*Built on Anthropic's Claude Code memory patterns and community best practices for setting up an
agent from zero — localized to run without any server or hosting.*
