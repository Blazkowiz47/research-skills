#!/usr/bin/env python3
"""Bind two existing local agent panes. The registry never carries message text."""
import argparse
from contextlib import contextmanager
import hashlib
import datetime as dt
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import sys
import time
import uuid
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
ROOT = Path.cwd().resolve()
MEM = ROOT / "memory"

WINDOWS = {"astra": "codex", "opus": "claude"}
LIMITS = {"consult": 1, "review": 1, "debate": 3, "consensus": 3}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def run(*args):
    return subprocess.check_output(args, text=True, timeout=6)


def tmux(*args):
    return run("tmux", *args)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def slug(value):
    check(re.fullmatch(r"[a-z0-9][a-z0-9-]*", value), "Invalid project or node.")
    return value


def registry(path):
    raw = path.read_text(encoding="utf-8")
    try:
        import yaml
    except ImportError:
        # macOS ships Ruby with a safe YAML loader.
        result = subprocess.run(
            ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.safe_load(STDIN.read))"],
            input=raw, text=True, capture_output=True, timeout=5, check=True,
        )
        return json.loads(result.stdout)
    try:
        return yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ValueError("Invalid KB registry.") from exc


def managed():
    path = MEM / "layout.json"
    if not path.exists() and not path.is_symlink():
        return False
    check(path.resolve() == path and read(path)["version"] == 2, "Invalid v2 project memory.")
    return True


def scope():
    if not managed():
        project = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:24]
        node = hashlib.sha256(socket.gethostname().encode()).hexdigest()[:16]
        return project, node
    project = slug(read(MEM / "layout.json")["project"])
    kb = Path(os.environ["KB_ROOT"]) / "system/registry"
    check(kb.is_absolute(), "Set KB_ROOT to an absolute path.")
    nodes = registry(kb / "nodes.yaml")["nodes"]
    name = os.environ["KB_NODE_NAME"]
    matches = [n for n, v in nodes.items() if name == n or name in v.get("aliases", [])]
    check(len(matches) == 1, "Unknown or ambiguous KB node.")
    node = slug(matches[0])
    paths = registry(kb / "projects.yaml")["projects"][project]["paths"]
    check(Path(paths[node]).is_absolute() and Path(paths[node]).resolve() == ROOT, "KB checkout mismatch.")
    return project, node


def state_path(binding):
    if managed():
        folder = MEM / "integrations/consult/sessions"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        check(base.is_absolute(), "XDG_STATE_HOME must be absolute.")
        folder = base.resolve() / "consult" / binding["project"]
    path = folder / (binding["node"] + ".json")
    check(path.resolve() == path, "Refusing linked registry.")
    return path


def pair():
    fields = "session_name window_name pane_id pane_tty pane_current_path pane_dead pane_in_mode synchronize-panes"
    fmt = "\t".join("#{" + k + "}" for k in fields.split())
    rows = [line.split("\t") for line in tmux("list-panes", "-a", "-F", fmt).splitlines()]
    session = os.getenv("CONSULT_SESSION")
    own = os.getenv("TMUX_PANE")
    if own:
        matches = [r[0] for r in rows if r[2] == own]
        check(len(matches) == 1 and session in (None, matches[0]), "Wrong session.")
        session = matches[0]
    groups = {}
    for s, window, pane, tty, path, dead, mode, sync in rows:
        if (session and s != session) or window not in WINDOWS.values() or Path(path).resolve() != ROOT:
            continue
        groups.setdefault(s, {}).setdefault(window, []).append((pane, tty, dead, mode, sync))
    candidates = [(s, g) for s, g in groups.items() if len(g) == 2]
    check(len(candidates) == 1, "Need one codex/claude pair in this checkout.")
    session, group = candidates[0]
    agents = {}
    for role, window in WINDOWS.items():
        check(len(group[window]) == 1, "Ambiguous target pane.")
        pane, tty, dead, mode, sync = group[window][0]
        check(dead == mode == sync == "0", "Pane dead, in copy mode, or synchronized.")
        ps = run("ps", "-t", tty.removeprefix("/dev/"), "-o", "pid=,pgid=,tpgid=,comm=")
        leaders = [row.split(None, 3) for row in ps.splitlines() if row.strip()]
        pids = [pid for pid, pg, fg, cmd in leaders if pid == pg == fg and Path(cmd).name == window]
        check(len(pids) == 1, f"Expected foreground {window} in {pane}.")
        agents[role] = dict(window=window, pane_id=pane, pid=int(pids[0]))
    return session, agents


def squash(text):
    return re.sub(r"[\s*_#`]", "", text)


