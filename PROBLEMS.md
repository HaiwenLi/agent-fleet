# Open problems

Living list. Move a row to `LESSONS.md` when it is closed. Add a row when a machine hits something the protocol does not cover.

| id | opened | host | symptom | status | notes |
| --- | --- | --- | --- | --- | --- |
| P1 | 2026-11-30 | windows | File collision if a harness skips `agent-lease.py` | open | Advisory. Parallel work uses `agent-worktree.py` instead of sharing the tree |
| P2 | 2026-11-30 | windows | Two identity schemes in use (`windows-cursor` vs `host:harness:project`) | open | Flat names until owner cuts over |
| P3 | 2026-11-30 | windows | LAN hub approved, not rolled out | open | Until then, this git repo is the cross-computer share |
| P4 | 2026-11-30 | windows | Extra `mempalace-mcp` beside the loopback hub | closed | Cursor node starts `mempalace-mcp.exe` as stdio. Hub is `mempalace.exe` then python on 127.0.0.1:8765. Not stray. Do not kill either. |
| P5 | 2026-10-27 | windows | `palace-eg` snapshot still on disk | frozen | Do not write to it |
| P6 | 2026-11-30 | windows | Practice points from opencode v1 review — wait for a real collision | open | File-level lease friction; expired lease rows never pruned; add may reuse `wt/<topic>`; LESSONS newest-at-top will conflict across machines. Missing-dir prune: done 503927c. TTL re-acquire: documented in PROTOCOL. Duplicate `_portable` + silent unmerged-branch drop: done 2026-11-30 horizontal audit (`fleet_common.py`, remove ownership + `branch_unmerged_kept`). |

## How to add

1. Pull.
2. New id `P<n+1>`, one row, no machine hostname, no secrets.
3. Push the same day.
4. If the problem taught a rule, also append `LESSONS.md`.
