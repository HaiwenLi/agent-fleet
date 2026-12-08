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
| 5 | Exit-code contract: 0 ok, 1 blocked/dirty/not-owner/branch-kept/handoff-failed/watch-held, 2 bad args, 4 io/git/mempalace-missing, 130 interrupt | `bin/agent-lease.py`; `bin/agent-worktree.py`; `bin/agent-handoff.py`; `HANDS-ON.md` daily loop | Selftests assert specific rc per case, including `INTERRUPT_RC` for an interrupt while the pending backlog drains, and 4 for a palace that vanished before `reply` acked |
| 6 | Worktree layout `<repo>/.worktrees/<topic>`, branch `wt/<topic>`, `.worktrees/` git-excluded, merged back through git | `bin/agent-worktree.py`; `ORCHESTRATION.md` layout; `PROTOCOL.md` Worktree | `agent-worktree.py selftest`; `git worktree list` |
| 7 | Unmerged work is never silently dropped: `remove` reports `branch_unmerged_kept` (exit 1), `--force` deletes with `forced: true` | `bin/agent-worktree.py` `remove`; `PROTOCOL.md` Worktree | `agent-worktree.py selftest` (unmerged → exit 1, force → removed) |
| 8 | Inbox closure is the ack join, and the join sees the whole log. A request stays open until a terminal `event.ack` (`applied` / `failed` / `blocked` / `superseded`) names it in `ack_of` or shares its `correlation_id`. `claimed` does not close it. A note with a terminal status does not close it. `list_all` pages with `--before-event-id` because one palace page stops at 500 rows | `bin/agent-handoff.py` `open_requests` / `list_all`; `PROTOCOL.md` Handoff on this machine | `agent-handoff.py selftest` (`open_requests` keeps the claimed row; `list_all` returns the older page that one 500-row page would drop) |
| 9 | Watch wakes only `task.request` and `task.reply`, one child at a time. An event that already has a terminal ack is not launched again, and the log row is not deleted — and that join is read again when the watch is about to launch (`acks_since`), never from a snapshot taken at start, because an ack appended while the watch was up (an inbound `task.reply` is acked the moment `reply` writes it) must still stop the launch; a failed read holds. A file name built from an event id goes through `safe_name`, so log data cannot write outside the log dir. An unresolvable repo is skipped once and left open. A request is claimed before launch. A failed claim, or a failed `blocked` ack, stays in the local pending file and the process exits 1 so the next start delivers it before following new mail. An unreadable pending file exits 1 and is not overwritten. The child is not forgotten until it exits | `bin/agent-handoff.py` `plan_wake` / `run_serial` / `remember_event` / `acks_since` / `safe_name` / `cmd_watch`; `PROTOCOL.md` Handoff on this machine | `agent-handoff.py selftest` (filter, one/none/several repos, `run_serial` order, a held event stays pending, `acks_since` stops at the older page, a closed event is neither claimed nor launched, a fake stream wakes only request/reply and starts the second child only after the first was waited, an event id cannot write outside the log dir, `INTERRUPT_RC` is 130 for an interrupt during the replay) |

## Standing rules for editing

- The portable-key function exists exactly once (`fleet_common.py`). Never add a
  second copy to a script (drifted twice already: 503927c, and a docstring
  divergence caught 2026-11-30).
- Any new script that needs `_portable`/`_resolved` imports from `fleet_common.py`
  and HANDS-ON copies it with the install set, then hash-compares.
- Lessons are only "landed" when they attach to a trigger point (a gate, a step,
  a selftest case), not when they live as prose. If a new rule has no 钉, it is
  a LESSONS entry, not an invariant.
