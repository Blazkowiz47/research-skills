"""Consult tests use disposable projects and a private tmux server."""
import contextlib
import datetime as dt
import io
import importlib.util
import json
import shutil
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

SCRIPT = Path(__file__).resolve().parents[1] / "consult/scripts/consult.py"
spec = importlib.util.spec_from_file_location("consult", SCRIPT)
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


LOCK_HELPER = """
import sys
from pathlib import Path
marker = Path(sys.argv[2]) / ".write-lock"
if sys.argv[3] == "lock":
    if marker.exists():
        sys.exit(1)
    marker.mkdir()
    print("test-token")
else:
    assert sys.argv[3:] == ["unlock", "--token", "test-token"]
    marker.rmdir()
"""


@unittest.skipIf(os.name != "posix", "Requires POSIX local state and tmux")
class Registry(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "example project"
        self.project.mkdir()
        for ctx in (patch.object(d, "ROOT", self.project),
                    patch.object(d, "MEM", self.project / "memory"),
                    patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root / "state")}, clear=True)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_standalone_is_private_and_isolated(self):
        project, node = d.scope()
        binding = dict(project=project, node=node)
        path = d.state_path(binding)
        self.assertFalse(path.exists())
        saved = d.save(path, {}, binding)
        self.assertEqual(d.read(path), saved)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.project.iterdir()), [])
        with patch.object(d, "ROOT", self.root / "second project"):
            self.assertNotEqual(d.scope()[0], project)
        with patch.object(d.socket, "gethostname", return_value="other-node"):
            self.assertNotEqual(d.scope()[1], node)
        with self.assertRaises(ValueError):
            d.save(path, {}, binding)
        self.assertEqual(d.read(path), saved)

    def test_kb_scope_without_commitment_plugin(self):
        write(d.MEM / "layout.json", {"version": 2, "project": "example"})
        with self.assertRaises(KeyError):
            d.scope()
        kb = self.root / "kb"
        os.environ.update(KB_ROOT=str(kb), KB_NODE_NAME="alias")
        folder = kb / "system/registry"
        write(folder / "nodes.yaml", {"nodes": {"node": {"aliases": ["alias"]}}})
        def projects(path):
            write(folder / "projects.yaml", {"projects": {"example": {"paths": {"node": str(path)}}}})
        with patch.object(d, "registry", d.read):
            projects(self.project)
            self.assertEqual(d.scope(), ("example", "node"))
            projects(self.root)
            with self.assertRaises(ValueError):
                d.scope()
            os.environ["KB_NODE_NAME"] = "other"
            with self.assertRaises(ValueError):
                d.scope()

    def test_two_agents_share_binding_and_reject_replaced_peer(self):
        project, node = d.scope()
        live = {"project": project, "node": node, "tmux_session": "pair",
                "agents": {"astra": {"session_id": "a", "pane_id": "%1"}, "opus": {"session_id": "b", "pane_id": "%2"}}}
        def invoke(*args, sender="astra", text=""):
            env = {"XDG_STATE_HOME": str(self.root / "state")}
            env.update({"CODEX_THREAD_ID": "a"} if sender == "astra" else {"TMUX_PANE": "%2"})
            with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", ["consult", *args]), \
                 patch.object(sys, "stdin", io.StringIO(text)), contextlib.redirect_stdout(io.StringIO()):
                d.main()
        path = d.state_path(live)
        with patch.object(d, "discover", return_value=live), patch.object(d, "preflight"), \
             patch.object(d, "deliver") as send:
            invoke("register")
            invoke("ask", "review", text="question content")
            key = d.read(path)["exchange"]["id"]
            live["agents"]["opus"]["session_id"] = "new"
            with self.assertRaises(ValueError):
                invoke("register")
            with self.assertRaises(ValueError):
                invoke("reply", key, sender="opus", text="wrong thread")
            live["agents"]["opus"]["session_id"] = "b"
            invoke("reply", key, sender="opus", text="reply content")
            self.assertEqual(send.call_count, 2)
            self.assertNotIn("content", path.read_text())
            invoke("finish", key)
            self.assertNotIn("exchange", d.read(path))

    def test_linked_state_refused(self):
        project, node = d.scope()
        binding = dict(project=project, node=node)
        path = d.state_path(binding)
        path.parent.mkdir(parents=True)
        path.symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            d.save(path, {}, binding)
        self.assertFalse((self.root / "outside").exists())



    def test_registry_lock_restart_and_rollover(self):
        helper = self.project / ".claude/skills/remember/scripts/memory.py"
        helper.parent.mkdir(parents=True)
        helper.write_text(LOCK_HELPER)
        active = d.MEM / "active/demo/record.json"
        board = dict(project="example", node="demo")
        today = dt.datetime.now(dt.timezone.utc).date().isoformat()
        write(d.MEM / "layout.json", dict(version=2, project="example", timezone="UTC"))
        write(active, dict(board, work_date=today))
        path = d.state_path(board)
        self.assertEqual(path, d.MEM / "integrations/consult/sessions/demo.json")
        first = d.save(path, {}, dict(board, agents={"astra": {"pane_id": "%1"}}))
        replacement = dict(board, agents={"astra": {"pane_id": "%7"}})
        with self.assertRaises(ValueError):
            d.save(path, {}, replacement)
        marker = d.MEM / ".write-lock"
        marker.mkdir()
        with self.assertRaises(subprocess.CalledProcessError):
            d.save(path, first, replacement)
        self.assertTrue(marker.exists())
        marker.rmdir()
        self.assertEqual(d.read(path), first)
        second = d.save(path, first, replacement)
        self.assertEqual(d.read(path)["agents"], replacement["agents"])
        write(active, dict(board, work_date="2000-01-01"))
        with self.assertRaises(ValueError):
            d.save(path, second, first)
        self.assertFalse(marker.exists())
        self.assertEqual(d.read(path), second)


