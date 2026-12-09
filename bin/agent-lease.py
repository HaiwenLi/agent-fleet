#!/usr/bin/env python3
r"""agent-lease.py — advisory file leases for agents on this machine.

Two harnesses editing the same path is the collision the playbook called
"多 session 并行无所有权矩阵". This is step 1: a local SQLite lease with
TTL, so a crashed agent cannot hold a path forever.

Not a hard lock. Agents check voluntarily. Truth is the row + expires_at.
BEGIN IMMEDIATE serializes concurrent claims (same pattern as the
public SQLite-CAS write-ups; no extra package).

Usage:
    python ~/.agents/bin/agent-lease.py acquire <path> --agent <identity> --intent "fix P3"
    python ~/.agents/bin/agent-lease.py release <path> --agent <identity>
    python ~/.agents/bin/agent-lease.py status [<path>]
    python ~/.agents/bin/agent-lease.py selftest

Stored keys are portable: workspace/<repo>/... if any path segment is
workspace (even under home); otherwise ~/... under home. The SQLite file
itself is still local and untracked.

Exit: 0 ok, 1 blocked / not holder, 2 bad args, 4 io error.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEFAULT_DB = Path.home() / ".agents" / "leases.sqlite"
DEFAULT_TTL = 30 * 60  # seconds


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# Portable-key logic lives once in fleet_common.py. HANDS-ON copies four
# files side by side. Do not reimplement _portable/_resolved here.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from fleet_common import _portable, _resolved  # noqa: E402  (sibling import after sys.path)


def _norm(path: str) -> str:
    key = _portable(_resolved(path))
    # Windows filesystems are case-insensitive, but Path.resolve keeps the
    # caller's spelling of a leaf that does not exist yet, so Foo.txt and
    # foo.txt were two keys until the file appeared. Fold the key's case on
    # Windows so both spellings claim the same lease. POSIX stays exact.
    return key.lower() if os.name == "nt" else key


def _connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db), timeout=10, isolation_level=None)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA busy_timeout=10000")
        con.execute("PRAGMA journal_mode=WAL")
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS leases (
                path TEXT PRIMARY KEY,
                agent TEXT NOT NULL,
                intent TEXT NOT NULL DEFAULT '',
                acquired_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                epoch INTEGER NOT NULL DEFAULT 1
            )
            """
        )
    except Exception:
        con.close()
        raise
    return con


def _rollback_quietly(con: sqlite3.Connection | None) -> None:
    if con is not None and con.in_transaction:
        try:
            con.execute("ROLLBACK")
        except sqlite3.Error:
            pass


def acquire(db: Path, path: str, agent: str, intent: str, ttl: int) -> int:
    if not path.strip():
        print(json.dumps({"ok": False, "reason": "bad_path"}))
        return 2
    agent = agent.strip()
    if not agent:
        print(json.dumps({"ok": False, "reason": "bad_agent"}))
        return 2
    if ttl <= 0:
        print(json.dumps({"ok": False, "reason": "bad_ttl", "ttl": ttl}))
        return 2
    now = _utc_now()
    try:
        expires = now + timedelta(seconds=ttl)
    except OverflowError:
        print(json.dumps({"ok": False, "reason": "bad_ttl", "ttl": ttl}))
        return 2
    con: sqlite3.Connection | None = None
    try:
        path = _norm(path)
        con = _connect(db)
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT * FROM leases WHERE path = ?", (path,)).fetchone()
        if row is not None and _parse_iso(row["expires_at"]) > now and row["agent"] != agent:
            con.execute("ROLLBACK")
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "blocked",
                        "path": path,
                        "holder": row["agent"],
                        "intent": row["intent"],
                        "expires_at": row["expires_at"],
                        "epoch": row["epoch"],
                    },
                    )
            )
            return 1
        if row is None:
            con.execute(
                "INSERT INTO leases (path, agent, intent, acquired_at, expires_at, epoch) "
                "VALUES (?, ?, ?, ?, ?, 1)",
                (path, agent, intent, _iso(now), _iso(expires)),
            )
            epoch = 1
        else:
            epoch = int(row["epoch"]) + 1
            con.execute(
                "UPDATE leases SET agent=?, intent=?, acquired_at=?, expires_at=?, epoch=? "
                "WHERE path=?",
                (agent, intent, _iso(now), _iso(expires), epoch, path),
            )
        con.execute("COMMIT")
        print(
            json.dumps(
                {
                    "ok": True,
                    "path": path,
                    "agent": agent,
                    "intent": intent,
                    "expires_at": _iso(expires),
                    "epoch": epoch,
                },
            )
        )
        return 0
    except (sqlite3.Error, OSError, ValueError, TypeError, RuntimeError) as exc:
        _rollback_quietly(con)
        print(json.dumps({"ok": False, "reason": "io", "error": str(exc)}), file=sys.stderr)
        return 4
    finally:
        if con is not None:
            con.close()


