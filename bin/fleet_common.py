#!/usr/bin/env python3
"""fleet_common.py — shared helpers for agent-lease.py and agent-worktree.py.

The portable-key logic must exist exactly once. HANDS-ON.md copies four
files into ~/.agents/bin: this module, the two scripts that import it, and
agent-handoff.py. Then selftest, then hash-compare. Editing this module
changes both importers; editing a script's local copy would reintroduce drift.

History: agent-lease.py and agent-worktree.py each carried their own copy of
_portable(); they already drifted once (503927c) and the two copies diverged
again on the docstring. Extracted here 2026-11-30.
"""
from __future__ import annotations

from pathlib import Path


def _resolved(path: str) -> Path:
    return Path(path).expanduser().resolve()


def _portable(resolved: Path) -> str:
    """workspace/<repo>/... wins even under home, so two machines match."""
    parts = resolved.parts
    if "workspace" in parts:
        i = parts.index("workspace")
        return "/".join(parts[i:])
    home = Path.home().resolve()
    try:
        rel = resolved.relative_to(home)
        return "~" if rel == Path(".") else "~/" + rel.as_posix()
    except ValueError:
        return resolved.as_posix()
