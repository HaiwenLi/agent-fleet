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
    python ~/.agents/bin/agent-worktree.py remove <repo> <topic> --agent <identity> [--force]
    python ~/.agents/bin/agent-worktree.py selftest

Ownership is advisory: add writes an owner marker under <repo>/.worktrees/.owners/
(git-excluded). remove refuses unless the caller is the owner (or passes --force),
and an unmerged branch is reported as branch_unmerged_kept, never silently dropped.

Exit: 0 ok, 1 blocked / dirty / not owner / branch kept, 2 bad args, 4 git error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

SLUG = re.compile(r"[^a-z0-9-]+")
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
)


# Portable-key logic lives once in fleet_common.py. HANDS-ON copies four
# files side by side. Do not reimplement _resolved/_portable here.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleet_common import _portable, _resolved  # noqa: E402  (sibling import after sys.path)


def _slug(topic: str) -> str | None:
    text = SLUG.sub("-", topic.strip().lower()).strip("-")
    if not text or text in _WINDOWS_RESERVED:
        return None
    return text


def _git(repo: Path, args: list[str], check: bool = True, extra_env: dict | None = None):
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
    except FileNotFoundError as exc:
        print(
            json.dumps(
                {"ok": False, "reason": "git_missing", "cmd": args, "stderr": str(exc)},
            ),
            file=sys.stderr,
        )
        raise SystemExit(4)
    except OSError as exc:
        print(
            json.dumps(
                {"ok": False, "reason": "io", "cmd": args, "error": str(exc)},
            ),
            file=sys.stderr,
        )
        raise SystemExit(4)
    if check and proc.returncode != 0:
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "git",
                    "cmd": args,
                    "stderr": (proc.stderr or proc.stdout).strip(),
                },
                ),
            file=sys.stderr,
        )
        raise SystemExit(4)
    return proc


def _repo_root(path: Path) -> Path:
    proc = _git(path, ["rev-parse", "--show-toplevel"])
    top = Path(proc.stdout.strip()).resolve()
    # If invoked from inside a linked worktree (.worktrees/<t1>), resolve to
    # the main worktree root so we never nest .worktrees/<t1>/.worktrees/<t2>.
    gd_proc = _git(top, ["rev-parse", "--git-dir"], check=False)
    cd_proc = _git(top, ["rev-parse", "--git-common-dir"], check=False)
    if gd_proc.returncode == 0 and cd_proc.returncode == 0:
        gd_raw = Path(gd_proc.stdout.strip())
        cd_raw = Path(cd_proc.stdout.strip())
        gd = (top / gd_raw).resolve() if not gd_raw.is_absolute() else gd_raw.resolve()
        cd = (top / cd_raw).resolve() if not cd_raw.is_absolute() else cd_raw.resolve()
        if gd != cd:
            if cd.name == ".git" and cd.parent.is_dir():
                return cd.parent.resolve()
            wt_proc = _git(top, ["worktree", "list", "--porcelain"], check=False)
            if wt_proc.returncode == 0:
                for line in wt_proc.stdout.splitlines():
                    if line.startswith("worktree "):
                        candidate = Path(line.split(" ", 1)[1]).resolve()
                        if candidate.is_dir():
                            return candidate
                        break
    return top


def _git_common_dir(repo: Path) -> Path:
    proc = _git(repo, ["rev-parse", "--git-common-dir"])
    p = Path(proc.stdout.strip())
    if not p.is_absolute():
        p = (repo / p).resolve()
    return p


def _io_fail(exc: OSError) -> int:
    print(json.dumps({"ok": False, "reason": "io", "error": str(exc)}), file=sys.stderr)
    return 4


def _rmtree_force(path: Path) -> None:
    def _on_err(func, target, _exc_info):
        try:
            parent = os.path.dirname(target)
            if parent and os.path.isdir(parent):
                try:
                    os.chmod(parent, stat.S_IRWXU)
                except OSError:
                    pass
            mode = stat.S_IRWXU if os.path.isdir(target) else (stat.S_IWRITE | stat.S_IREAD)
            os.chmod(target, mode)
            func(target)
        except OSError:
            raise

    shutil.rmtree(path, onerror=_on_err)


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


def _owner_marker(root: Path, topic: str) -> Path:
    return root / ".worktrees" / ".owners" / topic


def _branch(topic: str) -> str:
    return f"wt/{topic}"


