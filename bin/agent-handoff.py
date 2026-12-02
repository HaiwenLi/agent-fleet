#!/usr/bin/env python3
r"""agent-handoff.py — one command OpenCode and Cursor both run to pass work.

Run it from the project directory (any git repo on this machine). It talks
to the palace logstream through the mempalace CLI, so a harness with no
MemPalace MCP can still send, read, and close a task.

    python ~/.agents/bin/agent-handoff.py send --from windows-opencode --to windows-cursor --goal "..." --done "..."
    python ~/.agents/bin/agent-handoff.py inbox --agent windows-cursor
    python ~/.agents/bin/agent-handoff.py reply --agent windows-cursor --event <id> --body "..."
    python ~/.agents/bin/agent-handoff.py ack --agent windows-cursor --event <id> --status applied
    python ~/.agents/bin/agent-handoff.py selftest

send reads that repo's branch and HEAD. A missing origin is fine.
inbox lists task.request events for that identity which have no terminal
ack (applied, failed, blocked, superseded). A claimed ack stays listed.
A terminal ack closes the request when ack_of is that request, and also
when the ack shares the request's correlation_id. The live round acks the
task.reply, not the request, and both share one correlation.
reply appends task.reply on that correlation, then acks the reply.
ack appends event.ack. It does not edit the original event.

Exit: 0 ok, 1 the palace command failed, 2 bad args, 4 git or mempalace missing.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TERMINAL = frozenset({"applied", "failed", "blocked", "superseded"})
ACK_STATUS = TERMINAL | {"claimed"}
KEEP = (
    "id",
    "from_agent",
    "to_agent",
    "correlation_id",
    "stream",
    "topic",
    "branch",
    "base_commit",
    "status",
    "body",
    "created_at",
)


def _emit(payload: dict, code: int) -> int:
    # ASCII-safe JSON. A pwsh pipe decodes the CLI's stdout with the console
    # code page and will mojibake UTF-8 Chinese (LESSONS 2026-12-02).
    print(json.dumps(payload))
    return code


def _mempalace() -> str | None:
    return shutil.which("mempalace")


def _spawn_mempalace(argv: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Run the CLI and decode its stdout as UTF-8.

    On this Windows host, text=True uses the console code page (gbk). The CLI
    writes UTF-8, including Chinese stored in the logstream, and that decode
    raises before any JSON is parsed.
    """
    exe = _mempalace()
    if not exe:
        return None
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [exe, *argv],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
    )


