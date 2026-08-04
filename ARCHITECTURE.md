# Architecture

How the kit works, and why it's all local. Read this once — it explains every folder the installer
creates and every mechanism your agent relies on.

The one idea underneath everything: **memory lives in files, not in the chat.** The conversation is
erased on `/compact`; markdown files persist and auto-load into every new session. That is what makes
the agent feel like it remembers you.

---

## 1. Two levels of rules: global and project

Claude Code loads rules from most-specific to least-specific. The kit uses two levels:

| Level | Location | What it holds | Who it applies to |
|-------|----------|---------------|-------------------|
| **Global** | `~/.claude/CLAUDE.md` | Your baseline rules — language, timezone, safety, style | Every project on your machine |
| **Project** | `<agent>/.claude/CLAUDE.md` | This agent's identity, role, and memory | Only this agent |

More specific wins: a project rule overrides the global one. Write things once at the global level;
specialize per agent only where they differ.

An optional **coder overlay** (`~/.claude/rules/{bash,python,typescript}.md`) adds language
conventions — enable it only if you write code.

---

## 2. The 4-layer memory

Your agent's memory is a pyramid. Only the top layers load automatically; the cold archive is read
on demand. This keeps every session's starting context small (~3% of the window) while nothing is
ever lost.

| Layer | Files | Loads automatically? | Purpose |
|-------|-------|----------------------|---------|
| **IDENTITY** | `CLAUDE.md`, `core/USER.md`, `core/rules.md` | Yes (`@include`) | Who the agent is, who you are, the rules |
| **WARM** | `core/warm/decisions.md` | Yes | Key decisions from the last ~14 days |
| **HOT** | `core/hot/handoff.md` | Yes | The last ~10 conversation entries |
| **COLD** | `core/MEMORY.md`, `core/LEARNINGS.md`, `archive/` | No — read on demand | Long-term archive and lessons |

`core/hot/recent.md` is the full running journal. It grows continuously and is **never** loaded into
context — only the compact `handoff.md` is. That is the whole trick to staying lean.

---

## 3. Recall: finding the right memory at the right moment

The identity/warm/hot layers load every session on their own. The **cold archive** does not — so when
your prompt touches something recorded there, the kit surfaces it for you.

**Default recall is local and keyword-based.** A `UserPromptSubmit` hook (`local-recall.mjs`) reads
your prompt, extracts the salient words, greps the cold corpus (`MEMORY.md`, `LEARNINGS.md`,
`decisions.md`, `handoff.md`, `archive/`), scores matches by overlap and recency, and injects the top
few as context — wrapped so the agent sees them as relevant memory.

This is pure filesystem + grep: no database, no embeddings, no network. It is deterministic and
transparent — you can always see why something matched. Its limit is that it matches words, not
meaning: a query phrased with different words than the stored note may miss. Mitigations: keep
canonical tags in `MEMORY.md`, and the agent can always read a file in full.

**Optional semantic recall (OpenViking).** If you want meaning-based recall over a large archive, the
`optional/openviking/` module wires the agent to a locally running OpenViking instance. It is **off by
default** and entirely optional — the kit is complete without it.

---

## 4. Keeping memory compact (local scheduled jobs)

Memory would bloat without upkeep, so the kit ships small maintenance scripts run by your machine's
own scheduler (`cron` on Linux, `launchd` on macOS) — no server involved:

| Script | What it does |
|--------|--------------|
| `rotate-warm.sh` | Moves WARM entries older than ~14 days down to COLD |
| `trim-hot.sh` | Compresses HOT entries older than ~24h into WARM |
| `compress-warm.sh` | Re-compresses WARM when it grows past a size threshold |
| `memory-rotate.sh` | Archives COLD when it grows past a size threshold |

The installer sets these up locally. Skip them and memory still works — it just grows larger over time.

---

## 5. Self-learning: the agent improves from your corrections

When you correct the agent ("no", "that's wrong", "I already told you"), a hook detects it and captures
an episode to `core/learnings/episodes.jsonl`. Episodes are scored by recency, frequency, and impact.
A recurring or high-impact lesson gets **promoted** into the agent's actual rules; a stale one is
archived. Over time the agent stops repeating mistakes — without you editing rules by hand.

---

## 6. One agent, writing to itself

This kit sets up a **single agent per workspace**. Each agent owns its memory and writes only to its
own files — there is no shared memory and no coordination between agents. If you run more than one
agent, they are independent instances, not a team. (That is a deliberate choice: it keeps the system
simple, portable, and easy to reason about. Multi-agent coordination is out of scope here.)

The `examples/assistant/` folder is one complete, filled agent — a personal
assistant-strategist-coach — so you can see the finished shape before building your own.

---

## Folder map

```
~/.claude/
  CLAUDE.md                global rules (all projects)
  rules/{bash,python,typescript}.md   optional coder overlay

<agent>/.claude/
  CLAUDE.md                SOUL + @includes (identity)
  core/
    USER.md                your profile (@include)
    rules.md               boundaries, red lines (@include)
    AGENTS.md              models + subagents (read on demand)
    warm/decisions.md      decisions, ~14 days (@include)
    hot/handoff.md         last ~10 entries (@include)
    hot/recent.md          full journal (never loaded)
    MEMORY.md              cold archive index
    LEARNINGS.md           lessons from mistakes
    learnings/episodes.jsonl   self-learning capture
  tools/TOOLS.md           tools reference (read on demand)
  skills/                  curated skills
  hooks/                   safety, logging, recall, handoff, learning
  scripts/                 memory maintenance
```

*This architecture follows Anthropic's Claude Code memory patterns and community best practices for a
from-zero agent, localized to run with no server or hosting of any kind.*
