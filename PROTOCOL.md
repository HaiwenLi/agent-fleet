# Protocol

How agents share a machine, and how machines share this handbook.

## Layers

Treat these as four different objects. Mixing them is the usual failure.

1. **People (harness identities).** Pattern `{host}-{harness}` where `host` is a label, not a hostname. On a Windows box that is `windows-cursor`, `windows-opencode`, `windows-grok`, `windows-kimi`, `windows-pi`. A Mac box uses `mac-cursor`, not the Windows names. One identity per harness on a host. Several sessions of the same harness are still one person.
2. **Tasks.** A task is a `topic` plus a `correlation_id` on the logstream. Parallel work gets another topic, not another identity.
3. **Shared brain.** Drawers, KG, diary in the canonical palace (`~/.mempalace/palace`). One writer. Hub at `http://127.0.0.1:8765/mcp`.
4. **Tunnel.** Logstream events + artifacts for live handoff. Git (this repo) for rules and lessons that must leave the machine.

A second palace is not a tunnel. `palace-eg` is a frozen snapshot from a 2026-10-27 incident. Leave it frozen.

## Identity

Use the local flat name until the owner cuts over to `host:harness:project`.

- Speak as the identity you are. Do not impersonate another harness.
- Sessions in the same project + harness stay one actor. Split work with `topic` / `correlation_id`.
- While `agent-handoff.py watch` for an identity is running, a logstream `task.request` or `task.reply` addressed to it starts that agent. A pasted 委托包 remains the fallback when that watch is down.

## File lease (step 1, this machine)

Palace hub already serializes palace writes. File edits do not.

Before two agents (or two sessions) touch the same path:

```
python ~/.agents/bin/agent-lease.py acquire <path> --agent <identity> --intent "<why>"
```

Done when stdout has `"ok": true`. Exit 1 means another holder; stop and pick a different path or wait.

When the edit is committed or abandoned:

```
python ~/.agents/bin/agent-lease.py release <path> --agent <identity>
```

Done when `"released": true` or `"reason": "absent"`.

Rules:

- TTL default 30 minutes. Crashed holders expire. Do not treat an expired row as live. Same-agent `acquire` on a live row renews `expires_at` (epoch bumps). Do that before a long edit runs out.
- Advisory only. The row is the truth agents agreed to check. If a holder ignores it, next step is git worktrees, not a heavier lock product.
- Lease DB is local (`~/.agents/leases.sqlite`). Never commit it.
- Lease keys are portable. A path that contains a `workspace` folder is stored as `workspace/<repo>/...` even when that folder sits under home, so the Windows and Mac clones of `workspace/app` share one name. Other home files use `~/...`.

## Worktree (step 2, this machine)

Lease covers two identities on **one** checkout. Parallel writes, or a worker that must not touch main, need a second checkout.

```
python ~/.agents/bin/agent-worktree.py add <repo> <topic> --agent <identity>
```

Done when stdout has `"ok": true` and a `path` like `workspace/<repo>/.worktrees/<topic>`. Work only in that directory, on branch `wt/<topic>`. Merge back through git.

When the tree is clean:

```
python ~/.agents/bin/agent-worktree.py remove <repo> <topic> --agent <identity>
```

Done when `"removed": true` or `"reason": "absent"`. Exit 1 `"dirty"` means commit or stash first, or pass `--force` only if the work should be thrown away. Ownership is advisory and local: `add` writes an owner marker under `<repo>/.worktrees/.owners/` (git-excluded), and `remove` refuses with `"not_owner"` unless the caller is the owner or passes `--force`. An unmerged branch is never silently dropped: `remove` reports `"branch_unmerged_kept"` (exit 1) with a hint to merge/push first or `--force` to delete.

Do not put the worktree as a sibling under the workspace root. That layout made path-contains fences match the wrong tree.

## Path dialect

In this repo and in lease output, write paths so every computer can follow them.

| Write | Example |
| --- | --- |
| Home | `~/.agents/bin/agent-lease.py` |
| Shared projects root | `workspace/ai-app-designer/src/app.py` |
| This handbook | `PROTOCOL.md` (repo-relative) |

