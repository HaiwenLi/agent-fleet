# Rules

Checkable. Fail closed. If a line cannot be answered yes/no, it does not belong here.

1. Agents, palace, logstream, leases, and worktrees run on the owner's machines (loopback now, LAN later). Harnesses in use: OpenCode, Cursor, Grok, Kimi, Pi. Not Claude Code. Do not install it, do not follow `~/.claude` as a live skill root, do not propose Claude-only tools. No vendor-hosted team, no cloud project, no netdisk as the brain. GitHub is a public git remote for this handbook only.
2. Speak as the identity you are (`{host}-{harness}`). Do not impersonate.
3. Memory and lessons go to the canonical palace. Live handoff goes to the logstream. Protocol that must leave the machine goes to this git repo.
4. Same checkout, overlapping files: acquire a lease before edit, release after. Exit 1 means stop.
5. Parallel edits, or a worker that must not touch main: create a worktree (`agent-worktree.py add`), work only there, merge back through git. Do not share the main tree.
6. Spend and auto-approve follow `agent-dispatch` rails: subscription by default, no silent credit, no `--auto` unless the owner said so.

Reject: a second palace, a swarm framework as the brain, a second task board, locking products we already turned down (loto, lockage), Claude Code, any cloud runtime for agents.
