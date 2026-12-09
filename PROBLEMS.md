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
| P7 | 2026-12-08 | windows | `windows-kimi` / `windows-pi` have no launcher command | open | Launchers are now config-driven (`config.json` `launchers`), so a kimi/pi entry needs only a config line — but the actual CLI invocation for those harnesses is unknown. DECISIONS names four `{host}-{harness}` identities. Until a command is known, the watch logs `unknown_agent` and drops the event. |
| P8 | 2026-12-08 | windows | `project_slug` re-implements mempalace's routing slug; drift = permanent silent skip | open | The empty-slug drift is fixed 2026-12-08 (`project_slug` mirrors the palace's `or "project"` fallback, verified against mempalace/tasks.py after the grok review round). The general duplication risk — two copies of one routing rule — stays open; no cross-check against the palace exists. |
| P9 | 2026-12-08 | windows | Selftests live inside the production scripts | open | `agent-handoff.py` is ~1500 lines with ~450 of selftest + fake classes. Accepted for the test period (DECISIONS: no extra layer); revisit if the files keep growing. |
| P10 | 2026-12-08 | windows | Palace contract is asserted by fake CLIs, not the live palace | closed | Fixed 2026-12-09: `selftest --live` runs one real round under the smoke identity — send → open in the inbox join → reply via `--body-file` → applied ack → closed — through the production `cmd_*` paths, so the code the fakes drive is the code that runs against the real palace. Plain `selftest` stays hermetic: CLI flags are snapshotted at entry, because a test local named `live` shadowed the flag and made a plain selftest fire a real round before the fix (pinned red). |
| P11 | 2026-12-08 | windows | Owner wants two live interactive sessions (e.g. one OpenCode session + one Grok session) talking through the logstream, observable by switching between them | open | The watch wakes a headless one-shot agent per event: output lands in `child.log` and the reply in the logstream — inspectable, but not live. A session model would deliver mail into a running session instead of spawning (grok has `--continue` and `--leader-socket`; opencode has sessions). The launcher config already makes the per-harness command pluggable, so this is an evolution of the templates, not a rewrite. |
| P12 | 2026-12-08 | windows | `reply --body` on the command line can exceed the Windows 8191-char limit | closed | Fixed 2026-12-08: `cmd_reply` now writes `body.txt` in a temp directory and passes `--body-file` on live runs (keeping inline `--body` for `--dry-run`), pinned by `agent-handoff.py selftest`. The `--body-file` contract itself was verified against the palace parser and the live CLI before applying — the fakes cannot prove it. |
| P13 | 2026-12-09 | windows | Gemini R2 patch residuals: two fixes unpinned, one own finding unfixed, one deferred | open | `pending_write_failed` (rc 4) and the reader's remember-dedup landed without selftest pins; the reader still silently drops a dict payload whose `events` is not a list (our unique R2 finding, recorded in the Desktop retro series); `cmd_ack --body` stays inline because the palace's `logstream ack` takes no `--body-file` (verified live) — needs a palace-side flag or a body-length cap. |

## How to add

1. Pull.
2. New id `P<n+1>`, one row, no machine hostname, no secrets.
3. Push the same day.
4. If the problem taught a rule, also append `LESSONS.md`.
