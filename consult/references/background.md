# One background turn

Only when the user explicitly asks, launch **one** headless turn and return
control. Never launch a second caller, a polling agent or a chain of rounds.
For explicitly requested persistent tmux use the [interactive protocol](tmux.md)
instead and keep its verified exchange pending.

## Launch

- Prepare the same [brief](delegation.md), exact session and permissions as
  for synchronous work. Prefer a host-managed background command that keeps
  the process alive across replies and provides a retrievable handle,
  stdout, stderr and exit status. Suppress live tool output. A tool yielding
  while the caller waits is insufficient evidence of cross-turn support.
- If the host permits detached processes that survive the turn, the POSIX
  example below is an alternative. Use a private local temp directory
  outside the checkout. In one shell, first use `set --` followed by the
  [complete CLI command](../SKILL.md#ask-directly) from `env` through the
  last argument, omitting the heredoc. Include any resume flags. This only
  sets the argument list. Then run the following with the actual brief.
  Keep the quoted delimiter unique. Never put the prompt in an argument.

```sh
umask 077
[ "$1" = env ] || exit 1
job=$(mktemp -d "${TMPDIR:-/tmp}/consult.XXXXXXXX") || exit 1
nohup sh -c '
  dir=$1
  shift
  exec 3<&0
  "$@" <&3 3<&- >"$dir/output" 2>"$dir/errors" &
  exec 3<&-
  child=$!
  printf "%s\n" "$child" >"$dir/pid"
  ps -p "$child" -o ppid=,lstart=,comm= >"$dir/identity"
  wait "$child"
  printf "%s\n" "$?" >"$dir/status.tmp" && mv "$dir/status.tmp" "$dir/status"
' consult "$job" "$@" <<'BRIEF' >"$job/launcher" 2>&1 &
Replace this line with the complete scoped brief.
BRIEF
printf '%s\n' "$job"
```

- Verify a real handle, running child or completed status before announcing
  launch. If the environment cannot run in the background, explain and
  offer foreground execution. Never silently use tmux or run synchronously.
- Keep the handle or private job path, checkout, initiating thread, provider,
  intended session (new, default or explicit alternate), scope and review
  request in this chat. Reserve that pairing even before a first UUID arrives.
  Do not put job output or provisional IDs in project memory. Tell the user
  what is pending and how to ask for status, collection or cancellation.
  Promise a notification only if the host supports one.

## Check, collect or stop

- Recheck the exact original handle and scope. On a status request, report
  running, ready, failed or uncertain without resending or dumping logs.
  For the shell example use the atomic status file. Missing status plus
  no verified live process means uncertain, never success.
- On collection or a verified completion notification, require exit zero,
  validate the response and requested UUID, then apply the normal
  [session](sessions.md) and [review](delegation.md#review-selectively)
  rules once. For tmux require the matching completed packet. Mark results
  collected before follow-ups. A new follow-up waits by default.
- On stop, cancel only the verified job via the host handle or a confirmed
  live child matching the original launcher, start time and command.
  Never signal a PID on its own or kill a shared tmux session. Confirm
  termination before releasing the pairing. Report possible partial edits.
- Preserve the previous mapping on failure, cancellation or uncertainty.
  Never retry ambiguous delivery or overlap an unresolved job. Clean up
  only this job's private temporary files after confirmed completion and
  collection or confirmed cancellation. Keep diagnostics out of memory.
