# Evidence and options

The helper uses Python 3.9+ and the standard library. It reads local files and needs no project imports, KB checkout, network service or credentials. Paths in reports are local. Redact them before sharing externally.

## Select one source

```text
run_status.py TARGET [TARGET ...] [--project ROOT] [--run NAME] [--receipt PATH] [--exports]
              [--json] [--stale-after SECONDS]
              [--wait SECONDS [--until change|event|terminal] [--seen VALUE]]
              [--pane SESSION:WINDOW.PANE] [--gpu INDEX]
```

Several targets return one combined report. `--run`, `--receipt`, `--pane` and `--gpu` need a single target.

Pass an explicit file or a directory with exactly one of `status.json`, `run_info.json`, `final/run_info.json`, `sweep_tracking.json`, `progress.jsonl` and `progress.json`. When none exists, the helper also recognizes `logs/train.log` or `final/logs/train.log`. With multiple matches pass the desired file directly.

`--project` anchors relative target and receipt paths and confines companions to that directory. Without it, the selected directory or the file's parent bounds companion reads and anchors a relative receipt. `--run` checks exact identity or selects one sweep member. Give each attempt a distinct run ID or a start time.

## Existing formats

| Selected evidence | What the helper checks |
|---|---|
| One JSON object or JSONL stream | Last observation, phase, declared state, counters, up to five numeric metrics and a blocker indicator. A matching `--receipt` needs the same explicit `run_id`, a terminal state or exit code and a timestamp within the attempt. |
| `launch_run.py` JSON | Exit code and adjacent `.log` counters. A missing exit code has no terminal result. Pass this record directly. |
| `dl-core` `run_info.json` | Iteration or epoch, state, adjacent `metrics/summary.json`, checkpoint name and applicable `logs/train.log` tail. Checkpoint selection is a recorded choice. |
| `sweep_tracking.json` | Aggregate state counts. For member details use `--project . experiments/demo --run trial-01`. The helper derives `artifacts/sweeps/demo/trial-01/final` locally. Without run metadata it checks the member row and log. |
| `--exports` on training or a sweep | Check `evaluation/{best,last}/{validation,test}_scores.csv.gz.json` against the run, split, version 1 full single-rank genuine-probability export, checkpoint (`best.pth` or `latest.pth`), CSV size and modification time. The check skips payload reads and cannot verify score content. Select a member for sweeps over seven runs. |
| Dataset campaign `status.json` | Shard counts, `<dataset>/run.json` when present and `<dataset>/publication/receipt.json` or `--receipt`. Confirm publication with a matching attempt, dataset and shard roster counts. Cleanup needs separate evidence. |
| Delivery `status.json` | Published and staged dataset counts, errors, inference progress and cleanup counts when supplied. |
| Explicit `.log` | Last visible `Iteration 10/100`, `Step 10/100` or `Epoch 1/5` style counter. A log counter may describe an inner loop. |

## A portable progress stream

Use existing status files where possible. A new producer can write one snapshot or append one JSON object per observation. This example would support a phase estimate near the final sample.

```jsonl
{"run_id":"trial-01","phase":"train","status":"running","step":10,"total_steps":100,"updated_at":"2026-01-01T12:00:00Z"}
{"run_id":"trial-01","phase":"train","status":"running","step":20,"total_steps":100,"updated_at":"2026-01-01T12:00:10Z"}
{"run_id":"trial-01","phase":"train","status":"running","step":30,"total_steps":100,"updated_at":"2026-01-01T12:00:20Z","metrics":{"loss":0.3}}
```

Other pairs include `completed` and `total` with optional `unit`, `completed_bytes` and `total_bytes`, or `current_iteration` and `total_iterations`. Timestamps use Unix seconds or ISO 8601 with an offset. Naive or missing timestamps fall back to file modification time when available. A sweep member never borrows the shared tracker's modification time.

## Interpret a result

- `--json` returns schema version 1 with `run`, `state`, `reported_state`, `phase`, `progress`, `metrics`, `counts`, `observed_at`, `evidence_at`, `time_basis`, `age_seconds`, `freshness`, `eta_seconds`, `eta_reason`, `conflicts`, `notes` and `sources`. `attempt` is a short ID for a valid start time, or null. Optional fields include `blocker`, `blocker_id`, `stages`, `exports` and `resources`. A wait adds `wake` and, where applicable, `wake_detail`, `quiet_seconds` and `seen`. Timestamps in the result are UTC. With several targets, `runs` holds one such report each. The overall `wake` and `seen` sit beside it, and each target that caused the wake has its own `wake` and `wake_detail`. An unavailable target has `target`, `state` and `error`.
- The default stale threshold is 900 seconds. Adjust it for the known reporting interval. Stale or undated nonterminal evidence yields `unknown`. Old terminal results retain their outcome. Conflicting evidence or a clock more than five seconds ahead yields `conflict`. A completed training run can have incomplete exports. JSONL completion below the total needs corroboration, since a row can describe a subtask.
- A phase ETA needs three recent, strictly advancing, timestamped samples spanning at least five seconds with consistent run, start, state, phase, metric, unit and total. The helper subtracts elapsed time and suppresses a stalled estimate. For snapshots, observations accumulate only within a wait. A single snapshot gives no rate.
- A wait of 1–86,400 seconds starts at one second and backs off to 30 seconds between checks. Routine progress does not reset the backoff. A changed state, phase, count, progress, stage or freshness wakes the default wait. `--until event` ignores progress, metrics and timestamps. `--until terminal` continues to the end. Both also return on a new run identity or start time, a stall, or a failure count that crosses a power of two (1, 2, 4, 8, …). When counters exist, changing metrics or file times do not postpone a stall. Every mode surfaces existing blockers, conflicts and pauses unless `--seen` names them. A conflict gets a second check when time permits. One waiter per user per source is allowed. See [monitoring](monitoring.md) for wake reasons and limits.
- An initial torn read gets up to 0.3 seconds of retries. During a wait, a previously observed file that disappears or fails to parse gets about four seconds to recover, bounded by the remaining wait. A wait stays on the source it reserved. If a directory or link later leads elsewhere, the target becomes unavailable.
- Optional `--pane demo:1.0` (or `--pane %3`) and `--gpu 0` query tmux and NVIDIA device usage once after observing the files. Each probe has a two-second timeout. Device usage covers all jobs. Neither probe affects the state.
- Each observation covers up to 64 files and 12 MiB of content. JSON documents are limited to 4 MiB each. Logs and JSONL use the last 256 KiB and JSONL uses at most 128 lines. A torn final JSONL line triggers a warning and suppresses ETA. Rapid file replacement can make an observation unavailable.
- Exit 0 means a report was produced, including for failed runs or conflicts. Exit 1 means the wait timed out with a final observation. Exit 2 means invalid arguments or unavailable evidence. Evidence errors go to stderr in the selected format. With several targets, the combined report stays on stdout and exit 2 means at least one was unavailable. An interrupted observation exits 130.
