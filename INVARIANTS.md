# Invariants — registry of rules, their落点, and how each is verified

Written 2026-11-30 after the horizontal audit (external-review lens). The rule
"动落点先查登记簿" applies here: any change that touches one of the落点 below
must also update this file and re-run its 钉.

| # | Rule | 落点 (where it lives) | 钉 (how it is verified) |
|---|---|---|---|
| 1 | Portable keys: `workspace/<repo>/...` wins, else `~/...`; no drive letters, hostnames, account dirs in git | `bin/fleet_common.py` `_portable()`; `PROTOCOL.md` Path dialect; `HANDS-ON.md` step 1 | Both selftests exercise keys via temp paths; `git grep '[A-Z]:\\\\' bin PROTOCOL.md HANDS-ON.md` before push |
| 2 | Git hygiene: no `*.sqlite`, emails, tokens, machine paths in this repo | `README.md` Privacy; `AGENTS.md`; `DECISIONS.md` Privacy | Daily-loop step 7 grep for `[A-Z]:\`, `@`, `*.sqlite` before push |
| 3 | Lease: TTL 30 min; crashed holders expire; same-agent acquire on a live row renews (epoch bumps); holder enforced on release | `bin/agent-lease.py` `acquire`/`release`; `PROTOCOL.md` File lease | `agent-lease.py selftest` (block, foreign release, expired steal) |
| 4 | Ownership enforced on both tools: lease holder checks + worktree owner marker (`<repo>/.worktrees/.owners/<topic>`, git-excluded); `remove` refuses non-owner | `bin/agent-lease.py`; `bin/agent-worktree.py` `_owner_marker`/`remove`; `PROTOCOL.md` Worktree | `agent-worktree.py selftest` (foreign remove → not_owner) |
| 5 | Exit-code contract: 0 ok, 1 blocked/dirty/not-owner/branch-kept/handoff-failed, 2 bad args, 4 io/git | `bin/agent-lease.py`; `bin/agent-worktree.py`; `bin/agent-handoff.py`; `HANDS-ON.md` daily loop | Selftests assert specific rc per case |
| 6 | Worktree layout `<repo>/.worktrees/<topic>`, branch `wt/<topic>`, `.worktrees/` git-excluded, merged back through git | `bin/agent-worktree.py`; `ORCHESTRATION.md` layout; `PROTOCOL.md` Worktree | `agent-worktree.py selftest`; `git worktree list` |
| 7 | Unmerged work is never silently dropped: `remove` reports `branch_unmerged_kept` (exit 1), `--force` deletes with `forced: true` | `bin/agent-worktree.py` `remove`; `PROTOCOL.md` Worktree | `agent-worktree.py selftest` (unmerged → exit 1, force → removed) |

## Standing rules for editing

- The portable-key function exists exactly once (`fleet_common.py`). Never add a
  second copy to a script (drifted twice already: 503927c, and a docstring
  divergence caught 2026-11-30).
- Any new script that needs `_portable`/`_resolved` imports from `fleet_common.py`
  and HANDS-ON copies it with the install set, then hash-compares.
- Lessons are only "landed" when they attach to a trigger point (a gate, a step,
  a selftest case), not when they live as prose. If a new rule has no 钉, it is
  a LESSONS entry, not an invariant.