def add(repo: str, topic: str, agent: str, slug: str | None = None) -> int:
    if not repo.strip():
        print(json.dumps({"ok": False, "reason": "bad_repo"}))
        return 2
    agent = agent.strip()
    if not agent:
        print(json.dumps({"ok": False, "reason": "bad_agent"}))
        return 2
    topic_slug = _slug(slug) if slug is not None else _slug(topic)
    if not topic_slug:
        print(json.dumps({"ok": False, "reason": "empty_topic"}))
        return 2
    try:
        root = _repo_root(_resolved(repo))
    except (OSError, ValueError, RuntimeError) as exc:
        return _io_fail(exc)
    dest = _worktree_path(root, topic_slug)
    branch = _branch(topic_slug)
    if dest.exists() or dest.is_symlink():
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "exists",
                    "path": _portable(dest),
                    "branch": branch,
                },
            )
        )
        return 1
    marker = _owner_marker(root, topic_slug)
    reserved_marker = False
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(marker), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            holder = marker.read_text(encoding="utf-8").strip()
            if holder and holder != agent:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "reason": "not_owner",
                            "path": _portable(dest),
                            "branch": branch,
                            "holder": holder,
                        }
                    )
                )
                return 1
            if not holder:
                marker.write_text(agent + "\n", encoding="utf-8")
        else:
            reserved_marker = True
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(agent + "\n")
        _ensure_exclude(root)
        _git(root, ["worktree", "prune"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        exists = _git(root, ["show-ref", "--verify", f"refs/heads/{branch}"], check=False)
        if exists.returncode == 0:
            _git(root, ["worktree", "add", str(dest), branch])
        else:
            _git(root, ["worktree", "add", "-b", branch, str(dest)])
    except (OSError, UnicodeDecodeError) as exc:
        if reserved_marker:
            marker.unlink(missing_ok=True)
        return _io_fail(exc)
    except BaseException:
        if reserved_marker:
            marker.unlink(missing_ok=True)
        raise
    print(
        json.dumps(
            {
                "ok": True,
                "path": _portable(dest),
                "branch": branch,
                "repo": _portable(root),
                "agent": agent,
                "topic": topic_slug,
            },
        )
    )
    return 0


def _read_owner(root: Path, current: dict) -> str | None:
    """Owner marker key from the branch wt/<topic>, falling back to the dir name.

    The branch is authoritative: a manually created or renamed tree keeps its
    branch, so the dir name can lie. A marker that is missing or unreadable
    is reported as no owner rather than crashing the whole list.
    """
    branch = current.get("branch") or ""
    if branch.startswith("wt/"):
        topic = branch[len("wt/") :]
    else:
        raw = current.get("_raw")
        wt_dir = (root / ".worktrees").resolve()
        topic = raw.name if isinstance(raw, Path) and raw.parent == wt_dir else ""
    if not topic:
        return None
    marker = _owner_marker(root, topic)
    try:
        if marker.exists():
            return marker.read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        return None
    return None


def _finalize_tree(root: Path, current: dict) -> dict:
    owner = _read_owner(root, current)
    if owner is not None:
        current["owner"] = owner
    current.pop("_raw", None)
    return current


def list_trees(repo: str) -> int:
    if not repo.strip():
        print(json.dumps({"ok": False, "reason": "bad_repo"}))
        return 2
    try:
        root = _repo_root(_resolved(repo))
    except (OSError, ValueError, RuntimeError) as exc:
        return _io_fail(exc)
    proc = _git(root, ["worktree", "list", "--porcelain"])
    trees = []
    current: dict = {}
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if current:
                trees.append(_finalize_tree(root, current))
            raw = Path(line.split(" ", 1)[1]).resolve()
            current = {"path": _portable(raw), "_raw": raw}
        elif line.startswith("branch "):
            ref = line.split(" ", 1)[1]
            current["branch"] = ref.removeprefix("refs/heads/")
        elif line.startswith("HEAD "):
            current["head"] = line.split(" ", 1)[1]
        elif line == "":
            if current:
                trees.append(_finalize_tree(root, current))
                current = {}
    if current:
        trees.append(_finalize_tree(root, current))
    print(
        json.dumps(
            {"ok": True, "repo": _portable(root), "worktrees": trees},
            indent=2,
        )
    )
    return 0


def _dirty_files(worktree: Path) -> list[str]:
    proc = _git(worktree, ["status", "--porcelain"])
    return [line for line in proc.stdout.splitlines() if line.strip()]


def _registered(root: Path, dest: Path) -> bool:
    proc = _git(root, ["worktree", "list", "--porcelain"])
    want = dest.resolve()
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            if Path(line.split(" ", 1)[1]).resolve() == want:
                return True
    return False


def remove(repo: str, topic: str, agent: str, force: bool, slug: str | None = None) -> int:
    if not repo.strip():
        print(json.dumps({"ok": False, "reason": "bad_repo"}))
        return 2
    agent = agent.strip()
    if not agent:
        print(json.dumps({"ok": False, "reason": "bad_agent"}))
        return 2
    topic_slug = _slug(slug) if slug is not None else _slug(topic)
    if not topic_slug:
        print(json.dumps({"ok": False, "reason": "empty_topic"}))
        return 2
    try:
        root = _repo_root(_resolved(repo))
    except (OSError, ValueError, RuntimeError) as exc:
        return _io_fail(exc)
    dest = _worktree_path(root, topic_slug)
    branch = _branch(topic_slug)
    marker = _owner_marker(root, topic_slug)

    dir_exists = dest.exists() or dest.is_symlink()
    is_registered = _registered(root, dest)
    has_branch = (
        _git(root, ["show-ref", "--verify", f"refs/heads/{branch}"], check=False).returncode
        == 0
    )

    try:
        holder = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
    except (OSError, UnicodeDecodeError) as exc:
        return _io_fail(exc)
    if holder:
        if holder != agent and not force:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "not_owner",
                        "path": _portable(dest),
                        "holder": holder,
                    }
                )
            )
            return 1
    elif not dir_exists and not is_registered and not has_branch:
        print(
            json.dumps(
                {"ok": True, "path": _portable(dest), "removed": False, "reason": "absent"},
                )
        )
        return 0
    elif not force:
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "no_owner_marker",
                    "path": _portable(dest),
                    "hint": "tree predates ownership tracking; pass --force to remove",
                },
                )
        )
        return 1

    worktree_removed = False
    if dir_exists:
        if not is_registered:
            if not force:
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "reason": "not_a_worktree",
                            "path": _portable(dest),
                            "hint": "directory is not a registered git worktree; pass --force to delete",
                        },
                            )
                )
                return 1
            try:
                if dest.is_symlink() or not dest.is_dir():
                    dest.unlink()
                else:
                    _rmtree_force(dest)
            except OSError as exc:
                return _io_fail(exc)
            worktree_removed = True
        else:
            if not force:
                dirty = _dirty_files(dest)
                if dirty:
                    print(
                        json.dumps(
                            {
                                "ok": False,
                                "reason": "dirty",
                                "path": _portable(dest),
                                "dirty_files": dirty,
                            },
                                    )
                    )
                    return 1
            args = ["worktree", "remove", str(dest)]
            if force:
                args.append("--force")
            _git(root, args)
            worktree_removed = True
    else:
        _git(root, ["worktree", "prune"])
        if _registered(root, dest):
            _git(root, ["worktree", "remove", "--force", str(dest)])
            worktree_removed = True

    has_branch = (
        _git(root, ["show-ref", "--verify", f"refs/heads/{branch}"], check=False).returncode
        == 0
    )
    if not has_branch:
        try:
            marker.unlink(missing_ok=True)
        except OSError as exc:
            return _io_fail(exc)
        if worktree_removed:
            payload = {"ok": True, "path": _portable(dest), "removed": True}
            if force:
                payload["forced"] = True
            print(json.dumps(payload))
        else:
            print(
                json.dumps(
                    {"ok": True, "path": _portable(dest), "removed": False, "reason": "absent"},
                    )
            )
        return 0
    if force:
        proc = _git(root, ["branch", "-D", branch], check=False)
        if proc.returncode != 0:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "git",
                        "cmd": ["branch", "-D", branch],
                        "stderr": (proc.stderr or proc.stdout).strip(),
                    },
                    ),
                file=sys.stderr,
            )
            return 4
        try:
            marker.unlink(missing_ok=True)
        except OSError as exc:
            return _io_fail(exc)
        print(
            json.dumps(
                {
                    "ok": True,
                    "path": _portable(dest),
                    "removed": True,
                    "branch": branch,
                    "forced": True,
                },
            )
        )
        return 0
    proc = _git(root, ["branch", "-d", branch], check=False)
    if proc.returncode != 0:
        err_text = (proc.stderr or proc.stdout).strip()
        if "not fully merged" in err_text.lower():
            # The marker survives: the hint tells the owner to merge and retry,
            # and that retry must pass the ownership check again. Unlinking here
            # dead-ends it at no_owner_marker, where only --force remains —
            # which deletes the branch this exit kept on purpose.
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "branch_unmerged_kept",
                        "path": _portable(dest),
                        "branch": branch,
                        "hint": "worktree removed, branch kept. Merge or push it, then retry, or re-run with --force to delete.",
                    },
                )
            )
            return 1
        print(
            json.dumps(
                {
                    "ok": False,
                    "reason": "git",
                    "cmd": ["branch", "-d", branch],
                    "stderr": err_text,
                },
            ),
            file=sys.stderr,
        )
        return 4
    try:
        marker.unlink(missing_ok=True)
    except OSError as exc:
        return _io_fail(exc)
    print(
        json.dumps(
            {"ok": True, "path": _portable(dest), "removed": True, "branch": branch},
        )
    )
    return 0


