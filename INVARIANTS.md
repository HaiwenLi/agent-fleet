# Invariants — registry of rules, their落点, and how each is verified

Written 2026-11-30 after the horizontal audit (external-review lens). The rule
"动落点先查登记簿" applies here: any change that touches one of the落点 below
must also update this file and re-run its 钉.

| # | Rule | 落点 (where it lives) | 钉 (how it is verified) |
|---|---|---|---|
| 1 | Portable keys: `workspace/<repo>/...` wins, else `~/...`; no drive letters, hostnames, account dirs in git | `bin/fleet_common.py` `_portable()`; `PROTOCOL.md` Path dialect; `HANDS-ON.md` step 1 | Both selftests exercise keys via temp paths; `git grep '[A-Z]:\\\\' bin PROTOCOL.md HANDS-ON.md` before push |
| 2 | Git hygiene: no `*.sqlite`, emails, tokens, machine paths in this repo | `README.md` Privacy; `AGENTS.md`; `DECISIONS.md` Privacy | Daily-loop step 7 grep for `[A-Z]:\`, `@`, `*.sqlite` before push |
| 3 | Lease: TTL 30 min; crashed holders expire; same-agent acquire on a live row renews (epoch bumps); holder enforced on release; on Windows a not-yet-created path's key is case-folded | `bin/agent-lease.py` `acquire`/`release`/`_norm`; `PROTOCOL.md` File lease | `agent-lease.py selftest` (block, foreign release, expired steal, `bad_ttl`, Windows case-fold: `Foo.txt`/`foo.txt` block each other) |
| 4 | Ownership enforced on both tools: lease holder checks + worktree owner marker (`<repo>/.worktrees/.owners/<topic>`, git-excluded); `remove` refuses non-owner | `bin/agent-lease.py`; `bin/agent-worktree.py` `_owner_marker`/`remove`; `PROTOCOL.md` Worktree | `agent-worktree.py selftest` (foreign remove → not_owner) |
| 5 | Exit-code contract: 0 ok, 1 blocked/dirty/not-owner/branch-kept/handoff-failed/watch-held/watch-locked, 2 bad args (incl. `bad_ttl`), 4 io/git/mempalace-missing, 130 interrupt | `bin/agent-lease.py`; `bin/agent-worktree.py`; `bin/agent-handoff.py`; `HANDS-ON.md` daily loop | Selftests assert specific rc per case, including `bad_ttl` for a non-positive lease, `INTERRUPT_RC` for an interrupt while the pending backlog drains, and 4 for a palace that vanished before `reply` acked |
| 6 | Worktree layout `<repo>/.worktrees/<topic>`, branch `wt/<topic>`, `.worktrees/` git-excluded, merged back through git | `bin/agent-worktree.py`; `ORCHESTRATION.md` layout; `PROTOCOL.md` Worktree | `agent-worktree.py selftest`; `git worktree list` |
| 7 | Unmerged work is never silently dropped: `remove` reports `branch_unmerged_kept` (exit 1) with the owner marker still on disk, so the owner can merge and retry without `--force`; `--force` deletes with `forced: true` | `bin/agent-worktree.py` `remove`; `PROTOCOL.md` Worktree | `agent-worktree.py selftest` (unmerged → exit 1, retry after merge → 0, force → removed) |
| 8 | Inbox closure is the ack join, and the join sees the whole log. A request stays open until a terminal `event.ack` (`applied` / `failed` / `blocked` / `superseded`) names it in `ack_of` or shares its `correlation_id`. `claimed` does not close it. A note with a terminal status does not close it. `list_all` pages with `--before-event-id` because the palace's default page is 50 rows and it clamps `--limit` at 500 (`MAX_LIST_LIMIT`), so one page can drop an older terminal ack | `bin/agent-handoff.py` `open_requests` / `list_all`; `PROTOCOL.md` Handoff on this machine | `agent-handoff.py selftest` (`open_requests` keeps the claimed row; `list_all` returns the older page that one default page would drop) |
| 9 | Watch wakes only `task.request` and `task.reply`, one child at a time, one watch per identity. Which harnesses it can start, and the wake types, come from `config.json` (`DEFAULT_LAUNCHERS` / `_load_config`) — not the code — so adding a harness is a config edit. `project_slug` mirrors the palace's `task_slug` fallback (`project`), so a slugless repo name still routes. It re-reads the ack join at launch time (`acks_since`), claims a request before launch, and keeps owed events in a local pending file with a hold counter; after `--hold-limit` holds an event is skipped. A file name built from an event id goes through `safe_name`. A child runs under `--child-timeout`; a timed-out child is killed and left open | `bin/agent-handoff.py` `plan_wake` / `run_serial` / `remember_event` / `acks_since` / `safe_name` / `hold_event` / `_wait_child` / `_hold_lock` / `launcher_argv` / `_load_config` / `cmd_watch`; `PROTOCOL.md` Handoff on this machine | `agent-handoff.py selftest` (filter, repo match incl. the slugless-name fallback, serial order, a held event stays pending, ack read bounded by `--since-created-at`, a closed event is neither claimed nor launched, a fake stream wakes only request/reply and starts the second child after the first was waited, an event id cannot write outside the log dir, a second lock is refused, a timed-out child is terminated and logged, a held event gives up after hold_limit, a config merges launchers and a new harness launches without a script edit, `INTERRUPT_RC` is 130 during the replay) |

## Standing rules for editing

- The portable-key function exists exactly once (`fleet_common.py`). Never add a
  second copy to a script (drifted twice already: 503927c, and a docstring
  divergence caught 2026-11-30).
- Any new script that needs `_portable`/`_resolved` imports from `fleet_common.py`
  and HANDS-ON copies it with the install set, then hash-compares.
- Lessons are only "landed" when they attach to a trigger point (a gate, a step,
  a selftest case), not when they live as prose. If a new rule has no 钉, it is
  a LESSONS entry, not an invariant.
