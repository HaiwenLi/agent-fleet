# agent-fleet — for agents

This repo is the shared handbook. Palace memory and logstream live on the machine, not here.

- Follow [PROTOCOL.md](PROTOCOL.md) when starting a session, handing work, naming an identity, or claiming a file.
- Append [LESSONS.md](LESSONS.md) the same day something breaks or a workaround works. Newest entry at the top. Host label only.
- Check [PROBLEMS.md](PROBLEMS.md) before adding a lock, a second palace, or a new channel.
- Install [bin/agent-lease.py](bin/agent-lease.py) to `~/.agents/bin/` on each machine. Selftest must pass before relying on it.

Do not commit `*.sqlite`, hostnames, drive letters, account directories, emails, or tokens. In lessons and problems, write `~/...` or `workspace/<repo>/...`.
