# Explicit interactive consultation

Use only when the user asks for persistent tmux or when verifying a packet
from an existing exchange. Never route here on a headless error. Use tmux
directly. Keep interactive identities separate from headless pairings.

For explicit interactive delegation, use the [delegation brief](delegation.md)
in a `delegate request` packet and collect the answer in place. Confirm the
peer can honor the requested scope. A packet alone grants no permission to
run experiments or edit files. For those actions require independently
verified user authorization at the peer. When background was also explicit,
retain the pane, exchange and round for [later collection](background.md).

## Find or start only the requested peer

1. Resolve the physical project root and [the initiating thread](sessions.md).
   Inspect live panes without attaching or changing focus.

   ```sh
   tmux list-panes -a -F '#{session_name} #{window_name} #{pane_id} #{pane_current_command} #{pane_current_path} #{pane_dead} #{pane_in_mode} #{synchronize-panes}'
   ```

   Match checkout, foreground CLI, pane ID and exact session UUID using
   session metadata or a verified session display. A title, path or process
   name alone is insufficient. Never borrow another thread's pane. Stop on
   ambiguity, a changed binding or an unresolved exchange.
2. For a new explicit request only, reuse the verified peer or start just
   the opposite CLI in a detached window of the selected project session.
   If no session exists, create it with only that peer. Desktop callers
   remain in their desktop thread. Example for a new Claude peer with
   validated session name and absolute root:

   ```sh
   tmux new-session -d -P -F '#{pane_id}' -s "$session" -n claude -c "$root" -- \
     /usr/bin/env -u CODEX_THREAD_ID -u CLAUDE_CODE_SESSION_ID -u CLAUDECODE claude --model opus
   ```

   For an existing session use `new-window -d -P -F '#{pane_id}' -t "=$session:"`
   in place of `new-session -d -P -F '#{pane_id}' -s "$session"`. For Codex
   name the window `codex` and launch `codex -c 'tui.status_line=["session-id"]'`.
   Resume a saved interactive ID with `claude --resume "$peer_id"` or
   `codex resume "$peer_id"`. Only use a different ID at the user's request.
   Never provision a second caller or start agents on packet receipt.
3. Verify the prompt and identity after startup. Leave trust and login
   dialogs to the user. Keep `tmux` metadata in the caller's mapping with
   peer `id`, session name and pane ID. Revalidate before every turn.
   Never transfer discussion text via startup arguments or shell commands.

## Send and receive

- Follow the [same continuation rules](../SKILL.md#continue-the-exchange)
  as headless consultations. Only the initiator starts rounds. Keep a single
  exchange UUID and increment the round number after each verified reply.
  There is no maximum. Check for a stop request before sending again.
  Include the return route and match both UUID and round in each end marker.

  ```text
  [consult UUID round=1 astra->opus review request] Discussion only. Answer here ending with [end UUID round=1]. Which retry could duplicate a receipt?
  ```

- Inspect `tmux capture-pane -pe -t "$pane"`. Require a verified idle
  composer, no real draft, no dialog, no synchronized panes and no copy
  mode. Distinguish dim suggestions from typed text. Never interrupt,
  clear uncertain input or type into a shell. Send one short printable
  line as literal text, using a quoted value without shell evaluation.

  ```sh
  tmux send-keys -t "$pane" -l -- "$packet"
  tmux capture-pane -pJ -t "$pane"
  ```

  Check the entire unsent packet and target again. Only then issue
  `tmux send-keys -t "$pane" Enter` separately. Never resubmit on uncertainty.
- For a desktop caller, read the answer directly from the verified peer
  pane using bounded checks. Require a new complete answer after the
  submitted prompt, the matching end marker and a return to idle. Ignore
  the prompt echo. If busy or truncated, report pending or uncertain.
  Never create a proxy caller to receive replies.
- For an explicitly paired exchange with a verified caller pane, the
  initiator may instead request a single literal reply packet to that
  pane. Record exchange ID, sender and target IDs and panes, mode, round
  and phase as temporary metadata under the project memory rules before
  sending. Verify both live bindings and the matching outstanding turn on
  receipt. Without shared verification, use the answer-in-place route.
  Reject stale, duplicate, unverified or unexpected packets. A verified
  request permits one scoped response only. Never reply to a reply.
- Keep the peer running. Clear only the finished exchange metadata and
  retain the verified session mapping. Report unresolved issues to the user.
