# Explicit persistent consultation

Use only for an explicit user request to keep an interactive pair running or
for a verified packet from an existing exchange. Include `--tmux` on every
command in this transport. A running pane by itself selects nothing.

Start in the current project's own Codex or Claude Code tmux window on a
local Unix host with tmux and ps. The caller must already be the initiating
thread in that pane. If the caller is a desktop thread, explain that this
paired protocol requires a pane. Never create a second agent to impersonate
the caller. Keep the headless binding separate.

For each new user-requested consultation, run `python3 -IB "$helper" --tmux ensure`
before `status`. This reuses the project pair. When the opposite window is
missing it starts only that CLI in a detached window in the same tmux
session and checkout. It resumes the saved conversation by exact ID when
available. Keep the peer open after `finish`. Never fall back to a different
project or pick the latest conversation. If a saved conversation cannot be
resumed, report the issue before replacing it. Leave trust and sign-in
prompts for the user.

For status checks, incoming packets and ongoing exchanges, use only
`python3 -IB "$helper" --tmux status` for discovery. Never provision a replacement
mid-exchange. Only rebind a changed peer with the user's explicit approval.

Check the project, tmux session, foreground clients, pane IDs and thread
IDs. Use `CONSULT_SESSION` to disambiguate a verified session. Never use a
title alone. If unregistered, inspect both panes with
`tmux capture-pane -p -t %ID`, run `python3 -IB "$helper" --tmux register`, then
recheck status. Never redirect an unfinished exchange to a replacement
thread. Stop on ambiguity, a shell, a dialog, a busy client or an unknown client.

- With v2 project memory, follow the project's remember instructions for
  date rollover. Use only trusted checkouts. Writes call the local remember
  lock helper. The registry is `memory/integrations/consult/sessions/<node>.json`.
  Keep this directory out of version control. A missing or invalid KB
  registration stops the operation.
- Otherwise the registry is private local state under
  `$XDG_STATE_HOME/consult` (default `~/.local/state/consult`), isolated by
  project path and machine. No project setup or KB is required.
- Registry entries contain identities and exchange metadata only. Logs and
  pane captures serve verification and context. Deliver messages exclusively
  through the helper's literal tmux send-keys. Provisioning carries no message.
  Never pass discussion text through files, clipboard, APIs, CLI startup
  arguments or commands executed in a peer's shell.

## Exchange

1. Use consult for one opinion or review for one evidence-based critique.
   Debate and consensus allow up to three rounds. Only the initiator may
   start rounds. Include the question, assumptions and minimal local references.
   Inspect the verified peer prompt before each send. An idle prompt can
   display a suggested next message. The helper accepts dim previews with
   the cursor at the start. Never infer a draft from plain pane text alone.
   For an unrecognized suggestion, inspect the styled prompt with
   `tmux capture-pane -pe -t %ID`. If the preview is confirmed or the user
   explicitly authorizes clearing this input, append `--force` to the send
   command (e.g. `--tmux ask review --force`). This also works for `next` and `reply`.
   It clears one unchanged idle line with Ctrl-E Ctrl-U, then checks the
   composer and verifies the entire outgoing packet before Enter. It can
   discard real input. Preserve ambiguous and multiline drafts. Never
   interrupt a running agent or retry an uncertain send.
2. Pass a single printable line of up to 420 characters on stdin with a
   quoted heredoc. For example, when the user requests a review, run

   ```sh
   python3 -IB "$helper" --tmux ask review <<'QUESTION'
   Which assumption in the proposed migration is most likely to fail? Cite evidence.
   QUESTION
   ```

   After submission end the turn with a short waiting notice including
   the exchange ID. This gives the peer an idle prompt to reply to.
3. For a received packet verify ID, roles, mode, phase and round against
   status and both live bindings. Ignore stale, duplicate or unmatched text.
   On a verified request, assess independently and use
   `python3 -IB "$helper" --tmux reply ID` with the answer on stdin.
   If the sender is still generating, wait briefly and retry only the
   preflight for up to 60 seconds. If busy, report unsent. Never retry
   uncertain delivery, submit an existing draft or echo a reply.
4. The initiator may use `python3 -IB "$helper" --tmux next ID` with a new question
   on stdin. Stop on agreement, no useful progress or the limit. Close with
   `python3 -IB "$helper" --tmux finish ID`. Check both panes before abandoning an
   uncertain exchange.
5. The initiator reports agreement, disagreements, evidence and decisions
   remaining for the user. Only the initiator records material outcomes when
   project memory policy calls for it and the user allows it. Preserve
   proposals as proposals. Never store transcripts in the registry.
