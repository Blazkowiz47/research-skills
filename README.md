# Research Skills

Shared Codex and Claude skills for Sushrut/Mobai research workflows.

## Install

Clone this repository, then install the skills into both agents:

```sh
git clone git@github.com:Blazkowiz47/research-skills.git ~/1Projects/research-skills
cd ~/1Projects/research-skills
./install.sh
```

The default symlinks pick up updates to installed skills after a pull. Run the installer again for newly added skills.

```sh
cd ~/1Projects/research-skills
git pull --ff-only
```

Useful install variants:

```sh
./install.sh --target codex
./install.sh --target claude
./install.sh --method copy --force
./install.sh --skill create-dl-project
./install.sh --skill reuse-dl-component
./install.sh --skill create-course --target codex
./install.sh --skill rubberduck --target both
./install.sh --skill consult --target both
./install.sh --skill run-status --target both
./install.sh --skill project-discovery --target both
./install.sh --skill supervise --target both
./install.sh --skill orchestrate --target both
./install.sh --skill unslop --target both
./install.sh --skill maintain-course --target both
./install.sh --skill technical-diagrams --target both
```

Replaced skills are preserved under the agent's `skill-backups/`, outside skill
discovery. Check for duplicate names, broken links, and outdated/customized copies:

```sh
python3 scripts/check_installation.py --target both
python3 scripts/check_installation.py --target both --move-legacy-backups
```

The second command moves recognizable legacy backups of this repository's skills
and preserves their contents. `--agent-home /absolute/path` checks one explicit
agent home; installers accept it with a single target too.

## Skills

### `create-course`

Create a new personalized, evidence-driven learning project in a specified directory. It turns a topic or capability goal into a prerequisite-aware roadmap, curriculum, diagnostic, trackers, practice or lab system, reviews, and an executable first week and first day. Generated courses use a compact, Obsidian-friendly five-folder structure.

Example prompt:

```text
Use $create-course to build a personalized course on embedded Rust in /absolute/path/to/embedded-rust, with 6 hours per week.
```

Starter course depth generates 17 files for the first learning cycle. Standard and
deep include the selected profile's broader templates. Course creation uses POSIX
filesystem primitives; on Windows, run its helper under WSL. The metadata sync
helper previews updates to module markers, active-week navigation, and manifests
while preserving learner content. See [metadata synchronization](create-course/references/metadata-sync.md).

### `maintain-course`

Review recorded evidence, update an existing course's next session or weekly plan,
and create additional practice material when needed. Preserve first attempts and
past plans; advance skills only from linked evidence. Used courses are validated
with `validate_course.py --in-progress`, which allows real progress and checks
structural consistency and evidence links.

```text
Use $maintain-course to review this week's evidence and prepare my next study session.
```

### `create-dl-project`

Scaffold a new `dl-core` experiment project with `uv`, a chosen Torch version, and one backend:

- `core`: no external tracker
- `azure`: Azure extension wiring
- `mlflow`: local MLflow wiring
- `wandb`: Weights & Biases wiring

Example prompt:

```text
Use $create-dl-project to create a new dl-core experiment project.
```

### `project-discovery`

Use the same read-only helper to check a project runtime, share required inputs
with workers or find reusable code and recipes in registered evidence. Reuse
a verified setup until the environment changes. The lookup needs a configured
KB and a host Python with PyYAML. Local runtime inspection works offline.

```text
Use $project-discovery to find an existing video dataset wrapper before designing another.
/project-discovery Check the runtime and docs/protocol.md for the workers.
```

```sh
python3 -IB ~/.codex/skills/project-discovery/scripts/discover.py runtime --project . --input docs/protocol.md
python3 -IB ~/.claude/skills/project-discovery/scripts/discover.py find "video dataset wrapper"
```

See [runtime and component discovery](project-discovery/references/discovery.md)
for metadata limits, optional node settings and how to maintain evidence pointers.

### `reuse-dl-component`

Copy a same-named local `dataset` or `metric_manager` component from one `dl-core` experiment repo to another. The helper checks source syntax and project-local imports before running `dl-core add`, then copies the component and validates package exports. It restores previous files if an operation fails.

Example prompt:

```text
Use $reuse-dl-component to copy the ArcfaceDataset dataset from /home/ubuntu/1Projects/old_project to /home/ubuntu/1Projects/new_project.
```

For now, this skill intentionally supports same-name reuse only. Renaming requires manually checking decorators, class names, imports, and config references.

### `run-status`

Check one existing job from either agent. The [shared helper](run-status/SKILL.md)
reads selected local evidence, reports progress and freshness, and estimates a
phase ETA when recent samples support it. A single observation is the default.

```text
Use $run-status to check experiments/demo in this project. Did trial-01 finish exporting scores?
/run-status runs/example/progress.jsonl — how far along is it?
```

Run the same command directly from the project with Python 3.9+.

```sh
python3 ~/.codex/skills/run-status/scripts/run_status.py --project . experiments/demo --run trial-01 --exports
python3 ~/.claude/skills/run-status/scripts/run_status.py runs/example/progress.jsonl --json
```

For requested monitoring, one command can watch several jobs. It ignores routine
progress and returns on a new phase, failure, blocker, stall or completion.

