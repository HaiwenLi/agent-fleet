#!/usr/bin/env python3
r"""agent-handoff.py — one command OpenCode and Cursor both run to pass work.

Run it from the project directory (any git repo on this machine). It talks
to the palace logstream through the mempalace CLI, so a harness with no
MemPalace MCP can still send, read, and close a task.

    python ~/.agents/bin/agent-handoff.py send --from windows-opencode --to windows-cursor --goal "..." --done "..."
    python ~/.agents/bin/agent-handoff.py inbox --agent windows-cursor
    python ~/.agents/bin/agent-handoff.py reply --agent windows-cursor --event <id> --body "..."
    python ~/.agents/bin/agent-handoff.py ack --agent windows-cursor --event <id> --status applied
    python ~/.agents/bin/agent-handoff.py watch --agent windows-cursor --workspace <projects-root>
    python ~/.agents/bin/agent-handoff.py selftest
    python ~/.agents/bin/agent-handoff.py install-check

send reads that repo's branch and HEAD. A missing origin is fine.
inbox lists task.request events for that identity which have no terminal
ack (applied, failed, blocked, superseded). A claimed ack stays listed.
A terminal ack closes the request when ack_of is that request, and also
when the ack shares the request's correlation_id. The live round acks the
task.reply, not the request, and both share one correlation.
Lists are paged with --before-event-id. The palace's default page is 50
rows and it clamps --limit at 500 (min(limit, MAX_LIST_LIMIT), a clamp,
not an error), so one page can drop an older terminal ack and a finished
request would look open again. The request list and the ack list run at
the same time. Once a full ack page is older than every request just
read, later ack pages are skipped. --limit caps how many open rows are
printed. It does not cap the scan.
watch re-reads the acks when it is about to launch, not once at start: a
terminal ack appended while the watch was up (the normal case for an
inbound task.reply, which reply acks at once) would otherwise be invisible
and the watch would start an agent for an event that is already closed.
Which harnesses a watch can start, the wake types, and the timeout/hold
defaults come from ~/.mempalace/watch/config.json (--config), not the code.
reply appends task.reply on that correlation, then acks the reply.
ack appends event.ack. It does not edit the original event.

Exit: 0 ok, 1 blocked/held/palace-failed, 2 bad args or bad config, 4 io/git/mempalace missing, 130 interrupt.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import errno
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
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
INSTALL_FILES = ("agent-lease.py", "agent-worktree.py", "agent-handoff.py", "fleet_common.py")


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
    try:
        return subprocess.run(
            [*_command(exe), *argv],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
    except FileNotFoundError:
        return None
    except OSError as exc:
        return subprocess.CompletedProcess([*_command(exe), *argv], 1, "", str(exc))


def _opt(flag: str, value: str) -> list[str]:
    return [f"{flag}={value}"] if value.startswith("-") else [flag, value]


def _pos(value: str) -> list[str]:
    return ["--", value] if value.startswith("-") else [value]


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(
            ["git", "-C", str(repo), *args], 127, "", f"git_missing: {exc}"
        )


def project_facts(repo: Path) -> tuple[str, str, str]:
    """Return (project name, branch, full commit) or raise ValueError."""
    top = _git(repo, "rev-parse", "--show-toplevel")
    if top.returncode == 127 and top.stderr.startswith("git_missing:"):
        raise ValueError("git_missing")
    if top.returncode != 0:
        raise ValueError("not_a_repo")
    root = Path(top.stdout.strip()).resolve()
    project_name = root.name
    gd_proc = _git(root, "rev-parse", "--git-dir")
    cd_proc = _git(root, "rev-parse", "--git-common-dir")
    if gd_proc.returncode == 0 and cd_proc.returncode == 0:
        gd_raw = Path(gd_proc.stdout.strip())
        cd_raw = Path(cd_proc.stdout.strip())
        gd = (root / gd_raw).resolve() if not gd_raw.is_absolute() else gd_raw.resolve()
        cd = (root / cd_raw).resolve() if not cd_raw.is_absolute() else cd_raw.resolve()
        if gd != cd:
            if cd.name == ".git" and cd.parent.is_dir():
                project_name = cd.parent.resolve().name
            elif cd.name.endswith(".git") and len(cd.name) > 4:
                project_name = cd.name[:-4]
            else:
                wt_proc = _git(root, "worktree", "list", "--porcelain")
                if wt_proc.returncode == 0:
                    for line in wt_proc.stdout.splitlines():
                        if line.startswith("worktree "):
                            candidate = Path(line.split(" ", 1)[1]).resolve()
                            if candidate.is_dir():
                                project_name = candidate.name
                            break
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
    return project_name, name, sha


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


def finished_event(event: dict, acks: list[dict]) -> bool:
    """A terminal ack already names this event, or closes this request's correlation.

    The log row is not deleted and its status is not rewritten. The watch must
    not start an agent for it.
    """
    eid = event.get("id") if isinstance(event.get("id"), str) else ""
    if not eid:
        return False
    corr = correlation_id(event) if event.get("type") == "task.request" else None
    for ack in acks:
        if ack.get("type") != "event.ack" or ack.get("status") not in TERMINAL:
            continue
        if ack_of(ack) == eid:
            return True
        if corr and correlation_id(ack) == corr:
            return True
    return False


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


def reply_append_argv(
    request: dict,
    agent: str,
    body: str,
    status: str,
    body_file: Path | None = None,
) -> list[str]:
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
        *_opt("--stream", stream),
        *_opt("--room", room),
        *_opt("--from-agent", agent),
        *_opt("--to-agent", to_agent),
        *_opt("--correlation-id", corr),
        *_opt("--status", status),
    ]
    if body_file is not None:
        argv.extend(["--body-file", str(body_file)])
    else:
        argv.extend(_opt("--body", body))
    branch = request.get("branch")
    if isinstance(branch, str) and branch:
        argv.extend(_opt("--branch", branch))
    commit = request.get("base_commit")
    if isinstance(commit, str) and commit:
        argv.extend(_opt("--base-commit", commit))
    topic = request.get("topic")
    if isinstance(topic, str) and topic:
        argv.extend(_opt("--topic", topic))
    return argv


def _parse_json(text: str) -> dict:
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        start = text.find("{", pos)
        if start < 0:
            raise ValueError("no json from mempalace")
        try:
            parsed, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pos = start + 1
            continue
        if isinstance(parsed, dict) and not text[end:].strip():
            return parsed
        pos = start + 1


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
        return _emit(
            {"ok": False, "reason": "mempalace_bad_json", "detail": (proc.stdout or "")[:300]},
            1,
        )
    return _emit(payload, 0)


def cmd_send(args: argparse.Namespace) -> int:
    from_agent = args.from_agent.strip()
    to_agent = args.to_agent.strip()
    if not from_agent or not to_agent or not args.goal.strip() or not args.done.strip() or not args.repo.strip():
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    try:
        project, branch, commit = project_facts(Path(args.repo))
    except ValueError as exc:
        return _emit({"ok": False, "reason": str(exc)}, 4)
    if args.project.strip():
        project = args.project.strip()
    base = [
        "task",
        "create",
        "--json",
        *_opt("--project", project),
        *_opt("--from-agent", from_agent),
        *_opt("--to-agent", to_agent),
        *_opt("--branch", branch),
        *_opt("--base-commit", commit),
    ]
    if args.dry_run:
        # Inline goal/done so the printed argv is self-contained. A long body
        # only risks the real Windows command line (8191 chars), which uses
        # the file form below.
        return _run_mempalace([*base, *_opt("--goal", args.goal), *_opt("--done", args.done)], dry_run=True)
    try:
        with tempfile.TemporaryDirectory(prefix="agent-handoff-") as td:
            goal_file = Path(td) / "goal.txt"
            done_file = Path(td) / "done.txt"
            goal_file.write_text(args.goal, encoding="utf-8")
            done_file.write_text(args.done, encoding="utf-8")
            return _run_mempalace(
                [*base, "--goal-file", str(goal_file), "--done-file", str(done_file)],
                dry_run=False,
            )
    except OSError as exc:
        return _emit({"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4)


def list_all(fetch, base: list[str], page_size: int = 500, older_than=None) -> list[dict]:
    """Every event matching base, newest first.

    fetch(argv) returns one palace page. The palace's default page is 50
    rows and it clamps any --limit at 500 (min(limit, MAX_LIST_LIMIT), a
    clamp, not an error), so the caller asks for 500 — the largest page
    there is — and a full page is continued with --before-event-id
    (strictly older in append order). A short page, an empty page, or a
    cursor that does not move ends the walk. older_than(last_event) is
    checked only after a full page: when it is true, the next page is
    older still and is not fetched. Events already on the page stay.
    """
    if page_size < 1:
        raise ValueError("page_size")
    rows: list[dict] = []
    seen: set[str] = set()
    before: str | None = None
    while True:
        argv = [*base, "--limit", str(page_size), "--order", "desc"]
        if before:
            argv.extend(["--before-event-id", before])
        page = fetch(argv)
        raw_events = page.get("events")
        if raw_events is None:
            raw_events = []
        if not isinstance(raw_events, list):
            raise RuntimeError("bad_events_payload")
        events = [ev for ev in raw_events if isinstance(ev, dict)]
        if not events:
            break
        for event in events:
            eid = event.get("id")
            if isinstance(eid, str) and eid in seen:
                continue
            if isinstance(eid, str):
                seen.add(eid)
            rows.append(event)
        last = events[-1]
        last_id = last.get("id")
        if not isinstance(last_id, str) or last_id == before or len(events) < page_size:
            break
        if older_than is not None and older_than(last):
            break
        before = last_id
    return rows


ACK_LIST_ARGV = ["logstream", "list", "--json", "--type", "event.ack"]


def acks_since(fetch, event: dict, page_size: int = 500) -> list[dict]:
    """The acks that can still close `event`, read now rather than at start.

    An ack is appended after the event it closes, so the palace's
    --since-created-at (at or after the event's stamp) bounds the walk to
    exactly the acks that could name it. A row without a stamp cannot be
    bounded, so the whole ack log is read.
    """
    base = [*ACK_LIST_ARGV]
    stamp = event.get("created_at")
    if isinstance(stamp, str) and stamp:
        base.extend(["--since-created-at", stamp])
    return list_all(fetch, base, page_size=page_size)


def _parse_iso_ts(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def oldest_created_at(events: list[dict]) -> datetime | None:
    """Earliest created_at as UTC datetime, or None if any row has no valid stamp.

    A missing or unparseable stamp means the caller cannot prove a cutoff, so
    it must read the rest of the log.
    """
    stamps: list[datetime] = []
    for event in events:
        dt = _parse_iso_ts(event.get("created_at"))
        if dt is None:
            return None
        stamps.append(dt)
    if not stamps:
        return None
    return min(stamps)


def inbox_lists(fetch, agent: str) -> tuple[list[dict], list[dict]]:
    """Request rows for agent, and the acks that can close them.

    The two palace reads overlap. After the request read publishes its
    oldest created_at, a later full ack page older than that stamp is
    skipped. An ack is appended after its request, so an older stamp
    cannot close one of these requests. When there are zero requests, no
    further ack pages are needed.
    """
    req_base = [
        "logstream",
        "list",
        "--json",
        "--type",
        "task.request",
        "--to-agent",
        agent,
    ]
    ack_base = ACK_LIST_ARGV
    cutoff: dict[str, object] = {"at": None, "empty": False}
    ready = threading.Event()

    def fetch_requests() -> list[dict]:
        try:
            rows = list_all(fetch, req_base)
            if not rows:
                cutoff["empty"] = True
            else:
                oldest = oldest_created_at(rows)
                cutoff["at"] = oldest - timedelta(seconds=1) if isinstance(oldest, datetime) else None
            return rows
        except BaseException:
            cutoff["empty"] = True
            raise
        finally:
            ready.set()

    def ack_is_older(event: dict) -> bool:
        if not ready.is_set():
            return False
        if cutoff["empty"]:
            return True
        at = cutoff["at"]
        if not isinstance(at, datetime):
            return False
        dt = _parse_iso_ts(event.get("created_at"))
        if dt is None:
            return False
        return dt < at

    def fetch_acks() -> list[dict]:
        return list_all(fetch, ack_base, older_than=ack_is_older)

    with ThreadPoolExecutor(max_workers=2) as pool:
        req_job = pool.submit(fetch_requests)
        ack_job = pool.submit(fetch_acks)
        return req_job.result(), ack_job.result()


WAKE_TYPES = frozenset({"task.request", "task.reply"})

# Launcher command templates. Each key is an identity suffix; placeholders are
# {repo}, {prompt_file}, {prompt_text}. The dict (not the code) is the source of
# truth for which harnesses a watch can start, so adding kimi/pi is a config
# edit, not a script edit.
DEFAULT_LAUNCHERS = {
    "-cursor": ["cursor-agent", "--cwd", "{repo}", "--always-approve", "--prompt-file", "{prompt_file}"],
    "-opencode": ["opencode", "run", "--auto", "{prompt_text}"],
}

DEFAULT_CONFIG = {
    "launchers": DEFAULT_LAUNCHERS,
    "wake_types": ["task.request", "task.reply"],
    "allowed_senders": [],
    "child_timeout": 3600,
    "hold_limit": 3,
}

DEFAULT_CONFIG_PATH = Path.home() / ".mempalace" / "watch" / "config.json"


def _load_config_with_error(path: Path) -> tuple[dict, str | None]:
    """Merge a user config over the defaults and report parse/read errors."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if not path.exists():
        return cfg, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return cfg, str(exc)[:300]
    if not isinstance(data, dict):
        return cfg, "config root must be a JSON object"
    if isinstance(data.get("launchers"), dict):
        merged = dict(DEFAULT_LAUNCHERS)
        for key, value in data["launchers"].items():
            if (
                isinstance(key, str)
                and key
                and isinstance(value, list)
                and value
                and all(isinstance(p, str) for p in value)
                and value[0].strip()
            ):
                merged[key] = value
        cfg["launchers"] = merged
    if isinstance(data.get("wake_types"), list):
        cfg["wake_types"] = [t.strip() for t in data["wake_types"] if isinstance(t, str) and t.strip()]
    if "allowed_senders" in data:
        raw_allowed = data["allowed_senders"]
        if not isinstance(raw_allowed, list) or any(not isinstance(s, str) for s in raw_allowed):
            return cfg, "allowed_senders must be a list of non-empty strings"
        cleaned = [s.strip() for s in raw_allowed if s.strip()]
        if raw_allowed and not cleaned:
            return cfg, "allowed_senders must not contain only blank entries"
        cfg["allowed_senders"] = cleaned
    timeout = data.get("child_timeout")
    if not isinstance(timeout, bool) and isinstance(timeout, int) and timeout > 0:
        cfg["child_timeout"] = timeout
    hlimit = data.get("hold_limit")
    if not isinstance(hlimit, bool) and isinstance(hlimit, int) and hlimit >= 0:
        cfg["hold_limit"] = hlimit
    return cfg, None


def _load_config(path: Path) -> dict:
    """Merge a user config over the defaults; a missing or broken file falls back."""
    cfg, _ = _load_config_with_error(path)
    return cfg


_PLACEHOLDER_RE = re.compile(r"\{(?:repo|prompt_file|prompt_text)\}")


def _render_argv(template: list[str], repo: Path, prompt_file: Path, prompt_text: str) -> list[str]:
    values = {
        "{repo}": str(repo),
        "{prompt_file}": str(prompt_file),
        "{prompt_text}": prompt_text,
    }
    return [_PLACEHOLDER_RE.sub(lambda m: values[m.group(0)], piece) for piece in template]


def project_slug(value: str) -> str:
    """Same routing slug mempalace task create stores in project/<slug>.

    The palace's task_slug falls back to "project" when a name has no
    [a-z0-9] characters (mempalace/tasks.py: task_slug(project,
    fallback="project")), so a Chinese-only repo name routes to
    project/project. Mirror that fallback or the watch skips such a repo's
    mail forever (P8).
    """
    slug = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return slug[:40].rstrip("_") or "project"


def stream_project(stream: object) -> str | None:
    if not isinstance(stream, str) or not stream.startswith("project/"):
        return None
    slug = stream[len("project/") :]
    return slug or None


def match_repo(workspace: Path, stream: object) -> tuple[str, Path | None]:
    """Return (one|none|several|bad_stream, repo)."""
    slug = stream_project(stream)
    if slug is None:
        return "bad_stream", None
    if not workspace.is_dir():
        return "none", None
    matches = []
    try:
        entries = list(workspace.iterdir())
    except OSError:
        return "none", None
    for child in entries:
        if child.name.startswith("."):
            continue
        try:
            is_dir = child.is_dir()
        except OSError:
            continue
        if is_dir and project_slug(child.name) == slug:
            matches.append(child)
    if len(matches) == 1:
        return "one", matches[0]
    if not matches:
        return "none", None
    git_matches = [m for m in matches if (m / ".git").exists()]
    if len(git_matches) == 1:
        return "one", git_matches[0]
    return "several", None


def wake_prompt(event: dict, agent: str, repo: str) -> str:
    eid = event.get("id")
    kind = event.get("type")
    lines = [
        "Fleet watch delivered this logstream event.",
        f"id: {eid}",
        f"type: {kind}",
        f"repo: {repo}",
        f"correlation_id: {event.get('correlation_id')}",
        f"branch: {event.get('branch')}",
        f"base_commit: {event.get('base_commit')}",
    ]
    if kind == "task.request":
        lines.append("The watch already claimed this request. Do not claim it again.")
        lines.append(
            "When the work is done, run: "
            f"python ~/.agents/bin/agent-handoff.py reply --agent {agent} --event {eid} --body \"...\""
        )
    else:
        lines.append("This reply may already be acked by its sender; check before acting.")
        lines.append(
            "Close it with: "
            f"python ~/.agents/bin/agent-handoff.py ack --agent {agent} --event {eid} --status applied"
        )
    lines.append(f"You are {agent}. Do not start another watch.")
    lines.append("")
    lines.append(str(event.get("body") or ""))
    return "\n".join(lines) + "\n"


def launcher_argv(
    agent: str,
    repo: Path,
    prompt_file: Path,
    prompt_text: str,
    launchers: dict[str, list[str]] | None = None,
) -> list[str] | None:
    """Argv before resolving .ps1 wrappers. None means no configured launcher matches."""
    launchers = launchers if launchers is not None else DEFAULT_LAUNCHERS
    for suffix, template in sorted(launchers.items(), key=lambda kv: len(kv[0]), reverse=True):
        if suffix and agent.endswith(suffix):
            return _render_argv(template, repo, prompt_file, prompt_text)
    return None


def launcher_matches(agent: str, launchers: dict[str, list[str]] | None = None) -> bool:
    """True when a configured launcher's suffix matches this identity."""
    launchers = launchers if launchers is not None else DEFAULT_LAUNCHERS
    return any(bool(suffix) and agent.endswith(suffix) for suffix in launchers)


def plan_wake(event: dict, workspace: Path, skipped: dict[str, dict], wake_types=WAKE_TYPES) -> dict:
    eid = event.get("id") if isinstance(event.get("id"), str) else ""
    if not eid or eid in skipped or event.get("type") not in wake_types:
        return {"action": "ignore", "event": eid}
    reason, repo = match_repo(workspace, event.get("stream"))
    if reason != "one" or repo is None:
        return {"action": "skip", "event": eid, "reason": reason}
    return {"action": "launch", "event": eid, "repo": str(repo), "type": event.get("type")}


def _command(name: str) -> list[str]:
    found = shutil.which(name)
    if not found:
        return [name]
    lower = found.lower()
    if lower.endswith((".cmd", ".bat")):
        return ["cmd", "/c", found]
    if lower.endswith(".ps1"):
        return ["powershell", "-NoProfile", "-File", found]
    return [found]


_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)
_LOG_LOCK = threading.Lock()


