#!/usr/bin/env python3
r"""agent-worktree.py — isolated git working area for one topic.

git worktree: one checkout per topic so two agents can write without
sharing the main tree. This fleet does not run Claude Code.

The worktree sits at <repo>/.worktrees/<topic> on branch wt/<topic>.
That stays inside the project. A sibling folder under the workspace root
made path-contains fences match the wrong tree.

Usage:
    python ~/.agents/bin/agent-worktree.py add <repo> <topic> --agent <identity>
    python ~/.agents/bin/agent-worktree.py list <repo>
    python ~/.agents/bin/agent-worktree.py remove <repo> <topic> [--force]
    python ~/.agents/bin/agent-worktree.py selftest

Exit: 0 ok, 1 blocked / dirty, 2 bad args, 4 git error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SLUG = re.compile(r"[^a-z0-9-]+")


def _resolved(path: str) -> Path:
    return Path(path).expanduser().resolve()


def _portable(resolved: Path) -> str:
    parts = resolved.parts
    if "workspace" in parts:
        i = parts.index("workspace")
        return "/".join(parts[i:])
    home = Path.home().resolve()
    try:
        return "~/" + resolved.relative_to(home).as_posix()
    except ValueError:
        return resolved.as_posix()


def _slug(topic: str) -> str | None:
    text = SLUG.sub("-", topic.strip().lower()).strip("-")
    return text or None


def _git(repo: Path, args: list[str], check: bool = True, extra_env: dict | None = None):
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    if check and proc.returncode != 0:
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "git",
                    "cmd": args,
                    "stderr": (proc.stderr or proc.stdout).strip(),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        raise SystemExit(4)
    return proc


def _repo_root(path: Path) -> Path:
    proc = _git(path, ["rev-parse", "--show-toplevel"])
    return Path(proc.stdout.strip()).resolve()


def _git_common_dir(repo: Path) -> Path:
    proc = _git(repo, ["rev-parse", "--git-common-dir"])
    p = Path(proc.stdout.strip())
    if not p.is_absolute():
        p = (repo / p).resolve()
    return p


def _ensure_exclude(repo: Path) -> None:
    exclude = _git_common_dir(repo) / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    line = ".worktrees/"
    existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    if line not in existing.splitlines():
        with exclude.open("a", encoding="utf-8") as fh:
            if existing and not existing.endswith("\n"):
                fh.write("\n")
            fh.write(line + "\n")


def _worktree_path(repo: Path, topic: str) -> Path:
    return repo / ".worktrees" / topic


def _branch(topic: str) -> str:
    return f"wt/{topic}"


def add(repo: str, topic: str, agent: str) -> int:
    topic = _slug(topic)
    if not topic:
        print(json.dumps({"ok": False, "reason": "empty_topic"}))
        return 2
    root = _repo_root(_resolved(repo))
    dest = _worktree_path(root, topic)
    branch = _branch(topic)
    if dest.exists():
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "exists",
                    "path": _portable(dest),
                    "branch": branch,
                },
                ensure_ascii=False,
            )
        )
        return 1
    _ensure_exclude(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    exists = _git(root, ["show-ref", "--verify", f"refs/heads/{branch}"], check=False)
    if exists.returncode == 0:
        _git(root, ["worktree", "add", str(dest), branch])
    else:
        _git(root, ["worktree", "add", "-b", branch, str(dest)])
    print(
        json.dumps(
            {
                "ok": True,
                "path": _portable(dest),
                "branch": branch,
                "repo": _portable(root),
                "agent": agent,
                "topic": topic,
            },
            ensure_ascii=False,
        )
    )
    return 0


def list_trees(repo: str) -> int:
    root = _repo_root(_resolved(repo))
    proc = _git(root, ["worktree", "list", "--porcelain"])
    trees = []
    current: dict = {}
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if current:
                trees.append(current)
            current = {"path": _portable(Path(line.split(" ", 1)[1]))}
        elif line.startswith("branch "):
            ref = line.split(" ", 1)[1]
            current["branch"] = ref.replace("refs/heads/", "")
        elif line.startswith("HEAD "):
            current["head"] = line.split(" ", 1)[1]
        elif line == "":
            if current:
                trees.append(current)
                current = {}
    if current:
        trees.append(current)
    print(json.dumps({"ok": True, "repo": _portable(root), "worktrees": trees}, ensure_ascii=False, indent=2))
    return 0


def _dirty(worktree: Path) -> bool:
    proc = _git(worktree, ["status", "--porcelain"])
    return bool(proc.stdout.strip())


def _registered(root: Path, dest: Path) -> bool:
    proc = _git(root, ["worktree", "list", "--porcelain"])
    want = dest.resolve()
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if Path(line.split(" ", 1)[1]).resolve() == want:
                return True
    return False


def remove(repo: str, topic: str, force: bool) -> int:
    topic = _slug(topic)
    if not topic:
        print(json.dumps({"ok": False, "reason": "empty_topic"}))
        return 2
    root = _repo_root(_resolved(repo))
    dest = _worktree_path(root, topic)
    branch = _branch(topic)
    if dest.exists():
        if not force and _dirty(dest):
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "dirty",
                        "path": _portable(dest),
                    },
                    ensure_ascii=False,
                )
            )
            return 1
        args = ["worktree", "remove", str(dest)]
        if force:
            args.append("--force")
        _git(root, args)
    else:
        _git(root, ["worktree", "prune"])
        if _registered(root, dest):
            _git(root, ["worktree", "remove", "--force", str(dest)])
        else:
            print(json.dumps({"ok": True, "path": _portable(dest), "removed": False, "reason": "absent"}))
            return 0
    _git(root, ["branch", "-D" if force else "-d", branch], check=False)
    print(json.dumps({"ok": True, "path": _portable(dest), "removed": True, "branch": branch}))
    return 0


def selftest() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="agent-worktree-"))
    env = {
        "GIT_AUTHOR_NAME": "selftest",
        "GIT_AUTHOR_EMAIL": "selftest@example.invalid",
        "GIT_COMMITTER_NAME": "selftest",
        "GIT_COMMITTER_EMAIL": "selftest@example.invalid",
    }
    try:
        init = subprocess.run(
            ["git", "init", "-b", "main", str(tmp)], capture_output=True, text=True
        )
        if init.returncode != 0:
            subprocess.run(["git", "init", str(tmp)], check=True, capture_output=True, text=True)
        _git(tmp, ["commit", "--allow-empty", "-m", "init"], extra_env=env)
        rc = add(str(tmp), "中文名", "agent-a")
        if rc != 2:
            raise SystemExit(f"non-ascii topic should be empty_topic, got {rc}")
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"add failed: {rc}")
        dest = _worktree_path(tmp, "review-p3")
        if not dest.is_dir():
            raise SystemExit("worktree dir missing")
        rc = add(str(tmp), "review-p3", "agent-b")
        if rc != 1:
            raise SystemExit(f"second add should block, got {rc}")
        shutil.rmtree(dest, ignore_errors=True)
        rc = remove(str(tmp), "review-p3", force=False)
        if rc != 0:
            raise SystemExit(f"stale remove failed: {rc}")
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"add after stale remove failed: {rc}")
        rc = remove(str(tmp), "review-p3", force=False)
        if rc != 0:
            raise SystemExit(f"clean remove failed: {rc}")
        if dest.exists():
            raise SystemExit("worktree still on disk")
        print(json.dumps({"ok": True, "selftest": "passed"}))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser(prog="agent-worktree")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("repo")
    p_add.add_argument("topic")
    p_add.add_argument("--agent", required=True)

    p_list = sub.add_parser("list")
    p_list.add_argument("repo")

    p_rm = sub.add_parser("remove")
    p_rm.add_argument("repo")
    p_rm.add_argument("topic")
    p_rm.add_argument("--force", action="store_true")

    sub.add_parser("selftest")

    args = ap.parse_args()
    if args.cmd == "add":
        return add(args.repo, args.topic, args.agent)
    if args.cmd == "list":
        return list_trees(args.repo)
    if args.cmd == "remove":
        return remove(args.repo, args.topic, args.force)
    if args.cmd == "selftest":
        return selftest()
    return 2


if __name__ == "__main__":
    sys.exit(main())
