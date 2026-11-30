# agent-fleet

Shared handbook for how agents on this owner's machines work together.

Clone this repo on every computer that runs Cursor, OpenCode, or another harness. Agents and the palace stay on those machines. Cloud agent runtimes are out. This git repo is only the copy of protocol, tools, open problems, and lessons.

## Files

| File | When to open |
| --- | --- |
| [PROTOCOL.md](PROTOCOL.md) | Starting a session, handing work, claiming files, naming an agent |
| [ORCHESTRATION.md](ORCHESTRATION.md) | Swarm/policy tools vs this fleet; why worktrees, not a crew framework |
| [RULES.md](RULES.md) | Fail-closed checks, including local-only |
| [LESSONS.md](LESSONS.md) | After something broke or worked; append one dated entry |
| [PROBLEMS.md](PROBLEMS.md) | Before claiming a lock or rolling a new tool; check what is still open |
| [bin/agent-lease.py](bin/agent-lease.py) | Two agents on the same checkout, overlapping files |
| [bin/agent-worktree.py](bin/agent-worktree.py) | Parallel or worker edits: a second checkout |
| [AGENTS.md](AGENTS.md) | Always-loaded pointer for agents working inside this repo |

## Install on a new machine

1. Clone this repo.
2. Copy `bin/agent-lease.py` and `bin/agent-worktree.py` to `~/.agents/bin/`.
3. Run both `selftest` commands. Done when each prints `"selftest": "passed"`.
4. Confirm the palace hub is up on this machine (`http://127.0.0.1:8765/mcp`). The palace itself is not this repo.
5. Read `PROTOCOL.md` once. Then work.

## What git is for vs what the palace is for

- **This repo:** rules and lessons that every computer should follow. Pull before you change protocol. Push lessons the same day.
- **Palace drawers / KG / diary:** long-term memory on *this* machine.
- **Palace logstream:** live task handoff on *this* machine (RFC 003).
- **File leases:** collision control on *this* machine only. The SQLite file stays in `~/.agents/leases.sqlite` and is not committed.

## Privacy

This GitHub repo is **private** (`HaiwenLi/agent-fleet`). Still write as if another computer will read it.

Allowed in git: host labels (`windows`, `mac`); `~/...`; `workspace/<repo>/...`; repo-relative paths.

Keep out of git: drive letters, account directories, hostnames, emails, tokens, `*.sqlite`.

Lease stdout uses the same portable keys. Do not paste a resolved OS path into `LESSONS.md`.

## Sibling repos (not this one)

- `agent-profile` — the owner's voice and preferences across harnesses.
- `lan-knowledge-hub` — how a palace hub might listen on the LAN. Approved, not rolled out. Until it is, git is the cross-computer share.