```sh
python3 ~/.codex/skills/run-status/scripts/run_status.py runs/a/status.json runs/b/status.json --wait 3600 --until event
```

See [monitoring](run-status/references/monitoring.md) for host timeouts and wake
reasons, and [supported evidence](run-status/references/evidence.md) for launcher
receipts, training artifacts, dataset campaigns and generic JSON.

### `rubberduck`

Think through a half-formed research idea with a conversational partner that can clarify assumptions, challenge claims, search the literature, and use relevant project evidence. In `dl-core` projects, it understands the generated config, component, experiment, artifact, and temporary-script conventions without editing project code.

Example prompt:

```text
Use $rubberduck to help me explore whether this metric gap points to a dataset issue or a training issue.
```

### `consult`

Ask Codex or Claude Code for a second opinion or delegate work to the other agent.
The [consult skill](consult/SKILL.md) runs the opposite CLI headlessly from
the project root. Each initiating thread gets its own conversation in that
checkout. Follow-ups resume its exact ID. An explicit alternate thread stays
separate. A desktop caller needs no tmux window.

```text
Use $consult to ask the other agent to challenge our migration plan.
Use $consult to delegate the pipeline bottleneck investigation to Opus. Review the findings.
Use /consult to have Astra investigate flaky tests in the background.
```

For [delegation](consult/references/delegation.md), the peer does the
investigation and returns ranked findings with evidence. The caller waits
and selectively checks the most important claims. Investigation is read-only
by default. Experiments and edits require explicit scope. Request
[background execution](consult/references/background.md) to return immediately
and check, collect or stop the job later in the initiating chat.

The agent runs the signed-in peer CLI through a small Python 3.9+ helper. It
returns the full answer and verified session ID without the raw tool stream. The
agent keeps the ID in the initiating chat. With initialized
project memory, it also saves a [private per-thread mapping](consult/references/sessions.md)
in `memory/integrations/consult/sessions/`. The CLIs own their transcripts.
The [interactive tmux workflow](consult/references/tmux.md) is opt-in.

### `technical-diagrams`

Draw neural-network architectures, combined system/data-flow views, method-call
sequences, and control flow using translucent pastel shapes and light outlines.
Use Explain mode for understanding and Present mode for papers or slides. The
short entry point loads the shared style and the relevant diagram reference.
Network forward passes use the [vision guide renderer](technical-diagrams/references/network-record.md)
for numbered layers, tensor shapes and an expanded block. The local exporter
uses Python 3.9+ and Chrome, Chromium or Edge to produce an editable SVG and PNG.

The skill supports implicit selection for architecture, data-flow, and call-order
requests, and system explanations where a diagram helps. Explicit invocation:

```text
Use $technical-diagrams to explain how these classes call each other.
```

### `supervise`

Check user-written changes against an accepted implementation plan without taking over the coding. The skill reviews an accepted plan in chat or a named file even without project memory. With initialized memory, it keeps one durable record per plan under `memory/supervise/`. Separate chats can supervise different plans, and one chat can select between several named plans. The skill reviews staged, unstaged, untracked, or committed changes, runs proportionate validation, and reports whether the work is aligned, incomplete, off-plan, or needs an approved plan amendment.

Example prompt:

```text
/supervise the current changes
```

When more than one plan is active, name the plan:

```text
/supervise dataset-cache current changes
```

The explicit form also works:

```text
Use $supervise to check my current changes against the accepted plan.
```

### `orchestrate`

Execute an approved development plan with the current chat as orchestrator and
native Codex or Claude subagents as narrow implementation workers. The orchestrator
refines the breakdown, schedules independent work concurrently, critiques every
substantive task itself or through a read-only critic, and verifies corrections
and integration. Workers follow initialized project-memory conventions, with
coordinated writes. No separate orchestration runtime is installed.

Specify the worker model and effort when invoking; they apply to all workers and
critics unless you explicitly override an assignment. Use a model and effort
supported by the active host. For example, in Codex:

```text
Use $orchestrate to execute the approved plan. Use gpt-6.1-sol with high effort for all workers and critics.
```

In Claude Code, invoke `/orchestrate` with the approved plan and your selected
Claude model and effort. The orchestrator can split, reorder, and refine tasks
within scope; significant design or outcome changes return to you. It delegates
substantive implementation and may make small integration fixes itself.

### `unslop`

Remove common AI-writing patterns while preserving meaning and authorial voice. The research-aware rules protect citations, numerical results, calibrated uncertainty, technical terminology, scope boundaries, and reproducibility details.

Example prompt:

```text
Use $unslop to revise this discussion section without strengthening its claims or changing its citations and statistical results.
```

## Validation

Run the helper regression suite without package installs or training:

```sh
python3 -B -m unittest discover -s tests -v
```

CI runs these checks on Linux, macOS, and Windows; POSIX-only course creation tests
are skipped on native Windows. The suite covers recovery, preview behavior,
installation backups, launcher records, course profile/depth combinations,
metadata synchronization, and evidence requirements for existing courses.

[Behavioral cases](tests/behavioral_cases.json) provide realistic prompts for skill
selection and workflow evaluation. Run those in fresh disposable sessions and
judge actions and artifacts against the expected outcomes. The unit suite does not
claim to evaluate a model's response to those prompts.