def codex_id(pane, require_idle=False):
    # Daemon-backed Codex can omit TMUX_PANE. Match actual recent turns,
    # since a thread may have started in a different checkout.
    home = Path(os.getenv("CODEX_HOME", Path.home() / ".codex"))
    own = os.getenv("CODEX_THREAD_ID")
    candidates = [str(uuid.UUID(own))] if own else [
        f.stem for f in (home / "thread-writer-locks").glob("????????-*.lock")]
    visible = squash(tmux("capture-pane", "-pJ", "-S", "-160", "-t", pane))
    matches = []
    for sid in candidates:
        for log in (home / "sessions").glob(f"*/*/*/rollout-*-{sid}.jsonl"):
            with log.open("rb") as f:
                f.seek(max(0, log.stat().st_size - 2_000_000))
                if f.tell():
                    f.readline()
                turns = []
                cwd = activity = None
                for raw in f:
                    if not raw.endswith(b"\n"):
                        continue
                    entry = json.loads(raw)
                    data = entry.get("payload", {})
                    if entry["type"] == "event_msg" and data.get("type") in (
                        "task_started", "task_complete", "turn_aborted"
                    ):
                        activity = data["type"]
                    if entry["type"] == "turn_context":
                        cwd = data.get("cwd")
                    if entry["type"] == "response_item" and data.get("role") == "assistant":
                        for part in data.get("content", []):
                            text = squash(part.get("text", ""))
                            if len(text) >= 32:
                                turns.append(text[:72])
                if (not cwd or Path(cwd).resolve() == ROOT) and any(t in visible for t in turns[-5:]):
                    if require_idle:
                        check(activity in ('task_complete', 'turn_aborted'), 'Astra busy or status unavailable.')
                    matches.append(sid)
    check(len(matches) == 1, "Cannot match live Astra pane to one recent rollout. Check status after a visible turn.")
    return matches[0]