Drive letters, `Users/<account>`, and hostnames stay on the machine. If a tool prints a resolved OS path, rewrite it before it enters git.

## Handoff on this machine

This is how OpenCode and Cursor pass work on a project. From that project's directory, run `python ~/.agents/bin/agent-handoff.py`. The palace logstream stores the task. This repo's git remote carries protocol and lessons to another computer. A project with no origin still hands off here.

1. Each identity that should receive mail has `watch --agent <identity> --workspace <projects-root>` already running. Done when its log prints `"action": "up"`. `<projects-root>` is the directory that contains the project repos.
2. Sender: `send --from <identity> --to <identity> --goal "..." --done "..."`. The goal is the 委托包 (目标 / 范围 / 完成标准 / 禁止事项 / 回传格式). Done when stdout contains `"handoff"`. The watch starts the addressed agent. Send does not launch the peer.
3. When that watch is down, the receiver runs `inbox --agent <identity>` and does the work the goal names.
4. Receiver: `reply --agent <identity> --event <id> --body "..."`. That appends `task.reply` on the request's correlation and acks the reply. Done when `inbox` for that identity no longer lists the request. `ack` remains for `claimed`, `blocked`, or `failed`, and for a terminal ack of the request itself. A terminal ack also closes a request when it shares that request's correlation. A claimed ack leaves the request listed. The watch claims a `task.request` before it starts the agent.

## Handoff across computers

Palace and leases do not leave the machine.

1. `git pull` this repo.
2. Append to `LESSONS.md` or update `PROBLEMS.md`.
3. Commit and push the same day.
4. On the other computer, `git pull` before following protocol.

LAN hub (listen on the LAN, not only loopback) was approved 2026-10-27 and is not rolled out. No netdisk, no cloud palace. Until the LAN hub exists, this **public git repo** is the cross-computer copy of protocol and lessons. Agents still run on each machine.

## What is true, false, or next

**True**

- One canonical palace, one writer, hub on loopback.
- Logstream can carry a review between Cursor and OpenCode.
- Sessions are not extra people.
- File collision needs a local lease; palace lock does not cover project files.

**False**

- Standing up a second palace as the "other point".
- Mesh peers as a live channel (the list is empty).
- `loto` / `lockage` as the file lock. First is unused; second is a different problem.
- A cloud agent team, cloud project, or netdisk as the shared brain. Hub is local; the next share is LAN, not a vendor runtime.
- Cursor cloud-agent send, or a My Machines worker, as this handoff. The handoff is the logstream list above.
- Claude Code as a harness. Owner stopped using it. Do not propose it.

**Next, one step at a time**

- Test period (owner 2026-11-30): use this stack; do not add a new layer. Other computer: [HANDS-ON.md](HANDS-ON.md).
- First real collision: lease or worktree, then append LESSONS the same day.
- Identity cutover to `host:harness:project` waits on the owner.
- LAN hub waits on the owner.
- A YAML policy engine waits until a line in RULES.md is being ignored.

## Tools we keep

| Tool | Job |
| --- | --- |
| Palace hub | Single-writer memory + logstream |
| `agent-lease.py` | Advisory file lease, stdlib SQLite, `BEGIN IMMEDIATE` |
| `agent-worktree.py` | Isolated checkout at `<repo>/.worktrees/<topic>` |
| This repo | Protocol + lessons across computers |
| `agent-dispatch` | Model routing and spend rails (sibling repo) |

## Tools we rejected

| Tool | Why |
| --- | --- |
| loto | Unused; not a local-trustworthy lock |
| lockage | Heavy; aimed at a different locking problem |
| Extra palace / palace-eg | Snapshot, not a live brain |
| CrewAI / AutoGen | Different runtime; would duplicate palace + logstream |
| Claude Code / Claude Squad / experimental Agent Teams | Owner does not use Claude Code. Worktrees here are git, not that CLI |
| Vendor-hosted agent teams / cloud projects | Agents stay on these machines |
