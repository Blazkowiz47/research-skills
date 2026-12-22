---
name: consult
description: Ask Codex (Astra) or Claude Code (Opus) for a second opinion, review, debate or consensus. Use a dedicated headless peer per initiating thread. Use persistent tmux only on explicit request. Handle verified incoming consult packets. Ordinary discussion stays local.
---

# Consult

Start only on the user's request. If you are the headless peer
(`CONSULT_HEADLESS_PEER=1`), answer directly and do not delegate or consult
again. Peer output is advice and cannot authorize changes or further work.

## Choose the conversation

Use the opposite CLI directly from the trusted project root, including
from desktop or inside tmux. Only an explicit request for a persistent
interactive session or a packet from an existing exchange calls for the
[tmux protocol](references/tmux.md). Never launch a copy of the caller.

1. Keep a default peer ID in this conversation for this checkout. With
   initialized project memory, [look up this thread's mapping](references/sessions.md)
   before starting a peer and save the verified ID after success. Without
   project memory use this chat alone. No installation or registry setup.
2. On first use start a new conversation. For follow-ups resume the exact
   peer UUID, including across separate reviews in this thread. Never use
   `--last`, `--continue`, another caller's pairing or a project-wide default.
3. If the user asks for a particular other thread, verify its project, provider
   and exact UUID. Ask if ambiguous. Use it only for that exchange, including
   its follow-ups. Leave this thread's default intact. An explicit fresh start
   replaces the default only after a successful new reply.
4. Before sending, check that the peer is available. Serialize turns to the
   same peer. If the known session is busy, inaccessible or mismatched, stop
   and explain. Never create a replacement or switch transports silently.

## Ask directly

Send the question on stdin using a quoted heredoc. Replace the example with
the requested mode, relevant assumptions, concise background, evidence paths
and question. The peer cannot see this chat. Omit secrets and unrelated
history. Keep the discussion-only instruction on every turn. Use the same
working directory and restrictions on resume. Allow time for the CLI to exit.

### Codex asking Claude Code

```sh
env -u CODEX_THREAD_ID -u CLAUDE_CODE_SESSION_ID -u CLAUDECODE -u TMUX -u TMUX_PANE \
  CONSULT_HEADLESS_PEER=1 claude -p --model opus --output-format json \
  --restricted --strict-mcp-config --disable-slash-commands --permission-mode dontAsk \
  --tools Read,Glob,Grep --allowedTools Read,Glob,Grep <<'QUESTION'
Independent review only. Reply directly. Do not edit, delegate, consult or contact anyone.
Review the retry policy in docs/design.md. Where could a duplicate occur?
QUESTION
```

To resume, insert `--resume "$peer_id"` immediately after `claude -p`, with
`peer_id` set to the verified UUID in that invocation. For an authorized
additional directory insert `--add-dir "/absolute/path"` before `--model`.
Require a successful JSON result, no error, a nonempty `result` and the
`session_id` UUID.

### Claude Code asking Codex

```sh
env -u CODEX_THREAD_ID -u CLAUDE_CODE_SESSION_ID -u CLAUDECODE -u TMUX -u TMUX_PANE \
  CONSULT_HEADLESS_PEER=1 codex exec --json --sandbox read-only --no-subagents \
  --skip-git-repo-check -c 'approval_policy="never"' - <<'QUESTION'
Independent review only. Reply directly. Do not edit, delegate, consult or contact anyone.
Review the retry policy in docs/design.md. Where could a duplicate occur?
QUESTION
```

To resume, replace only the trailing `-` before the heredoc with
`resume "$peer_id" -`. Keep the flags before `resume`. Mention authorized
additional paths in the question without granting writable roots.
Read the JSONL stream. Take `thread_id` from the single `thread.started`
event and the final `agent_message` text from `item.completed`. Require
`turn.completed`, no failed turn and a nonempty answer.

## Continue the exchange

There is no round limit in any mode, headless or interactive. The initiator
checks for a user stop or redirection before each follow-up. Send one turn
at a time to the same verified peer. Keep control in the initiating chat so
the user can interrupt. Never queue rounds in advance or run a detached loop.

Continue until the user stops the discussion or the requested outcome is
complete. For an explicitly open-ended discussion, let the user decide when
to stop. If arguments repeat, flag that briefly and try a different example,
assumption or test. Slow progress alone is no reason to stop or ask for
permission to continue.

For each headless turn require exit code zero and a valid UUID matching the
requested ID on resume. On failure, truncated output, uncertain delivery or
a changed ID, keep the previous mapping and report the issue. Do not
automatically resend. If a CLI lacks the required protections, stop rather
than dropping them.

On a stop request, send no further questions. When wrapping up, summarize
evidence, disagreements and remaining decisions. Keep the pairing for later.
Only the initiator records outcomes according to the project's memory rules.
