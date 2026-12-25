"""Use disposable files and fake clocks. No tracker, GPU or tmux session required."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "run-status/scripts/run_status.py"
spec = importlib.util.spec_from_file_location("run_status", SCRIPT)
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)


class Status(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="status fixture ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = self.root / "run"
        self.run.mkdir()
        self.now = time.time()
        self.data = dict(run_id="example", status="running", phase="train",
                         updated_at=self.now - 2, step=40, total_steps=100)

    def write(self, path, data):
        path = self.run / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return path

    def read(self, target=".", *args):
        return rs.observe(rs.parse([str(self.run / target), *args]), self.now, [])

    def cli(self, *args, script=SCRIPT):
        return subprocess.run([sys.executable, "-B", str(script), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, timeout=10)

    def test_one_shot_and_staleness(self):
        path = self.write("status.json", self.data)
        before = (path.read_bytes(), path.stat().st_mtime_ns)
        result = self.read()
        self.assertEqual(result["state"], "running")
        self.assertEqual(result["progress"], dict(done=40, total=100, unit="steps"))
        self.assertIsNone(result["eta_seconds"])
        self.assertEqual(self.read(".", "--stale-after", "1")["state"], "unknown")
        self.assertEqual(json.loads(self.cli(self.run, "--json").stdout)["run"], "example")
        self.assertIn("40/100 steps", self.cli(self.run).stdout)
        self.assertEqual(before, (path.read_bytes(), path.stat().st_mtime_ns))
        self.assertEqual(list(self.run.iterdir()), [path])
        self.assertEqual(self.cli(self.run, "--run", "other").returncode, 2)
        self.write("status.json", dict(self.data, state="failed"))
        self.assertEqual(self.read()["state"], "conflict")
        self.write("status.json", dict(self.data, updated_at=self.now + 60))
        self.assertEqual(self.read()["state"], "conflict")
        self.write("status.json", dict(self.data, status="completed", updated_at=1))
        self.assertEqual(self.read()["state"], "completed")
        self.assertEqual(self.read()["freshness"], "stale")

    def test_eta_resets_and_partial_line(self):
        rows = [dict(self.data, step=i * 10, updated_at=self.now - 40 + 10 * i)
                for i in (1, 2, 3)]

        def stream(items, partial=b""):
            self.write("progress.jsonl", b"".join(json.dumps(row).encode() + b"\n"
                                                 for row in items) + partial)
            return self.read()
        self.assertEqual(stream(rows)["eta_seconds"], 60)
        for change in ({"step": 1}, {"step": 20}, {"phase": "eval"}, {"total_steps": 101},
                       {"run_id": "b"}, {"unit": "files"}, {"started_at": 1},
                       {"updated_at": self.now - 80}, {"status": "failed"}):
            self.assertIsNone(stream(rows[:-1] + [dict(rows[-1], **change)])["eta_seconds"])
        partial = stream(rows, b'{"step":')
        self.assertEqual(partial["progress"]["done"], 30)
        self.assertTrue(partial["notes"])
        self.assertIsNone(partial["eta_seconds"])
        self.assertIsNone(stream(rows[:2])["eta_seconds"])
        self.assertEqual(stream(rows[:1] * 160 + rows)["eta_seconds"], 60)

    def test_invalid_or_ambiguous_evidence(self):
        for value in [b'{', b'{"metric":"x","step":NaN}', b'{"step": 1,"step":2}', [],
                      {"some": "document"}, {"step": -2}, b"x" * (rs.MAX_JSON + 1)]:
            self.write("status.json", value)
            proc = self.cli(self.run, "--json")
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(json.loads(proc.stderr)["state"], "unknown")
        self.write("progress.json", self.data)
        self.assertIn("unique", self.cli(self.run).stderr)
        self.assertEqual(self.cli(self.root / "missing").returncode, 2)
        self.assertEqual(self.cli(self.run, "--project", self.root / "other").returncode, 2)

    @unittest.skipIf(os.name == "nt", "Requires symlinks and FIFOs")
    def test_path_escape_special_files_and_replacement(self):
        secret = self.write(self.root / "elsewhere", self.data)
        path = self.run / "status.json"
        path.symlink_to(secret)
        self.assertEqual(self.cli(self.run).returncode, 2)
        path.unlink()
        os.mkfifo(path)
        self.assertEqual(self.cli(path).returncode, 2)
        path.unlink()
        self.write(path, self.data)
        reader = rs.Reader(self.run)
        reader.read(path)
        secret.replace(path)
        with self.assertRaisesRegex(ValueError, "changed"):
            reader.sources()

    def test_launcher_and_receipt_conflicts(self):
        launch = dict(project=str(self.run), command=["do not print me"], pid=1,
                      started_at=self.now - 2, finished_at=None, exit_code=None)
        self.write("attempt.log", b"secret text\nEpoch 2/25 loss=2.0\n")
        for code, expected in [(None, "unknown"), (130, "interrupted"), (0, "completed"), (1, "failed")]:
            self.write("attempt.json", dict(launch, exit_code=code,
                                            finished_at=self.now if code is not None else None))
            result = self.read("attempt.json")
            self.assertEqual(result["state"], expected)
            self.assertEqual(result["log_progress"]["done"], 2)
            self.assertNotIn("secret text", json.dumps(result))
            self.assertNotIn("do not print", json.dumps(result))
        self.write("status.json", self.data)
        self.write("receipt.json", dict(run_id="other", status="complete"))
        with self.assertRaises(ValueError):
            self.read(".", "--receipt", "receipt.json")
        self.write("receipt.json", dict(run_id="example", status="failed", finished_at=self.now))
        result = self.read(".", "--receipt", "receipt.json")
        self.assertEqual(result["state"], "conflict")
        self.assertEqual(result["receipt_state"], "failed")
        self.assertIsNone(result["eta_seconds"])

    def test_publication_is_independent_of_packing_and_cleanup(self):
        source = dict(dataset="clips", phase="packing", total_shards=2,
                      verified_shards=2, started=self.now - 8, updated=self.now)
        self.write("status.json", source)
        self.assertEqual(self.read()["stages"],
                         dict(packing="verified", publication="unknown", cleanup="unknown"))
        self.write("status.json", dict(source, phase="published"))
        self.assertNotEqual(self.read()["state"], "completed")
        receipt = dict(dataset="clips", status="complete", verified_at=self.now - 1,
                       manifest_sha256="one", shards=[dict(dataset="clips")] * 2)
        self.write("clips/run.json", dict(dataset="clips", manifest_sha256="one"))
        path = "clips/publication/receipt.json"
        self.write(path, receipt)
        result = self.read()
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["stages"]["publication"], "completed")
        self.assertEqual(result["stages"]["cleanup"], "unknown")
        for fields in [dict(shards=[]), dict(dataset="other"), dict(verified_at=self.now - 13),
                       dict(manifest_sha256="old"),
                       dict(shards=[dict(dataset="clips", blob_path="same")] * 2)]:
            self.write(path, dict(receipt, **fields))
            self.assertEqual(self.read()["state"], "conflict")

    def test_delivery_and_cache_progress(self):
        self.write("status.json", dict(jobs=[], published_datasets=["x"], staged_datasets=["a"],
                   inference=dict(phase="inferred", sources_complete=3, sources_total=4),
                   cleanup=dict(complete_jobs=4, pending_jobs=1), errors=["private failure"]))
        result = self.read()
        self.assertEqual(result["counts"]["published_datasets"], 1)
        self.assertEqual(result["counts"]["cleanup_pending_jobs"], 1)
        self.assertEqual(result["progress"]["done"], 3)
        self.assertNotIn("private failure", json.dumps(result))
        self.write("status.json", dict(completed=[{}, {}], total=2))
        self.assertEqual(self.read()["state"], "unknown")

    def test_sweep_training_and_export_sidecars(self):
        folder = Path("artifacts/sweeps/demo/member/final")
        self.write("experiments/demo/sweep_tracking.json",
                   dict(total_runs=1, sweep_id="batch", runs={
                       "0": dict(status="completed", tracking_run_name="member",
                                 artifact_dir="/do/not/follow")}))
        self.write(folder / "run_info.json", dict(status="completed", run_name="member",
                   sweep_name="demo", current_iteration=70, total_iterations=100))
        summary = dict(run_name="member", sweep_name="demo", status="completed",
                       selection_metric="validation/top1", selection_value=0.9)
        self.write(folder / "metrics/summary.json", summary)
        for checkpoint in ("best", "last"):
            for split in ("validation", "test"):
                csv = self.write(folder / "evaluation" / checkpoint / (split + "_scores.csv.gz"),
                                 b"This score payload should never be read.")
                info = csv.stat()
                self.write(str(csv) + ".json", dict(
                    complete=True, schema_version=1, sampling="all", run="member",
                    checkpoint="best.pth" if checkpoint == "best" else "latest.pth",
                    split=split, csv_bytes=info.st_size, score_kind="genuine_probability",
                    csv_mtime_ns=info.st_mtime_ns, rows=123))
        options = ("experiments/demo", "--project", str(self.run), "--exports")
        self.assertEqual(self.read(*options)["counts"]["verified_exports"], 4)
        result = self.read(*options, "--run", "member")
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["selection"]["value"], 0.9)
        self.assertEqual(result["progress"]["unit"], "iterations")
        self.assertEqual(self.read(folder.parent)["run"], "member")
        csv.write_bytes(b"changed")
        self.assertEqual(self.read(*options)["state"], "conflict")
        csv.unlink()
        self.assertEqual(self.read(*options)["counts"]["missing_exports"], 1)
        self.assertEqual(self.read(*options)["state"], "unknown")
        self.write(folder / "metrics/summary.json", dict(summary, status="failed"))
        self.assertEqual(self.read(folder)["state"], "conflict")

    def test_log_and_series_are_observations_only(self):
        self.write("final/logs/train.log", b"old\n" * rs.TAIL + b"Iteration 183/500\n")
        result = self.read()
        self.assertEqual(result["progress"]["done"], 183)
        self.assertEqual(result["state"], "unknown")
        self.assertTrue(result["notes"])
        self.write("loss.jsonl", dict(metric="train/loss", step=200, epoch=2, value=0.1))
        metric = self.read("loss.jsonl")
        self.assertEqual(metric["metrics"], {"train/loss": 0.1})
        self.assertEqual(metric["progress"]["unit"], "steps")

    def test_wait_backoff_timeout_and_terminal(self):
        args = rs.parse([str(self.run), "--wait", "70"])
        def simulate(change, terminal=False):
            sleeps = []

            def observe(args, now, history):
                return dict(run="item", phase="train", state="completed" if terminal else "running",
                            progress={"done": len(sleeps) if change else 0}, age_seconds=len(sleeps))

            result = rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleeps.append, read=observe)
            return result["wake"], sleeps

        self.assertEqual(simulate(True), ("changed", [1]))
        self.assertEqual(simulate(False), ("timeout", [1, 2, 4, 8, 16, 30, 9]))
        args.until = "terminal"
        self.assertEqual(simulate(True, True), ("terminal", []))
        self.assertEqual(simulate(True)[0], "timeout")

    def watch(self, frame, *options, targets=("run",)):
        """Wait on simulated reports. frame(seconds, target name) returns the fields to report."""
        args = rs.parse([*(str(self.root / name) for name in targets), *map(str, options)])
        sleeps, reads = [], []

        def observe(one, now, history):
            reads.append(one.target.name)
            base = dict(run=one.target.name, state="running", phase="train", age_seconds=sum(sleeps))
            return dict(base, **frame(sum(sleeps), one.target.name))
        result = rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleeps.append, read=observe)
        return result, sum(sleeps), len(reads)

    def test_routine_progress_keeps_backing_off(self):
        def busy(t, _):
            return dict(progress=dict(done=int(t), total=9999, unit="steps"), metrics=dict(loss=t),
                        counts=dict(completed=int(t), failed=0))
        # 1, 2, 4, 8 and 16 seconds, then every 30 seconds until the bound.
        for until in ("event", "terminal"):
            result, waited, reads = self.watch(busy, "--wait", 3600, "--until", until)
            self.assertEqual((result["wake"], waited, reads), ("timeout", 3600, 125))
        self.assertEqual(self.watch(busy, "--wait", 3600)[1:], (1, 2))
        self.assertEqual(self.watch(busy)[1:], (0, 1))

    def test_event_wait_reports_what_matters(self):
        cases = [(dict(phase="eval"), "changed"), (dict(run="other"), "changed"),
                 (dict(stages=dict(publication="completed")), "changed"),
                 (dict(counts=dict(failed=1)), "attention"), (dict(blocker="Error"), "attention"),
                 (dict(state="paused"), "attention"), (dict(state="failed"), "terminal"),
                 (dict(state="completed"), "terminal")]
        for change, wake in cases:
            with self.subTest(change):
                result, waited, reads = self.watch(lambda t, _: change if t > 100 else {},
                                                   "--wait", 900, "--until", "event")
                self.assertEqual((result["wake"], waited, reads), (wake, 121, 9))
        # Freshness alone is not an event while evidence still moves.
        def aging(t, _):
            return dict(progress=dict(done=int(t)), reported_state="running",
                        state="running" if t < 100 else "unknown", freshness="fresh" if t < 100 else "stale")
        self.assertEqual(self.watch(aging, "--wait", 900, "--until", "event")[0]["wake"], "timeout")

    def test_existing_problems_surface_until_acknowledged(self):
        def failing(count, **fields):
            return lambda t, _: dict(counts=dict(failed=count(t)), progress=dict(done=int(t)), **fields)
        blocked = dict(blocker="Old error", blocker_id="aaaaaaaa")
        for until in ("event", "terminal"):
            options = ("--wait", 120, "--until", until)
            for fields, count in ((blocked, 0), ({}, 1), (dict(state="paused"), 0)):
                with self.subTest(until=until, fields=fields):
                    frame = failing(lambda _, count=count: count, **fields)
                    result, waited, reads = self.watch(frame, *options)
                    self.assertEqual((result["wake"], waited, reads), ("attention", 0, 1))
                    # The same problem then allows a full wait with normal backoff.
                    again = self.watch(frame, *options, "--seen", result["seen"])
                    self.assertEqual((again[0]["wake"], again[1:]), ("timeout", (120, 9)))
            # More failures wake again at each doubling, including between two waits.
            seen = self.watch(failing(lambda _: 1), *options)[0]["seen"]
            self.assertEqual(self.watch(failing(lambda _: 2), *options, "--seen", seen)[1], 0)
            result, waited, _ = self.watch(failing(lambda t: 1 if t < 50 else 9), *options, "--seen", seen)
            self.assertEqual((result["wake"], waited, result["wake_detail"]), ("attention", 61, ["failed=9"]))
            # A different blocker, another run and a blocker that returns are new.
            seen = self.watch(failing(lambda _: 0, **blocked), *options)[0]["seen"]
            for fields in (dict(blocked, blocker_id="bbbbbbbb"), dict(blocked, run="next")):
                self.assertEqual(self.watch(failing(lambda _: 0, **fields), *options, "--seen", seen)[1], 0)
            result, waited, _ = self.watch(lambda t, _: {} if t == 3 else blocked, "--wait", 120,
                                           "--until", "terminal", "--seen", seen)
            self.assertEqual((result["wake"], waited), ("attention", 7))
        self.assertEqual(self.cli("x", "--wait", 1, "--seen", "bad").returncode, 2)

    def test_blocker_identity_hides_text_and_ignores_numbers(self):
        def blocker(**fields):
            self.write("status.json", dict(self.data, **fields))
            report = self.read()
            self.assertNotIn("disk", json.dumps(report))
            return report["blocker_id"]
        first = blocker(error="disk full, retry 3 at 12:01 job a1b2")
        self.assertEqual(first, blocker(error="disk full, retry 14 at 13:59 job c3d4"))
        self.assertNotEqual(first, blocker(error="disk missing"))

        def delivery(*errors):
            return blocker(jobs=[], published_datasets=[], errors=list(errors))
        self.assertEqual(delivery("disk 1"), delivery("disk 2", "disk 3"))
        self.assertNotEqual(delivery("disk 1"), delivery("disk 1", "network"))

    def test_wake_names_the_target_that_caused_it(self):
        def marks(frame, *options, until="event"):
            result, *_ = self.watch(frame, "--wait", 900, "--until", until, *options, targets=("a", "b"))
            return result, {run["run"]: (run["wake"], run["wake_detail"]) for run in result["runs"] if "wake" in run}

        def stalled(t, name):
            return dict(progress=dict(done=5 if name == "b" else int(t)))
        result, found = marks(stalled, "--stale-after", 60)
        self.assertEqual((result["wake"], found), ("stalled", {"b": ("stalled", ["no progress for 60s"])}))
        self.assertEqual(result["runs"][1]["quiet_seconds"], 60)

        def mixed(t, name):
            return dict(blocker="Old") if name == "a" else dict(phase="eval" if t > 5 else "train")
        first, found = marks(mixed)
        self.assertEqual(found, {"a": ("attention", ["blocker"])})
        # A new event is not blamed on the job that was already blocked.
        result, found = marks(mixed, "--seen", first["seen"])
        self.assertEqual((result["wake"], found), ("changed", {"b": ("changed", ["phase eval"])}))
        self.assertEqual(result["seen"], first["seen"])
        _, found = marks(lambda t, name: dict(counts=dict(failed=int(name == "b" and t > 5))), until="terminal")
        self.assertEqual(found, {"b": ("attention", ["failed=1"])})
        # One finished member is an event, but only the last one ends a terminal wait.
        def finish(t, name):
            return dict(state="completed" if name == "a" and t > 1 or t > 9 else "running")
        result, found = marks(finish)
        self.assertEqual((result["wake"], found), ("changed", {"a": ("changed", ["state completed"])}))
        result, found = marks(finish, until="terminal")
        self.assertEqual((result["wake"], found), ("terminal", {"b": ("terminal", ["completed"])}))

    def test_wake_cause_in_human_output(self):
        self.write("a.json", dict(self.data, run_id="a"))
        self.write("b.json", dict(self.data, run_id="b", error="private text"))
        proc = self.cli("run/a.json", "run/b.json", "--wait", 5, "--until", "event")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        first, rest = proc.stdout.split("\n\n", 1)
        self.assertNotIn("Ended the wait", first)
        self.assertIn("Ended the wait · attention (blocker)", rest)
        self.assertIn("--seen ", rest)
        self.assertNotIn("private text", proc.stdout)
        # The token from one agent's relative path works with an absolute path.
        seen = rest.rsplit("--seen ", 1)[1].strip()
        self.write("b.json", dict(self.data, run_id="b", status="failed", error="private text"))
        proc = self.cli(self.run / "a.json", self.run / "b.json", "--wait", 5, "--until", "event",
                        "--seen", seen, "--json")
        self.assertEqual(json.loads(proc.stdout)["runs"][1]["wake_detail"], ["failed"])

    def test_stall_ignores_metrics_when_counters_exist(self):
        limits = ("--wait", 600, "--stale-after", 600, "--until", "event")

        def ticking(**fields):
            return lambda t, _: dict(fields, metrics=dict(elapsed=t),
                                     sources=[dict(path="x", mtime=rs.iso(self.now + t))])
        for fields in (dict(progress=dict(done=5)), dict(log_progress=dict(done=5)),
                       dict(counts=dict(pending=4, failed=0))):
            result, waited, _ = self.watch(ticking(**fields), *limits)
            self.assertEqual(result["wake"], "stalled")
            self.assertAlmostEqual(waited, 600, delta=1)  # File times have whole seconds.
        for fields in ({}, dict(counts=dict(failed=0))):
            self.assertEqual(self.watch(ticking(**fields), *limits)[0]["wake"], "timeout")

    def test_stall_ignores_heartbeats_and_counts_prior_silence(self):
        limits = ("--wait", 86400, "--stale-after", 600)
        frozen = dict(progress=dict(done=5, total=9, unit="shards"))
        for until in ("event", "terminal"):
            result, waited, reads = self.watch(lambda t, _: frozen, *limits, "--until", until)
            self.assertEqual((result["wake"], waited, reads), ("stalled", 600, 25))
        moving = self.watch(lambda t, _: dict(progress=dict(done=min(int(t), 1000))),
                            *limits, "--until", "terminal")
        self.assertEqual((moving[0]["wake"], moving[1]), ("stalled", 1621))

        def silent(age):
            sources = [dict(path="x", mtime=rs.iso(self.now - age))]
            return self.watch(lambda t, _: dict(frozen, sources=sources), *limits, "--until", "event")
        self.assertTrue(80 < silent(500)[1] < 101)
        # A stall that was visible at the start gets a full interval, so a repeated wait cannot spin.
        self.assertEqual(silent(5000)[1], 600)
        # Without counters, a changing log or status file counts as activity.
        growing = self.watch(lambda t, _: dict(sources=[dict(path="x", mtime=rs.iso(self.now + t))]),
                             "--wait", 3600, "--stale-after", 600, "--until", "terminal")
        self.assertEqual(growing[0]["wake"], "timeout")

    def test_brief_conflict_is_confirmed(self):
        def frame(until):
            return lambda t, _: dict(state="conflict" if 31 <= t < until else "running")
        options = ("--wait", 100, "--until", "terminal")
        self.assertEqual(self.watch(frame(32), *options)[0]["wake"], "timeout")
        result, waited, _ = self.watch(frame(99), *options)
        self.assertEqual((result["wake"], waited), ("attention", 32))

        # Confirming one target's first read must not hide what happens to another meanwhile.
        def settling(t, name):
            if name == "a":
                return dict(state="conflict" if t < 1 else "running")
            return dict(phase="train" if t < 1 else "eval")
        result, waited, _ = self.watch(settling, "--wait", 100, "--until", "event", targets=("a", "b"))
        self.assertEqual((result["wake"], waited), ("changed", 1))
        self.assertEqual([run.get("wake") for run in result["runs"]], [None, "changed"])

        # A finished target that turns bad must not count as finished when the last one ends.
        for bad in (dict(state="conflict"), dict(error="gone")):
            def reopened(t, name, bad=bad):
                return (bad if name == "a" else dict(state="completed")) if t > 5 else dict(
                    state="completed" if name == "a" else "running")
            result, *_ = self.watch(reopened, "--wait", 100, "--until", "terminal", targets=("a", "b"))
            self.assertEqual((result["wake"], result["runs"][0]["wake"]), ("attention", "attention"))

    def test_several_targets_share_one_wait(self):
        names, options = ("a", "b"), ("--wait", 900, "--until", "terminal")

        def finish(**ends):
            return lambda t, name: dict(state=ends[name][1] if t >= ends[name][0] else "running",
                                        progress=dict(done=int(t)))
        result, waited, reads = self.watch(finish(a=(3, "completed"), b=(60, "completed")),
                                           *options, targets=names)
        self.assertEqual((result["wake"], waited, reads), ("terminal", 61, 14))
        self.assertEqual([run["state"] for run in result["runs"]], ["completed"] * 2)
        result, waited, _ = self.watch(finish(a=(7, "failed"), b=(60, "completed")), *options, targets=names)
        self.assertEqual((result["wake"], waited), ("attention", 7))
        # A member that already failed is visible at once. The wait can then continue for the other.
        for until in ("event", "terminal"):
            half = (finish(a=(0, "failed"), b=(60, "completed")), "--wait", 900, "--until", until)
            result, waited, _ = self.watch(*half, targets=names)
            self.assertEqual((result["wake"], waited, result["runs"][0]["wake_detail"]),
                             ("attention", 0, ["failed"]))
            result, waited, _ = self.watch(*half, "--seen", result["seen"], targets=names)
            self.assertEqual((result["wake"], waited), ("terminal", 61))
        result, waited, _ = self.watch(lambda t, name: dict(state="completed" if name == "a" else "running"),
                                       *options, "--stale-after", 60, targets=names)
        self.assertEqual((result["wake"], waited), ("stalled", 60))

    def test_several_targets_on_the_command_line(self):
        good, other = self.write("good.json", self.data), self.write("b.json", dict(self.data, run_id="b"))
        proc = self.cli(good, other, good, "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([run["run"] for run in json.loads(proc.stdout)["runs"]], ["example", "b"])
        proc = self.cli(good, self.run / "missing.json", "--json")
        self.assertEqual(proc.returncode, 2)
        first, second = json.loads(proc.stdout)["runs"]
        self.assertEqual((first["state"], second["state"]), ("running", "unknown"))
        self.assertIn("missing.json", second["error"])
        self.assertIn("unavailable", self.cli(good, self.run / "missing.json").stdout)
        for options in (("--run", "example"), ("--receipt", "x"), ("--gpu", 0), ("--pane", "%1")):
            self.assertIn("single target", self.cli(good, other, *options).stderr)
        self.assertEqual(self.cli(good, "--until", "event").returncode, 2)

    def test_disappearing_evidence_ends_the_wait(self):
        path = self.write("status.json", self.data)
        saved = path.read_bytes()

        def wait(returns_after, *targets):
            args = rs.parse([*map(str, targets or [path]), "--wait", "600", "--until", "terminal"])
            sleeps = []
            path.write_bytes(saved)

            def sleep(seconds):
                sleeps.append(seconds)
                if len(sleeps) == 2:
                    path.unlink()
                elif len(sleeps) == returns_after:
                    path.write_text(json.dumps(dict(self.data, status="completed")))
            return rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleep), sleeps
        # A missing file can be a replacement in progress.
        report, sleeps = wait(4)
        self.assertEqual((report["wake"], sleeps), ("terminal", [1, 2, 0.1, 0.2]))
        with self.assertRaisesRegex(ValueError, "Last seen running, 40 steps"):
            wait(None)
        # A directory keeps its first source, even when another candidate appears meanwhile.
        self.assertEqual(wait(4, self.run)[0]["wake"], "terminal")
        self.write("logs/train.log", b"Step 99/100\n")
        self.assertEqual(wait(4, self.run)[0]["run"], "example")
        with self.assertRaisesRegex(ValueError, "Last seen running, 40 steps"):
            wait(None, self.run)
        report, _ = wait(None, path, self.write("other.json", self.data))
        self.assertEqual(report["wake"], "attention")
        self.assertIn("Last seen running", report["runs"][0]["error"])
        self.assertEqual(report["runs"][1]["state"], "running")
        self.assertNotIn("wake", report["runs"][1])

    def test_wait_stays_on_the_reserved_source(self):
        path = self.write("status.json", self.data)
        other = self.write(self.root / "other.json", dict(self.data, run_id="other"))
        done = dict(self.data, run_id="unrelated", status="completed")

        def swap():
            path.unlink()
            self.write("progress.json", done)
        args = rs.parse([str(self.run), "--wait", "5", "--until", "terminal"])
        with rs.single_wait(args):
            swap()
            with self.assertRaises(FileNotFoundError):
                rs.wait_for(args, sleep=self.fail)
        # Without a wait, each check still selects the current source.
        args = rs.parse([str(self.run)])
        with rs.single_wait(args):
            self.assertEqual(rs.wait_for(args)["run"], "unrelated")

        # Several targets report the loss beside the valid sibling.
        (self.run / "progress.json").unlink()
        self.write("status.json", self.data)
        args = rs.parse([str(self.run), str(other), "--wait", "5", "--until", "terminal"])
        with rs.single_wait(args):
            swap()
            report = rs.wait_for(args, sleep=self.fail)
        self.assertEqual([run["state"] for run in report["runs"]], ["unknown", "running"])
        # A source that appears after the reservation has no reservation of its own.
        (self.run / "progress.json").unlink()
        args = rs.parse([str(self.run), str(other), "--wait", "5", "--until", "terminal"])
        with rs.single_wait(args):
            self.write("progress.json", done)
            report = rs.wait_for(args, sleep=self.fail)
        self.assertIn("source changed", report["runs"][0]["error"])

    @unittest.skipIf(os.name == "nt", "Requires symlinks")
    def test_wait_rejects_a_retargeted_link(self):
        self.write("a/status.json", self.data)
        self.write("b/status.json", dict(self.data, status="completed"))
        link = self.run / "latest"
        for target in (link, link / "status.json"):
            for options in ((), ("--project", str(self.run))):
                with self.subTest(target=target.name, options=options):
                    link.symlink_to(self.run / "a")
                    args = rs.parse([str(target), *options, "--wait", "5", "--until", "terminal"])
                    with rs.single_wait(args):
                        link.unlink()
                        link.symlink_to(self.run / "b")
                        with self.assertRaisesRegex(ValueError, "source changed"):
                            rs.wait_for(args, sleep=self.fail)
                    link.unlink()

    def test_acknowledgement_covers_one_attempt(self):
        path = self.run / "status.json"

        def wait(changes, *options):
            """Write each set of fields at its time while waiting."""
            args = rs.parse([str(path), "--wait", "60", "--until", "terminal", *options])
            sleeps, pending = [], dict(changes)

            def sleep(seconds):
                sleeps.append(seconds)
                for when in [t for t in pending if t <= sum(sleeps)]:
                    self.write(path, dict(self.data, **pending.pop(when)))
            self.write(path, dict(self.data, **pending.pop(0)))
            report = rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleep)
            return report, sum(sleeps)
        old = dict(failed=1, started_at=self.now - 90)
        new = dict(failed=1, started_at=self.now - 5)
        seen = wait({0: old})[0]["seen"]
        self.assertEqual(wait({0: old}, "--seen", seen)[0]["wake"], "timeout")
        # The same start time in another format is the same attempt.
        same = dict(old, started_at=rs.datetime.fromtimestamp(old["started_at"], rs.timezone.utc).isoformat())
        self.assertEqual(wait({0: same}, "--seen", seen)[0]["wake"], "timeout")
        report, waited = wait({0: new}, "--seen", seen)
        self.assertEqual((report["wake"], waited, report["wake_detail"]), ("attention", 0, ["failed=1"]))
        report, waited = wait({0: old, 3: new}, "--seen", seen)
        self.assertEqual((report["wake"], waited, report["wake_detail"]), ("attention", 3, ["failed=1"]))
        # A healthy new attempt also ends the wait, even if its start time was briefly missing.
        for changes in ({0: dict(started_at=1), 3: dict(started_at=2)},
                        {0: dict(started_at=1), 1: {}, 3: dict(started_at=2)}):
            report, waited = wait(changes)
            self.assertEqual((report["wake"], waited, report["wake_detail"]), ("changed", 3, ["new attempt"]))
        self.assertEqual(wait({0: {}, 3: dict(started_at=2)})[0]["wake"], "timeout")
        self.assertEqual(wait({0: dict(started_at="private")})[0]["attempt"], None)

    def test_invalid_selection_keeps_sibling_reports(self):
        good = self.write("status.json", self.data)
        (self.root / "blank").mkdir()
        self.write(self.root / "two/status.json", self.data)
        self.write(self.root / "two/progress.json", self.data)
        for bad in ("blank", "two", "missing.json"):
            with self.subTest(bad):
                proc = self.cli(good, self.root / bad, "--wait", 5, "--until", "event", "--json")
                self.assertEqual(proc.returncode, 2)
                report = json.loads(proc.stdout)
                self.assertEqual([run["state"] for run in report["runs"]], ["running", "unknown"])
                self.assertEqual((report["wake"], report["runs"][1]["wake"]), ("attention", "attention"))
                self.assertEqual(self.cli(self.root / bad, "--wait", 5).returncode, 2)
        outside = self.cli(good, self.root / "two/status.json", "--project", self.run, "--wait", 5, "--json")
        self.assertIn("escapes", json.loads(outside.stdout)["runs"][1]["error"])

    def test_one_watcher_across_processes(self):
        path = self.write("status.json", self.data)
        other = self.write("other.json", self.data)
        holder = rs.parse([str(self.run / "status.json"), "--wait", "10"])
        with rs.single_wait(holder) as checked:
            self.assertTrue(checked)
            proc = self.cli(other, path, "--wait", 1)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("status.json. Reuse its result", proc.stderr)
            self.assertEqual(self.cli(path).returncode, 0)
        self.write("status.json", dict(self.data, status="completed"))
        self.assertEqual(self.cli(path, "--wait", 1).returncode, 0)
        self.assertEqual(set(self.run.iterdir()), {path, other})

    @unittest.skipIf(os.name == "nt", "Simulates another POSIX host")
    def test_temp_lock_and_unavailable_reservation(self):
        path = self.write("status.json", dict(self.data, status="completed"))
        args = rs.parse([str(path), "--wait", "10"])
        with patch.object(rs.sys, "platform", "darwin"), \
                patch("tempfile.gettempdir", return_value=str(self.root)):
            with rs.single_wait(args) as checked:
                self.assertTrue(checked)
                with self.assertRaisesRegex(ValueError, "existing watcher"):
                    rs.reserve(path)
            rs.reserve(path).close()
        # A sandbox that forbids the reservation must not push the agent back to manual polling.
        with patch.object(rs.sys, "platform", "darwin"), \
                patch("tempfile.gettempdir", return_value=str(self.root / "missing")), \
                patch("builtins.print") as output:
            self.assertEqual(rs.main([str(path), "--wait", "10"]), 0)
        self.assertIn("Could not check for other watchers", output.call_args.args[0])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux abstract socket")
    def test_one_watcher_with_no_lock_files(self):
        path = self.write("status.json", self.data)
        args = rs.parse([str(self.run), "--wait", "10"])
        with rs.single_wait(args):
            with self.assertRaisesRegex(ValueError, "existing watcher"):
                with rs.single_wait(rs.parse([str(path), "--wait", "3"])):
                    self.fail("second waiter acquired reservation")
            self.read()
        with rs.single_wait(args):
            self.assertEqual(list(self.run.iterdir()), [path])

    def test_optional_hardware_hints(self):
        args = rs.parse([str(self.run), "--pane", "demo:1.0", "--gpu", "2"])
        with patch("subprocess.check_output", side_effect=["0 bash\n", "90, 6000, 16000\n"]) as probe:
            hints = rs.resources(args)
            self.assertEqual(hints["pane"], "bash")
            self.assertIn("all jobs", hints["device_2"])
            self.assertEqual(probe.call_count, 2)
        with patch("subprocess.check_output", side_effect=FileNotFoundError):
            self.assertEqual(rs.resources(args), {"pane": "unavailable", "gpu": "unavailable"})

    def test_campaign_phase_cannot_override_failure_or_unverified_publication(self):
        for status in ("failed", "paused", "blocked"):
            self.write("status.json", dict(dataset="clips", phase="packing", status=status))
            self.assertEqual(self.read()["state"], status)
        record = dict(dataset="clips", phase="published", status="completed")
        self.write("status.json", record)
        self.assertEqual(self.read()["state"], "unknown")
        path = "clips/publication/receipt.json"
        receipt = dict(dataset="clips", status="completed", shards=[dict(dataset="clips")],
                       verified_at=self.now - 3)
        self.write(path, receipt)
        self.assertEqual(self.read()["state"], "conflict")
        for start in (self.now - 1, "bad"):
            self.write("status.json", dict(record, started_at=start))
            self.assertEqual(self.read()["state"], "conflict")
        self.write("status.json", dict(record, started_at=self.now - 6))
        self.assertEqual(self.read()["state"], "completed")
        self.write(path, dict(receipt, verified_at=self.now + 100))
        self.assertEqual(self.read()["state"], "conflict")

    def test_member_never_borrows_shared_file_mtime(self):
        self.write("experiments/demo/sweep_tracking.json",
                   dict(total_runs=2, runs={"0": dict(tracking_run_name="member", status="running"),
                                            "1": dict(tracking_run_name="other", status="running")}))
        options = ("experiments/demo", "--project", str(self.run), "--run", "member")
        result = self.read(*options)
        self.assertEqual((result["state"], result["freshness"]), ("unknown", "unknown"))
        log = self.write("artifacts/sweeps/demo/member/final/logs/train.log", b"Iteration 9/10\n")
        os.utime(log, (self.now, self.now))
        self.assertEqual(self.read(*options)["progress"]["done"], 9)
        self.assertEqual(self.read(*options)["state"], "running")
        self.assertEqual(self.read(*options, "--exports")["stages"]["exports"], "incomplete")
        os.utime(log, (1, 1))
        self.assertEqual(self.read(*options)["state"], "unknown")
        self.assertEqual(self.read(*options)["freshness"], "stale")

    def test_early_stream_completion_needs_corroborating_receipt(self):
        self.write("progress.jsonl", dict(self.data, status="completed", started_at=self.now - 30))
        self.assertEqual(self.read()["state"], "conflict")
        options = (".", "--receipt", "receipt.json")
        for invalid_time in (None, self.now - 60, self.now + 60):
            self.write("receipt.json", dict(run_id="example", exit_code=0, finished_at=invalid_time))
            with self.assertRaises(ValueError):
                self.read(*options)
        self.write("receipt.json", dict(run_id="example", exit_code=0, finished_at=self.now))
        result = self.read(*options)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["age_seconds"], 0)

    def test_snapshot_eta_uses_source_time_and_excludes_stalls(self):
        args = rs.parse([str(self.run)])
        for ages, eta in [((30, 20, 10), 60), ((3, 2, 1), None),
                          ((80, 70, 60), None), ((None, None, None), None)]:
            history = []
            for i, age in enumerate(ages, 1):
                when = self.now - age if age is not None else None
                self.write("status.json", dict(self.data, step=i * 10, updated_at=when))
                result = rs.observe(args, self.now, history)
            self.assertEqual(result["eta_seconds"], eta)

    def test_append_and_wait_retry_are_bounded(self):
        path = self.write("train.log", b"Step 3/10\n")
        reader = rs.Reader(self.run)
        rs.log_tail(reader, path)
        with path.open("ab") as log:
            log.write(b"Step 4/10\n")
        reader.sources()
        self.assertIn("advanced", reader.notes[-1])
        args = rs.parse([str(self.run), "--wait", "10"])
        sleeps = []

        def transient(*_):
            if not sleeps:
                raise rs.Changed("replaced")
            if len(sleeps) == 1:
                raise json.JSONDecodeError("torn", "", 0)
            return dict(run="demo", state="completed")

        report = rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleeps.append, read=transient)
        self.assertEqual(report["wake"], "terminal")
        self.assertEqual(sleeps, [0.1, 0.2])

        def failed(*_):
            raise rs.Changed("persistent")

        sleeps.clear()
        with self.assertRaises(rs.Changed):
            rs.wait_for(args, clock=lambda: sum(sleeps), sleep=sleeps.append, read=failed)
        self.assertEqual(sleeps, [0.1, 0.2])

    def test_incomplete_exports_do_not_invalidate_training(self):
        self.write("run_info.json", dict(run_name="demo", status="completed"))
        report = self.read(".", "--exports")
        self.assertEqual(report["stages"]["exports"], "incomplete")
        self.assertEqual(report["counts"]["missing_exports"], 4)
        self.assertEqual(report["state"], "unknown")
        self.assertEqual(self.read()["state"], "completed")

    def test_installed_on_both_agents(self):
        self.write("status.json", self.data)
        win = os.name == "nt"
        cmd = ["cmd", "/c", str(REPO / "install.bat")] if win else ["bash", str(REPO / "install.sh")]
        for mode in (["copy"] if win else ["copy", "symlink"]):
            env = dict(os.environ, CODEX_HOME=str(self.root / mode / "codex"),
                       CLAUDE_HOME=str(self.root / mode / "claude"))
            subprocess.run([*cmd, "--target", "both", "--skill", "run-status", "--method", mode],
                           cwd=self.root, env=env, check=True, capture_output=True)
            for key in ("CODEX_HOME", "CLAUDE_HOME"):
                script = Path(env[key]) / "skills/run-status/scripts/run_status.py"
                self.assertTrue((script.parents[1] / "references/monitoring.md").is_file())
                proc = self.cli(self.run, "--json", script=script)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(proc.stdout)["state"], "running")


if __name__ == "__main__":
    unittest.main()
