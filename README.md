# agent-fleet

Shared handbook for how agents on this owner's machines work together.

Clone this repo on every computer that runs Cursor, OpenCode, Grok, Kimi, or Pi. Agents and the palace stay on those machines. This git repo is only the copy of protocol, tools, open problems, and lessons.

**New machine:** start at [HANDS-ON.md](HANDS-ON.md). **What we already decided:** [DECISIONS.md](DECISIONS.md). Owner: use and test this for a while; do not add a new layer yet.

## Files

| File | When to open |
| --- | --- |
| [HANDS-ON.md](HANDS-ON.md) | First clone on another computer; daily loop; first tests |
| [DECISIONS.md](DECISIONS.md) | What is locked, what is rejected, test period |
| [PROTOCOL.md](PROTOCOL.md) | Starting a session, handing work, claiming files, naming an agent |
| [ORCHESTRATION.md](ORCHESTRATION.md) | Why worktrees and leases, not a crew framework |
| [RULES.md](RULES.md) | Fail-closed checks, including local-only and not Claude Code |
| [LESSONS.md](LESSONS.md) | After something broke or worked; append one dated entry |
| [RUNBOOK.md](RUNBOOK.md) | Windows Explorer file Copy works but Paste is grey; delayed clipboard failure |
| [PROBLEMS.md](PROBLEMS.md) | Before claiming a lock or rolling a new tool; check what is still open |
| [bin/agent-handoff.py](bin/agent-handoff.py) | OpenCode and Cursor passing a task on a project |
| [bin/agent-lease.py](bin/agent-lease.py) | Two agents on the same checkout, overlapping files |
| [bin/agent-worktree.py](bin/agent-worktree.py) | Parallel or worker edits: a second checkout |
| [bin/fleet_common.py](bin/fleet_common.py) | Shared portable-key helper imported by both scripts |
| [INVARIANTS.md](INVARIANTS.md) | Registry of rules → all their落点 → how each is verified |
| [AGENTS.md](AGENTS.md) | Always-loaded pointer for agents working inside this repo |

## What git is for vs what the palace is for

- **This repo:** rules and lessons that every computer should follow. Pull before you change protocol. Push lessons the same day.
- **Palace drawers / KG / diary:** long-term memory on *this* machine.
- **Palace logstream:** live task handoff on *this* machine (RFC 003).
- **File leases:** collision control on *this* machine only. The SQLite file stays in `~/.agents/leases.sqlite` and is not committed.

## Privacy

This GitHub repo is **public** (`HaiwenLi/agent-fleet`). Keep it free of machine paths, emails, tokens, and personal data.

Allowed in git: host labels (`windows`, `mac`); `~/...`; `workspace/<repo>/...`; repo-relative paths.

Keep out of git: drive letters, account directories, hostnames, emails, tokens, `*.sqlite`.

Lease stdout uses the same portable keys. Do not paste a resolved OS path into `LESSONS.md`.

## Sibling repos (not this one)

- `agent-profile` — the owner's voice and preferences across harnesses.
- `agent-dispatch` — model routing and spend rails. Not this repo.
- `lan-knowledge-hub` — how a palace hub might listen on the LAN. Approved, not rolled out. Until it is, git is the cross-computer share.
