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
                proc = self.cli(self.run, "--json", script=script)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(proc.stdout)["state"], "running")


if __name__ == "__main__":
    unittest.main()
