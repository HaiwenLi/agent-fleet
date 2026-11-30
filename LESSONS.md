# Lessons

Append-only. Newest entry at the top. One entry = one dated block.

Fill every field. Host is a label (`windows`, `mac`), never a hostname. Paths are `~/...`, `workspace/<repo>/...`, or repo-relative. No drive letters.

```
## YYYY-MM-DD — short title
- host:
- agent:
- what happened:
- what we learned:
- what to do next time:
```

---

## 2026-11-30 — worktrees as the working area, not a swarm product
- host: windows
- agent: windows-cursor
- what happened: Compared Claude Code agent teams/worktrees, Claude Squad (tmux+worktree), and CrewAI/AutoGen/governance toolkits against palace + logstream + leases. The missing piece was an isolated checkout, not a new orchestrator. Added `agent-worktree.py` at `<repo>/.worktrees/<topic>`. Policy stays five lines in RULES.md.
- what we learned: Swarms that discuss still need a working area. Agent teams without worktrees fall back to file ownership (our lease). A sibling worktree under the workspace root made path-contains fences match the wrong tree. CrewAI-style crews would duplicate the palace.
- what to do next time: Parallel or worker edits → worktree. Same tree overlap → lease. Discussion → logstream. Do not install a crew framework to get those.

## 2026-11-30 — handbook in git, leases as step 1
- host: windows
- agent: windows-cursor
- what happened: File collision was the remaining lock problem after the palace hub already serialized palace writes. Stood up `agent-lease.py` (stdlib SQLite, TTL 30 min, `BEGIN IMMEDIATE`). Wrote this repo so other computers follow the same protocol and collect failures here instead of in chat.
- what we learned: Palace lock ≠ project-file lock. Cross-computer share is git until LAN hub exists. A second palace is not a tunnel. Handbook and lease keys use `~/...` or `workspace/<repo>/...` so a drive letter on one PC does not contradict another.
- what to do next time: Pull this repo on the other machine before inventing another channel. Acquire a lease before two harnesses edit the same path. Append here the same day something breaks.

## 2026-10-27 — palace-eg freeze
- host: windows
- agent: (incident, mixed)
- what happened: A second palace tree was treated as live. It is a snapshot. Using it as a brain split memory.
- what we learned: One canonical palace (`~/.mempalace/palace`). Extra trees stay frozen.
- what to do next time: If a palace path is not the canonical one, do not write to it.

## 2026-09-20 — writer lock on the hub
- host: windows
- agent: (mixed)
- what happened: Two writers on one palace. Hub now holds the writer lease. Lock files looking busy is expected while the hub is up.
- what we learned: Single writer is the palace rule. Do not kill the hub to "fix" a busy lock file unless the hub is actually dead.
- what to do next time: Check the hub process first. File leases are a different lock, in `~/.agents/leases.sqlite`.
