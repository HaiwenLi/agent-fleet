# Open problems

Living list. Move a row to `LESSONS.md` when it is closed. Add a row when a machine hits something the protocol does not cover.

| id | opened | host | symptom | status | notes |
| --- | --- | --- | --- | --- | --- |
| P1 | 2026-11-30 | windows | File collision if a harness skips `agent-lease.py` | open | Advisory. Parallel work uses `agent-worktree.py` instead of sharing the tree |
| P2 | 2026-11-30 | windows | Two identity schemes in use (`windows-cursor` vs `host:harness:project`) | open | Flat names until owner cuts over |
| P3 | 2026-11-30 | windows | LAN hub approved, not rolled out | open | Until then, this git repo is the cross-computer share |
| P4 | 2026-11-30 | windows | Extra `mempalace-mcp` process beside the hub may be a stray stdio client | open | Confirm before killing anything. Hub on loopback is the writer |
| P5 | 2026-10-27 | windows | `palace-eg` snapshot still on disk | frozen | Do not write to it |

## How to add

1. Pull.
2. New id `P<n+1>`, one row, no machine hostname, no secrets.
3. Push the same day.
4. If the problem taught a rule, also append `LESSONS.md`.