def safe_name(value: str) -> str:
    """One file name under a directory we own: no separators, no traversal.

    Used for every name this script builds from log data or an identity, so
    an event id cannot write outside the log dir or hit Windows reserved names.
    """
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    if not cleaned:
        return "event"
    head = cleaned.split(".", 1)[0].lower()
    if head in _WIN_RESERVED:
        cleaned = "evt_" + cleaned
    if len(cleaned) > 100:
        digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:12]
        cleaned = f"{cleaned[:80]}_{digest}"
    return cleaned


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _watch_line(log_dir: Path, record: dict) -> None:
    record["ts"] = _utc_stamp()
    line = json.dumps(record)
    with _LOG_LOCK:
        print(line, flush=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / "watch.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def _load_skips(path: Path) -> dict[str, dict] | None:
    """Event ids this watch will not deliver again, with why and when.

    New format is a dict {id: {"reason": ..., "at": ...}}. A legacy list of
    ids is still read so an old skip file is not dropped on upgrade.
    None means the file exists but is unreadable and must not be overwritten.
    """
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(data, dict):
        return {
            key: value
            for key, value in data.items()
            if isinstance(key, str) and isinstance(value, dict)
        }
    if isinstance(data, list):
        return {item: {"reason": "legacy", "at": ""} for item in data if isinstance(item, str)}
    return None


def _save_skips(path: Path, skipped: dict[str, dict]) -> None:
    _save_json(path, skipped, indent=2, sort_keys=True)


INTERRUPT_RC = 130


def _save_json(
    path: Path,
    payload: object,
    indent: int | None = None,
    sort_keys: bool = False,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=indent, sort_keys=sort_keys)
        for attempt in range(3):
            try:
                os.replace(tmp_path, path)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 2:
                    raise
                time.sleep(0.05)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _pending_path(skip_path: Path) -> Path:
    stem = skip_path.stem
    if stem.endswith(".skip"):
        stem = stem[: -len(".skip")]
    return skip_path.with_name(stem + ".pending.json")


def load_pending(path: Path) -> list[dict] | None:
    """Return owed events. None means the file is unreadable and must not be overwritten."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if isinstance(data, list) and all(isinstance(item, dict) for item in data):
        return data
    return None


def remember_event(path: Path, pending: list[dict], event: dict) -> list[dict]:
    """Append event and flush before the caller handles it. A later crash still owes it."""
    eid = event.get("id")
    if not isinstance(eid, str) or not eid:
        return pending
    if any(item.get("id") == eid for item in pending):
        return pending
    stored = [*pending, event]
    _save_json(path, stored)
    return stored


def forget_event(path: Path, pending: list[dict], eid: str) -> list[dict]:
    stored = [item for item in pending if item.get("id") != eid]
    _save_json(path, stored)
    return stored


def run_serial(events: list[dict], step) -> str:
    """step(event) -> (outcome, finish). finish() runs before the next event.

    "hold" stops the run. The caller leaves that event stored for the next start.
    """
    for event in events:
        outcome, finish = step(event)
        if outcome == "hold":
            return "hold"
        if finish is not None:
            finish()
    return "done"


def _call_mempalace(argv: list[str]) -> dict:
    """Run one palace command and return its JSON object.

    The only place that spawns the CLI and parses its stdout. Every caller
    maps RuntimeError the same way, so a second copy of this body is drift.
    """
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


def cmd_inbox(args: argparse.Namespace) -> int:
    agent = args.agent.strip()
    if not agent or args.limit < 0:
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    try:
        request_rows, ack_rows = inbox_lists(_call_mempalace, agent)
    except RuntimeError as exc:
        reason = str(exc)
        if reason == "mempalace_missing":
            return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    open_rows = open_requests(request_rows + ack_rows)
    if args.limit > 0:
        open_rows = open_rows[: args.limit]
    slim = [{key: event.get(key) for key in KEEP} for event in open_rows]
    return _emit({"ok": True, "agent": agent, "open": slim, "count": len(slim)}, 0)


def cmd_reply(args: argparse.Namespace) -> int:
    agent = args.agent.strip()
    event_id = args.event.strip()
    status = args.status.strip()
    if not agent or not event_id or not args.body.strip() or not status:
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    found_holder: dict[str, dict | None] = {"event": None}

    def _fetch_until_found(argv: list[str]) -> dict:
        page = _call_mempalace(argv)
        for ev in page.get("events") or []:
            if isinstance(ev, dict) and ev.get("id") == event_id:
                found_holder["event"] = ev
                break
        return page

    try:
        listed = list_all(
            _fetch_until_found,
            ["logstream", "list", "--json", "--type", "task.request"],
            older_than=lambda _last: found_holder["event"] is not None,
        )
    except RuntimeError as exc:
        reason = str(exc)
        if reason == "mempalace_missing":
            return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
        return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    request = found_holder["event"] or next(
        (event for event in listed if event.get("id") == event_id),
        None,
    )
    if request is None:
        return _emit({"ok": False, "reason": "request_not_found", "event": event_id}, 1)
    try:
        dry_argv = reply_append_argv(request, agent, args.body, status)
    except ValueError:
        return _emit({"ok": False, "reason": "bad_request", "event": event_id}, 2)
    if args.dry_run:
        return _emit({"ok": True, "dry_run": True, "argv": dry_argv, "ack_status": "applied"}, 0)
    try:
        with tempfile.TemporaryDirectory(prefix="agent-handoff-") as td:
            body_file = Path(td) / "body.txt"
            body_file.write_text(args.body, encoding="utf-8")
            argv = reply_append_argv(request, agent, args.body, status, body_file=body_file)
            try:
                reply = _call_mempalace(argv)
            except RuntimeError as exc:
                reason = str(exc)
                if reason == "mempalace_missing":
                    return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
                return _emit({"ok": False, "reason": "mempalace_failed", "detail": reason}, 1)
    except OSError as exc:
        return _emit({"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4)
    reply_id = reply.get("id")
    if not isinstance(reply_id, str) or not reply_id:
        return _emit({"ok": False, "reason": "reply_missing_id", "reply": reply}, 1)
    ack_argv = [
        "logstream",
        "ack",
        "--json",
        *_opt("--from-agent", agent),
        "--status",
        "applied",
        *_pos(reply_id),
    ]
    try:
        ack = _call_mempalace(ack_argv)
    except RuntimeError as exc:
        if str(exc) == "mempalace_missing":
            return _emit(
                {"ok": False, "reason": "mempalace_missing", "stage": "ack", "reply": reply},
                4,
            )
        return _emit(
            {"ok": False, "reason": "ack_failed", "reply": reply, "detail": str(exc)},
            1,
        )
    return _emit({"ok": True, "reply": reply, "ack": ack}, 0)


def cmd_ack(args: argparse.Namespace) -> int:
    agent = args.agent.strip()
    event_id = args.event.strip()
    if not agent or not event_id:
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    argv = [
        "logstream",
        "ack",
        "--json",
        *_opt("--from-agent", agent),
        *_opt("--status", args.status),
    ]
    if args.body:
        argv.extend(_opt("--body", args.body))
    argv.extend(_pos(event_id))
    return _run_mempalace(argv, args.dry_run)


def _hold_lock(path: Path):
    """Return an open handle holding an exclusive lock on path, else None.

    The OS drops the lock when the process exits (even on a crash), so a
    wedged watch cannot lock the identity out. The handle must stay open for
    the life of the watch. One byte is ensured so msvcrt has something to
    lock. None means another watch holds it.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, io.SEEK_END)
            if handle.tell() == 0:
                handle.write("\n")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle
    except OSError as exc:
        handle.close()
        if os.name == "nt" or exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK):
            return None
        raise


