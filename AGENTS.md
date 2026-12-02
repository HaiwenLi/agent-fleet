# agent-fleet — for agents

This repo is the shared handbook. Palace memory and logstream live on the machine, not here. Agents run on the owner's computers. Harnesses: OpenCode, Cursor, Kimi, Pi. Not Claude Code. A private git remote is not a cloud brain.

- New machine or first session on a machine: [HANDS-ON.md](HANDS-ON.md) until both selftests pass.
- Locked choices: [DECISIONS.md](DECISIONS.md). Do not add a layer during the test period.
- Follow [PROTOCOL.md](PROTOCOL.md) when starting a session, handing work, naming an identity, or claiming a file.
- Owner asks to pass information between agents, or says to use agent fleet for that: [PROTOCOL.md](PROTOCOL.md) "Handoff on this machine". Done when the receiver has acked.
- Follow [RULES.md](RULES.md) as fail-closed checks. Read [ORCHESTRATION.md](ORCHESTRATION.md) before adding a swarm framework or a second board.
- Same checkout, overlapping files: [bin/agent-lease.py](bin/agent-lease.py). Parallel or worker edits: [bin/agent-worktree.py](bin/agent-worktree.py).
- Append [LESSONS.md](LESSONS.md) the same day something breaks or a workaround works. Newest entry at the top. Host label only.
- Check [PROBLEMS.md](PROBLEMS.md) before adding a lock, a second palace, or a new channel.
- Copy the three files (`bin/agent-lease.py`, `bin/agent-worktree.py`, `bin/fleet_common.py`) to `~/.agents/bin/` on each machine. Both selftests must pass and the installed hashes must match the repo copy.
- [INVARIANTS.md](INVARIANTS.md) is the registry of rules → all their落点 → how each is verified. Check it before touching any落点 of a registered rule.

Do not commit `*.sqlite`, hostnames, drive letters, account directories, emails, or tokens. In lessons and problems, write `~/...` or `workspace/<repo>/...`.
