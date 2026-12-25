# Monitoring with few checks

The helper polls local files inside one process. Choose a wait long enough to avoid repeated tool calls while respecting the requested deadline and host limits.

## Choose the wait

| Need | Command |
|---|---|
| Current status | No wait |
| Meaningful events during a run | `--wait SECONDS --until event` |
| Only the end | `--wait SECONDS --until terminal` |
| The next counter update | `--wait SECONDS` |

The last form returns at the first progress change. Do not use it to follow a healthy run.

- Take the bound from the request or a supported ETA. Up to 86,400 seconds is allowed.
- Pass up to 16 related targets in one command. `--until terminal` returns when all of them finish, or earlier if one fails or needs attention.
- Set `--stale-after` above the longest normal gap between counter updates. The default is 900 seconds. A shorter known interval finds a dead job sooner. A long quiet phase needs a larger value.
- If phases alternate routinely, such as training and evaluation each epoch, use `--until terminal`.

## Block once on the host

Live tool schemas take precedence over these notes.

- **Stay in the foreground by default.** Keep the turn open and repeat bounded waits until the assigned endpoint. A `timeout` or a long wait is no reason to end the assignment early.
- **Use the background only when the user or host explicitly allows it** and the host resumes the agent on completion. Only then may the turn end while the wait runs. Otherwise a background command still needs a blocking wait in the same turn.
- **Claude Code.** Set the tool timeout above `--wait`, since the default can be shorter. For an allowed background task, rely on its completion notice and do not read the output file in a loop. Its background time limit must also exceed `--wait`.
- **Codex.** Use the longest yield time the tool allows. If the command yields while still running, continue the same session with an empty input and the longest allowed yield. Do not start a second wait or run separate status commands in between.
- **Either host.** If the tool cap is shorter than the watch, set `--wait` just below the cap and repeat. Do not promise a later notification unless the host provides one.

For a command the agent launched itself, the exit of that command is the best signal. For CI and remote jobs, prefer the service's own blocking watch or notification when one is available and authorized. This helper reads local files only.

## Act on the wake reason

| `wake` | Meaning | Next step |
|---|---|---|
| `terminal` | Every target reached an end state | Report the outcome of each. It can be a failure. |
| `attention` | A blocker, conflict, pause, lost source or failure count, or one of several targets failed | Report it. Inspect the named evidence. |
| `changed` | A new run, phase, stage or state, including one of several targets finishing | Report it if relevant and continue. |
| `stalled` | Counters stopped for `--stale-after` seconds, even if metrics or a heartbeat still update | Check the log, pane or process once. Report what is unverified. |
| `timeout` | The bound expired | Continue an assigned watch. Otherwise report the last observation. |

This table covers `event` and `terminal`. The latter skips routine phase, stage and state changes.

- `wake_detail` names the cause. With several targets, only those that caused the wake carry `wake` and `wake_detail`. A stalled one also has `quiet_seconds`.
- Problems that already exist end a wait at once. After reporting them, continue with `--seen VALUE`, copied from `seen` in the last report. Repeat this for each later wait. A different blocker, a new attempt with its own start time or a recurring problem wakes the wait again. Rising failure counts trigger alerts at powers of two (1, 2, 4, 8, …). Never pass a value whose problems were not reported.
- An unavailable target cannot be marked as seen. Correct its path or drop it, then continue with the others.
- After a stall, raise `--stale-after` if the job is known to be quiet. A repeated wait allows a full interval before it reports the same stall again.
- An `existing watcher` error means another process of this user already waits on that source. Reuse its result or take one observation without `--wait`. Do not retry in a loop.
- Keep an explicit long watch until its endpoint. Between waits, skip progress messages unless the user asked for them or something changed.

## Limits

A stall means the observed evidence stopped advancing. The process may still be running. Reused run IDs need distinct start times to distinguish attempts. Each wait starts with a new baseline for phases and stages, so compare its report with the previous one. Existing problems always surface unless passed with `--seen`. Blockers are compared without numbers or IDs, so two errors that differ only there count as the same. Frozen counters behind a live heartbeat are found only within one wait longer than `--stale-after`. With shorter waits, compare the counters across reports. Linux checks for duplicate watchers through a socket and other systems use an empty lock file in the temp directory. Agents with different temp directories or network namespaces cannot see each other. The report notes when the host prevents the check.
