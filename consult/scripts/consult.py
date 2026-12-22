#!/usr/bin/env python3
"""Consult a thread-specific headless peer, or explicitly select the paired tmux protocol."""
import argparse
from contextlib import contextmanager
import hashlib
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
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
    return run("tmux", "-u", *args)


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


def pair(allow_single=False):
    fields = "session_name window_name pane_id pane_tty pane_current_path pane_dead pane_in_mode synchronize-panes"
    fmt = "\t".join("#{" + k + "}" for k in fields.split())
    rows = [line.split("\t") for line in tmux("list-panes", "-a", "-F", fmt).splitlines()]
    check(all(len(row) == len(fields.split()) for row in rows), "Cannot parse tmux pane inventory.")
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
    candidates = [(s, g) for s, g in groups.items() if allow_single or len(g) == 2]
    check(len(candidates) == 1, "Need one project tmux session with a codex or claude window.")
    session, group = candidates[0]
    if allow_single and len(group) == 1:
        missing = next(w for w in WINDOWS.values() if w not in group)
        check(not any(r[1] == missing and (r[0] == session or Path(r[4]).resolve() == ROOT)
                      for r in rows), "Peer window already exists in another folder or session. Inspect it first.")
    agents = {}
    for role, window in WINDOWS.items():
        if window not in group:
            continue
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
    screen = tmux("capture-pane", "-pJ", "-S", "-160", "-t", pane)
    visible = squash(screen)
    # A newly provisioned Codex has no transcript until its first turn.
    # Accept only the dedicated thread-id footer on a window we launched.
    footer = screen.rstrip().split("\n")[-1].strip()
    fresh = None
    if re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", footer):
        start = tmux("display-message", "-pt", pane, "#{pane_start_command}")
        if "tui.status_line=" in start and "session-id" in start:
            check(not own or own == footer, "Codex footer mismatch.")
            fresh = footer
            candidates = [fresh]
    matches = []
    for sid in candidates:
        logs = list((home / "sessions").glob(f"*/*/*/rollout-*-{sid}.jsonl"))
        if not logs and sid == fresh:
            return sid
        for log in logs:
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
                own_turn = (sid == own and os.getenv("TMUX_PANE") == pane and cwd
                            and activity == "task_started" and not require_idle)
                if (not cwd or Path(cwd).resolve() == ROOT) and (
                        sid == fresh or own_turn or any(t in visible for t in turns[-5:])):
                    if require_idle:
                        check(activity in ('task_complete', 'turn_aborted') or
                              (sid == fresh and not turns and activity is None), 'Astra busy or status unavailable.')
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


def ensure():
    project, node = scope()
    base = dict(project=project, node=node)
    path = state_path(base)
    # Serialize discovery and window creation. Wait for startup outside the lock.
    with locked(path, base):
        old = read(path) if path.exists() else {}
        check(not old.get("exchange"), "Exchange open. Check status before starting another.")
        check(not old or all(old.get(k) == v for k, v in base.items()), "Wrong project registry.")
        session, agents = pair(allow_single=True)
        role, peer = ("astra", "opus") if os.getenv("CODEX_THREAD_ID") else ("opus", "astra")
        check(role in agents, "Start from this project's own Codex or Claude tmux window.")
        sender = agents[role]
        if role == "astra":
            sid = codex_id(sender["pane_id"])
            check(sid == os.environ["CODEX_THREAD_ID"], "Wrong Codex sender.")
        else:
            sid, _ = claude(session, sender)
            check(os.getenv("TMUX_PANE") == sender["pane_id"] or
                  os.getenv("CLAUDE_CODE_SESSION_ID") == sid, "Wrong Claude sender.")
        check(os.getenv("TMUX_PANE", sender["pane_id"]) == sender["pane_id"], "Sender mismatch.")
        previous = old.get("agents", {}).get(peer, {}).get("session_id")
        if previous:
            previous = str(uuid.UUID(previous))
        created = None
        if peer not in agents:
            window = WINDOWS[peer]
            cli = shutil.which(window)
            check(cli and os.path.isabs(cli), f"Missing {window} CLI.")
            args = [cli]
            if peer == "astra":
                args.extend(["-c", 'tui.status_line=["session-id"]'])
            if previous:
                args.extend(["resume" if peer == "astra" else "--resume", previous])
            created = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "="+session+":",
                           "-c", str(ROOT), "-n", window, "--", "/usr/bin/env",
                           "-u", "CODEX_THREAD_ID", "-u", "CLAUDE_CODE_SESSION_ID", *args).strip()
            check(re.fullmatch(r"%[0-9]+", created), "Unknown created pane. Inspect before retrying.")
    deadline = time.monotonic() + 15
    while True:
        try:
            binding = discover()
            break
        except (ValueError, FileNotFoundError, subprocess.CalledProcessError) as exc:
            if not created or time.monotonic() >= deadline:
                raise ValueError(f"Check {session}:{WINDOWS[peer]} for startup, trust or sign-in. {exc}") from exc
            time.sleep(0.4)
    live = binding["agents"]
    check(binding["tmux_session"] == session and speaker(binding) == role and
          live[role] == dict(sender, session_id=sid), "Initiator changed.")
    check(live[peer]["pane_id"] == (created or agents[peer]["pane_id"]), "Unexpected peer pane.")
    check(not previous or live[peer]["session_id"] == previous,
          "Saved peer differs. Inspect both panes before explicitly registering a replacement.")
    if not all(old.get(k) == v for k, v in binding.items()):
        save(path, old, binding)
    return binding