def release(db: Path, path: str, agent: str) -> int:
    if not path.strip():
        print(json.dumps({"ok": False, "reason": "bad_path"}))
        return 2
    agent = agent.strip()
    if not agent:
        print(json.dumps({"ok": False, "reason": "bad_agent"}))
        return 2
    now = _utc_now()
    con: sqlite3.Connection | None = None
    try:
        path = _norm(path)
        con = _connect(db)
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT * FROM leases WHERE path = ?", (path,)).fetchone()
        if row is None or _parse_iso(row["expires_at"]) <= now:
            con.execute("DELETE FROM leases WHERE path = ?", (path,))
            con.execute("COMMIT")
            print(
                json.dumps(
                    {"ok": True, "path": path, "released": False, "reason": "absent"},
                    )
            )
            return 0
        if row["agent"] != agent:
            con.execute("ROLLBACK")
            print(
                json.dumps(
                    {
                        "ok": False,
                        "reason": "not_holder",
                        "path": path,
                        "holder": row["agent"],
                    },
                    )
            )
            return 1
        con.execute("DELETE FROM leases WHERE path = ?", (path,))
        con.execute("COMMIT")
        print(
            json.dumps(
                {"ok": True, "path": path, "released": True, "agent": agent},
            )
        )
        return 0
    except (sqlite3.Error, OSError, ValueError, TypeError, RuntimeError) as exc:
        _rollback_quietly(con)
        print(json.dumps({"ok": False, "reason": "io", "error": str(exc)}), file=sys.stderr)
        return 4
    finally:
        if con is not None:
            con.close()


def status(db: Path, path: str | None) -> int:
    if path is not None and not path.strip():
        print(json.dumps({"ok": False, "reason": "bad_path"}))
        return 2
    now = _utc_now()
    con: sqlite3.Connection | None = None
    try:
        con = _connect(db)
        if path is not None:
            path = _norm(path)
            rows = con.execute("SELECT * FROM leases WHERE path = ?", (path,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM leases ORDER BY path").fetchall()
        live = []
        for row in rows:
            expired = _parse_iso(row["expires_at"]) <= now
            live.append(
                {
                    "path": row["path"],
                    "agent": row["agent"],
                    "intent": row["intent"],
                    "expires_at": row["expires_at"],
                    "epoch": row["epoch"],
                    "expired": expired,
                }
            )
        print(
            json.dumps(
                {"ok": True, "now": _iso(now), "leases": live},
                indent=2,
            )
        )
        return 0
    except (sqlite3.Error, OSError, ValueError, TypeError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "reason": "io", "error": str(exc)}), file=sys.stderr)
        return 4
    finally:
        if con is not None:
            con.close()


