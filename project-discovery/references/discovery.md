# Discovery contract

```text
discover.py runtime [--project DIR] [--tool NAME ...] [--input RELATIVE_FILE ...] [--expect FINGERPRINT] [--json]
discover.py find QUERY [--from-project SLUG] [--include-notes] [--limit 1..10] [--json]
```

Repeat `--tool` and `--input` for each required item. Both modes support schema version 1 JSON. Exit 0 reports observed runtime data or matches. Exit 1 returns a runtime needing review or a bounded search with no match. Exit 2 indicates invalid input or unavailable evidence. Read warnings and coverage gaps even on success.

## Runtime checks

Use a trusted Python 3.9+ installation. Reading TOML requires Python 3.11+ or an existing `tomli`. Use a host with PyYAML for YAML registries. Local runtime inspection works without a KB. If Python itself is missing, check the host's known launcher and project instructions. Do not run a project binary or auto-download Python to bootstrap the helper.

The helper examines the selected root, project instructions, `.python-version`, `requires-python`, `uv.lock` metadata, `.venv/pyvenv.cfg` and the platform's existing virtual environment executable. It checks tools via PATH and inputs by file presence. It never executes a discovered binary, imports project modules, opens `.env`, runs a package manager or writes a cache. It cannot establish package compatibility, GPU access or working imports. Validate the smallest required behavior when authorized.

The optional registry can select `uv`, `uv-no-sync`, `venv` or `host` by project and node. A managed uv environment without a recorded policy requires review. Read the current instructions. Use the local environment only if allowed. Unavailable environments, conflicting numeric pins and changed launch rules suppress the prefix. Missing extra tools and inputs appear independently. The fingerprint covers location, node, runner, instruction and pin contents, interpreter identity and lock metadata. It excludes worker-specific inputs and optional tools. A match cannot establish unchanged source or data contents.

## Discovery scope

Set `KB_ROOT` to an absolute KB checkout and `KB_NODE_NAME` to one registered node or alias. The helper reads the canonical `system/registry/nodes.yaml` and `projects.yaml` mappings directly. An unknown identity stops lookup. Without a usable registry, inspect the current project within scope and report that other projects were unavailable. Never infer a checkout from a similar directory name.

The optional `system/registry/discovery.json` adds dated launch policies and reusable pointers. Keep machine-specific data in the KB. A minimal configuration looks like this.

```json
{
  "version": 1,
  "nodes": {"lab": {"bootstrap": ["python3"], "checked_on": "2026-01-02"}},
  "projects": {"vision": {"lab": {"runner": "uv", "checked_on": "2026-01-02", "evidence": "AGENTS.md:8", "anchor": "Use plain uv run"}}},
  "components": [{
    "name": "VideoReader", "aliases": ["video decoder"], "kind": "reader",
    "project": "vision", "node": "lab", "date": "2026-01-01",
    "source": "src/video.py", "evidence": "wiki/workstreams/vision/runs.md",
    "anchor": "VideoReader passed", "assumptions": "RGB input", "limits": "Check timestamp units."
  }]
}
```

Use stable phrases from existing evidence. A pointer can cite a workstream summary, a project section of a dated device ingestion, or a registered local memory note. Optional `local_note` and `local_anchor` take priority on the source node. Use `revision` only for a recorded version. Source paths are historical hints. No existence check or import is made. A matching anchor verifies the pointer only. Check the current local record and any pending ingestion before relying on a claim.

Strong names, aliases or complementary components in one project avoid a broad search. On a miss, weak match or `--include-notes`, search selected local overviews, active summaries, topic notes and legacy summaries. Fall back to compact workstream pages per project. Text matches give line pointers without reproducing raw notes. The helper skips tasks, scratch, integrations, broad journal history and unrelated source trees. Up to 512 pointers, 128 registered projects, 24 topic files per project, 256 evidence files, 384 KiB per evidence file and 6 MiB total. Use `--from-project` for targeted follow-up. A miss never establishes absence.
