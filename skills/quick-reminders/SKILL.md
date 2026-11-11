---
name: quick-reminders
description: Local reminders — add, list, and complete short reminders kept in the operator's global layer, the same list from every project. No API key, no network. Use when the user says "remind me", "add a reminder", "what are my reminders", "mark reminder done".
---

# Quick Reminders

Tiny local to-do list stored in `~/.claude/agent-kit/core/reminders.md`, one list for every
project. Pure filesystem —
no key, no service.

## Usage

```bash
bash <this skill dir>/scripts/reminders.sh add "call the dentist"
bash <this skill dir>/scripts/reminders.sh list
bash <this skill dir>/scripts/reminders.sh done 3      # complete the open reminder on line 3
```

Storage: `~/.claude/agent-kit/core/reminders.md` (override with `REMINDERS_FILE`).

## Notes

- Open reminders are `- [ ]`, completed are `- [x]`.
- This is deliberately minimal — for anything larger, use a dedicated task tool.