def _try_ack(agent: str, argv: list[str], action: str, event: str, log_dir: Path) -> bool:
    """Run one ack; log the action on success, action_failed on failure."""
    try:
        _call_mempalace(argv)
        _watch_line(log_dir, {"watch": agent, "action": action, "event": event})
        return True
    except RuntimeError as exc:
        _watch_line(log_dir, {"watch": agent, "action": action + "_failed", "event": event, "detail": str(exc)[:300]})
        return False


def _terminate_tree(proc: subprocess.Popen[str], force: bool = False) -> None:
    """Signal the child process group/tree so wrapper grandchildren do not orphan."""
    pid = getattr(proc, "pid", None)
    if isinstance(proc, subprocess.Popen) and isinstance(pid, int) and pid > 0:
        if os.name == "nt":
            if not force:
                ctrl_break = getattr(signal, "CTRL_BREAK_EVENT", None)
                if ctrl_break is not None:
                    try:
                        proc.send_signal(ctrl_break)
                        return
                    except OSError:
                        pass
            try:
                res = subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(pid)],
                    capture_output=True,
                    timeout=5,
                )
                if res.returncode == 0:
                    return
            except (OSError, subprocess.SubprocessError):
                pass
        else:
            sig = signal.SIGKILL if force else signal.SIGTERM
            try:
                os.killpg(pid, sig)
                return
            except OSError:
                pass
    if force:
        proc.kill()
    else:
        proc.terminate()


def _wait_child(
    proc: subprocess.Popen[str],
    handle,
    agent: str,
    event_id: str,
    log_dir: Path,
    timeout: int | None,
) -> None:
    """Wait for the child, killing its process tree after timeout. Leaves the request open.

    A timed-out child is terminated, then killed, and logged as child_timeout.
    No ack is written, so the request stays claimed and visible in inbox
    rather than being silently closed.
    """
    limit = timeout if isinstance(timeout, int) and timeout > 0 else None
    try:
        code = proc.wait(timeout=limit)
        _watch_line(log_dir, {"watch": agent, "action": "child_exit", "event": event_id, "rc": code})
    except subprocess.TimeoutExpired:
        _terminate_tree(proc, force=False)
        try:
            code = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _terminate_tree(proc, force=True)
            try:
                code = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                code = None
        _watch_line(log_dir, {"watch": agent, "action": "child_timeout", "event": event_id, "rc": code})
    finally:
        handle.close()


def hold_event(
    path: Path,
    pending: list[dict],
    eid: str,
    limit: int,
    skip_path: Path,
    skipped: dict[str, dict],
    log_dir: Path,
    agent: str,
) -> tuple[list[dict], bool]:
    """Count one more failed delivery of eid. Returns (pending, gave_up).

    When the count exceeds limit the event is moved to the skip file (so the
    operator can see why it was dropped) and forgotten from pending, which
    breaks the restart loop a persistently failing palace would otherwise
    cause. Otherwise it stays pending for the next start.
    """
    entry = next((item for item in pending if item.get("id") == eid), None)
    if entry is None:
        return pending, False
    holds = entry.get("_holds") if isinstance(entry.get("_holds"), int) else 0
    holds += 1
    entry["_holds"] = holds
    if holds > limit:
        skipped[eid] = {"reason": "hold_limit", "at": _utc_stamp()}
        _save_skips(skip_path, skipped)
        pending = forget_event(path, pending, eid)
        _watch_line(log_dir, {"watch": agent, "action": "give_up", "event": eid, "holds": holds})
        return pending, True
    _save_json(path, pending)
    _watch_line(log_dir, {"watch": agent, "action": "held", "event": eid, "holds": holds})
    return pending, False


