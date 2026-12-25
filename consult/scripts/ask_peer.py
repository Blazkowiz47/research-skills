#!/usr/bin/env python3
"""Run one headless peer turn and print only its verified ID and answer.

The peer command keeps its own flags and reads the question from stdin. Raw output
stays in private temporary files that disappear when this process ends. It is never
printed on failure, since it can hold secrets or instructions.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid


CALLER = ("CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE", "TMUX", "TMUX_PANE")
# Documented options only. An unknown one could change which session or access is used.
FLAGS = {"claude": {"-p", "--restricted", "--strict-mcp-config", "--disable-slash-commands"},
         "codex": {"--json", "--no-subagents", "--skip-git-repo-check"}}
SINGLE = {"claude": {"--resume", "--model", "--effort", "--output-format", "--permission-mode"},
          "codex": {"--sandbox", "--model", "-c"}}
SEVERAL = {"claude": {"--add-dir", "--tools", "--allowedTools"}, "codex": set()}
REPEATABLE = {"--add-dir", "-c"}
CAUSES = (("usage or rate limit", r"rate.?limit|usage limit|quota|too many requests|\b429\b"),
          ("sign-in", r"log ?in|sign ?in|unauthori[sz]ed|authenticat|\b401\b"),
          ("unsupported option or model", r"unknown option|unexpected argument|unrecognized|model.{0,40}not"),
          ("network", r"network|connection|timed? ?out|\bdns\b|unreachable"))


class NotSent(Exception):
    """The peer did not start, or no saved output could be read."""


class Failed(Exception):
    """An unusable turn. The detail is raw peer text. Classify it, never print it."""

    def __init__(self, reason, detail=""):
        super().__init__(reason)
        self.detail = detail if isinstance(detail, str) else ""


class Stopped(BaseException):
    """The caller or host asked this process to stop."""


def cause(text):
    return next((name for name, pattern in CAUSES if re.search(pattern, text, re.I)), "unclassified")


def identity(value):
    try:
        if isinstance(value, str) and str(uuid.UUID(value)) == value.lower():
            return value.lower()
    except ValueError:
        pass
    return None


def decode(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Repeated key")
        return dict(pairs)
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def codex(stream):
    """Accept one thread with one turn. Its completion must be the last event."""
    stage, found, answer, phase, warnings = "new", None, None, None, 0
    for line in stream:
        if not line.strip():
            continue
        event = decode(line)
        kind = event.get("type")
        if kind in ("error", "turn.failed"):
            error = event.get("error")
            raise Failed("Codex reported an error", error.get("message") if isinstance(error, dict)
                         else event.get("message"))
        if kind == "thread.started" and stage == "new":
            stage, found = "thread", event.get("thread_id")
        elif kind == "turn.started" and stage == "thread":
            stage = "turn"
        elif kind in ("item.started", "item.updated", "item.completed") and stage in ("thread", "turn"):
            stage, item = "turn", event["item"]
            if item.get("type") == "agent_message":
                # A message that starts but never completes must not leave an older one as the answer.
                answer, phase = (item.get("text") if kind == "item.completed" else None), item.get("phase")
            elif item.get("type") == "error" and kind == "item.completed":
                warnings += 1
        elif kind == "turn.completed" and stage == "turn":
            stage = "done"
        else:
            raise Failed("Codex events are repeated, unknown or out of order")
    if stage != "done":
        raise Failed("Codex did not complete the turn")
    if phase not in (None, "final_answer"):
        raise Failed("Codex returned commentary without a final answer")
    return found, answer, dict(peer_warnings=warnings)


def claude(stream):
    """Accept one successful result, also at the end of the list from a verbose setting."""
    data = decode(stream.read())
    rows = data if isinstance(data, list) else [data]
    kinds = [row.get("type") for row in rows]
    if kinds.count("result") != 1 or kinds[-1] != "result" or "error" in kinds:
        raise Failed("Expected one final Claude result")
    result = rows[-1]
    if result.get("subtype") != "success" or result.get("is_error") is not False or result.get("errors"):
        raise Failed("Claude did not confirm success", result.get("result"))
    if result.get("stop_reason") == "max_tokens":
        raise Failed("Claude's answer was cut off")
    return result.get("session_id"), result.get("result"), dict(
        denied_tool_calls=len(result.get("permission_denials") or []))


def reduce(peer, stream, expected):
    try:
        found, answer, notes = {"codex": codex, "claude": claude}[peer](stream)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
        raise Failed("Output is empty, truncated or malformed") from None
    found = identity(found)
    if not found or (expected and found != expected):
        raise Failed("The peer ID is invalid or differs from the requested one")
    if not isinstance(answer, str) or not answer.strip():
        raise Failed("The peer returned no complete answer")
    return dict(id=found, answer=answer, **{key: value for key, value in notes.items() if value})


def program(word):
    return re.sub(r"\.(exe|cmd|bat)$", "", re.split(r"[/\\]", word)[-1].lower())


def check_command(peer, command, expected):
    """Parse the command as the CLI would. Return it without the env prefix that ask() applies."""
    def require(condition, reason):
        if not condition:
            raise ValueError(reason)

    words = list(command)
    if program(words[0]) == "env":
        words.pop(0)
        while words:
            if words[0] == "-u" and words[1:2] and words[1] in CALLER:
                del words[:2]
            elif words[0] == "CONSULT_HEADLESS_PEER=1":
                del words[0]
            else:
                break
    require(words and program(words[0]) == peer, f"expected the documented {peer} command")
    options, resume = words[1:], None
    if peer == "codex":
        require(options[:1] == ["exec"] and options[-1] == "-", "expected codex exec ending in -")
        options = options[1:-1]
        if options[-2:-1] == ["resume"]:
            resume = options[-1]
            options = options[:-2]
    seen = {}
    while options:
        name = options.pop(0)
        require(name in FLAGS[peer] | SINGLE[peer] | SEVERAL[peer], "unsupported or misplaced argument")
        require(name not in seen or name in REPEATABLE, "repeated option")
        values = []
        while options and not options[0].startswith("-") and (
                name in SEVERAL[peer] or name in SINGLE[peer] and not values):
            values.append(options.pop(0))
        require(values or name in FLAGS[peer], "option without a value")
        seen[name] = values
    if peer == "claude":
        resume = seen.get("--resume", [None])[0]
        require("-p" in seen and seen.get("--output-format") == ["json"], "expected -p and JSON output")
    else:
        require("--json" in seen, "expected --json output")
    require((resume is None) == (expected is None) and (resume is None or identity(resume) == expected),
            "the resumed ID and --expect must be the same full UUID")
    return words


def resolve(command):
    """Find the program. A Windows batch launcher would reinterpret some characters."""
    found = shutil.which(command[0])
    if not found:
        raise NotSent("The peer CLI was not found")
    if found.lower().endswith((".cmd", ".bat")) and any(re.search(r"[&|<>^%!\r\n]", c) for c in command):
        raise NotSent("An argument is unsafe for a Windows batch launcher")
    return [found, *command[1:]]


def stop(child):
    if child.poll() is not None:
        return
    if os.name == "nt":  # A batch launcher does not pass termination on to the CLI.
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(child.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
    else:
        child.terminate()
    try:
        child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def ask(peer, command, expected):
    env = {key: value for key, value in os.environ.items() if key not in CALLER}
    env["CONSULT_HEADLESS_PEER"] = "1"
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            child = subprocess.Popen(command, stdout=output, stderr=errors, env=env)
        except OSError as exc:
            raise NotSent(f"The peer CLI could not start ({type(exc).__name__})") from None
        try:
            code = child.wait()
        except BaseException:
            stop(child)
            raise
        output.seek(0)
        try:
            result = reduce(peer, output, expected)
            if code == 0:
                return result
            failure = Failed("The CLI failed, so its answer is not accepted")
        except Failed as exc:
            failure = exc
        size = errors.seek(0, os.SEEK_END)
        errors.seek(max(0, size - 4000))
        detail = failure.detail + "\n" + errors.read().decode("utf-8", "replace")
        status = f"exit {code}" if code >= 0 else f"signal {-code}"
        raise Failed(f"{failure}. CLI {status}. Withheld {output.seek(0, os.SEEK_END)} bytes of output "
                     f"and {size} bytes of errors", detail)


def interrupt(number, _):
    for name in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    raise Stopped(number)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if "--" in argv else len(argv)
    command = argv[split + 1:]
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     usage="%(prog)s {codex,claude} [--expect UUID] (-- COMMAND ... | --file PATH)")
    parser.add_argument("peer", choices=("codex", "claude"), help="CLI that answers")
    parser.add_argument("--expect", metavar="UUID", help="Exact peer ID, required on resume")
    parser.add_argument("--file", type=Path, help="Reduce output already saved by a finished job")
    args = parser.parse_args(argv[:split])
    if bool(command) == bool(args.file):
        parser.error("Pass either a peer command after -- or --file")
    expected = identity(args.expect)
    if args.expect is not None and not expected:
        parser.error("--expect needs a full UUID")
    if command:
        try:
            command = check_command(args.peer, command, expected)
        except ValueError as exc:
            parser.error(f"Nothing was sent: {exc}")
        if sys.stdin is None or sys.stdin.isatty():
            parser.error("Send the question on stdin")
    try:
        if args.file:
            try:
                stream = args.file.open("rb")
            except OSError as exc:
                raise NotSent(f"Saved output is unreadable ({type(exc).__name__})") from None
            with stream:
                result = reduce(args.peer, stream, expected)
        else:
            command = resolve(command)
            for name in ("SIGINT", "SIGTERM", "SIGHUP"):
                if hasattr(signal, name):
                    signal.signal(getattr(signal, name), interrupt)
            result = ask(args.peer, command, expected)
    except NotSent as exc:
        print(f"{exc}. No answer accepted.", file=sys.stderr)
        return 2
    except Stopped as exc:
        print("Stopped. The peer may have received the question. Do not resend automatically.", file=sys.stderr)
        return 128 + exc.args[0]
    except Failed as exc:
        print(f"{exc}. Possible cause: {cause(exc.detail)}. Raw details are omitted.\n"
              "Delivery is uncertain. Do not resend automatically.", file=sys.stderr)
        return 1
    except Exception as exc:  # A traceback could show raw peer output.
        print(f"The helper failed ({type(exc).__name__}). Delivery is uncertain. "
              "Do not resend automatically.", file=sys.stderr)
        return 1
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