def project_facts(repo: Path) -> tuple[str, str, str]:
    """Return (project name, branch, full commit) or raise ValueError."""
    top = _git(repo, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise ValueError("not_a_repo")
    root = Path(top.stdout.strip())
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    commit = _git(root, "rev-parse", "HEAD")
    if branch.returncode != 0 or commit.returncode != 0:
        raise ValueError("no_commit")
    name = branch.stdout.strip()
    sha = commit.stdout.strip()
    if name == "HEAD":
        raise ValueError("detached")
    if len(sha) < 7 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("bad_commit")
    return root.name, name, sha


def ack_of(event: dict) -> str | None:
    meta = event.get("metadata") or {}
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except json.JSONDecodeError:
            return None
    if isinstance(meta, dict):
        target = meta.get("ack_of")
        if isinstance(target, str) and target:
            return target
    return None


def correlation_id(event: dict) -> str | None:
    value = event.get("correlation_id")
    if isinstance(value, str) and value:
        return value
    return None


def open_requests(events: list[dict]) -> list[dict]:
    """task.request rows with no terminal ack on the request or its correlation."""
    closed_ids: set[str] = set()
    closed_correlations: set[str] = set()
    for event in events:
        if event.get("type") != "event.ack":
            continue
        if event.get("status") not in TERMINAL:
            continue
        target = ack_of(event)
        if target:
            closed_ids.add(target)
        corr = correlation_id(event)
        if corr:
            closed_correlations.add(corr)
    open_rows = []
    for event in events:
        if event.get("type") != "task.request":
            continue
        if event.get("id") in closed_ids:
            continue
        corr = correlation_id(event)
        if corr and corr in closed_correlations:
            continue
        open_rows.append(event)
    return open_rows


def reply_append_argv(request: dict, agent: str, body: str, status: str) -> list[str]:
    """Argv for mempalace logstream append of one task.reply. No I/O."""
    stream = request.get("stream") if isinstance(request.get("stream"), str) else ""
    room = request.get("room") if isinstance(request.get("room"), str) and request.get("room") else "delegation"
    corr = correlation_id(request) or ""
    to_agent = request.get("from_agent") if isinstance(request.get("from_agent"), str) else ""
    if not stream or not corr or not to_agent or not body.strip():
        raise ValueError("bad_request")
    argv = [
        "logstream",
        "append",
        "--json",
        "--type",
        "task.reply",
        "--stream",
        stream,
        "--room",
        room,
        "--from-agent",
        agent,
        "--to-agent",
        to_agent,
        "--correlation-id",
        corr,
        "--status",
        status,
        "--body",
        body,
    ]
    branch = request.get("branch")
    if isinstance(branch, str) and branch:
        argv.extend(["--branch", branch])
    commit = request.get("base_commit")
    if isinstance(commit, str) and commit:
        argv.extend(["--base-commit", commit])
    topic = request.get("topic")
    if isinstance(topic, str) and topic:
        argv.extend(["--topic", topic])
    return argv


def _parse_json(text: str) -> dict:
    start = text.find("{")
    if start < 0:
        raise ValueError("no json from mempalace")
    parsed = json.loads(text[start:])
    if not isinstance(parsed, dict):
        raise ValueError("mempalace json was not an object")
    return parsed


def _run_mempalace(argv: list[str], dry_run: bool) -> int:
    if dry_run:
        return _emit({"ok": True, "dry_run": True, "argv": argv}, 0)
    proc = _spawn_mempalace(argv)
    if proc is None:
        return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": err[:500]}, 1)
    try:
        payload = _parse_json(proc.stdout)
    except ValueError:
        sys.stdout.write(proc.stdout)
        if proc.stdout and not proc.stdout.endswith("\n"):
            sys.stdout.write("\n")
        return 0
    return _emit(payload, 0)


def cmd_send(args: argparse.Namespace) -> int:
    try:
        project, branch, commit = project_facts(Path(args.repo))
    except ValueError as exc:
        return _emit({"ok": False, "reason": str(exc)}, 4)
    if args.project:
        project = args.project
    argv = [
        "task",
        "create",
        "--json",
        "--project",
        project,
        "--from-agent",
        args.from_agent,
        "--to-agent",
        args.to_agent,
        "--goal",
        args.goal,
        "--done",
        args.done,
        "--branch",
        branch,
        "--base-commit",
        commit,
    ]
    return _run_mempalace(argv, args.dry_run)


def _list(argv_tail: list[str]) -> dict:
    proc = _spawn_mempalace(argv_tail)
    if proc is None:
        raise RuntimeError("mempalace_missing")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(detail[:500] or "mempalace_failed")
    try:
        return _parse_json(proc.stdout or "")
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def cmd_inbox(args: argparse.Namespace) -> int:
    limit = str(args.limit)
    try:
        requests = _list(
            [
                "logstream",
                "list",
                "--json",
                "--type",
                "task.request",
                "--to-agent",
                args.agent,
                "--limit",
                limit,
                "--order",
                "desc",
            ]
        )
        acks = _list(
            [
                "logstream",
                "list",
                "--json",
                "--type",
                "event.ack",
                "--limit",
                "500",
                "--order",
                "desc",
            ]
        )
    except RuntimeError as exc:
        reason = str(exc)
        if reason == "mempalace_missing":
            return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    events = list(requests.get("events") or []) + list(acks.get("events") or [])
    slim = []
    for event in open_requests(events):
        slim.append({key: event.get(key) for key in KEEP})
    return _emit({"ok": True, "agent": args.agent, "open": slim, "count": len(slim)}, 0)


def _call_mempalace(argv: list[str]) -> dict:
    proc = _spawn_mempalace(argv)
    if proc is None:
        raise RuntimeError("mempalace_missing")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(detail[:500] or "mempalace_failed")
    try:
        return _parse_json(proc.stdout or "")
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def cmd_reply(args: argparse.Namespace) -> int:
    try:
        listed = _list(
            [
                "logstream",
                "list",
                "--json",
                "--type",
                "task.request",
                "--limit",
                "500",
                "--order",
                "desc",
            ]
        )
    except RuntimeError as exc:
        reason = str(exc)
        if reason == "mempalace_missing":
            return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    request = next(
        (event for event in (listed.get("events") or []) if event.get("id") == args.event),
        None,
    )
    if request is None:
        return _emit({"ok": False, "reason": "request_not_found", "event": args.event}, 1)
    try:
        argv = reply_append_argv(request, args.agent, args.body, args.status)
    except ValueError:
        return _emit({"ok": False, "reason": "bad_request", "event": args.event}, 2)
    if args.dry_run:
        return _emit({"ok": True, "dry_run": True, "argv": argv, "ack_status": "applied"}, 0)
    try:
        reply = _call_mempalace(argv)
    except RuntimeError as exc:
        reason = str(exc)
        if reason == "mempalace_missing":
            return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    reply_id = reply.get("id")
    if not isinstance(reply_id, str) or not reply_id:
        return _emit({"ok": False, "reason": "reply_missing_id", "reply": reply}, 1)
    ack_argv = [
        "logstream",
        "ack",
        "--json",
        "--from-agent",
        args.agent,
        "--status",
        "applied",
        reply_id,
    ]
    try:
        ack = _call_mempalace(ack_argv)
    except RuntimeError as exc:
        return _emit(
            {"ok": False, "reason": "ack_failed", "reply": reply, "detail": str(exc)},
            1,
        )
    return _emit({"ok": True, "reply": reply, "ack": ack}, 0)


def cmd_ack(args: argparse.Namespace) -> int:
    argv = [
        "logstream",
        "ack",
        "--json",
        "--from-agent",
        args.agent,
        "--status",
        args.status,
        args.event,
    ]
    if args.body:
        argv.extend(["--body", args.body])
    return _run_mempalace(argv, args.dry_run)


def selftest() -> int:
    sample = [
        {"id": "evt_a", "type": "task.request", "status": "open"},
        {"id": "evt_b", "type": "task.request", "status": "open"},
        {
            "id": "ack_a",
            "type": "event.ack",
            "status": "applied",
            "metadata": {"ack_of": "evt_a"},
        },
        {
            "id": "ack_b",
            "type": "event.ack",
            "status": "claimed",
            "correlation_id": "task_b",
            "metadata": {"ack_of": "evt_b"},
        },
        {
            "id": "evt_c",
            "type": "task.request",
            "status": "open",
            "correlation_id": "review_1",
        },
        {
            "id": "ack_c",
            "type": "event.ack",
            "status": "applied",
            "correlation_id": "review_1",
            "metadata": {"ack_of": "reply_c"},
        },
    ]
    sample[1]["correlation_id"] = "task_b"
    if [event["id"] for event in open_requests(sample)] != ["evt_b"]:
        return _emit({"ok": False, "selftest": "open_requests"}, 1)
    try:
        reply_argv = reply_append_argv(
            {
                "stream": "project/demo",
                "room": "delegation",
                "from_agent": "windows-opencode",
                "correlation_id": "review_1",
                "branch": "main",
                "base_commit": "abc1234",
            },
            "windows-cursor",
            "verdict",
            "ready",
        )
    except ValueError:
        return _emit({"ok": False, "selftest": "reply_argv"}, 1)
    if (
        "task.reply" not in reply_argv
        or "review_1" not in reply_argv
        or "windows-opencode" not in reply_argv
        or "project/demo" not in reply_argv
    ):
        return _emit({"ok": False, "selftest": "reply_argv", "argv": reply_argv}, 1)

    script = str(Path(__file__).resolve())
    bad = subprocess.run([sys.executable, script, "send"], capture_output=True, text=True)
    if bad.returncode != 2:
        return _emit({"ok": False, "selftest": "bad_args", "rc": bad.returncode}, 1)

    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp) / "empty"
        empty.mkdir()
        missing = subprocess.run(
            [
                sys.executable,
                script,
                "send",
                "--from",
                "windows-opencode",
                "--to",
                "windows-cursor",
                "--goal",
                "g",
                "--done",
                "d",
                "--repo",
                str(empty),
                "--dry-run",
            ],
            capture_output=True,
            text=True,
        )
        if missing.returncode != 4 or "not_a_repo" not in missing.stdout:
            return _emit({"ok": False, "selftest": "not_a_repo", "rc": missing.returncode}, 1)

        repo = Path(tmp) / "demo"
        repo.mkdir()
        env = {
            **dict(**{k: v for k, v in __import__("os").environ.items()}),
            "GIT_AUTHOR_NAME": "fleet",
            "GIT_AUTHOR_EMAIL": "fleet",
            "GIT_COMMITTER_NAME": "fleet",
            "GIT_COMMITTER_EMAIL": "fleet",
        }
        for args in (
            ["init"],
            ["add", "-A"],
            ["commit", "--allow-empty", "-m", "init"],
        ):
            made = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=env)
            if made.returncode != 0 and args[0] != "add":
                return _emit({"ok": False, "selftest": "git_init", "detail": made.stderr[-300:]}, 1)
        sha = _git(repo, "rev-parse", "HEAD").stdout.strip()
        sent = subprocess.run(
            [
                sys.executable,
                script,
                "send",
                "--from",
                "windows-opencode",
                "--to",
                "windows-cursor",
                "--goal",
                "pass the plan",
                "--done",
                "plan file exists",
                "--repo",
                str(repo),
                "--dry-run",
            ],
            capture_output=True,
            text=True,
        )
        if sent.returncode != 0:
            return _emit({"ok": False, "selftest": "dry_run", "rc": sent.returncode, "out": sent.stdout[-300:]}, 1)
        payload = json.loads(sent.stdout)
        argv = payload.get("argv") or []
        if "create" not in argv or sha not in argv or "demo" not in argv:
            return _emit({"ok": False, "selftest": "argv", "argv": argv}, 1)

    return _emit({"ok": True, "selftest": "passed"}, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pass a project task between agents on this machine.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    send = sub.add_parser("send")
    send.add_argument("--from", dest="from_agent", required=True)
    send.add_argument("--to", dest="to_agent", required=True)
    send.add_argument("--goal", required=True)
    send.add_argument("--done", required=True)
    send.add_argument("--repo", default=".")
    send.add_argument("--project", default="")
    send.add_argument("--dry-run", action="store_true")

    inbox = sub.add_parser("inbox")
    inbox.add_argument("--agent", required=True)
    inbox.add_argument("--limit", type=int, default=50)

    reply = sub.add_parser("reply")
    reply.add_argument("--agent", required=True)
    reply.add_argument("--event", required=True)
    reply.add_argument("--body", required=True)
    reply.add_argument("--status", default="ready")
    reply.add_argument("--dry-run", action="store_true")

    ack = sub.add_parser("ack")
    ack.add_argument("--agent", required=True)
    ack.add_argument("--event", required=True)
    ack.add_argument("--status", default="applied", choices=sorted(ACK_STATUS))
    ack.add_argument("--body", default="")
    ack.add_argument("--dry-run", action="store_true")

    sub.add_parser("selftest")
    args = parser.parse_args(argv)
    if args.cmd == "selftest":
        return selftest()
    if args.cmd == "send":
        return cmd_send(args)
    if args.cmd == "inbox":
        return cmd_inbox(args)
    if args.cmd == "reply":
        return cmd_reply(args)
    return cmd_ack(args)


if __name__ == "__main__":
    sys.exit(main())
