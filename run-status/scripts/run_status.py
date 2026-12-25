#!/usr/bin/env python3
"""Inspect a selected local research run. No tracker, project imports or job control."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import sys
import time


MAX_JSON = 4 * 1024 * 1024
TAIL = 256 * 1024
TERMINAL = {"completed", "failed", "interrupted", "cancelled", "stopped"}
ALIASES = {"complete": "completed", "done": "completed", "succeeded": "completed",
           "success": "completed", "finished": "completed", "error": "failed",
           "active": "running", "canceled": "cancelled", "pending": "queued"}
# Counts whose first nonzero value is worth reporting during a wait.
ADVERSE = ("failed", "interrupted", "cancelled", "stopped", "blocked", "held", "errors",
           "cleanup_error_jobs")
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RuntimeError)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def label(value, default="unknown"):
    if not isinstance(value, str) or not re.fullmatch(r"[\w .+/@:\[\]()-]{1,180}", value):
        return default
    return value


def component(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.+ -]+", value)
            and value.strip() == value and value not in (".", ".."), "Invalid run or dataset name")
    return value


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def count(value):
    require(number(value) and value >= 0 and int(value) == value, "Invalid counter")
    return int(value)


def state(value):
    name = label(value).strip().lower()
    name = ALIASES.get(name, name)
    return name if name in TERMINAL | {"running", "paused", "queued", "blocked"} else "unknown"


def stamp(value):
    if number(value):
        return float(value)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.utcoffset() is not None:
                return parsed.timestamp()
        except (ValueError, OverflowError, OSError):
            pass
    return None


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds")


def version(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


class Changed(ValueError):
    """An observation crossed a file update. It may be safe to retry."""


class Reader:
    """Scope companion files to the selected root, with one budget per observation."""

    def __init__(self, root):
        self.root = root
        self.files = {}
        self.tails = set()
        self.remaining = 12 * 1024 * 1024
        self.notes = []

    def path(self, path):
        path = path.resolve()
        require(path.is_relative_to(self.root), "Evidence escapes the selected root")
        return path

    def read(self, path, *, tail=False, metadata=False):
        path = self.path(path)
        require(len(self.files) < 64, "Too many sources. Select one run.")
        info = path.stat()
        require(stat.S_ISREG(info.st_mode), "Expected a regular file")
        if path in self.files and version(self.files[path]) != version(info):
            raise Changed("Source changed during observation")
        self.files[path] = info
        if metadata:
            return info
        size = info.st_size
        if not tail:
            require(size <= MAX_JSON, f"Oversized JSON file {path.name}")
        length = min(size, TAIL) if tail else size
        self.remaining -= length
        require(self.remaining >= 0, "Read limit reached. Select one run.")
        with path.open("rb") as f:
            f.seek(size - length)
            raw = f.read(length)
        if len(raw) != length:
            raise Changed("Evidence changed during read. Retry.")
        if tail:
            self.tails.add(path)
        if tail and size > length:
            self.notes.append(f"Read the last {TAIL} bytes of {path.name}")
            raw = raw.partition(b"\n")[2]
        if tail:
            return raw
        return decode(raw)

    def sources(self):
        for path, info in self.files.items():
            current = path.stat()
            if version(current) == version(info):
                continue
            if (path in self.tails and current.st_size > info.st_size
                    and (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino)):
                self.notes.append(f"{path.name} advanced after the sampled offset")
                continue
            raise Changed(f"{path.name} changed during observation. Retry.")
        return [{"path": str(path), "mtime": iso(info.st_mtime)}
                for path, info in self.files.items()]


def decode(raw):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "Duplicate JSON key")
        return dict(pairs)

    def invalid(_):
        raise ValueError("Non-finite JSON value")

    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)
    require(isinstance(data, dict), "Expected one JSON object")
    return data


def timestamp(data):
    for key in ("finished_at", "finished", "updated_at", "updated", "timestamp",
                "time", "last_update", "verified_at"):
        if key in data and data[key] is not None:
            return stamp(data[key])
    return None


def progress(data):
    for key, total, unit in (
        ("verified_shards", "total_shards", "shards"),
        ("staged_frames", "total_frames", "frames"),
        ("current_iteration", "total_iterations", "iterations"),
        ("current_epoch", "total_epochs", "epochs"),
        ("step", "total_steps", "steps"), ("iteration", "total_iterations", "iterations"),
        ("epoch", "total_epochs", "epochs"), ("completed", "total", "items"),
        ("done", "total", "items"), ("complete", "total", "items"),
        ("current", "total", "items"), ("completed_bytes", "total_bytes", "bytes"),
    ):
        value = data.get(key)
        if value is None or isinstance(value, bool):
            continue
        if key == "completed" and isinstance(value, list):
            value = len(value)
        limit = data.get(total)
        if limit is None and key in ("step", "epoch", "iteration"):
            limit = data.get("total")
        return {"done": count(value), "total": count(limit) if limit is not None else None,
                "unit": label(data.get("unit"), unit)}
    return None


def identity(data, fallback):
    for key in ("run_id", "run_name", "dataset", "run", "sweep_id"):
        if data.get(key) is not None:
            name = label(str(data[key]), "")
            require(name, f"Invalid {key}")
            return name
    return fallback


def metrics(data):
    values = {}
    group = data.get("final_metrics") or data.get("metrics") or {}
    require(isinstance(group, dict), "Expected a metrics object")
    if (label(data.get("metric"), "") and number(data.get("value"))
            and not re.search("token|secret|key|password", data["metric"], re.I)):
        values[label(data["metric"])] = data["value"]
    for key, value in group.items():
        if len(values) >= 5:
            break
        if number(value) and label(key, "") and not re.search("token|secret|key|password", key, re.I):
            values[key] = value
    return values


def jsonl(reader, path):
    raw = reader.read(path, tail=True)
    lines = raw.splitlines()
    if len(lines) > 128:
        reader.notes.append("Used the last 128 lines")
    rows = []
    for index, line in enumerate(lines[-128:]):
        if not line.strip():
            continue
        try:
            rows.append(decode(line))
        except (json.JSONDecodeError, UnicodeDecodeError):
            if index != min(len(lines), 128) - 1 or raw.endswith(b"\n"):
                raise
            reader.notes.append("Ignored an unfinished last line")
    require(rows, "No complete JSONL observation")
    return rows


def log_tail(reader, path):
    """Only extract numeric counters. Never echo a log line or infer terminal success."""
    raw = reader.read(path, tail=True)
    pattern = rb"(?i)\b(epoch|step|iteration)\s*[:=]?\s*(\d{1,14})\s*/\s*(\d{1,14})\b"
    latest = None
    for match in re.finditer(pattern, raw):
        latest = match
    if latest is None:
        return {}
    return {"current": int(latest[2]), "total": int(latest[3]),
            "unit": latest[1].decode().lower() + "s"}


def estimate(samples, now, stale_after):
    """Three strictly advancing observations within one recent, consistent window."""
    if len(samples) < 3:
        return None, "Need three recent observations"
    window = samples[-3:]
    if len({s[0] for s in window}) != 1:
        return None, "Run, phase, unit or total changed"
    a, b, c = window
    total = c[0][-1]
    if not total or not (a[1] < b[1] < c[1] < total):
        return None, "Missing total, reset or no progress"
    if not all(s[2] is not None for s in window) or not (
            now - stale_after <= a[2] < b[2] < c[2] <= now):
        return None, "Need recent ordered timestamps"
    span = c[2] - a[2]
    age = now - c[2]
    if span < 5 or age > 1.5 * span:
        return None, "Too little history or progress has stalled"
    remaining = (total - c[1]) * span / (c[1] - a[1]) - age
    if remaining <= 0:
        return None, "No update since the projected finish"
    return math.ceil(remaining), None


def sample(data, fallback):
    p = progress(data)
    if not p:
        return None
    key = (identity(data, fallback), stamp(data.get("started_at", data.get("started"))),
           state(data.get("status") or data.get("state")), label(data.get("phase")),
           label(data.get("metric")), p["unit"], p["total"])
    return key, p["done"], timestamp(data)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def fingerprint(*values):
    """Tell blockers apart without showing their text. Ignore changing numbers, times and IDs."""
    words = re.findall(r"\w+|[^\w\s]", json.dumps(values, sort_keys=True))
    return digest(" ".join("#" if re.search(r"\d", word) else word for word in words))


def generic(data, fallback):
    phase = label(data.get("phase"))
    reported = state(data.get("status") or data.get("state") or phase)
    if data.get("complete") is True and reported == "unknown":
        reported = "completed"
    started = stamp(data.get("started_at", data.get("started")))
    result = dict(run=identity(data, fallback), phase=phase, reported_state=reported,
                  attempt=digest(f"{started:.6f}") if started is not None else None,
                  progress=progress(data), metrics=metrics(data), conflicts=[], counts={})
    if state(data.get("state")) not in ("unknown", reported) and reported != "unknown":
        result["conflicts"].append("State and status disagree")
    for key in ("failed", "held", "skipped", "pending", "verified_shards", "staged_frames"):
        if number(data.get(key)):
            result["counts"][key] = count(data[key])
    if data.get("blocker") or data.get("error") or data.get("error_message"):
        result["blocker"] = "Source reports a blocker or error"
        result["blocker_id"] = fingerprint(*(data.get(k) for k in ("blocker", "error", "error_message")))
    if "exit_code" in data:
        code = data["exit_code"]
        require(code is None or type(code) is int, "Invalid exit code")
        result.update(phase="execution", exit_code=code)
        if code is not None:
            outcome = {0: "completed", 130: "interrupted"}.get(code, "failed")
            if reported != "unknown" and outcome != reported:
                result["conflicts"].append("Exit code disagrees with reported state")
            result["reported_state"] = outcome
    return result


def training(reader, path, data, result):
    result["phase"] = "training"
    summary_path = path.parent / "metrics/summary.json"
    summary = reader.read(summary_path) if summary_path.exists() else {}
    for key in ("run_name", "sweep_name", "experiment_name"):
        if summary.get(key) and summary[key] != data.get(key):
            result["conflicts"].append(f"Training summary disagrees on {key}")
            return
    reported = state(summary.get("status"))
    if reported != "unknown" and reported != result["reported_state"]:
        result["conflicts"].append("Run and metrics summary states disagree")
    result["metrics"].update(metrics(summary))
    if number(summary.get("selection_value")):
        result["selection"] = {"metric": label(summary.get("selection_metric")),
                               "value": summary["selection_value"]}
    checkpoint = data.get("selected_checkpoint_path")
    if isinstance(checkpoint, str) and checkpoint:
        result["selected_checkpoint"] = label(re.split(r"[/\\]", checkpoint)[-1])
    log = reader.path(path.parent / "logs/train.log")
    if log.is_file() and (result["reported_state"] not in TERMINAL
                          or log.stat().st_mtime > reader.files[path].st_mtime + 5):
        counters = log_tail(reader, log)
        if result["reported_state"] in TERMINAL:
            result["conflicts"].append("Training log changed after the final run record")
        if counters:
            result["log_progress"] = progress(counters)


def exports(reader, runs, result):
    """Validate the four best/last × validation/test sidecars, never read score payloads."""
    checked = []
    missing = 0
    require(0 < len(runs) <= 7, "Select one run for export verification")
    for name, directory in runs:
        for checkpoint in ("best", "last"):
            expected = "best.pth" if checkpoint == "best" else "latest.pth"
            for split in ("validation", "test"):
                csv = directory / "evaluation" / checkpoint / f"{split}_scores.csv.gz"
                sidecar = csv.with_name(csv.name + ".json")
                if not sidecar.exists() or not csv.exists():
                    missing += 1
                    continue
                doc = reader.read(sidecar)
                info = reader.read(csv, metadata=True)
                valid = (doc.get("complete") is True and doc.get("schema_version") == 1
                         and doc.get("run") == name and doc.get("split") == split
                         and doc.get("sampling") == "all" and doc.get("world_size", 1) == 1
                         and doc.get("rank", 0) == 0 and doc.get("score_kind") == "genuine_probability"
                         and re.split(r"[/\\]", doc.get("checkpoint", ""))[-1] == expected
                         and doc.get("csv_bytes") == info.st_size
                         and doc.get("csv_mtime_ns") == info.st_mtime_ns)
                if not valid:
                    result["conflicts"].append(f"Unverified {name} {checkpoint} {split} export")
                    continue
                checked.append(dict(run=name, checkpoint=checkpoint, split=split, rows=count(doc["rows"])))
    result["exports"] = checked
    result["counts"].update(verified_exports=len(checked), expected_exports=len(runs) * 4,
                            missing_exports=missing)
    result.setdefault("stages", {})["exports"] = (
        "completed" if len(checked) == 4 * len(runs) else "incomplete")
    if missing:
        reader.notes.append("Missing export files or manifests. Training status does not cover export.")


def sweep(reader, path, data, result, args):
    runs = data["runs"]
    require(isinstance(runs, dict) and len(runs) <= 10000, "Invalid or oversized sweep")
    statuses = Counter(state(row.get("status")) for row in runs.values())
    total = count(data["total_runs"])
    require(total >= len(runs) and total > 0, "Inconsistent sweep size")
    statuses["unreported"] += total - len(runs)
    overall = "unknown"
    if statuses["completed"] == total:
        overall = "completed"
    elif statuses["running"]:
        overall = "running"
    elif sum(statuses[k] for k in TERMINAL) == total:
        overall = "failed" if statuses["failed"] else "stopped"
    elif statuses["queued"]:
        overall = "queued"
    result.update(phase="sweep", reported_state=overall, counts=dict(statuses),
                  progress=dict(done=statuses["completed"], total=total, unit="runs"))
    if not (args.run or args.exports):
        return path, data
    named = [(row.get("tracking_run_name"), row) for row in runs.values()]
    if args.run:
        named = [pair for pair in named if pair[0] == args.run]
        require(len(named) == 1, "No unique matching sweep member")
    else:
        require(total == len(named), "Incomplete roster. Select a named run for export verification.")
    require(len(set(name for name, _ in named)) == len(named), "Duplicate sweep member names")
    require(args.project and path.parent.parent == reader.root / "experiments",
            "For sweep members or exports use --project ROOT experiments/SWEEP")
    sweep_dir = reader.root / "artifacts/sweeps" / path.parent.name
    folders = [(name, reader.path(sweep_dir / component(name) / "final")) for name, _ in named]
    primary = path
    if args.run:
        info = folders[0][1] / "run_info.json"
        if not info.exists():
            result.update(generic(named[0][1], args.run), phase="training")
            log = folders[0][1] / "logs/train.log"
            if log.is_file():
                result["progress"] = progress(log_tail(reader, log)) or result["progress"]
            reader.notes.append("Awaiting run_info.json. State from sweep and progress from log if present.")
            if args.exports:
                exports(reader, folders, result)
            return (log if log in reader.files else None), named[0][1]
        primary = info
        member = reader.read(info)
        data = member
        require(member["run_name"] == args.run and member["sweep_name"] == path.parent.name,
                "Sweep member identity mismatch")
        result.update(generic(member, args.run))
        training(reader, info, member, result)
        if state(named[0][1]["status"]) != result["reported_state"]:
            result["conflicts"].append("Sweep and run states disagree")
    if args.exports:
        exports(reader, folders, result)
    return primary, data


def campaign(reader, path, data, result, explicit, now):
    dataset = component(data["dataset"])
    folder = path.parent / dataset
    phase = result["phase"]
    p = result["progress"]
    if (not data.get("status") and not data.get("state")
            and phase in ("packing", "fetching", "catalogue", "publishing", "cleanup")):
        result["reported_state"] = "running"
    publication = "reported" if phase == "published" else "unknown"
    cleanup = state(data.get("cleanup_status"))
    packed = "unknown"
    if p and p["total"] and p["done"] == p["total"] and p["unit"] == "shards":
        packed = "verified"
    receipt = explicit or folder / "publication/receipt.json"
    if explicit or receipt.exists():
        doc = reader.read(receipt)
        matches = doc.get("dataset") == dataset
        start_value = data.get("started_at", data.get("started"))
        start = stamp(start_value)
        verified = stamp(doc.get("verified_at"))
        if "verified_at" in doc and (verified is None or verified > now + 5):
            matches = False
        bound = False
        if start_value is not None:
            bound = start is not None and verified is not None and start <= verified
            matches &= bound
        finished = stamp(data.get("finished_at", data.get("finished")))
        if verified is not None and finished is not None and verified > finished + 5:
            matches = False
        run = reader.read(folder / "run.json") if (folder / "run.json").exists() else {}
        for record in (data, run):
            for key in ("dataset", "manifest_sha256", "reviews_sha256", "run_id"):
                if record.get(key) is not None:
                    matches &= record[key] == doc.get(key)
                    bound |= key in ("manifest_sha256", "run_id") and bool(record[key])
        matches &= bound
        shards = doc.get("shards")
        if not matches:
            result["conflicts"].append("Publication receipt does not match dataset or attempt")
        elif state(doc.get("status")) == "completed":
            require(isinstance(shards, list), "Expected a publication shard list")
            blobs = [item["blob_path"] for item in shards if "blob_path" in item]
            if (not shards
                    or any(item.get("dataset") != dataset for item in shards)
                    or (blobs and (not all(blobs) or len(set(blobs)) != len(shards)))
                    or len(shards) != data.get("total_shards", len(shards))
                    or len(shards) != data.get("verified_shards", len(shards))):
                result["conflicts"].append("Publication shard list or dataset disagrees")
            else:
                publication = "completed"
                result["counts"]["published_shards"] = len(shards)
                if phase == "published":
                    if result["reported_state"] in {"unknown", "completed"}:
                        result["reported_state"] = "completed"
                    else:
                        result["conflicts"].append("Publication and campaign states disagree")
        elif phase == "published":
            result["conflicts"].append("Publication receipt does not confirm published phase")
    elif phase == "published":
        if result["reported_state"] == "completed":
            result["reported_state"] = "unknown"
        reader.notes.append("Publication reported without a receipt")
    result["stages"] = dict(packing=packed, publication=publication, cleanup=cleanup)


def delivery(data, result):
    counts = result["counts"]
    for key in ("published_datasets", "staged_datasets", "errors"):
        if isinstance(data.get(key), list):
            counts[key] = len(data[key])
    cleanup = data.get("cleanup") or {}
    for key in ("complete_jobs", "pending_jobs", "error_jobs"):
        if key in cleanup:
            counts["cleanup_" + key] = count(cleanup[key])
    inference = data.get("inference") or {}
    if inference.get("sources_complete") is not None:
        result["progress"] = progress(dict(current=inference["sources_complete"],
                                           total=inference.get("sources_total"), unit="sources"))
        result["phase"] = label(inference.get("phase"), "delivery")
    if counts.get("errors") or data.get("background_error") or data.get("source_error"):
        result["blocker"] = "Delivery reports errors. Check the selected status file."
        errors = data["errors"] if isinstance(data.get("errors"), list) else []
        result["blocker_id"] = fingerprint(sorted({fingerprint(error) for error in errors}),
                                           data.get("background_error"), data.get("source_error"))


def locate(reader, target, args):
    pinned = getattr(args, "pinned", None)
    if pinned:
        # A file that vanishes during a wait must not redirect the wait to a sibling source.
        return reader.path(target / pinned)
    if not target.is_dir():
        return target
    choices = [target / name for name in ("status.json", "run_info.json", "final/run_info.json",
                                          "sweep_tracking.json", "progress.jsonl", "progress.json")]
    hits = [path for path in choices if path.is_file()]
    if not hits:
        hits = [target / name for name in ("logs/train.log", "final/logs/train.log")
                if (target / name).is_file()]
    require(len(hits) == 1, "Select one explicit status file. Directory has no unique run source.")
    args.pinned = hits[0].relative_to(target)
    return reader.path(hits[0])


def select(args):
    project = args.project.expanduser().resolve() if args.project else None
    require(project is None or project.is_dir(), "Expected a project directory")
    path = args.target.expanduser()
    target = ((project / path) if project else path).resolve()
    reader = Reader(project or (target if target.is_dir() else target.parent))
    path = locate(reader, reader.path(target), args)
    # Later reads must stay on the first source and root, which a wait has reserved.
    source = getattr(args, "source", None)
    if source is not None and source != (reader.root, path):
        if not path.exists():
            raise FileNotFoundError(path)
        raise ValueError("Selected source changed since it was first checked. Select it again.")
    args.source = reader.root, path
    return reader, path


def observe(args, now, prior):
    reader, path = select(args)
    receipt = None
    if args.receipt:
        receipt = reader.path(reader.root / args.receipt.expanduser())
    fallback = path.parent.name if path.name in ("status.json", "run_info.json", "progress.jsonl",
                                                    "progress.json", "sweep_tracking.json") else path.stem
    if path.name == "train.log" and path.parent.name == "logs":
        fallback = path.parents[2].name if path.parents[1].name == "final" else path.parents[1].name
    if path.suffix == ".jsonl":
        rows = jsonl(reader, path)
    elif path.suffix == ".log":
        rows = [log_tail(reader, path)]
        require(rows[0], "No supported progress counter in log tail")
        reader.notes.append("Log counters alone do not establish liveness or completion")
    else:
        rows = [reader.read(path)]
    data = rows[-1]
    require(data.keys() & {"status", "state", "phase", "exit_code", "runs", "completed", "complete",
                           "current", "done", "step", "epoch", "iteration", "verified_shards",
                           "published_datasets", "metrics", "current_iteration", "current_epoch",
                           "completed_bytes", "staged_frames"},
            "No supported status or progress fields")
    result = generic(data, fallback)
    primary = path
    is_sweep = "runs" in data and "total_runs" in data
    is_training = path.name == "run_info.json"
    require(not args.exports or is_sweep or is_training, "Exports require a training run or sweep")
    if is_sweep:
        primary, data = sweep(reader, path, data, result, args)
    elif is_training:
        training(reader, path, data, result)
        if args.exports:
            exports(reader, [(data["run_name"], path.parent)], result)
    elif "published_datasets" in data and "jobs" in data:
        delivery(data, result)
    elif "dataset" in data and ("verified_shards" in data or "total_shards" in data or
                                data.get("phase") in ("packing", "publishing", "published")):
        campaign(reader, path, data, result, receipt, now)
        receipt = None
    elif "exit_code" in data:
        companion = path.with_suffix(".log")
        if companion.is_file():
            result["log_progress"] = progress(log_tail(reader, companion))
        if data["exit_code"] is None:
            reader.notes.append("No exit receipt. A recorded PID does not establish liveness.")
    if args.run:
        require(args.run == result["run"], "Selected run does not match evidence")
    when = timestamp(data)
    if receipt:
        doc = reader.read(receipt)
        terminal = generic(doc, "")
        require(data.get("run_id") and doc.get("run_id") == data["run_id"],
                "Receipt needs matching explicit run_id")
        require(terminal["reported_state"] in TERMINAL, "Expected a terminal receipt")
        started = data.get("started_at", data.get("started"))
        end = timestamp(doc)
        require(end is not None and end <= now + 5 and
                (started is None or (stamp(started) is not None and end >= stamp(started))),
                "Receipt needs a finish time for this attempt")
        result["conflicts"].extend(terminal["conflicts"])
        if result["reported_state"] not in ("unknown", terminal["reported_state"]):
            result["conflicts"].append("Receipt and status disagree")
        result["receipt_state"] = terminal["reported_state"]
        if not result["conflicts"]:
            result["reported_state"] = terminal["reported_state"]
            when = end
    p = result["progress"]
    if p and p["total"] is not None and p["done"] > p["total"]:
        result["conflicts"].append("Progress exceeds total")
    if (path.suffix == ".jsonl" and result["reported_state"] == "completed"
            and p and p["total"] is not None and p["done"] < p["total"] and not receipt):
        result["conflicts"].append("Stream reports completion before reaching the total")
    basis = "timestamp"
    if when is None:
        when = reader.files[primary].st_mtime if primary else None
        basis = "mtime" if primary else "unknown"
    age = now - when if when is not None else None
    if age is None:
        freshness = "unknown"
    elif age < -5:
        freshness = "future"
    else:
        freshness = "stale" if age > args.stale_after else "fresh"
    current = result["reported_state"]
    if freshness == "future":
        result["conflicts"].append("Source clock is ahead")
    if result["conflicts"]:
        current = "conflict"
    elif ((freshness != "fresh" and current not in TERMINAL)
          or (current == "completed" and result.get("stages", {}).get("exports") == "incomplete")):
        current = "unknown"
    result.update(schema_version=1, observed_at=iso(now), evidence_at=iso(when) if when is not None else None,
                  time_basis=basis, age_seconds=round(age, 1) if age is not None else None,
                  freshness=freshness, state=current,
                  notes=reader.notes, sources=reader.sources())
    if path.suffix == ".jsonl":
        samples = [sample(row, fallback) for row in rows[-3:]]
    else:
        point = sample(data, fallback)
        if point and current == "running" and not result.get("blocker"):
            if not prior or point[:2] != prior[-1][:2]:
                prior.append(point)
                del prior[:-3]
        else:
            prior.clear()
        samples = prior
    incomplete = any("unfinished" in note for note in reader.notes)
    if current == "running" and not result.get("blocker") and all(samples) and not incomplete:
        eta, reason = estimate(samples, now, args.stale_after)
    else:
        eta, reason = None, "Need fresh, consistent running progress"
    result.update(eta_seconds=eta, eta_reason=reason)
    return result


def each(args):
    return [argparse.Namespace(**{**vars(args), "target": target}) for target in args.targets]


def reserve(source):
    """Hold one waiter per user and source until exit. Return None if the host cannot check."""
    import errno
    import os

    user = os.getuid() if hasattr(os, "getuid") else "user"
    name = f"run-status-{user}-{hashlib.sha256(str(source).encode()).hexdigest()}"
    handle = None
    try:
        if sys.platform.startswith("linux"):
            import socket
            busy = {errno.EADDRINUSE}
            handle = socket.socket(socket.AF_UNIX)
            handle.bind("\0" + name)
        else:
            # The OS drops the lock on exit. The empty file in the temp directory is harmless.
            import tempfile
            busy = {errno.EAGAIN, errno.EACCES, errno.EDEADLK}
            flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
            handle = os.fdopen(os.open(Path(tempfile.gettempdir()) / name, flags, 0o600), "r+b")
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if handle is not None:
            handle.close()
            if exc.errno in busy:
                raise ValueError(f"Found an existing watcher of {source}. Reuse its result, "
                                 "or check once without --wait.") from exc
        return None
    return handle


@contextmanager
def single_wait(args):
    """Reserve every selected source without touching run files. Yield whether all were checked."""
    held = {}
    args.reserved = each(args) if args.wait else None
    try:
        for one in args.reserved or []:
            try:
                source = select(one)[1]
            except ERRORS:
                if len(args.targets) == 1:
                    raise
                one.source = ()  # Never watch a source that appears later without a reservation.
                continue  # The first read reports this target beside its valid siblings.
            if source not in held:
                held[source] = reserve(source)
        yield None not in held.values()
    finally:
        args.reserved = None
        for handle in held.values():
            if handle is not None:
                handle.close()


def explain(exc, target):
    return str(exc) if type(exc) in (ValueError, Changed) else f"Cannot read {target} ({type(exc).__name__})"


def snapshot(args, history, last, deadline, clock, sleep, read):
    """Retry a torn read briefly. Allow a few more seconds once the source has been seen."""
    pauses = [0.1, 0.2] + ([1, 3] if last else [])
    retry = (Changed, json.JSONDecodeError) + ((OSError,) if last else ())
    while True:
        try:
            return read(args, time.time(), history)
        except ERRORS as exc:
            if isinstance(exc, retry) and pauses and not (args.wait and clock() >= deadline):
                pause = pauses.pop(0)
                sleep(min(pause, max(0, deadline - clock())) if args.wait else pause)
                continue
            if not last and len(args.targets) == 1:
                raise
            error = explain(exc, args.target)
            if last:
                p = last.get("progress")
                seen = f", {p['done']} {p['unit']}" if p else ""
                error += f". Last seen {last['state']}{seen} at {last.get('observed_at')}"
            if len(args.targets) == 1:
                raise ValueError(error) from exc
            return dict(target=str(args.target), state="unknown", error=error)


def issues(args, report):
    """Map each problem to a level and description. A count reaches a new level when it doubles."""
    found = {}
    if (report["state"] in {"conflict", "blocked", "paused"}
            or (len(args.targets) > 1 and report["state"] in TERMINAL - {"completed"})):
        found[report["state"]] = 1, report["state"]
    if report.get("blocker"):
        found["blocker-" + report.get("blocker_id", "unknown")] = 1, "blocker"
    if args.until != "change":
        for name in ADVERSE:
            value = (report.get("counts") or {}).get(name)
            if value:
                found[name + "-count"] = int(value).bit_length(), f"{name}={value}"
    place = ((args.project or Path()) / args.target.expanduser()).expanduser().resolve()
    key = digest(f"{place}\n{report.get('run')}\n{report.get('attempt')}")
    return {f"{key}.{name}": value for name, value in found.items()}


def acknowledged(text):
    known = {}
    for item in text.split(","):
        if not re.fullmatch(r"[0-9a-f]{8}\.[\w-]{1,40}\.\d{1,3}", item):
            raise argparse.ArgumentTypeError("Copy the exact seen value from the previous report")
        name, level = item.rsplit(".", 1)
        known[name] = int(level)
    return known


def signature(report, until):
    """What ends a wait. Events and terminal waits leave out counters, metrics and timestamps."""
    keys = {"change": ("run", "state", "phase", "progress", "counts", "stages", "freshness", "blocker"),
            "event": ("run", "phase", "stages", "receipt_state"), "terminal": ("run",)}
    found = {key: report.get(key) for key in keys[until]}
    if until == "event":
        # Use the reported state. Staleness alone is judged by the stall check.
        found.update(state=report.get("reported_state", report["state"]),
                     blocker=bool(report.get("blocker")), conflict=report["state"] == "conflict")
    return found


def activity(report):
    """Evidence of work. Use metrics and file times only for a source without real counters."""
    counts = report.get("counts") or {}
    work = [report.get(k) for k in ("progress", "log_progress")] + [counts]
    if not any(work[:2]) and not counts.keys() - set(ADVERSE):
        work += [report.get("metrics"), [source["mtime"] for source in report.get("sources", [])]]
    return work + [report.get(k) for k in ("run", "reported_state", "phase", "stages")]


def quiet_for(report, limit):
    """Count silence before the wait. Restart the count for a stall that was already visible."""
    times = [stamp(source["mtime"]) for source in report.get("sources", [])]
    age = time.time() - max(times) if times else 0
    return age if 0 < age < limit else 0


def wait_for(args, clock=time.monotonic, sleep=time.sleep, read=observe):
    """One bounded wait. Re-read the selected data, never send a signal to the job."""
    watches = [Watch(one) for one in getattr(args, "reserved", None) or each(args)]
    several = len(watches) > 1
    deadline = clock() + args.wait
    delay = 1.0
    while True:
        for watch in watches:
            watch.report = snapshot(watch.args, watch.history, watch.report, deadline, clock, sleep, read)
        reports = [watch.report for watch in watches]
        result = dict(schema_version=1, runs=reports) if several else reports[0]
        if not args.wait:
            return result
        now = clock()
        left = deadline - now
        for watch in watches:
            watch.judge(now, left)
        reasons = {watch.wake.get("wake") for watch in watches}
        if all(watch.ended for watch in watches):
            reason = "terminal"
            for watch in watches:
                watch.wake = dict(wake=reason, wake_detail=[watch.report["state"]]) if watch.finished else {}
        else:
            reason = next((r for r in ("attention", "changed", "stalled") if r in reasons),
                          "timeout" if left <= 0 else None)
        if reason is None:
            if any(watch.held for watch in watches):
                sleep(min(left, 1.0))
                continue
            # Meet the stall threshold for a quiet target. Moving targets keep the normal backoff.
            due = [watch.moved + args.stale_after - now for watch in watches
                   if args.until != "change" and not watch.ended and now > watch.moved]
            sleep(min(left, max(0.1, min([delay, *due]))))
            delay = min(30.0, delay * 2)
            continue
        for watch in watches:
            if several:
                watch.report.update(watch.wake)
        seen = [f"{name}.{level}" for watch in watches if not watch.held
                for name, level in watch.known.items()]
        extra = {} if several else watches[0].wake
        if seen and reason != "terminal":
            extra = dict(extra, seen=",".join(seen))
        return dict(result, **{**extra, "wake": reason})


class Watch:
    """Compare one target with its own earlier reports, so a wake names its cause."""

    def __init__(self, args):
        self.args = args
        self.known = args.seen
        self.history = []
        self.report = self.found = self.work = self.attempt = None
        self.moved = 0
        self.ended = self.finished = self.conflict = self.held = False
        self.wake = {}

    def judge(self, now, left):
        report, args = self.report, self.args
        self.wake = {}
        if report.get("error"):
            self.known, self.ended = {}, False
            self.wake = dict(wake="attention", wake_detail=["unavailable"])
            return
        conflict = report["state"] == "conflict"
        # Companion files may be mid-update. Confirm a new conflict before using this report.
        self.held = conflict and not self.conflict and left > 0
        self.conflict = conflict
        if self.held:
            self.ended = False
            return
        work = activity(report)
        if work != self.work:
            self.moved = now - (quiet_for(report, args.stale_after) if self.work is None else 0)
            self.work = work
        found = issues(args, report)
        fresh = [text for name, (level, text) in found.items() if level > self.known.get(name, 0)]
        self.known = {name: level for name, (level, _) in found.items()}
        previous, self.found = self.found, signature(report, args.until)
        changed = [f"{k} {value}" if isinstance(value, str) else k for k, value in self.found.items()
                   if previous and previous[k] != value]
        # A start time that first appears, or is missing for a while, does not mean a new attempt.
        attempt, self.attempt = self.attempt, report.get("attempt") or self.attempt
        if attempt and attempt != self.attempt:
            changed.append("new attempt")
        self.finished = report["state"] in TERMINAL and not self.ended
        self.ended = report["state"] in TERMINAL
        quiet = now - self.moved
        if fresh:
            self.wake = dict(wake="attention", wake_detail=fresh)
        elif changed:
            self.wake = dict(wake="changed", wake_detail=changed)
        elif args.until != "change" and not self.ended and quiet >= args.stale_after:
            self.wake = dict(wake="stalled", wake_detail=[f"no progress for {quiet:.0f}s"],
                             quiet_seconds=round(quiet))


def ending(report, prefix):
    detail = ", ".join(report.get("wake_detail", []))
    lines = [f"{prefix} · {report['wake']}" + (f" ({detail})" if detail else "")]
    if report.get("seen"):
        lines.append("Continue past known problems with --seen " + report["seen"])
    return lines


def human(report):
    if "runs" in report:
        blocks = []
        for run in report["runs"]:
            text = f"{run['target']} · unavailable\n{run['error']}" if "error" in run else human(
                {k: v for k, v in run.items() if k != "wake"})
            blocks.append("\n".join([text] + (ending(run, "Ended the wait") if "wake" in run else [])))
        return "\n\n".join(blocks + (["\n".join(ending(report, "Wait ended"))] if "wake" in report else []))
    headline = f"{report['run']} · {report['state']} · {report['phase']}"
    if report["reported_state"] != report["state"]:
        headline += f" (reported {report['reported_state']})"
    lines = [headline]
    for key in ("progress", "log_progress"):
        p = report.get(key)
        if p:
            total = f"/{p['total']}" if p["total"] is not None else ""
            lines.append(("Log " if key == "log_progress" else "") + f"{p['done']}{total} {p['unit']}")
    for group in ("counts", "stages", "metrics", "resources"):
        if report.get(group):
            lines.append(" · ".join(f"{k}={v:.6g}" if isinstance(v, float) else f"{k}={v}"
                                    for k, v in report[group].items()))
    if "selection" in report:
        lines.append("Selected {metric}={value:.6g}".format(**report["selection"]))
    if "selected_checkpoint" in report:
        lines.append("Selected checkpoint " + report["selected_checkpoint"])
    if "receipt_state" in report:
        lines.append("Receipt " + report["receipt_state"])
    if "exit_code" in report:
        lines.append(f"Exit {report['exit_code']}" if report["exit_code"] is not None else "No exit yet")
    if report["eta_seconds"] is not None:
        lines.append(f"Estimated {report['eta_seconds']}s remaining in this phase")
    elif report["state"] == "running":
        lines.append("ETA unavailable. " + report["eta_reason"])
    if report.get("blocker"):
        lines.append(report["blocker"])
    lines.extend(report["conflicts"] + report["notes"])
    lines.append("{freshness} · {evidence_at} ({time_basis}) · checked {observed_at}".format(**report))
    paths = [s["path"] for s in report["sources"]]
    lines.extend(paths[:3])
    if len(paths) > 3:
        lines.append(f"{len(paths) - 3} more sources in --json")
    if report.get("wake"):
        lines.extend(ending(report, "Wait ended"))
    return "\n".join(lines)


def resources(args):
    """Explicit, bounded context only. Neither a shell nor GPU usage implies run state."""
    import subprocess

    hints = {}
    if args.pane:
        try:
            line = subprocess.check_output(
                ["tmux", "-N", "display-message", "-p", "-t", args.pane,
                 "#{pane_dead} #{pane_current_command}"], timeout=2,
                stderr=subprocess.DEVNULL, text=True)
            dead, command = line.strip().split(" ", 1)
            hints["pane"] = "closed" if dead == "1" else label(command)
        except (OSError, ValueError, subprocess.SubprocessError):
            hints["pane"] = "unavailable"
    if args.gpu is not None:
        try:
            line = subprocess.check_output(
                ["nvidia-smi", "-i", str(args.gpu),
                 "--query-gpu=utilization.gpu,memory.used,memory.total",
                 "--format=csv,noheader,nounits"], timeout=2, stderr=subprocess.DEVNULL, text=True)
            use, used, total = map(int, line.split(","))
            hints[f"device_{args.gpu}"] = f"{use}% busy, {used}/{total} MiB (all jobs)"
        except (OSError, ValueError, subprocess.SubprocessError):
            hints["gpu"] = "unavailable"
    return hints


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", type=Path, nargs="+", metavar="TARGET",
                        help="Run directory, JSON, JSONL or training log. Pass several to check them together")
    parser.add_argument("--project", type=Path, help="Root for relative paths and containment")
    parser.add_argument("--run", help="Check this identity, or select this exact sweep member")
    parser.add_argument("--receipt", type=Path, help="Corroborate with one matching receipt")
    parser.add_argument("--exports", action="store_true", help="Check best/last validation/test manifests")
    parser.add_argument("--stale-after", type=int, default=900, metavar="SECONDS")
    parser.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="Wait at most this long")
    parser.add_argument("--until", choices=("change", "event", "terminal"), default="change",
                        help="Any counter change, a meaningful event, or the end of every target")
    parser.add_argument("--seen", type=acknowledged, default={}, metavar="VALUE",
                        help="Continue past the problems named by the last report's seen value")
    parser.add_argument("--pane", help="Optional tmux session:window.pane or %%ID to check once")
    parser.add_argument("--gpu", type=int, help="Optional NVIDIA device index to check once")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    args.targets = list(dict.fromkeys(args.targets))
    args.target = args.targets[0]
    if len(args.targets) > 16:
        parser.error("Select at most 16 targets")
    if len(args.targets) > 1 and (args.run or args.receipt or args.pane or args.gpu is not None):
        parser.error("--run, --receipt, --pane and --gpu need a single target")
    if args.wait < 0 or args.wait > 86400 or args.stale_after <= 0:
        parser.error("Use a positive stale threshold and a wait from 0 to 86400 seconds")
    if args.until != "change" and not args.wait:
        parser.error(f"--until {args.until} requires --wait SECONDS")
    if args.seen and not args.wait:
        parser.error("--seen requires --wait SECONDS")
    if args.pane and not re.fullmatch(r"%\d+|[\w-]+:\d+\.\d+", args.pane):
        parser.error("Select one tmux pane by session:window.pane or %ID")
    if args.gpu is not None and args.gpu < 0:
        parser.error("Select a non-negative device index")
    return args


def main(argv=None):
    args = parse(argv)
    try:
        with single_wait(args) as checked:
            report = wait_for(args)
        runs = report.get("runs", [report])
        if not checked:
            for run in runs:
                run.setdefault("notes", []).append("Could not check for other watchers on this host")
        if args.gpu is not None or args.pane:
            report["resources"] = resources(args)
        print(json.dumps(report, allow_nan=False, sort_keys=True) if args.json else human(report))
        if any("error" in run for run in runs):
            return 2
        return 1 if report.get("wake") == "timeout" else 0
    except KeyboardInterrupt:
        return 130
    except ERRORS as exc:
        error = explain(exc, args.target)
        print(json.dumps(dict(schema_version=1, state="unknown", error=error)) if args.json
              else f"Status unavailable. {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