def selftest() -> int:
    if _portable(Path.home().resolve()) != "~":
        raise SystemExit(f"_portable(home) should be '~', got {_portable(Path.home().resolve())!r}")
    fd, name = tempfile.mkstemp(prefix="agent-lease-", suffix=".sqlite")
    os.close(fd)
    db = Path(name)
    bad_db_dir = Path(tempfile.mkdtemp(prefix="agent-lease-bad-"))
    probe = str(Path(tempfile.gettempdir()) / "agent-lease-probe.txt")
    try:
        rc = acquire(db, "   ", "agent-a", "empty path", 60)
        if rc != 2:
            raise SystemExit(f"empty path acquire should be bad args (2), got {rc}")
        rc = release(db, "", "agent-a")
        if rc != 2:
            raise SystemExit(f"empty path release should be bad args (2), got {rc}")
        rc = status(db, "   ")
        if rc != 2:
            raise SystemExit(f"whitespace path status should be bad args (2), got {rc}")
        rc = acquire(db, probe, "", "empty agent", 60)
        if rc != 2:
            raise SystemExit(f"empty agent should be bad args (2), got {rc}")
        rc = release(db, probe, "   ")
        if rc != 2:
            raise SystemExit(f"whitespace agent release should be bad args (2), got {rc}")
        rc = status(bad_db_dir, None)
        if rc != 4:
            raise SystemExit(f"unopenable db path should exit 4, got {rc}")
        rc = acquire(db, probe, "agent-a", "first hold", 60)
        if rc != 0:
            raise SystemExit(f"first acquire failed: {rc}")
        # Same-agent acquire on a live row renews (epoch bumps to 2).
        rc = acquire(db, probe, "agent-a", "renew hold", 60)
        if rc != 0:
            raise SystemExit(f"same-agent renew failed: {rc}")
        con = _connect(db)
        row = con.execute("SELECT epoch FROM leases WHERE path = ?", (_norm(probe),)).fetchone()
        con.close()
        if row is None or int(row["epoch"]) != 2:
            raise SystemExit(f"renew should bump epoch to 2, got {row['epoch'] if row else None}")
        rc = acquire(db, probe, "agent-a", "bad ttl", 0)
        if rc != 2:
            raise SystemExit(f"zero ttl should be bad args (2), got {rc}")
        rc = acquire(db, probe, "agent-a", "bad ttl", -5)
        if rc != 2:
            raise SystemExit(f"negative ttl should be bad args (2), got {rc}")
        rc = acquire(db, probe, "agent-a", "overflow ttl", 10**18)
        if rc != 2:
            raise SystemExit(f"overflow ttl should be bad args (2), got {rc}")
        rc = acquire(db, probe, "agent-b", "should block", 60)
        if rc != 1:
            raise SystemExit(f"second acquire should block, got {rc}")
        rc = release(db, probe, "agent-b")
        if rc != 1:
            raise SystemExit(f"foreign release should fail, got {rc}")
        rc = release(db, probe, "agent-a")
        if rc != 0:
            raise SystemExit(f"holder release failed: {rc}")
        rc = release(db, probe, "agent-a")
        if rc != 0:
            raise SystemExit(f"absent release should succeed (0), got {rc}")
        rc = acquire(db, probe, "agent-b", "after release", 60)
        if rc != 0:
            raise SystemExit(f"acquire after release failed: {rc}")
        # Expired row must be stealable.
        con = _connect(db)
        past = _iso(_utc_now() - timedelta(seconds=5))
        con.execute(
            "UPDATE leases SET expires_at=? WHERE path=?",
            (past, _norm(probe)),
        )
        con.close()
        rc = acquire(db, probe, "agent-a", "steal expired", 60)
        if rc != 0:
            raise SystemExit(f"steal expired failed: {rc}")
        # Whitespace-padded agent name normalizes to the same holder.
        rc = release(db, probe, " agent-a ")
        if rc != 0:
            raise SystemExit(f"padded holder release should succeed, got {rc}")
        rc = acquire(db, probe, "agent-a", "corrupt probe", 60)
        if rc != 0:
            raise SystemExit(f"re-acquire before corrupt test failed: {rc}")
        con = _connect(db)
        con.execute("UPDATE leases SET expires_at=? WHERE path=?", ("not-a-timestamp", _norm(probe)))
        con.close()
        rc = status(db, probe)
        if rc != 4:
            raise SystemExit(f"corrupt expires_at should exit 4, got {rc}")
        con = _connect(db)
        con.execute("DELETE FROM leases WHERE path=?", (_norm(probe),))
        con.close()
        # A not-yet-created path folds case on Windows: both spellings are
        # one key, so the second acquire blocks.
        if os.name == "nt":
            upper = str(Path(tempfile.gettempdir()) / "agent-lease-case-fold-probe-unique.TXT")
            rc = acquire(db, upper, "agent-a", "case fold", 60)
            if rc != 0:
                raise SystemExit(f"case-fold acquire failed: {rc}")
            lower = str(Path(tempfile.gettempdir()) / "agent-lease-case-fold-probe-unique.txt")
            rc = acquire(db, lower, "agent-b", "should block", 60)
            if rc != 1:
                raise SystemExit(f"case-fold acquire should block, got {rc}")
        print(json.dumps({"ok": True, "selftest": "passed"}))
        return 0
    finally:
        try:
            bad_db_dir.rmdir()
        except OSError:
            pass
        try:
            db.unlink(missing_ok=True)
            Path(str(db) + "-wal").unlink(missing_ok=True)
            Path(str(db) + "-shm").unlink(missing_ok=True)
        except OSError:
            time.sleep(0.05)


def main() -> int:
    ap = argparse.ArgumentParser(prog="agent-lease")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_acq = sub.add_parser("acquire")
    p_acq.add_argument("path")
    p_acq.add_argument("--agent", required=True)
    p_acq.add_argument("--intent", default="")
    p_acq.add_argument("--ttl", type=int, default=DEFAULT_TTL)

    p_rel = sub.add_parser("release")
    p_rel.add_argument("path")
    p_rel.add_argument("--agent", required=True)

    p_st = sub.add_parser("status")
    p_st.add_argument("path", nargs="?")

    sub.add_parser("selftest")

    args = ap.parse_args()
    db = Path(args.db)
    if args.cmd == "acquire":
        return acquire(db, args.path, args.agent, args.intent, args.ttl)
    if args.cmd == "release":
        return release(db, args.path, args.agent)
    if args.cmd == "status":
        return status(db, args.path)
    if args.cmd == "selftest":
        return selftest()
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