def dim_preview(pane, idx, row):
    # Only accept a dim suggestion on the same line we just inspected.
    styled = tmux("capture-pane", "-p", "-e", "-t", pane).splitlines()
    if idx >= len(styled):
        return False
    spans = re.split(r"\x1b\[([0-9;]*)m", styled[idx])
    if "".join(spans[::2]) != row:
        return False
    dim = False
    visible = ""
    for i in range(0, len(spans), 2):
        if i:
            # RGB colors also contain 2. Only count an explicit faint attribute.
            attr = spans[i-1].split(";")[0]
            if attr in ("", "0", "22"):
                dim = False
            elif attr == "2":
                dim = True
        if not dim:
            visible += spans[i]
    return bool(row[1:].strip()) and visible.strip() in ("", row[0])


def verify_prompt(binding, target, draft="", *, force=False, cleared=None):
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
    pending = None
    if draft:
        rest = draft
        for row in rows:
            check(row and rest.startswith(row), "Unexpected input. Inspect peer manually.")
            rest = rest[len(row):].lstrip()
        check(not rest, "Incomplete input. Inspect peer manually.")
    else:
        x, y = map(int, tmux("display-message", "-pt", pane, "#{cursor_x} #{cursor_y}").split())
        expected = {"", "Ask Codex to do anything"} if target == "astra" else {""}
        check(y == idx and x >= 2, "Cursor outside composer.")
        check(len(rows) == 1, "Multiline or changed prompt.")
        if x != 2 or rows[0] not in expected:
            if force:
                pending = (screen[idx], x, y)
            elif not (x == 2 and (screen[idx] == cleared or dim_preview(pane, idx, screen[idx]))):
                raise ValueError("Draft or unrecognized preview. Inspect before using --force.")
    return pane, pending


def preflight(binding, target, line, *, force=False):
    pane, pending = verify_prompt(binding, target, force=force)
    width = int(tmux("display-message", "-pt", pane, "#{pane_width}"))
    check(len(line.encode()) <= 5 * (width - 6), "Shorten message for this pane.")
    return pane, pending


def deliver(binding, target, line, approved=None):
    pane, pending = preflight(binding, target, line, force=approved is not None)
    check(pending == approved, "Input changed. Refusing to clear.")
    if pending is not None:
        tmux("send-keys", "-t", pane, "C-e", "C-u")
        time.sleep(0.2)
        # A ghost suggestion can remain visible in an empty composer.
        verify_prompt(binding, target, cleared=pending[0])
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
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["status", "ensure", "register", "ask", "reply", "next", "finish"])
    parser.add_argument("key", nargs="?", help="Mode for ask, exchange UUID for reply/next/finish")
    parser.add_argument("--force", action="store_true", help="Clear a verified idle single-line prompt before sending")
    parser.add_argument("--tmux", action="store_true", help="Explicitly use the persistent tmux pair")
    parser.add_argument("--from", dest="sender", choices=WINDOWS.values(), help="Disambiguate the calling CLI")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--peer-id", help="Exact alternate peer UUID, leaving the default pair untouched")
    selection.add_argument("--fresh", action="store_true", help="Replace the default peer after a successful new ask")
    parser.add_argument("--add-dir", action="append", default=[], help="Additional context directory for this turn")
    args = parser.parse_args()
    if os.getenv("CONSULT_HEADLESS_PEER"):
        parser.error("A headless peer cannot initiate another consultation.")
    if not args.tmux:
        if args.action in ("register", "reply") or args.force:
            parser.error("register, reply and --force require explicit --tmux mode")
        # Isolated Python (-I) omits the script directory. Load only our installed sibling.
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from consult_headless import consult
        finally:
            sys.path.pop(0)
        print(json.dumps(consult(args, ROOT, LIMITS), ensure_ascii=False))
        return
    if args.sender or args.peer_id is not None or args.fresh or args.add_dir:
        parser.error("Headless options cannot redirect a tmux exchange")
    if args.force and args.action not in ("ask", "reply", "next"):
        parser.error("--force only applies to ask, reply and next")
    if args.action == "ensure":
        print(json.dumps(ensure(), indent=2))
        return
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
    _, approved = preflight(binding, peer, line, force=args.force)
    # Reserve the round without holding a memory lock across tmux operations.
    reserved = save(path, old, dict(binding, exchange=dict(state, phase="sending")))
    try:
        deliver(binding, peer, line, approved)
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
