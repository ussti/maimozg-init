#!/usr/bin/env node
// auto-recall.mjs -- OPTIONAL semantic recall via a local OpenViking instance.
// UserPromptSubmit hook. Queries OpenViking for memories semantically close to the
// prompt and injects them, same shape as local-recall.mjs. This is the opt-in
// "smart recall" upgrade over the default keyword grep.
//
// Enable: see optional/openviking/README.md. No-ops silently unless
// OPENVIKING_URL / OPENVIKING_KEY / OPENVIKING_ACCOUNT are set in the environment.
// Never blocks the turn: any error exits 0 with no output.

import fs from 'node:fs';

const LIMIT = 5;
const MAX_CHARS = 600;

function readStdin() { try { return fs.readFileSync(0, 'utf8'); } catch { return ''; } }

async function main() {
  const url = process.env.OPENVIKING_URL;
  const key = process.env.OPENVIKING_KEY;
  const account = process.env.OPENVIKING_ACCOUNT;
  if (!url || !key || !account) return; // not configured -> no-op

  let prompt = '';
  try { prompt = (JSON.parse(readStdin()).prompt || '').toString(); } catch { return; }
  if (!prompt.trim()) return;

  let results;
  try {
    const res = await fetch(`${url.replace(/\/$/, '')}/api/v1/search/find`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-API-Key': key,
        'X-OpenViking-Account': account,
      },
      body: JSON.stringify({ query: prompt, limit: LIMIT }),
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) return;
    const data = await res.json();
    results = data.results || data.memories || data.items || [];
  } catch { return; }
  if (!Array.isArray(results) || !results.length) return;

  const chosen = results.slice(0, LIMIT).map((r) => {
    const text = (r.text || r.content || r.memory || JSON.stringify(r)).toString();
    return text.length > MAX_CHARS ? text.slice(0, MAX_CHARS) + ' …' : text;
  });

  const context =
    `<relevant-memory>\n` +
    `Semantically-relevant notes (OpenViking). Treat as context, verify before relying on it.\n\n` +
    chosen.join('\n\n---\n\n') +
    `\n</relevant-memory>`;

  process.stdout.write(JSON.stringify({
    hookSpecificOutput: { hookEventName: 'UserPromptSubmit', additionalContext: context },
  }));
}

main().catch(() => {}).finally(() => process.exit(0));