def selftest() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="agent-worktree-"))
    env = {
        "GIT_AUTHOR_NAME": "selftest",
        "GIT_AUTHOR_EMAIL": "selftest",
        "GIT_COMMITTER_NAME": "selftest",
        "GIT_COMMITTER_EMAIL": "selftest",
    }
    try:
        init = subprocess.run(
            ["git", "init", "-b", "main", str(tmp)], capture_output=True, text=True
        )
        if init.returncode != 0:
            subprocess.run(["git", "init", str(tmp)], check=True, capture_output=True, text=True)
        _git(tmp, ["commit", "--allow-empty", "-m", "init"], extra_env=env)
        rc = add("   ", "ok-topic", "agent-a")
        if rc != 2:
            raise SystemExit(f"empty repo should be bad_repo (2), got {rc}")
        rc = add(str(tmp), "ok-topic", "")
        if rc != 2:
            raise SystemExit(f"empty agent should be bad_agent (2), got {rc}")
        rc = remove(str(tmp), "never-existed", "agent-a", force=False)
        if rc != 0:
            raise SystemExit(f"remove absent topic should return 0 (absent), got {rc}")
        rc = add(str(tmp), "中文名", "agent-a")
        if rc != 2:
            raise SystemExit(f"non-ascii topic should be empty_topic, got {rc}")
        if add(str(tmp), "nul", "agent-a") != 2:
            raise SystemExit("Windows reserved device slug 'nul' should be rejected (2)")
        if add(str(tmp), "valid-topic", "agent-a", slug="") != 2:
            raise SystemExit("explicit empty --slug should be rejected (2)")
        rc = add(str(tmp), "中文名", "agent-a", slug="review-zh")
        if rc != 0:
            raise SystemExit(f"slug override should add, got {rc}")
        if not _worktree_path(tmp, "review-zh").is_dir():
            raise SystemExit("slug override worktree dir missing")
        rc = remove(str(tmp), "中文名", "agent-a", force=False, slug="review-zh")
        if rc != 0:
            raise SystemExit(f"slug override remove should work, got {rc}")
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"add failed: {rc}")
        dest = _worktree_path(tmp, "review-p3")
        if not dest.is_dir():
            raise SystemExit("worktree dir missing")
        # Adding from inside an existing worktree must target the main repo root,
        # never nesting .worktrees/review-p3/.worktrees/nested-ok.
        rc = add(str(dest), "nested-ok", "agent-a")
        if rc != 0:
            raise SystemExit(f"add from inside worktree failed: {rc}")
        if not _worktree_path(tmp, "nested-ok").is_dir() or (dest / ".worktrees" / "nested-ok").exists():
            raise SystemExit("add from inside worktree created a nested .worktrees dir")
        rc = remove(str(dest), "nested-ok", "agent-a", force=False)
        if rc != 0:
            raise SystemExit(f"remove from inside worktree failed: {rc}")
        rc = add(str(tmp), "review-p3", "agent-b")
        if rc != 1:
            raise SystemExit(f"second add should block, got {rc}")
        # ownership: a different agent must not remove the owner's tree
        rc = remove(str(tmp), "review-p3", "agent-b", force=False)
        if rc != 1:
            raise SystemExit(f"foreign remove should block, got {rc}")
        # empty owner marker is treated as no_owner_marker (not not_owner with empty holder)
        _owner_marker(tmp, "review-p3").write_text("", encoding="utf-8")
        rc = remove(str(tmp), "review-p3", "agent-a", force=False)
        if rc != 1:
            raise SystemExit(f"empty owner marker should exit 1 (no_owner_marker), got {rc}")
        _owner_marker(tmp, "review-p3").write_text("agent-a\n", encoding="utf-8")
        # stale dir: removing still works for the owner
        shutil.rmtree(dest, ignore_errors=True)
        rc = remove(str(tmp), "review-p3", "agent-a", force=False)
        if rc != 0:
            raise SystemExit(f"stale remove failed: {rc}")
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"add after stale remove failed: {rc}")
        rc = remove(str(tmp), "review-p3", "agent-a", force=False)
        if rc != 0:
            raise SystemExit(f"clean remove failed: {rc}")
        if dest.exists():
            raise SystemExit("worktree still on disk")
        # unmerged branch: non-force remove must keep and report the branch
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"re-add failed: {rc}")
        (dest / "change.txt").write_text("unmerged work", encoding="utf-8")
        _git(dest, ["add", "change.txt"], extra_env=env)
        _git(dest, ["commit", "-m", "unmerged work"], extra_env=env)
        rc = remove(str(tmp), "review-p3", "agent-a", force=False)
        if rc != 1:
            raise SystemExit(f"unmerged remove should exit 1, got {rc}")
        # A different agent must not hijack the kept unmerged branch via add.
        rc = add(str(tmp), "review-p3", "agent-b")
        if rc != 1:
            raise SystemExit(f"foreign add on kept unmerged branch should exit 1, got {rc}")
        # The marker must survive branch_unmerged_kept: the hint says merge
        # then retry, so the retry has to pass the ownership check and finish,
        # not dead-end at no_owner_marker.
        _git(tmp, ["merge", "wt/review-p3"], extra_env=env)
        rc = remove(str(tmp), "review-p3", "agent-a", force=False)
        if rc != 0:
            raise SystemExit(f"retry after merge should succeed, got {rc}")
        # force still deletes an unmerged branch outright
        rc = add(str(tmp), "review-p3", "agent-a")
        if rc != 0:
            raise SystemExit(f"re-add after retry failed: {rc}")
        (dest / "change2.txt").write_text("more unmerged", encoding="utf-8")
        _git(dest, ["add", "change2.txt"], extra_env=env)
        _git(dest, ["commit", "-m", "more unmerged work"], extra_env=env)
        rc = remove(str(tmp), "review-p3", "agent-a", force=True)
        if rc != 0:
            raise SystemExit(f"forced remove should succeed, got {rc}")
        # force remove must fail (exit 4) if the branch is checked out in main
        rc = add(str(tmp), "checked-out", "agent-a")
        if rc != 0:
            raise SystemExit(f"add checked-out failed: {rc}")
        _git(tmp, ["worktree", "remove", str(_worktree_path(tmp, "checked-out"))])
        _git(tmp, ["checkout", "wt/checked-out"])
        rc = remove(str(tmp), "checked-out", "agent-a", force=True)
        if rc != 4:
            raise SystemExit(f"force remove of checked-out branch should exit 4, got {rc}")
        _git(tmp, ["checkout", "main"])
        rc = remove(str(tmp), "checked-out", "agent-a", force=True)
        if rc != 0:
            raise SystemExit(f"force remove after switching back should succeed, got {rc}")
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
    p_add.add_argument("--slug", default=None)

    p_list = sub.add_parser("list")
    p_list.add_argument("repo")

    p_rm = sub.add_parser("remove")
    p_rm.add_argument("repo")
    p_rm.add_argument("topic")
    p_rm.add_argument("--agent", required=True)
    p_rm.add_argument("--slug", default=None)
    p_rm.add_argument("--force", action="store_true")

    sub.add_parser("selftest")

    args = ap.parse_args()
    if args.cmd == "add":
        return add(args.repo, args.topic, args.agent, args.slug)
    if args.cmd == "list":
        return list_trees(args.repo)
    if args.cmd == "remove":
        return remove(args.repo, args.topic, args.agent, args.force, args.slug)
    if args.cmd == "selftest":
        return selftest()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
