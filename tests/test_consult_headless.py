"""Exercise the installed entry point using disposable CLI stand-ins, never live peers."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid

SCRIPT = Path(__file__).resolve().parents[1] / "consult/scripts/consult.py"
FAKE = r'''
import json, os, sys, uuid
from pathlib import Path
peer = Path(sys.argv[0]).name
args = sys.argv[1:]
payload = sys.stdin.read()
record = dict(peer=peer, args=args, cwd=os.getcwd(), prompt=payload)
with Path(os.environ['TRACE']).open('a') as f:
    print(json.dumps(record), file=f)
assert peer != "tmux"
assert not any(k in os.environ for k in ["CODEX_THREAD_ID","CLAUDE_CODE_SESSION_ID","TMUX","TMUX_PANE"])
assert os.environ.get("CONSULT_HEADLESS_PEER") == "1"
assert "--last" not in args and "--continue" not in args
mode = os.getenv("FAIL")
if mode == "exit":
    sys.exit(1)
if mode == "garbage":
    print("bad payload")
    sys.exit()
flag = "--resume" if peer == "claude" else "resume"
sid = args[args.index(flag)+1] if flag in args and mode != "swap" else str(uuid.uuid4())
if peer == "claude":
    assert "-p" in args and "--restricted" in args and "--strict-mcp-config" in args
    assert args[args.index("--tools")+1] == "Read,Glob,Grep"
    assert args[args.index("--output-format")+1] == "json"
    print(json.dumps(dict(type="result", subtype="success", is_error=mode=="error",
                          session_id=sid, result="peer opinion")))
else:
    assert args[0]=="exec" and "--json" in args and args[-1]=="-"
    assert args[args.index("--sandbox")+1]=="read-only" and "--add-dir" not in args
    print(json.dumps(dict(type="thread.started", thread_id=sid)))
    print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text="earlier"))))
    print(json.dumps(dict(type="item.completed", item=dict(type="agent_message", text="peer opinion"))))
    if mode != "incomplete":
        print(json.dumps(dict(type="turn.failed" if mode=="error" else "turn.completed")))
'''


@unittest.skipUnless(os.name == "posix", "Unix CLI stand-ins")
class Headless(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "sample checkout"
        self.project.mkdir()
        self.state = self.root / "state"
        self.trace = self.root / "trace"
        self.id = str(uuid.uuid4())
        self.env = dict(PATH=str(self.root), XDG_STATE_HOME=str(self.state),
                        HOME=str(self.root), CODEX_THREAD_ID=self.id, TRACE=str(self.trace),
                        TMUX="already connected", TMUX_PANE="%2", CONSULT_SESSION="unrelated")
        for peer in ("codex", "claude", "tmux"):
            file = self.root / peer
            file.write_text("#!" + sys.executable + "\n" + FAKE)
            file.chmod(0o700)

    def invoke(self, *args, prompt="Private question", fail=False):
        r = subprocess.run([sys.executable, "-IB", str(SCRIPT), *args], cwd=self.project,
                           input=prompt, text=True, capture_output=True, env=self.env, timeout=8)
        if fail:
            self.assertNotEqual(r.returncode, 0, r.stdout)
            return r.stderr
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def calls(self):
        return [json.loads(line) for line in self.trace.read_text().splitlines()]

    def test_isolate_and_resume_both_directions(self):
        for caller, peer in (("CODEX_THREAD_ID","claude"), ("CLAUDE_CODE_SESSION_ID","codex")):
            self.env.pop("CODEX_THREAD_ID", None)
            self.env[caller] = self.id
            a = self.invoke("ask", "consult")
            self.env[caller] = str(uuid.uuid4())
            b = self.invoke("ask", "consult")
            self.assertNotEqual(a["peer_id"], b["peer_id"])
            self.env[caller] = self.id
            c = self.invoke("ask", "review")
            self.assertEqual(a["peer_id"], c["peer_id"])
            self.assertEqual(c["answer"], "peer opinion")
            self.assertEqual([r["peer"] for r in self.calls()[-3:]], [peer]*3)
            self.assertIn(a["peer_id"], self.calls()[-1]["args"])
            self.invoke("finish", c["exchange"]["id"])
            self.assertEqual(self.invoke("status")["peer_id"], a["peer_id"])
        self.assertEqual(len(list(self.state.rglob("*.json"))), 4)
        for p in self.state.rglob("*.json"):
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("Private question", p.read_text())
            self.assertNotIn("peer opinion", p.read_text())
        self.assertFalse(list(self.project.iterdir()))

    def test_explicit_other_thread_does_not_rebind(self):
        a = self.invoke("ask", "consult")
        alt = str(uuid.uuid4())
        b = self.invoke("ask", "debate", "--peer-id", alt)
        self.assertEqual(b["peer_id"], alt)
        key = b["exchange"]["id"]
        self.invoke("next", key, fail=True)
        self.assertEqual(self.invoke("next", key, "--peer-id", alt)["peer_id"], alt)
        self.assertEqual(self.invoke("ask", "consult")["peer_id"], a["peer_id"])
        fresh = self.invoke("ask", "consult", "--fresh")
        self.assertNotEqual(fresh["peer_id"], a["peer_id"])
        self.assertEqual(self.invoke("status")["peer_id"], fresh["peer_id"])
        self.assertEqual(len(self.calls()), 5)

    def test_status_and_ensure_never_launch(self):
        for op in ["status","ensure"]:
            self.assertIsNone(self.invoke(op)["peer_id"])
        self.invoke("register", fail=True)
        self.invoke("reply", self.id, fail=True)
        self.invoke("ask", "review", "--force", fail=True)
        self.invoke("ask", "review", "--peer-id", "latest", fail=True)
        self.invoke("ask", "consult", "--peer-id", "", fail=True)
        self.invoke("ask", "review", "--tmux", "--peer-id", self.id, fail=True)
        self.env["CLAUDE_CODE_SESSION_ID"] = self.id
        self.invoke("ask", "review", fail=True)
        self.assertEqual(self.invoke("status","--from","claude")["binding"]["peer"], "codex")
        del self.env["CLAUDE_CODE_SESSION_ID"], self.env["CODEX_THREAD_ID"]
        self.invoke("ask", "review", fail=True)
        self.env.update(CODEX_THREAD_ID=self.id, CONSULT_HEADLESS_PEER="1")
        self.invoke("ask", "review", fail=True)
        self.assertFalse(self.trace.exists())
        self.assertFalse(self.state.exists())

    def test_multiline_context_and_checkout_scope(self):
        extra = self.root / "other project"
        extra.mkdir()
        prompt = "Material\n" + ("Private question " * 100)
        a = self.invoke("ask", "review", "--add-dir", str(extra), prompt=prompt)
        call, = self.calls()
        self.assertEqual(call["cwd"], str(self.project))
        self.assertIn(str(extra), call["args"])
        self.assertIn(prompt, call["prompt"])
        self.assertNotIn("Private question", str(call["args"]))
        self.project = extra
        b = self.invoke("ask", "review")
        self.assertNotEqual(a["peer_id"], b["peer_id"])

    def test_failure_preserves_binding_and_does_not_retry(self):
        for sender in ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"):
            self.env.pop("CODEX_THREAD_ID", None)
            self.env[sender] = self.id
            a = self.invoke("ask", "consult")
            for fail in ["exit", "garbage", "error", "swap"] + (["incomplete"] if sender.startswith("CLAUDE") else []):
                self.env["FAIL"] = fail
                before = len(self.calls())
                self.invoke("ask", "consult", fail=True)
                self.assertEqual(len(self.calls()), before+1)
                self.assertEqual(self.invoke("status")["peer_id"], a["peer_id"])
            self.env.pop("FAIL")

    def test_rounds_and_shared_peer_lock(self):
        import fcntl
        a = self.invoke("ask", "consensus")
        key = a["exchange"]["id"]
        self.invoke("next", key)
        self.assertEqual(self.invoke("next", key)["exchange"]["round"], 3)
        self.invoke("next", key, fail=True)
        with (self.state/"consult/headless"/("claude-"+a["peer_id"]+".lock")).open("r+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.env["CODEX_THREAD_ID"] = str(uuid.uuid4())
            self.assertIn("already in use", self.invoke("ask", "review", "--peer-id", a["peer_id"], fail=True))
        self.assertEqual(len(self.calls()), 3)