def claude(session, agent):
    home = Path(os.getenv("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
    data = read(home / "sessions" / f"{agent['pid']}.json")
    target = data.get("tmux", "")
    check(target.startswith(session + ":") and target.endswith("." + agent["pane_id"])
          and Path(data["cwd"]).resolve() == ROOT and data["pid"] == agent["pid"], "Claude pane mismatch.")
    return str(uuid.UUID(data["sessionId"])), data["status"]


def discover():
    project, node = scope()
    session, agents = pair()
    agents["astra"]["session_id"] = codex_id(agents["astra"]["pane_id"])
    agents["opus"]["session_id"], _ = claude(session, agents["opus"])
    return dict(project=project, node=node, tmux_session=session, agents=agents)


def speaker(binding):
    agents = binding["agents"]
    if os.getenv("CODEX_THREAD_ID") == agents["astra"]["session_id"]:
        role = "astra"
    else:
        role = "opus"
        check(not os.getenv("CODEX_THREAD_ID"), "Codex thread mismatch.")
        check(os.getenv("TMUX_PANE") == agents[role]["pane_id"] or
              os.getenv("CLAUDE_CODE_SESSION_ID") == agents[role]["session_id"], "Unknown requester.")
    check(os.getenv("TMUX_PANE", agents[role]["pane_id"]) == agents[role]["pane_id"], "Sender mismatch.")
    return role


def verify_prompt(binding, target, draft=""):
    session, agents = pair()
    original = binding["agents"]
    check(session == binding["tmux_session"] and all(
        all(original[r][k] == v for k, v in a.items()) for r, a in agents.items()), "Panes changed.")
    pane = agents[target]["pane_id"]
    sid, state = claude(session, agents["opus"])
    check(sid == original["opus"]["session_id"], "Claude session changed.")
    if target == "opus":
        check(state == "idle", "Opus busy.")
    else:
        check(codex_id(pane, require_idle=True) == original["astra"]["session_id"], "Astra session changed.")
    screen = tmux("capture-pane", "-p", "-t", pane).splitlines()
    marker = "❯" if target == "opus" else "›"
    idx = max((i for i, row in enumerate(screen) if row.startswith(marker)), default=-1)
    check(idx >= 0 and idx >= len(screen)-10, "Cannot identify composer.")
    tail = "\n".join(screen[max(0, idx-4):]).lower()
    check("esc to interrupt" not in tail and "esc to cancel" not in tail, "Peer busy.")
    # The clients may wrap at word boundaries or add TUI padding.
    def boundary(row):
        return row.startswith("─") if target == "opus" else not row.strip()

    end = next((i for i in range(idx+1, len(screen)) if boundary(screen[i])), None)
    check(end is not None, "Unexpected composer.")
    rows = [screen[idx][1:].strip()] + [r.strip() for r in screen[idx+1:end]]
    if draft:
        rest = draft
        for row in rows:
            check(row and rest.startswith(row), "Unexpected input. Inspect peer manually.")
            rest = rest[len(row):].lstrip()
        check(not rest, "Incomplete input. Inspect peer manually.")
    else:
        x, y = map(int, tmux("display-message", "-pt", pane, "#{cursor_x} #{cursor_y}").split())
        expected = {"", "Ask Codex to do anything"} if target == "astra" else {""}
        check(x == 2 and len(rows) == 1 and rows[0] in expected, "Draft or changed prompt.")
        check(y == idx, "Cursor outside composer.")
    return pane


def preflight(binding, target, line):
    pane = verify_prompt(binding, target)
    width = int(tmux("display-message", "-pt", pane, "#{pane_width}"))
    check(len(line.encode()) <= 5 * (width - 6), "Shorten message for this pane.")
    return pane


def deliver(binding, target, line):
    pane = preflight(binding, target, line)
    tmux("send-keys", "-t", pane, "-l", "--", line)
    time.sleep(0.35)
    verify_prompt(binding, target, line)
    tmux("send-keys", "-t", pane, "Enter")

def change(old, role, action, key, text):
    peer = "opus" if role == "astra" else "astra"
    if action == "ask":
        check(not old, "Exchange already open. Check status.")
        check(key in LIMITS, "Choose consult, review, debate or consensus.")
        state = dict(id=str(uuid.uuid4()), initiator=role, mode=key, round=1)
    else:
        check(old and key == old["id"], "Unknown exchange.")
        check(old.get("phase") != "sending", "Uncertain delivery. Inspect both panes.")
        state = dict(old)
        if action == "reply":
            check(role != state["initiator"] and state["phase"] == "request", "Unexpected reply.")
        else:
            check(role == state["initiator"] and state["phase"] == "reply", "Unexpected follow-up.")
            state["round"] += 1
    limit = LIMITS[state["mode"]]
    check(state["round"] <= limit, "Round limit reached.")
    check(text and text.isprintable() and len(text) <= 420, "Use one printable line, 1–420 characters.")
    state["phase"] = "reply" if action == "reply" else "request"
    header = (f"[consult {state['id']} {state['round']}/{limit} {role}->{peer} "
              f"{state['mode']} {state['phase']}]")
    home = "~/.claude" if peer == "opus" else "~/.codex"
    directive = f"Discussion only. Use global consult ({home}/skills/consult/SKILL.md)."
    return state, peer, f"{header} {directive} {text} [end]"


@contextmanager
def locked(path, data):
    if managed():
        helper = next((p for root in (".agents", ".claude")
                       if (p := ROOT / root / "skills/remember/scripts/memory.py").is_file()), None)
        check(helper and helper.resolve() == helper, "Missing trusted local remember helper.")
        cmd = [sys.executable, "-IB", str(helper), "--memory", str(MEM)]
        token = run(*cmd, "lock", "--owner", f"consult-{os.getpid()}").strip()
        try:
            layout = read(MEM / "layout.json")
            current = read(MEM / "active" / data["node"] / "record.json")
            now = dt.datetime.now(ZoneInfo(layout["timezone"]))
            check(current["project"] == data["project"] == layout["project"]
                  and current["node"] == data["node"] and current["work_date"] == now.date().isoformat()
                  and not list(MEM.glob(".rollover-*")), "Follow remember rollover before writing.")
            yield now
        finally:
            run(*cmd, "unlock", "--token", token)
    else:
        import fcntl
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield dt.datetime.now(dt.timezone.utc)


def save(path, expected, data):
    check(state_path(data) == path, "Project state changed. Recheck status.")
    with locked(path, data) as now:
        check(state_path(data) == path and (read(path) if path.exists() else {}) == expected,
              "Registry changed. Recheck status.")
        data = dict(data, verified_at=now.isoformat(timespec="seconds"))
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
            tmp = Path(f.name)
            try:
                json.dump(data, f, indent=2)
                f.write("\n")
                f.flush()
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "register", "ask", "reply", "next", "finish"])
    parser.add_argument("key", nargs="?", help="Mode for ask, exchange UUID for reply/next/finish")
    args = parser.parse_args()
    binding = discover()
    path = state_path(binding)
    old = read(path) if path.exists() else {}
    matched = all(old.get(k) == v for k, v in binding.items())
    active = old.get("exchange")
    if args.action == "status":
        print(json.dumps(dict(live=binding, registry=str(path), registered=matched, exchange=active), indent=2))
        return
    if args.action == "register":
        check(not active or matched, "Check unfinished exchange before rebinding.")
        print(json.dumps(save(path, old, dict(old, **binding)), indent=2))
        return
    role = speaker(binding)
    if args.action == "finish":
        check(active and active["id"] == args.key and active["initiator"] == role, "Wrong exchange or agent.")
        check(binding["agents"][role]["session_id"] == old["agents"][role]["session_id"], "Initiator changed.")
        save(path, old, {k: v for k, v in old.items() if k != "exchange"})
        print("Exchange closed.")
        return
    check(matched, "Unregistered or changed pair. Inspect status first.")
    state, peer, line = change(active, role, args.action, args.key, sys.stdin.read().removesuffix("\n"))
    preflight(binding, peer, line)
    # Reserve the round without holding a memory lock across tmux operations.
    reserved = save(path, old, dict(binding, exchange=dict(state, phase="sending")))
    try:
        deliver(binding, peer, line)
        save(path, reserved, dict(binding, exchange=state))
    except Exception:
        print("Delivery uncertain. Inspect both panes. Do not retry.", file=sys.stderr)
        raise
    print(f"Submitted {state['phase']} {state['id']} round {state['round']} to {peer}.")


if __name__ == "__main__":
    try:
        main()
    except (AttributeError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Consult stopped. {exc}")