class Protocol(unittest.TestCase):
    def test_routing_and_state_exclude_content(self):
        for role in ("astra", "opus"):
            state, target, line = d.change(None, role, "ask", "review", "private question")
            self.assertNotEqual(role, target)
            self.assertNotIn("private question", json.dumps(state))
            self.assertTrue(line.startswith("[consult "))
            self.assertIn("global consult", line)
            self.assertNotIn(".agents/", line)

    def test_limits_and_replays(self):
        for mode, limit in d.LIMITS.items():
            state, _, _ = d.change(None, "astra", "ask", mode, "Check?")
            key = state["id"]
            for i in range(1, limit + 1):
                self.assertEqual(i, state["round"])
                with self.assertRaises(ValueError):
                    d.change(state, "astra", "reply", key, "wrong sender")
                state, _, _ = d.change(state, "opus", "reply", key, "OK")
                with self.assertRaises(ValueError):
                    d.change(state, "opus", "reply", key, "duplicate")
                if i < limit:
                    state, _, _ = d.change(state, "astra", "next", key, "more?")
            with self.assertRaises(ValueError):
                d.change(state, "astra", "next", key, "overflow")

    def test_bad_input(self):
        for text in ("", "one\ntwo", "hello\x1b", "x" * 421):
            with self.assertRaises(ValueError):
                d.change(None, "opus", "ask", "review", text)

    def test_busy_draft_and_unsafe_target(self):
        live = {"astra": dict(pane_id="%1"), "opus": dict(pane_id="%2", session_id="s")}
        binding = dict(tmux_session="test", agents=live)
        for state, draft in [("running", ""), ("idle", "unsaved")]:
            with patch.object(d, "pair", return_value=("test", live)), \
                 patch.object(d, "claude", return_value=("s", state)), \
                 patch.object(d, "tmux", side_effect=["❯ "+draft+"\n───\n", "2 0"]) as calls:
                with self.assertRaises(ValueError):
                    d.deliver(binding, "opus", "do not submit")
                self.assertFalse(any(c.args[0] == "send-keys" for c in calls.call_args_list))
        for mode, sync, foreground in [("1", "0", "codex"), ("0", "1", "codex"), ("0", "0", "zsh")]:
            rows = "\n".join("\t".join(["test", name, "%1", "/dev/ttys000", str(d.ROOT),
                                        "0", mode, sync]) for name in ["codex", "claude"])
            with patch.dict(os.environ, {}, clear=True), patch.object(d, "tmux", return_value=rows), \
                 patch.object(d, "run", return_value="1 1 1 "+foreground):
                with self.assertRaises(ValueError):
                    d.pair()

    def test_no_enter_after_changed_draft(self):
        with patch.object(d, "verify_prompt", side_effect=["%1", ValueError("changed")]), \
             patch.object(d, "tmux", side_effect=["100", ""]) as calls:
            with self.assertRaises(ValueError):
                d.deliver({}, "opus", "already typed")
            self.assertNotIn("Enter", calls.call_args.args)


# Two tiny test terminals echo input literally. No model or shell receives messages.
TERMINAL = """
import os,sys,tty
tty.setraw(0)
role=sys.argv[1]
prompt = '❯ ' if role=='opus' else '› '
def draw(line):
    footer = '─'*50 if role=='opus' else ''
    sys.stdout.write('\\033[2J\\033[H'+prompt+line+'\\r\\n'+footer+'\\033[H'+prompt+line)
    sys.stdout.flush()
line=''
draw(line)
while True:
    c=os.read(0,1)
    if c==b'\\r':
        print('\\r\\nSUBMITTED '+line,flush=True)
    else:
        line+=c.decode('ascii')
        draw(line)
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("tmux"), "Requires tmux")
class IsolatedTmux(unittest.TestCase):
    def test_both_directions(self):
        socket = "consult-test-" + uuid.uuid4().hex
        def isolated(*args):
            return d.run("tmux", "-L", socket, "-f", "/dev/null", *args)
        agents = {}
        try:
            for role, window in d.WINDOWS.items():
                cmd = ["new-session", "-s", "fixture", "-x", "100", "-y", "10"] if not agents else [
                    "new-window", "-t", "fixture:"]
                pane = isolated(*cmd, "-d", "-P", "-F", "#{pane_id}", "-n", window,
                                shlex.join([sys.executable, "-B", "-c", TERMINAL, role])).strip()
                agents[role] = dict(pane_id=pane, session_id=role)
            time.sleep(.35)
            binding = dict(tmux_session="fixture", agents=agents)
            with patch.object(d, "tmux", isolated), patch.object(d, "pair", return_value=("fixture", agents)), \
                 patch.object(d, "codex_id", return_value="astra"), \
                 patch.object(d, "claude", return_value=("opus", "idle")):
                text = "Literal $(echo ignored) ; Enter -t %4 'quote' and \"text\""
                state, peer, line = d.change(None, "astra", "ask", "review", text)
                for i in range(2):
                    if i:
                        state, peer, line = d.change(state, "opus", "reply", state["id"], text)
                    d.deliver(binding, peer, line)
                    time.sleep(.15)
                    screen = isolated("capture-pane", "-pJ", "-t", agents[peer]["pane_id"])
                    self.assertIn("SUBMITTED " + line, screen)
                    self.assertEqual(1, screen.count("SUBMITTED "))
        finally:
            subprocess.run(["tmux", "-L", socket, "kill-server"], check=False)


if __name__ == "__main__":
    unittest.main()
