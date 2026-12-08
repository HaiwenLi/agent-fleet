# Decisions

Locked in 2026-11-30. Change only by appending [LESSONS.md](LESSONS.md) and editing this file in the same commit.

## Stack

| Layer | Tool | Job |
| --- | --- | --- |
| Memory | Canonical palace `~/.mempalace/palace`, hub `http://127.0.0.1:8765/mcp` | Lessons, KG, diary on this machine |
| Live talk / handoff | Logstream + artifacts (RFC 003) | `task.request` / `task.reply` / ack. Sessions are topics, not extra people |
| Handoff command | `agent-handoff.py` | `send` / `inbox` / `reply` / `ack` / `watch`. `watch` stays up and starts the addressed agent |
| Same checkout | `agent-lease.py` | Advisory SQLite lease, TTL 30 min, `BEGIN IMMEDIATE` |
| Parallel / worker writes | `agent-worktree.py` | `workspace/<repo>/.worktrees/<topic>`, branch `wt/<topic>` |
| Spend | Sibling `agent-dispatch` | Subscription default, no silent credit, no `--auto` unless asked |
| Rules that travel | This private git repo | Protocol, lessons, problems. Not a palace |

OpenCode owns project work. While `watch --agent <identity>` is running, a `task.request` or `task.reply` for that identity starts its agent. Paste remains the fallback when that watch is down. Identities: `{host}-{harness}` with host label `windows` / `mac` / `linux`. Flat names until the owner cuts over to `host:harness:project`.

## Rejected

- Claude Code, Claude Squad, experimental Agent Teams, `~/.claude` as a live skill root
- CrewAI, AutoGen, or any crew runtime as the brain
- Vendor-hosted agent teams, cloud projects, netdisk as the palace
- A second palace (`palace-eg` stays frozen)
- A second task board (logstream is the list)
- loto, lockage
- YAML governance product until someone ignores [RULES.md](RULES.md)
- LAN hub rollout until this protocol has been used on a real collision (approved 2026-10-27, not started)

## Test period

Owner 2026-11-30: no further design until we use this for a while and test it.

- Other computer: follow [HANDS-ON.md](HANDS-ON.md).
- First real collision: lease or worktree, then a LESSONS entry the same day.
- Do not add a step 3 tool in the meantime.
- 2026-12-02: owner asked for one command both harnesses run on a project. `agent-handoff.py` calls this logstream. It is not a new channel.
- 2026-12-07: owner asked the receive to be automatic, within half a minute of the send. `agent-handoff.py watch` is that receive. It is not a new channel. The woken agent runs non-interactively. Other uses of `--auto` stay on the old rule.

## Voice

Owner voice input has STT errors. Agents correct from context. If the swap would change the work, name the intended word once (this session: cloud → Claude) and continue. Do not make the owner retype.

## Privacy in git

Host labels, `~/...`, `workspace/<repo>/...`, repo-relative paths. No drive letters, account folders, hostnames, personal mailboxes, tokens, lease databases. Git commits on this repo use the GitHub noreply identity for HaiwenLi, not a personal inbox. Do not paste that address into docs.