def _stop_proc(proc: subprocess.Popen[str] | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            _terminate_tree(proc, force=False)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _terminate_tree(proc, force=True)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
    finally:
        for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
            if stream is not None and hasattr(stream, "close"):
                try:
                    stream.close()
                except OSError:
                    pass


def cmd_watch(args: argparse.Namespace) -> int:
    """Block on the logstream and start one agent for each new request or reply."""
    args.agent = args.agent.strip()
    if not args.agent:
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    exe = _mempalace()
    if not exe and not args.dry_run:
        return _emit({"ok": False, "reason": "mempalace_missing"}, 4)
    if not args.workspace.strip():
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    workspace = Path(args.workspace).expanduser().resolve()
    if not workspace.is_dir():
        return _emit({"ok": False, "reason": "workspace_missing"}, 2)
    log_dir = Path(args.log_dir).expanduser()
    skip_path = Path(args.skip_file).expanduser()
    config_path = Path(getattr(args, "config", None) or DEFAULT_CONFIG_PATH).expanduser()
    cfg, config_error = _load_config_with_error(config_path)
    if config_error and not args.dry_run:
        return _emit({"ok": False, "reason": "bad_config", "detail": config_error}, 2)
    launchers: dict[str, list[str]] = cfg["launchers"]
    wake_types = set(cfg["wake_types"])
    allowed_senders = set(cfg.get("allowed_senders") or [])
    child_timeout = getattr(args, "child_timeout", None)
    if child_timeout is None:
        child_timeout = cfg["child_timeout"]
    elif child_timeout <= 0:
        return _emit({"ok": False, "reason": "bad_args", "child_timeout": child_timeout}, 2)
    hold_limit = getattr(args, "hold_limit", None)
    if hold_limit is None:
        hold_limit = cfg["hold_limit"]
    elif hold_limit < 0:
        return _emit({"ok": False, "reason": "bad_args", "hold_limit": hold_limit}, 2)
    skipped = _load_skips(skip_path)
    if skipped is None:
        return _emit({"ok": False, "reason": "skip_unreadable"}, 4)
    up_record = {
        "watch": args.agent,
        "action": "up",
        "workspace": str(workspace),
        "dry_run": bool(args.dry_run),
        "skipped": len(skipped),
        "config": str(config_path),
        "launchers": sorted(launchers),
        "wake_types": sorted(wake_types),
        "allowed_senders": sorted(allowed_senders),
    }
    if config_error:
        up_record["config_error"] = config_error
    if args.dry_run:
        try:
            _watch_line(log_dir, up_record)
        except OSError as exc:
            return _emit({"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4)
        return _emit({"ok": True, "dry_run": True, "watch": args.agent}, 0)

    # One watch per identity: the palace cursor and the pending file are both
    # per-agent, so a second watch would deliver each event twice.
    try:
        lock_handle = _hold_lock(skip_path.with_name(safe_name(args.agent) + ".lock"))
    except OSError as exc:
        return _emit({"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4)
    if lock_handle is None:
        try:
            _watch_line(log_dir, {"watch": args.agent, "action": "watch_locked"})
        except OSError:
            pass
        return _emit({"ok": False, "reason": "watch_locked", "agent": args.agent}, 1)

    pending_path = _pending_path(skip_path)
    legacy_pending = skip_path.with_name(skip_path.stem + ".pending.json")
    if not pending_path.exists() and legacy_pending != pending_path and legacy_pending.exists():
        loaded = load_pending(legacy_pending)
        if loaded is None:
            lock_handle.close()
            return _emit({"ok": False, "reason": "pending_unreadable"}, 1)
        try:
            _save_json(pending_path, loaded)
            legacy_pending.unlink(missing_ok=True)
        except OSError as exc:
            lock_handle.close()
            return _emit({"ok": False, "reason": "pending_migrate_failed", "detail": str(exc)[:300]}, 4)
    else:
        loaded = load_pending(pending_path)
        if loaded is None:
            lock_handle.close()
            return _emit({"ok": False, "reason": "pending_unreadable"}, 1)
    pending = loaded
    lock = threading.Lock()
    child: subprocess.Popen[str] | None = None
    listener: subprocess.Popen[str] | None = None
    reader_threads: list[threading.Thread] = []

    def remember(event: dict) -> bool:
        nonlocal pending
        eid = event.get("id")
        with lock:
            already = isinstance(eid, str) and any(item.get("id") == eid for item in pending)
            if already:
                return False
            pending = remember_event(pending_path, pending, event)
            return True

    def forget(eid: str) -> None:
        nonlocal pending
        with lock:
            pending = forget_event(pending_path, pending, eid)

    def _do_hold(eid: str):
        nonlocal pending
        with lock:
            pending, gave_up = hold_event(
                pending_path,
                pending,
                eid,
                hold_limit,
                skip_path,
                skipped,
                log_dir,
                args.agent,
            )
        return ("done", None) if gave_up else ("hold", None)

    def step(event: dict):
        nonlocal child
        raw_eid = event.get("id")
        eid = raw_eid if isinstance(raw_eid, str) else ""

        def drop() -> None:
            if eid:
                forget(eid)

        if event.get("type") not in wake_types or (eid and eid in skipped):
            return "done", drop if eid else None
        sender = event.get("from_agent")
        if allowed_senders and (not isinstance(sender, str) or sender not in allowed_senders):
            _watch_line(
                log_dir,
                {"watch": args.agent, "action": "untrusted_sender", "event": eid, "from_agent": sender},
            )
            return "done", drop if eid else None
        plan = plan_wake(event, workspace, skipped, wake_types)
        eid = plan.get("event") or eid
        if plan["action"] == "ignore":
            return "done", drop if eid else None
        if plan["action"] == "skip":
            if eid:
                skipped[eid] = {"reason": plan.get("reason") or "skip", "at": _utc_stamp()}
                _save_skips(skip_path, skipped)
            _watch_line(log_dir, {"watch": args.agent, **plan})
            return "done", drop if eid else None
        if not launcher_matches(args.agent, launchers):
            # A config error, not a routable event: hold in pending.json without
            # adding to skip.json, so fixing config.json and restarting replays it.
            _watch_line(log_dir, {"watch": args.agent, "action": "unknown_agent", "event": eid})
            return _do_hold(eid)
        # Read the acks now, not at watch start: a terminal ack appended while
        # this watch was up must stop the launch. Without this read an inbound
        # task.reply, which `reply` acks the moment it writes it, would start
        # an agent for an event that is already closed.
        try:
            fresh_acks = acks_since(_call_mempalace, event)
        except RuntimeError as exc:
            _watch_line(
                log_dir,
                {"watch": args.agent, "action": "ack_read_failed", "event": eid, "detail": str(exc)[:300]},
            )
            return _do_hold(eid)
        if finished_event(event, fresh_acks):
            _watch_line(log_dir, {"watch": args.agent, "action": "finished", "event": eid})
            return "done", drop if eid else None
        prompt = wake_prompt(event, args.agent, plan["repo"])
        stem = safe_name(eid)
        prompt_path = log_dir / f"{stem}.prompt.txt"
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            prompt_path.write_text(prompt, encoding="utf-8")
        except OSError as exc:
            _watch_line(
                log_dir,
                {"watch": args.agent, "action": "prompt_write_failed", "event": eid, "detail": str(exc)[:300]},
            )
            return _do_hold(eid)
        argv = launcher_argv(args.agent, Path(plan["repo"]), prompt_path, prompt, launchers)
        assert argv is not None
        if event.get("type") == "task.request":
            if not _try_ack(
                args.agent,
                ["logstream", "ack", "--json", *_opt("--from-agent", args.agent), "--status", "claimed", *_pos(eid)],
                "claimed",
                eid,
                log_dir,
            ):
                return _do_hold(eid)
        child_log = log_dir / f"{stem}.child.log"
        try:
            child_handle = child_log.open("w", encoding="utf-8")
        except OSError as exc:
            _watch_line(
                log_dir,
                {"watch": args.agent, "action": "child_log_failed", "event": eid, "detail": str(exc)[:300]},
            )
            return _do_hold(eid)
        popen_kwargs: dict[str, object] = {
            "cwd": plan["repo"],
            "stdout": child_handle,
            "stderr": subprocess.STDOUT,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            popen_kwargs["start_new_session"] = True
        try:
            started = subprocess.Popen(_spawn_from(argv), **popen_kwargs)
        except OSError as exc:
            child_handle.close()
            if event.get("type") == "task.request":
                if not _try_ack(
                    args.agent,
                    [
                        "logstream",
                        "ack",
                        "--json",
                        *_opt("--from-agent", args.agent),
                        "--status",
                        "blocked",
                        *_opt("--body", str(exc)[:300]),
                        *_pos(eid),
                    ],
                    "blocked",
                    eid,
                    log_dir,
                ):
                    return _do_hold(eid)
            _watch_line(
                log_dir,
                {"watch": args.agent, "action": "launch_failed", "event": eid, "detail": str(exc)[:300]},
            )
            return "done", drop

        child = started

        def finish(proc: subprocess.Popen[str] = started, handle=child_handle, event_id: str = eid) -> None:
            nonlocal child
            child = proc
            _wait_child(proc, handle, args.agent, event_id, log_dir, child_timeout)
            child = None
            forget(event_id)

        try:
            _watch_line(
                log_dir,
                {
                    "watch": args.agent,
                    "action": "launch",
                    "event": eid,
                    "type": plan.get("type"),
                    "pid": started.pid,
                    "repo": plan["repo"],
                    "child_log": str(child_log),
                },
            )
        except BaseException:
            child_handle.close()
            raise
        return "done", finish

    # The pending replay runs inside the same guard as the listener loop: an
    # interrupt while a backlog is draining must still stop the child it
    # started and exit 130, or the next start replays that event into a
    # second child while the first is alive.
    prev_sigterm = None
    sigterm = getattr(signal, "SIGTERM", None)
    if sigterm is not None and threading.current_thread() is threading.main_thread():
        def _on_sigterm(_signum, _frame):
            raise KeyboardInterrupt
        prev_sigterm = signal.signal(sigterm, _on_sigterm)

    exit_payload: dict | None = None
    exit_rc = 0
    try:
        _watch_line(log_dir, up_record)
        held = run_serial(list(pending), step)
        if held == "hold":
            exit_payload, exit_rc = {"ok": False, "reason": "held"}, 1
        else:
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            listener_kwargs: dict[str, object] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "env": env,
            }
            if os.name == "nt":
                listener_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            else:
                listener_kwargs["start_new_session"] = True
            try:
                listener = subprocess.Popen(
                    [*_command(exe), "logstream", "watch", *_opt("--agent", args.agent), "--follow", "--json"],
                    **listener_kwargs,
                )
            except OSError as exc:
                rc = 4 if isinstance(exc, FileNotFoundError) else 1
                reason = "mempalace_missing" if rc == 4 else "mempalace_failed"
                exit_payload, exit_rc = {"ok": False, "reason": reason, "detail": str(exc)[:300]}, rc
            else:
                events: queue.Queue[dict | None] = queue.Queue()
                write_failed = threading.Event()

                def _read_stdout() -> None:
                    assert listener is not None and listener.stdout is not None
                    try:
                        for line in listener.stdout:
                            text = line.strip()
                            if not text:
                                continue
                            try:
                                payload = json.loads(text)
                            except json.JSONDecodeError:
                                try:
                                    _watch_line(log_dir, {"watch": args.agent, "action": "bad_json"})
                                except OSError:
                                    pass
                                continue
                            if not isinstance(payload, dict):
                                try:
                                    _watch_line(log_dir, {"watch": args.agent, "action": "bad_json"})
                                except OSError:
                                    pass
                                continue
                            raw_events = payload.get("events")
                            if not isinstance(raw_events, list):
                                try:
                                    _watch_line(log_dir, {"watch": args.agent, "action": "bad_payload"})
                                except OSError:
                                    pass
                                continue
                            for event in raw_events:
                                if isinstance(event, dict) and event.get("type") in wake_types:
                                    try:
                                        added = remember(event)
                                    except OSError as exc:
                                        write_failed.set()
                                        try:
                                            _watch_line(
                                                log_dir,
                                                {
                                                    "watch": args.agent,
                                                    "action": "pending_write_failed",
                                                    "event": event.get("id"),
                                                    "detail": str(exc)[:300],
                                                },
                                            )
                                        except OSError:
                                            pass
                                        return
                                    if added:
                                        events.put(event)
                    finally:
                        events.put(None)

                def _read_stderr() -> None:
                    assert listener is not None and listener.stderr is not None
                    for line in listener.stderr:
                        text = line.strip()
                        if text:
                            try:
                                _watch_line(
                                    log_dir,
                                    {"watch": args.agent, "action": "stderr", "line": text[:500]},
                                )
                            except OSError:
                                continue

                t_out = threading.Thread(target=_read_stdout, daemon=True)
                t_err = threading.Thread(target=_read_stderr, daemon=True)
                reader_threads.extend([t_out, t_err])
                t_out.start()
                t_err.start()
                while True:
                    event = events.get()
                    if write_failed.is_set():
                        exit_payload, exit_rc = {"ok": False, "reason": "pending_write_failed"}, 4
                        break
                    if event is None:
                        rc_val = listener.poll()
                        if rc_val is None:
                            try:
                                rc_val = listener.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                rc_val = None
                        try:
                            _watch_line(log_dir, {"watch": args.agent, "action": "watch_exit", "rc": rc_val})
                        except OSError:
                            pass
                        exit_payload, exit_rc = {"ok": False, "reason": "watch_exit"}, 1
                        break
                    if run_serial([event], step) == "hold":
                        exit_payload, exit_rc = {"ok": False, "reason": "held", "event": event.get("id")}, 1
                        break
    except KeyboardInterrupt:
        try:
            _watch_line(log_dir, {"watch": args.agent, "action": "stopped"})
        except OSError:
            pass
        exit_rc = INTERRUPT_RC
    except OSError as exc:
        exit_payload, exit_rc = {"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4
    finally:
        try:
            _stop_proc(child)
        finally:
            try:
                _stop_proc(listener)
            finally:
                for t in reader_threads:
                    t.join(timeout=1)
                try:
                    lock_handle.close()
                finally:
                    if sigterm is not None and prev_sigterm is not None:
                        signal.signal(sigterm, prev_sigterm)
    if exit_payload is not None:
        return _emit(exit_payload, exit_rc)
    return exit_rc


def _spawn_from(argv: list[str]) -> list[str]:
    head, *rest = argv
    return [*_command(head), *rest]


def _load_self():
    """Import this file as a module so the selftest can drive cmd_* in process."""
    spec = importlib.util.spec_from_file_location("agent_handoff_selftest", Path(__file__).resolve())
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load self")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _init_smoke_repo(repo: Path) -> None:
    """Create a minimal temporary git repo with one commit on main.

    Using a temp repo keeps `selftest --live` working when run from the
    installed copy (~/.agents/bin) or from a detached-HEAD checkout.
    """
    repo.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "fleet",
        "GIT_AUTHOR_EMAIL": "fleet",
        "GIT_COMMITTER_NAME": "fleet",
        "GIT_COMMITTER_EMAIL": "fleet",
    }
    init = subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], capture_output=True, text=True, env=env)
    if init.returncode != 0:
        subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True, text=True, env=env)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "smoke"],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def _live_round(agent: str) -> int:
    """One real palace round under a smoke identity (P10).

    The hermetic selftest drives every cmd_* with fakes, so a pass proves
    the code matches our assumptions, not the palace. This round reuses
    the production cmd_send / cmd_inbox / cmd_reply paths against the
    real CLI - the same argv builders, the same JSON parsing, the same
    paging and inbox join - and asserts the contract end to end: send
    -> the request appears open in the inbox join -> reply (body through
    --body-file) + applied ack -> the request is closed.

    Runs under a smoke identity so real inboxes are never polluted; the
    events stay in the append-only log, which is what a smoke identity
    is for. Skips with rc 0 when no palace is installed - CI has none
    and must stay green.
    """
    if not agent.strip():
        return _emit({"ok": False, "selftest": "live", "reason": "bad_args"}, 2)
    if _mempalace() is None:
        return _emit({"ok": True, "selftest": "live", "skipped": "mempalace_missing"}, 0)

    def run(fn, ns: argparse.Namespace) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = fn(ns)
        lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
        try:
            return rc, json.loads(lines[-1])
        except (ValueError, IndexError):
            return rc, {}

    def _cleanup(eid: str) -> None:
        run(
            cmd_ack,
            argparse.Namespace(
                agent=agent,
                event=eid,
                status="failed",
                body="live selftest cleanup",
                dry_run=False,
            ),
        )

    baseline_rc, baseline = run(cmd_inbox, argparse.Namespace(agent=agent, limit=0))
    if baseline_rc != 0:
        return _emit(
            {"ok": False, "selftest": "live", "reason": "inbox_failed", "detail": baseline}, 1
        )
    baseline_ids = {row.get("id") for row in baseline.get("open") or []}

    with tempfile.TemporaryDirectory(prefix="agent-handoff-live-") as td:
        smoke_repo = Path(td) / "agent-fleet-smoke"
        try:
            _init_smoke_repo(smoke_repo)
        except (OSError, subprocess.SubprocessError) as exc:
            return _emit(
                {"ok": False, "selftest": "live", "reason": "git_init_failed", "detail": str(exc)[:300]},
                4,
            )
        send_ns = argparse.Namespace(
            from_agent=agent,
            to_agent=agent,
            goal="live smoke: palace contract round (send -> inbox -> reply -> ack)",
            done="reply + applied ack; the inbox returns to its baseline",
            repo=str(smoke_repo),
            project="agent-fleet-smoke",
            dry_run=False,
        )
        send_rc, sent = run(cmd_send, send_ns)

    task = sent.get("task") if isinstance(sent.get("task"), dict) else {}
    event_id = task.get("id")
    if send_rc != 0 or not isinstance(event_id, str) or not event_id:
        return _emit(
            {"ok": False, "selftest": "live", "reason": "send_failed", "rc": send_rc, "detail": sent},
            1,
        )

    mid_rc, mid = run(cmd_inbox, argparse.Namespace(agent=agent, limit=0))
    open_ids = {row.get("id") for row in mid.get("open") or []}
    if mid_rc != 0 or event_id not in open_ids:
        _cleanup(event_id)
        return _emit(
            {
                "ok": False,
                "selftest": "live",
                "reason": "request_not_open_after_send",
                "event": event_id,
                "rc": mid_rc,
            },
            1,
        )

    reply_ns = argparse.Namespace(
        agent=agent,
        event=event_id,
        body="pong (live smoke round)",
        status="ready",
        dry_run=False,
    )
    reply_rc, replied = run(cmd_reply, reply_ns)
    reply_obj = replied.get("reply") if isinstance(replied.get("reply"), dict) else {}
    if (
        reply_rc != 0
        or not replied.get("ok")
        or not isinstance(reply_obj.get("id"), str)
        or not reply_obj.get("id")
        or not isinstance(replied.get("ack"), dict)
    ):
        _cleanup(event_id)
        return _emit(
            {"ok": False, "selftest": "live", "reason": "reply_failed", "event": event_id, "detail": replied},
            1,
        )

    end_rc, end = run(cmd_inbox, argparse.Namespace(agent=agent, limit=0))
    end_ids = {row.get("id") for row in end.get("open") or []}
    if end_rc != 0 or event_id in end_ids:
        _cleanup(event_id)
        return _emit(
            {
                "ok": False,
                "selftest": "live",
                "reason": "request_still_open_after_reply",
                "event": event_id,
                "rc": end_rc,
            },
            1,
        )
    leftover = sorted(str(i) for i in (end_ids - baseline_ids))
    return _emit(
        {
            "ok": True,
            "selftest": "live",
            "round": event_id,
            "baseline_open": len(baseline_ids),
            "final_open": len(end_ids),
            "new_leftovers": leftover,
        },
        0,
    )


def selftest(live: bool = False, agent: str = "windows-smoke") -> int:
    # Snapshot the CLI flags before ~800 lines of test body: a test local
    # named `live` or `agent` must never rebind them (one did - the ack-page
    # fake event - and a plain `selftest` fired a real palace round). Plain
    # selftest stays hermetic so CI without a palace stays green.
    run_live = bool(live)
    smoke_agent = "windows-smoke" if agent is None else agent
    if run_live and not smoke_agent.strip():
        return _emit({"ok": False, "selftest": "live", "reason": "bad_args"}, 2)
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

    def _pages(argv: list[str]) -> dict:
        before = None
        if "--before-event-id" in argv:
            before = argv[argv.index("--before-event-id") + 1]
        pages = {
            None: [{"id": "e3"}, {"id": "e2"}],
            "e2": [{"id": "e1"}],
        }
        return {"events": pages.get(before, [])}

    paged = [event["id"] for event in list_all(_pages, ["logstream", "list"], page_size=2)]
    if paged != ["e3", "e2", "e1"]:
        return _emit({"ok": False, "selftest": "list_all", "ids": paged}, 1)
    one_page = [event["id"] for event in _pages(["logstream", "list", "--limit", "2", "--order", "desc"])["events"]]
    if one_page != ["e3", "e2"]:
        return _emit({"ok": False, "selftest": "list_all_one_page", "ids": one_page}, 1)

    calls: list[str] = []

    def _full_then_older(argv: list[str]) -> dict:
        calls.append("page" if "--before-event-id" not in argv else "older")
        if "--before-event-id" in argv:
            return {"events": [{"id": "too-old", "created_at": "2020-01-01T00:00:00Z"}]}
        return {
            "events": [
                {"id": "n1", "created_at": "2020-01-02T00:00:00Z"},
                {"id": "n0", "created_at": "2020-01-01T00:00:00Z"},
            ]
        }

    stopped = list_all(_full_then_older, ["logstream", "list"], page_size=2, older_than=lambda event: True)
    if [event["id"] for event in stopped] != ["n1", "n0"] or calls != ["page"]:
        return _emit({"ok": False, "selftest": "list_all_stop", "calls": calls}, 1)

    gate = threading.Event()

    def _overlap(argv: list[str]) -> dict:
        kind = "ack" if "event.ack" in argv else "request"
        if kind == "request":
            if not gate.wait(1):
                raise RuntimeError("acks did not start while requests were in flight")
            return {"events": [{"id": "req", "type": "task.request", "created_at": "2026-12-01T00:00:00Z"}]}
        gate.set()
        return {"events": []}

    try:
        overlapped = inbox_lists(_overlap, "windows-cursor")
    except RuntimeError as exc:
        return _emit({"ok": False, "selftest": "inbox_parallel", "detail": str(exc)}, 1)
    if overlapped[0][0]["id"] != "req" or overlapped[1] != []:
        return _emit({"ok": False, "selftest": "inbox_parallel", "rows": len(overlapped[0])}, 1)

    if project_slug("ai-app-designer") != "ai_app_designer":
        return _emit({"ok": False, "selftest": "project_slug"}, 1)
    # The palace's task_slug falls back to "project" for a slugless name;
    # mirror it or such a repo's mail is skipped forever (P8).
    if project_slug("中文名") != "project" or project_slug("---") != "project":
        return _emit({"ok": False, "selftest": "project_slug_fallback"}, 1)
    with tempfile.TemporaryDirectory() as slug_root:
        root = Path(slug_root)
        (root / "ai-app-designer").mkdir()
        (root / "other").mkdir()
        reason, repo = match_repo(root, "project/ai_app_designer")
        if reason != "one" or repo is None or repo.name != "ai-app-designer":
            return _emit({"ok": False, "selftest": "match_one", "reason": reason}, 1)
        (root / "AI app designer").mkdir()
        reason, _repo = match_repo(root, "project/ai_app_designer")
        if reason != "several":
            return _emit({"ok": False, "selftest": "match_several", "reason": reason}, 1)
        reason, _repo = match_repo(root, "project/missing")
        if reason != "none":
            return _emit({"ok": False, "selftest": "match_none", "reason": reason}, 1)
        note = {"id": "n1", "type": "note", "stream": "project/ai_app_designer"}
        ack = {"id": "a1", "type": "event.ack", "stream": "project/ai_app_designer"}
        if plan_wake(note, root, {})["action"] != "ignore" or plan_wake(ack, root, {})["action"] != "ignore":
            return _emit({"ok": False, "selftest": "wake_filter"}, 1)
        old_reply = {"id": "reply_old", "type": "task.reply", "correlation_id": "review_old"}
        old_request = {"id": "req_old", "type": "task.request", "correlation_id": "review_old"}
        done_ack = {
            "id": "ack_old",
            "type": "event.ack",
            "status": "applied",
            "correlation_id": "review_old",
            "metadata": {"ack_of": "reply_old"},
        }
        claimed_only = {
            "id": "ack_claim",
            "type": "event.ack",
            "status": "claimed",
            "correlation_id": "review_old",
            "metadata": {"ack_of": "req_old"},
        }
        if not finished_event(old_reply, [done_ack]) or not finished_event(old_request, [done_ack]):
            return _emit({"ok": False, "selftest": "finished_event"}, 1)
        if finished_event(old_request, [claimed_only]):
            return _emit({"ok": False, "selftest": "claimed_not_finished"}, 1)
        request = {"id": "r1", "type": "task.request", "stream": "project/missing"}
        if plan_wake(request, root, {})["reason"] != "none":
            return _emit({"ok": False, "selftest": "wake_skip"}, 1)
    cursor_argv = launcher_argv("windows-cursor", Path("repo"), Path("prompt.txt"), "hello")
    opencode_argv = launcher_argv("windows-opencode", Path("repo"), Path("prompt.txt"), "hello")
    if (
        cursor_argv is None
        or "--always-approve" not in cursor_argv
        or "--prompt-file" not in cursor_argv
        or opencode_argv is None
        or opencode_argv[:3] != ["opencode", "run", "--auto"]
    ):
        return _emit({"ok": False, "selftest": "launcher"}, 1)
    # A config adds a harness without editing the script, and an identity with
    # no configured launcher is not launched.
    kimi_argv = launcher_argv(
        "windows-kimi", Path("repo"), Path("prompt.txt"), "hello", {"-kimi": ["kimi", "run", "{prompt_text}"]}
    )
    if kimi_argv != ["kimi", "run", "hello"]:
        return _emit({"ok": False, "selftest": "launcher_config", "argv": kimi_argv}, 1)
    if launcher_argv("windows-pi", Path("repo"), Path("prompt.txt"), "hello") is not None:
        return _emit({"ok": False, "selftest": "launcher_unconfigured"}, 1)
    with tempfile.TemporaryDirectory() as cfg_root:
        cfg_file = Path(cfg_root) / "config.json"
        cfg_file.write_text(
            json.dumps(
                {
                    "launchers": {"-kimi": ["kimi", "run", "{prompt_text}"]},
                    "wake_types": ["task.request"],
                    "child_timeout": 60,
                    "hold_limit": 1,
                }
            ),
            encoding="utf-8",
        )
        loaded = _load_config(cfg_file)
        if "-cursor" not in loaded["launchers"] or "-kimi" not in loaded["launchers"]:
            return _emit({"ok": False, "selftest": "config_merge"}, 1)
        if loaded["wake_types"] != ["task.request"] or loaded["child_timeout"] != 60 or loaded["hold_limit"] != 1:
            return _emit({"ok": False, "selftest": "config_fields"}, 1)
    prompt = wake_prompt({"id": "evt_live", "type": "task.request", "body": "pong"}, "windows-cursor", "/repo")
    if (
        "already claimed" not in prompt
        or "reply --agent windows-cursor --event evt_live" not in prompt
        or "repo: /repo" not in prompt
        or "You are windows-cursor" not in prompt
    ):
        return _emit({"ok": False, "selftest": "wake_prompt"}, 1)
    with tempfile.TemporaryDirectory() as pending_root:
        pending_file = Path(pending_root) / "agent.pending.json"
        stored = remember_event(pending_file, [], {"id": "evt_hold", "type": "task.request"})
        if run_serial(stored, lambda event: ("hold", None)) != "hold":
            return _emit({"ok": False, "selftest": "hold"}, 1)
        if load_pending(pending_file)[0]["id"] != "evt_hold":
            return _emit({"ok": False, "selftest": "pending_kept"}, 1)
        (Path(pending_root) / "bad.pending.json").write_text("{", encoding="utf-8")
        if load_pending(Path(pending_root) / "bad.pending.json") is not None:
            return _emit({"ok": False, "selftest": "pending_unreadable"}, 1)
        sequence: list[str] = []

        def serial_step(event: dict):
            sequence.append("start-" + event["id"])

            def finish(eid: str = event["id"]) -> None:
                sequence.append("end-" + eid)

            return "done", finish

        if run_serial([{"id": "a"}, {"id": "b"}], serial_step) != "done":
            return _emit({"ok": False, "selftest": "serial"}, 1)
        if sequence != ["start-a", "end-a", "start-b", "end-b"]:
            return _emit({"ok": False, "selftest": "serial_order", "sequence": sequence}, 1)
    if INTERRUPT_RC != 130:
        return _emit({"ok": False, "selftest": "interrupt_rc"}, 1)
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
            **os.environ,
            "GIT_AUTHOR_NAME": "fleet",
            "GIT_AUTHOR_EMAIL": "fleet",
            "GIT_COMMITTER_NAME": "fleet",
            "GIT_COMMITTER_EMAIL": "fleet",
        }
        for args in (
            ["init"],
            ["add", "-A"],
            ["-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", "init"],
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

    module = _load_self()
    # One wrapper runs the palace CLI. A second copy is the drift this repo
    # already paid for twice with _portable.
    if hasattr(module, "_list"):
        return _emit({"ok": False, "selftest": "one_cli_wrapper"}, 1)
    if safe_name("../evil/id") != "evil_id" or safe_name("..") != "event":
        return _emit({"ok": False, "selftest": "safe_name"}, 1)

    live_event = {"id": "evt_live", "type": "task.reply", "created_at": "2026-12-08T00:00:00Z"}
    ack_calls: list[list[str]] = []

    def _ack_pages(argv: list[str]) -> dict:
        ack_calls.append(argv)
        if "--since-created-at" not in argv:
            return {"events": []}
        return {
            "events": [
                {
                    "id": "a_close",
                    "type": "event.ack",
                    "status": "applied",
                    "created_at": "2026-12-08T00:00:03Z",
                    "metadata": {"ack_of": "evt_live"},
                }
            ]
        }

    fresh = acks_since(_ack_pages, live_event, page_size=2)
    since_value = None
    if ack_calls and "--since-created-at" in ack_calls[0]:
        since_value = ack_calls[0][ack_calls[0].index("--since-created-at") + 1]
    if since_value != "2026-12-08T00:00:00Z":
        return _emit({"ok": False, "selftest": "acks_since_since_arg", "argv": ack_calls[0] if ack_calls else []}, 1)
    if not finished_event(live_event, fresh):
        return _emit({"ok": False, "selftest": "acks_since_closes"}, 1)

    # No stamp cannot be bounded, so the whole ack log is read without the arg.
    unstamped_calls: list[list[str]] = []

    def _no_stamp(argv: list[str]) -> dict:
        unstamped_calls.append(argv)
        return {"events": []}

    acks_since(_no_stamp, {"id": "x", "type": "task.reply"})
    if not unstamped_calls or "--since-created-at" in unstamped_calls[0]:
        return _emit(
            {"ok": False, "selftest": "acks_since_unstamped", "argv": unstamped_calls[0] if unstamped_calls else []},
            1,
        )

    class _FakePopen:
        """Stands in for both the palace listener and a woken child.

        stream_lines is what the listener prints. A child is recognised by a
        file handle on stdout, and its name is the child log stem, so the
        timeline shows which event started which child and when it was waited.
        """

        stream_lines: list[str] = []
        timeline: list[tuple[str, str]] = []
        pid = 4242

        def __init__(self, argv: list[str], **kwargs: object) -> None:
            stdout = kwargs.get("stdout")
            if stdout is subprocess.PIPE:
                self.stdout = iter(list(type(self).stream_lines))
                self.stderr = iter(())
                self._name = "listener"
            else:
                self.stdout = None
                self.stderr = None
                self._name = Path(getattr(stdout, "name", "child")).stem
                type(self).timeline.append(("start", self._name))

        def poll(self) -> int:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            type(self).timeline.append(("wait", self._name))
            return 0

        def terminate(self) -> None:
            return None

        def kill(self) -> None:
            return None

    def _reset_fake(stream_lines: list[str] | None = None) -> None:
        _FakePopen.stream_lines = list(stream_lines or [])
        _FakePopen.timeline = []

    # An event already closed by an ack appended after the watch started must
    # not be claimed and must not start a child.
    with tempfile.TemporaryDirectory() as watch_root:
        root = Path(watch_root)
        (root / "workspace" / "demo").mkdir(parents=True)
        skip_path = root / "watch" / "agent.skip.json"
        skip_path.parent.mkdir(parents=True, exist_ok=True)
        closed_event = {
            "id": "evt_done",
            "type": "task.request",
            "stream": "project/demo",
            "correlation_id": "corr_1",
            "created_at": "2026-12-08T00:00:00Z",
        }
        skip_path.with_name(skip_path.stem + ".pending.json").write_text(
            json.dumps([closed_event]), encoding="utf-8"
        )
        closing_ack = {
            "id": "a_close",
            "type": "event.ack",
            "status": "applied",
            "created_at": "2026-12-08T00:00:03Z",
            "metadata": {"ack_of": "evt_done"},
        }
        claims: list[list[str]] = []

        def _fake_cli(argv: list[str]) -> dict:
            if "list" in argv:
                return {"events": [closing_ack]}
            claims.append(argv)
            return {"id": "ack_1"}

        watch_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(skip_path),
            config=str(root / "watch" / "config.json"),
            child_timeout=3600,
            hold_limit=3,
            dry_run=False,
        )
        real_popen = subprocess.Popen
        module._mempalace = lambda: "mempalace"
        module._call_mempalace = _fake_cli
        _reset_fake()
        subprocess.Popen = _FakePopen
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                module.cmd_watch(watch_args)
        finally:
            subprocess.Popen = real_popen
        log_text = (root / "logs" / "watch.log").read_text(encoding="utf-8")
        if claims:
            return _emit({"ok": False, "selftest": "closed_event_claimed", "claims": len(claims)}, 1)
        if '"action": "finished"' not in log_text or '"action": "launch"' in log_text:
            return _emit({"ok": False, "selftest": "closed_event_launched", "log": log_text[-400:]}, 1)

    # An event id is log data, so it must not write outside the log dir.
    with tempfile.TemporaryDirectory() as traversal_root:
        root = Path(traversal_root)
        (root / "workspace" / "demo").mkdir(parents=True)
        skip_path = root / "watch" / "agent.skip.json"
        skip_path.parent.mkdir(parents=True, exist_ok=True)
        evil_event = {
            "id": "../evil",
            "type": "task.reply",
            "stream": "project/demo",
            "correlation_id": "corr_evil",
            "created_at": "2026-12-08T00:00:00Z",
        }
        skip_path.with_name(skip_path.stem + ".pending.json").write_text(
            json.dumps([evil_event]), encoding="utf-8"
        )
        traversal_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(skip_path),
            config=str(root / "watch" / "config.json"),
            child_timeout=3600,
            hold_limit=3,
            dry_run=False,
        )
        module._mempalace = lambda: "mempalace"
        module._call_mempalace = lambda argv: {"events": []}
        _reset_fake()
        real_popen = subprocess.Popen
        subprocess.Popen = _FakePopen
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                module.cmd_watch(traversal_args)
        finally:
            subprocess.Popen = real_popen
        if (root / "evil.prompt.txt").exists() or (root / "evil.child.log").exists():
            return _emit({"ok": False, "selftest": "event_id_escapes_log_dir"}, 1)
        if not (root / "logs" / "evil.prompt.txt").exists():
            return _emit({"ok": False, "selftest": "sanitized_prompt_missing"}, 1)
        if not (root / "logs" / "evil.child.log").exists():
            return _emit({"ok": False, "selftest": "sanitized_child_log_missing"}, 1)

    # The listener side: only task.request and task.reply wake, and the second
    # event waits for the first child instead of starting a second one.
    with tempfile.TemporaryDirectory() as stream_root:
        root = Path(stream_root)
        (root / "workspace" / "demo").mkdir(parents=True)
        stream_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(root / "watch" / "agent.skip.json"),
            config=str(root / "watch" / "config.json"),
            child_timeout=3600,
            hold_limit=3,
            dry_run=False,
        )
        wake_events = [
            {"id": "note_1", "type": "note", "stream": "project/demo"},
            {"id": "ack_1", "type": "event.ack", "stream": "project/demo"},
            {
                "id": "evt_a",
                "type": "task.request",
                "stream": "project/demo",
                "correlation_id": "corr_a",
                "created_at": "2026-12-08T00:00:01Z",
            },
            {
                "id": "evt_b",
                "type": "task.request",
                "stream": "project/demo",
                "correlation_id": "corr_b",
                "created_at": "2026-12-08T00:00:02Z",
            },
        ]
        module._mempalace = lambda: "mempalace"
        module._call_mempalace = lambda argv: {"events": []}
        _reset_fake([json.dumps({"events": wake_events}) + "\n"])
        real_popen = subprocess.Popen
        subprocess.Popen = _FakePopen
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                module.cmd_watch(stream_args)
        finally:
            subprocess.Popen = real_popen
        if _FakePopen.timeline != [
            ("start", "evt_a.child"),
            ("wait", "evt_a.child"),
            ("start", "evt_b.child"),
            ("wait", "evt_b.child"),
        ]:
            return _emit(
                {"ok": False, "selftest": "one_child_at_a_time", "timeline": _FakePopen.timeline}, 1
            )

    # An interrupt while the pending backlog drains still exits 130.
    with tempfile.TemporaryDirectory() as interrupt_root:
        root = Path(interrupt_root)
        (root / "workspace").mkdir(parents=True)
        interrupt_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(root / "watch" / "agent.skip.json"),
            config=str(root / "watch" / "config.json"),
            child_timeout=3600,
            hold_limit=3,
            dry_run=False,
        )

        def _interrupt(events: list[dict], step) -> str:
            raise KeyboardInterrupt

        module._mempalace = lambda: "mempalace"
        module._call_mempalace = lambda argv: {"events": []}
        real_run_serial = module.run_serial
        module.run_serial = _interrupt
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                interrupted = module.cmd_watch(interrupt_args)
        finally:
            module.run_serial = real_run_serial
        if interrupted != INTERRUPT_RC:
            return _emit({"ok": False, "selftest": "replay_interrupt", "rc": interrupted}, 1)

    # A palace that vanished before the ack is exit 4, not 1.
    request_row = {
        "id": "req_1",
        "type": "task.request",
        "stream": "project/demo",
        "room": "delegation",
        "from_agent": "windows-opencode",
        "correlation_id": "corr_1",
        "created_at": "2026-12-08T00:00:00Z",
    }

    def _fake_reply_cli(argv: list[str]) -> dict:
        if "list" in argv:
            return {"events": [request_row]}
        if "append" in argv:
            return {"id": "reply_1"}
        raise RuntimeError("mempalace_missing")

    module._call_mempalace = _fake_reply_cli
    reply_args = argparse.Namespace(
        agent="windows-cursor",
        event="req_1",
        body="done",
        status="ready",
        dry_run=False,
    )
    with contextlib.redirect_stdout(io.StringIO()):
        missing_rc = module.cmd_reply(reply_args)
    if missing_rc != 4:
        return _emit({"ok": False, "selftest": "reply_ack_missing_rc", "rc": missing_rc}, 1)

    # One watch per identity: a second lock on the same file is refused.
    with tempfile.TemporaryDirectory() as lock_root:
        lock_file = Path(lock_root) / "agent.lock"
        first = module._hold_lock(lock_file)
        if first is None:
            return _emit({"ok": False, "selftest": "watch_lock_acquire"}, 1)
        second = module._hold_lock(lock_file)
        first.close()
        if second is not None:
            return _emit({"ok": False, "selftest": "watch_lock_held"}, 1)

    # A child that outlives its timeout is terminated and logged, not acked.
    class _TimeoutProc:
        def __init__(self) -> None:
            self.terminated = False
            self.killed = False

        def wait(self, timeout: float | None = None) -> int:
            if timeout is not None and not self.terminated and not self.killed:
                raise subprocess.TimeoutExpired(cmd="child", timeout=timeout)
            return 0

        def terminate(self) -> None:
            self.terminated = True

        def kill(self) -> None:
            self.killed = True

    class _Handle:
        def __init__(self) -> None:
            self.closed = False

        def close(self) -> None:
            self.closed = True

    with tempfile.TemporaryDirectory() as timeout_root:
        timeout_log = Path(timeout_root) / "logs"
        proc = _TimeoutProc()
        handle = _Handle()
        with contextlib.redirect_stdout(io.StringIO()):
            module._wait_child(proc, handle, "windows-cursor", "evt_x", timeout_log, 3600)
        if not proc.terminated or not handle.closed:
            return _emit({"ok": False, "selftest": "child_timeout"}, 1)
        if '"action": "child_timeout"' not in (timeout_log / "watch.log").read_text(encoding="utf-8"):
            return _emit({"ok": False, "selftest": "child_timeout_log"}, 1)

    # A held event gives up after hold_limit and is moved to the skip file.
    with tempfile.TemporaryDirectory() as hold_root:
        hold_root_path = Path(hold_root)
        hold_pending = hold_root_path / "p.pending.json"
        hold_skip = hold_root_path / "s.skip.json"
        hold_log = hold_root_path / "logs"
        hold_list = [{"id": "evt_h", "type": "task.request"}]
        with contextlib.redirect_stdout(io.StringIO()):
            hold_list, gave_up = module.hold_event(
                hold_pending, hold_list, "evt_h", 3, hold_skip, {}, hold_log, "windows-cursor"
            )
        if gave_up or hold_list[0].get("_holds") != 1:
            return _emit({"ok": False, "selftest": "hold_count"}, 1)
        with contextlib.redirect_stdout(io.StringIO()):
            for _ in range(3):
                hold_list, gave_up = module.hold_event(
                    hold_pending, hold_list, "evt_h", 3, hold_skip, {}, hold_log, "windows-cursor"
                )
        if not gave_up or hold_list:
            return _emit({"ok": False, "selftest": "hold_give_up"}, 1)
        if "evt_h" not in module._load_skips(hold_skip):
            return _emit({"ok": False, "selftest": "hold_skipped"}, 1)

    # Preamble containing '{' before JSON object must still parse.
    if _parse_json('[warn] {default}\n{"ok": true}') != {"ok": True}:
        return _emit({"ok": False, "selftest": "parse_json_preamble"}, 1)

    # safe_name guards Windows reserved device names and caps length.
    if safe_name("NUL") == "NUL" or safe_name("con.txt").lower().startswith("con."):
        return _emit({"ok": False, "selftest": "safe_name_reserved"}, 1)
    if len(safe_name("a" * 300)) > 100:
        return _emit({"ok": False, "selftest": "safe_name_length"}, 1)

    # _pending_path strips .skip so <agent>.skip.json -> <agent>.pending.json.
    if _pending_path(Path("/tmp/windows-cursor.skip.json")).name != "windows-cursor.pending.json":
        return _emit({"ok": False, "selftest": "pending_path_name"}, 1)

    # _load_config rejects bools for int fields and empty launcher entries.
    with tempfile.TemporaryDirectory() as bad_cfg_root:
        bad_cfg = Path(bad_cfg_root) / "config.json"
        bad_cfg.write_text(
            json.dumps(
                {
                    "child_timeout": True,
                    "hold_limit": False,
                    "launchers": {"-empty": [], "": ["echo"], "-blank": [""]},
                }
            ),
            encoding="utf-8",
        )
        loaded_bad = _load_config(bad_cfg)
        if (
            loaded_bad["child_timeout"] != DEFAULT_CONFIG["child_timeout"]
            or loaded_bad["hold_limit"] != DEFAULT_CONFIG["hold_limit"]
            or "-empty" in loaded_bad["launchers"]
            or "" in loaded_bad["launchers"]
            or "-blank" in loaded_bad["launchers"]
        ):
            return _emit({"ok": False, "selftest": "config_validation"}, 1)

    # inbox_lists with zero requests stops paging acks, and timestamp comparison
    # handles fractional seconds vs 'Z' correctly.
    ack_calls_empty = 0

    def _empty_reqs(argv: list[str]) -> dict:
        nonlocal ack_calls_empty
        if "task.request" in argv:
            return {"events": []}
        ack_calls_empty += 1
        if ack_calls_empty == 1:
            return {"events": [{"id": f"a{i}", "created_at": "2026-12-08T00:00:00Z"} for i in range(500)]}
        return {"events": [{"id": "a_old", "created_at": "2025-01-01T00:00:00Z"}]}

    inbox_lists(_empty_reqs, "windows-cursor")
    if ack_calls_empty > 1:
        return _emit({"ok": False, "selftest": "inbox_empty_stops_acks", "calls": ack_calls_empty}, 1)
    if oldest_created_at([{"created_at": "2026-12-08T00:00:00Z"}, {"created_at": "2026-12-08T00:00:00.500Z"}]) != _parse_iso_ts("2026-12-08T00:00:00Z"):
        return _emit({"ok": False, "selftest": "iso_ts_order"}, 1)

    # A locked watch must not log "action": "up" before failing with watch_locked.
    with tempfile.TemporaryDirectory() as locked_root:
        root = Path(locked_root)
        (root / "workspace").mkdir()
        skip_f = root / "watch" / "windows-cursor.skip.json"
        held_lock = module._hold_lock(skip_f.with_name("windows-cursor.lock"))
        assert held_lock is not None
        try:
            locked_args = argparse.Namespace(
                agent="windows-cursor",
                workspace=str(root / "workspace"),
                log_dir=str(root / "logs"),
                skip_file=str(skip_f),
                config=str(root / "watch" / "config.json"),
                child_timeout=60,
                hold_limit=3,
                dry_run=False,
            )
            module._mempalace = lambda: "mempalace"
            with contextlib.redirect_stdout(io.StringIO()):
                locked_rc = module.cmd_watch(locked_args)
            log_text = (root / "logs" / "watch.log").read_text(encoding="utf-8")
            if locked_rc != 1 or '"action": "up"' in log_text or '"action": "watch_locked"' not in log_text:
                return _emit({"ok": False, "selftest": "locked_no_up"}, 1)
        finally:
            held_lock.close()

    # Non-dict JSON lines from the listener must log bad_json and exit cleanly
    # instead of crashing the reader thread and deadlocking events.get().
    with tempfile.TemporaryDirectory() as nondict_root:
        root = Path(nondict_root)
        (root / "workspace").mkdir()
        nondict_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(root / "watch" / "agent.skip.json"),
            config=str(root / "watch" / "config.json"),
            child_timeout=60,
            hold_limit=3,
            dry_run=False,
        )
        module._mempalace = lambda: "mempalace"
        module._call_mempalace = lambda argv: {"events": []}
        _reset_fake(["[]\n", "123\n"])
        real_popen = subprocess.Popen
        subprocess.Popen = _FakePopen
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                nondict_rc = module.cmd_watch(nondict_args)
        finally:
            subprocess.Popen = real_popen
        log_text = (root / "logs" / "watch.log").read_text(encoding="utf-8")
        if nondict_rc != 1 or '"action": "bad_json"' not in log_text:
            return _emit({"ok": False, "selftest": "nondict_json_safe"}, 1)

    # cmd_reply uses --body-file on real execution (avoids Windows 8191-char cap).
    reply_seen: list[list[str]] = []

    def _capture_reply(argv: list[str]) -> dict:
        reply_seen.append(argv)
        if "list" in argv:
            return {"events": [request_row]}
        if "append" in argv:
            return {"id": "reply_file_1"}
        return {"id": "ack_file_1"}

    module._call_mempalace = _capture_reply
    with contextlib.redirect_stdout(io.StringIO()):
        reply_rc = module.cmd_reply(reply_args)
    append_argv = next((a for a in reply_seen if "append" in a), [])
    if reply_rc != 0 or "--body-file" not in append_argv:
        return _emit({"ok": False, "selftest": "reply_body_file", "rc": reply_rc, "argv": append_argv}, 1)

    # launcher_matches must agree with launcher_argv on empty suffix keys.
    if launcher_matches("windows-pi", {"": ["echo"]}):
        return _emit({"ok": False, "selftest": "launcher_matches_empty_suffix"}, 1)

    # _live_round skips cleanly (rc 0) when mempalace is missing, rejects
    # whitespace agent (rc 2), works from any install dir via temp git repo,
    # and cleans up open smoke tasks on mid-round failure.
    module._mempalace = lambda: None
    with contextlib.redirect_stdout(io.StringIO()) as skip_buf:
        skip_rc = module._live_round("windows-smoke")
    if skip_rc != 0 or '"skipped": "mempalace_missing"' not in skip_buf.getvalue():
        return _emit({"ok": False, "selftest": "live_skip_missing", "rc": skip_rc}, 1)

    with contextlib.redirect_stdout(io.StringIO()):
        bad_live_rc = module._live_round("   ")
    if bad_live_rc != 2:
        return _emit({"ok": False, "selftest": "live_bad_agent", "rc": bad_live_rc}, 1)

    fake_log: list[dict] = []
    cleanup_acks: list[list[str]] = []

    def _fake_live_palace(argv: list[str]) -> dict:
        if argv[:2] == ["task", "create"]:
            ev = {
                "id": "smoke_req_1",
                "type": "task.request",
                "stream": "project/agent_fleet_smoke",
                "room": "delegation",
                "from_agent": "windows-smoke",
                "to_agent": "windows-smoke",
                "correlation_id": "smoke_corr_1",
                "created_at": "2026-12-08T00:00:00Z",
            }
            fake_log.append(ev)
            return {"ok": True, "task": ev}
        if argv[:2] == ["logstream", "list"]:
            want_type = argv[argv.index("--type") + 1] if "--type" in argv else None
            return {"events": [e for e in fake_log if want_type is None or e.get("type") == want_type]}
        if argv[:2] == ["logstream", "append"]:
            rep = {"id": "smoke_rep_1", "type": "task.reply", "correlation_id": "smoke_corr_1"}
            fake_log.append(rep)
            return rep
        if argv[:2] == ["logstream", "ack"]:
            status_val = argv[argv.index("--status") + 1]
            target = argv[-1]
            if status_val == "failed":
                cleanup_acks.append(argv)
            ack_ev = {
                "id": f"smoke_ack_{len(fake_log)}",
                "type": "event.ack",
                "status": status_val,
                "correlation_id": "smoke_corr_1",
                "created_at": "2026-12-08T00:00:05Z",
                "metadata": {"ack_of": target},
            }
            fake_log.append(ack_ev)
            return ack_ev
        return {}

    module._mempalace = lambda: "mempalace"
    module._call_mempalace = _fake_live_palace
    module._run_mempalace = lambda argv, dry_run: module._emit(_fake_live_palace(argv), 0)
    with contextlib.redirect_stdout(io.StringIO()) as live_buf:
        live_ok_rc = module._live_round("windows-smoke")
    if live_ok_rc != 0 or '"round": "smoke_req_1"' not in live_buf.getvalue():
        return _emit({"ok": False, "selftest": "live_round_happy", "rc": live_ok_rc}, 1)

    # Simulate reply failure after send succeeds -> must trigger cleanup ack.
    fake_log.clear()
    cleanup_acks.clear()

    def _fail_on_append(argv: list[str]) -> dict:
        if argv[:2] == ["logstream", "append"]:
            raise RuntimeError("boom")
        return _fake_live_palace(argv)

    module._call_mempalace = _fail_on_append
    module._run_mempalace = lambda argv, dry_run: module._emit(_fake_live_palace(argv), 0)
    with contextlib.redirect_stdout(io.StringIO()):
        live_fail_rc = module._live_round("windows-smoke")
    if live_fail_rc != 1 or not cleanup_acks:
        return _emit({"ok": False, "selftest": "live_round_cleanup", "rc": live_fail_rc}, 1)

    # allowed_senders in config blocks untrusted senders from launching a child.
    with tempfile.TemporaryDirectory() as allow_root:
        root = Path(allow_root)
        (root / "workspace" / "demo").mkdir(parents=True)
        cfg_f = root / "watch" / "config.json"
        cfg_f.parent.mkdir(parents=True, exist_ok=True)
        cfg_f.write_text(json.dumps({"allowed_senders": ["windows-opencode"]}), encoding="utf-8")
        allow_args = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(root / "workspace"),
            log_dir=str(root / "logs"),
            skip_file=str(root / "watch" / "agent.skip.json"),
            config=str(cfg_f),
            child_timeout=60,
            hold_limit=3,
            dry_run=False,
        )
        untrusted = {
            "id": "evt_untrusted",
            "type": "task.request",
            "from_agent": "lan-stranger",
            "stream": "project/demo",
            "created_at": "2026-12-08T00:00:00Z",
        }
        module._mempalace = lambda: "mempalace"
        module._call_mempalace = lambda argv: {"events": []}
        _reset_fake([json.dumps({"events": [untrusted]}) + "\n"])
        real_popen = subprocess.Popen
        subprocess.Popen = _FakePopen
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                module.cmd_watch(allow_args)
        finally:
            subprocess.Popen = real_popen
        allow_log = (root / "logs" / "watch.log").read_text(encoding="utf-8")
        if _FakePopen.timeline or '"action": "untrusted_sender"' not in allow_log:
            return _emit({"ok": False, "selftest": "allowed_senders"}, 1)

    # project_facts inside a linked worktree must report the main repo name, not the topic dir.
    with tempfile.TemporaryDirectory(prefix="agent-handoff-wt-") as wt_td:
        wt_main = Path(wt_td) / "demo-main-repo"
        _init_smoke_repo(wt_main)
        wt_linked = wt_main / ".worktrees" / "topic-x"
        wt_linked.parent.mkdir(parents=True, exist_ok=True)
        wt_add = _git(wt_main, "worktree", "add", "-b", "wt/topic-x", str(wt_linked))
        if wt_add.returncode != 0:
            return _emit({"ok": False, "selftest": "worktree_project_facts_setup"}, 1)
        proj_name, proj_branch, _ = project_facts(wt_linked)
        if proj_name != "demo-main-repo" or proj_branch != "wt/topic-x":
            return _emit({"ok": False, "selftest": "worktree_project_facts", "got": [proj_name, proj_branch]}, 1)

    # Broken config.json reports a config_error instead of failing silently.
    with tempfile.TemporaryDirectory(prefix="agent-handoff-cfgerr-") as cfg_td:
        bad_cfg = Path(cfg_td) / "config.json"
        bad_cfg.write_text("{not-valid-json", encoding="utf-8")
        _, cfg_err = _load_config_with_error(bad_cfg)
        if not cfg_err:
            return _emit({"ok": False, "selftest": "config_error_report"}, 1)

    # cmd_reply stops paging as soon as the target request is found on page 1.
    reply_pages = 0
    orig_call = module._call_mempalace
    try:
        def _paged_reply_call(argv: list[str]) -> dict:
            nonlocal reply_pages
            if argv[:2] == ["logstream", "list"]:
                reply_pages += 1
                if reply_pages == 1:
                    evs = [
                        {
                            "id": f"r-{i}",
                            "type": "task.request",
                            "stream": "project/demo",
                            "from_agent": "windows-opencode",
                            "correlation_id": "corr-1",
                        }
                        for i in range(500)
                    ]
                    return {"events": evs}
                return {"events": [{"id": "r-old", "type": "task.request"}]}
            return {"ok": True}

        module._call_mempalace = _paged_reply_call
        with contextlib.redirect_stdout(io.StringIO()):
            rc = module.cmd_reply(
                argparse.Namespace(
                    agent="windows-cursor",
                    event="r-0",
                    body="done",
                    status="ready",
                    dry_run=True,
                )
            )
        if rc != 0 or reply_pages != 1:
            return _emit({"ok": False, "selftest": "reply_early_stop", "rc": rc, "pages": reply_pages}, 1)
    finally:
        module._call_mempalace = orig_call

    # Round 3 pins: fail-closed allowed_senders, real _stop_proc.
    with tempfile.TemporaryDirectory(prefix="agent-handoff-r3-") as r3_td:
        r3_root = Path(r3_td)
        (r3_root / "workspace" / "demo").mkdir(parents=True)
        bad_allow = r3_root / "watch" / "bad_allow.json"
        bad_allow.parent.mkdir(parents=True, exist_ok=True)
        bad_allow.write_text(json.dumps({"allowed_senders": "windows-opencode"}), encoding="utf-8")
        _, bad_err = _load_config_with_error(bad_allow)
        if not bad_err:
            return _emit({"ok": False, "selftest": "allowed_senders_wrong_type"}, 1)
        bad_args_ns = argparse.Namespace(
            agent="windows-cursor",
            workspace=str(r3_root / "workspace"),
            log_dir=str(r3_root / "logs"),
            skip_file=str(r3_root / "watch" / "agent.skip.json"),
            config=str(bad_allow),
            child_timeout=60,
            hold_limit=3,
            dry_run=False,
        )
        module._mempalace = lambda: "mempalace"
        with contextlib.redirect_stdout(io.StringIO()):
            if module.cmd_watch(bad_args_ns) != 2:
                return _emit({"ok": False, "selftest": "bad_config_fail_closed"}, 1)

        p_kwargs: dict[str, object] = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True}
        if os.name == "nt":
            p_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            p_kwargs["start_new_session"] = True
        real_child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], **p_kwargs)
        _stop_proc(real_child)
        if real_child.poll() is None:
            real_child.kill()
            real_child.wait(timeout=5)
            return _emit({"ok": False, "selftest": "stop_proc_real_child"}, 1)

    if not run_live:
        return _emit({"ok": True, "selftest": "passed"}, 0)
    return _live_round(smoke_agent)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_install_check(args: argparse.Namespace) -> int:
    """Compare the four installed copies to the repo bin, byte for byte.

    Run from inside the clone: the repo bin is this script's own directory.
    A selftest that prints "passed" does not prove the installed copy matches
    this checkout (the copy can drift), so this is the machine-checkable form
    of the hash-compare in HANDS-ON.
    """
    repo_bin = Path(__file__).resolve().parent
    if not args.dir.strip():
        return _emit({"ok": False, "reason": "bad_args"}, 2)
    installed = Path(args.dir).expanduser().resolve()
    if repo_bin == installed:
        return _emit(
            {
                "ok": False,
                "reason": "run_from_clone",
                "hint": "run this from the repo checkout, not the installed copy",
            },
            2,
        )
    missing = []
    mismatched = []
    try:
        for name in INSTALL_FILES:
            source = repo_bin / name
            if not source.exists():
                return _emit({"ok": False, "reason": "repo_file_missing", "file": name}, 4)
            target = installed / name
            if not target.exists():
                missing.append(name)
            elif _sha256(source) != _sha256(target):
                mismatched.append(name)
    except OSError as exc:
        return _emit({"ok": False, "reason": "io", "detail": str(exc)[:300]}, 4)
    if missing or mismatched:
        return _emit(
            {
                "ok": False,
                "repo": str(repo_bin),
                "installed": str(installed),
                "missing": missing,
                "mismatched": mismatched,
            },
            1,
        )
    return _emit(
        {"ok": True, "repo": str(repo_bin), "installed": str(installed), "files": list(INSTALL_FILES)},
        0,
    )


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

    watch = sub.add_parser("watch")
    watch.add_argument("--agent", required=True)
    watch.add_argument("--workspace", required=True)
    watch.add_argument("--log-dir", default=str(Path.home() / ".mempalace" / "watch" / "logs"))
    watch.add_argument("--skip-file", default="")
    watch.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    watch.add_argument("--child-timeout", type=int, default=None)
    watch.add_argument("--hold-limit", type=int, default=None)
    watch.add_argument("--dry-run", action="store_true")

    selftest_cmd = sub.add_parser("selftest")
    selftest_cmd.add_argument("--live", action="store_true")
    selftest_cmd.add_argument("--agent", default="windows-smoke")
    install = sub.add_parser("install-check")
    install.add_argument("--dir", default=str(Path.home() / ".agents" / "bin"))
    args = parser.parse_args(argv)
    if args.cmd == "watch" and not args.skip_file.strip():
        safe = safe_name(args.agent)
        args.skip_file = str(Path.home() / ".mempalace" / "watch" / f"{safe}.skip.json")
    if args.cmd == "selftest":
        return selftest(live=args.live, agent=args.agent)
    if args.cmd == "install-check":
        return cmd_install_check(args)
    if args.cmd == "send":
        return cmd_send(args)
    if args.cmd == "inbox":
        return cmd_inbox(args)
    if args.cmd == "reply":
        return cmd_reply(args)
    if args.cmd == "watch":
        return cmd_watch(args)
    return cmd_ack(args)


if __name__ == "__main__":
    sys.exit(main())
