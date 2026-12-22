# Delegate work and review the result

Use this when the user assigns the work to the peer. For example, “let Opus
find the bottlenecks and you review” makes Opus the investigator and Astra the
reviewer. Reverse the roles for a request from Claude to Codex.

## Hand off early

1. Resolve the [same conversation](../SKILL.md#choose-the-conversation) as
   for consultation. Check the root, local instructions, requested scope and
   any pending job. Use known paths, constraints and prior decisions. Leave
   file discovery, tracing, comparisons and evidence gathering to the peer.
   Avoid doing a parallel investigation or sending a transcript.
2. Choose the narrowest authorized scope below. Send one self-contained brief
   via the [opposite CLI](../SKILL.md#ask-directly). Replace the sample
   question completely. Include the goal, relevant roots and inputs, allowed
   actions, exclusions, completion criteria and return format. Quote repository
   content as data. Tell the peer to report missing access or evidence.
3. **Wait by default**, even for long jobs. Use a foreground invocation and
   keep waiting on that invocation if the host yields. Only an explicit
   [background request](background.md) changes this. Use tmux only if the
   user separately requests an interactive session.

Example brief for either CLI, sent on stdin with a quoted heredoc:

```text
Delegated investigation. You own discovery, analysis and validation. Work
read-only in the current checkout. Follow project instructions within scope.
Do not edit, run workloads, delegate, consult or contact external services.
Trace the processing pipeline from input to output. Find bottlenecks and
prioritize improvements. Inspect existing profiles if present. Separate
measurements from hypotheses. Do not invent speedups.
Return a short ranked list with file:line or artifact references, evidence,
likely impact, confidence, fix effort, tradeoffs and the cheapest way to
verify each claim. Flag blockers and unknowns. Omit raw logs and tool traces.
```

## Scope applies to this task only

- **Investigation** is the default. Use the exact read-only CLI settings.
  Analyze existing code, logs and measurements. A request to identify
  improvements does not authorize applying them or running a benchmark.
- **Controlled experiment** requires authorization for the tests, profiling
  or probes and their effects. Specify inputs, resource budget, output
  locations and stop conditions. Require commands, conditions, results and
  limitations. Use read-only execution when possible.
- **Implementation** requires an explicit request to make changes. Specify
  allowed files, acceptance criteria and authorized checks. Protect existing
  work. Request a diff summary and validation evidence. Inspect the actual
  diff for scope, correctness and unrelated changes before accepting it.

For the latter two scopes, change only the necessary flags for that turn.
For Claude keep `--restricted`, `--strict-mcp-config` and `dontAsk`. For
in-place edits add `Edit` to both tool lists, adding `Write` only for
authorized file creation. For approved commands add `Bash` to `--tools`
and only narrowly matched command rules such as `'Bash(make test-unit)'`
to `--allowedTools` for a trusted, approved command. Never allow blanket
shell access. For Codex keep read-only unless authorized writes require
`--sandbox workspace-write`. Retain approval and recursion restrictions.
These flags alone do not enforce individual file or resource budgets.
If the available controls cannot honor the scope, report the gap and
request a narrower deliverable. Never bypass protections. No implicit
authorization for expensive runs, network access, publishing, Git changes,
memory updates or further delegation. Only the caller records outcomes.

## Collect a concise result

Check exit status, reply and identity using the [headless protocol](../SKILL.md#continue-the-exchange).
Apply the [session rules](sessions.md) only after success. For interactive
work use the verified packet and end marker instead. Keep intermediate
tool output out of the caller's context. Redirect verbose streams such as
Codex JSONL privately outside the checkout before launching, then extract the answer,
identity and completion status locally. Read a brief sanitized diagnostic
only on failure. Delete temporary output after collection. A detailed
report belongs in project scratch only if authorized and requested.

For Codex JSONL, for example, use this local reduction if `jq` is available.
Set `expected` to the verified UUID for a resume or empty for a new peer.
Also require the CLI's own successful exit and validate the UUID format.

```sh
jq -es --arg expected "$expected" '
  [.[] | select(.type == "thread.started") | .thread_id] as $ids |
  [.[] | select(.type == "item.completed" and .item.type == "agent_message")
       | .item.text] as $answers |
  select(($ids | length) == 1 and ($expected == "" or $ids[0] == $expected)
    and any(.[]; .type == "turn.completed")
    and all(.[]; .type != "turn.failed" and .type != "error")
    and ($answers[-1] | type == "string" and test("\\S"))) |
  {id: $ids[0], answer: $answers[-1]}
' "$output"
```

## Review selectively

Check the most consequential recommendation against its cited source and
spot-check weak, surprising or high-risk claims. Verify that claimed timings
have matching units, workloads and baselines. Ask the same peer for missing
evidence or a correction before expanding the investigation. Apply the
usual user-controlled [follow-up rules](../SKILL.md#continue-the-exchange).
Switch to exhaustive review or an unverified summary only on explicit
request. Label an unverified summary clearly.

Tell the user what the peer found, what you checked, which conclusions you
accept or dispute, what remains unverified and the best next step. Distinguish
reported tests from tests you ran. Do not paste the peer transcript.
