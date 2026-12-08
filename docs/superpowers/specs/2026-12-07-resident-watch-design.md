# Resident watch

Owner decision, 2026-12-07. A send on the logstream should start the addressed agent with no paste. The agent should have the message within 30 seconds while the watch is up.

## Why

The logstream on this machine holds 21 handoffs (180 events). Once an agent is already working, the median request-to-reply time is about 10 minutes, and that stretch is the work. Closing a reply is usually under a minute. Reading the log with `agent-handoff.py inbox` takes about half a second.

The slow part is the wait before anyone starts. Pickup was recorded on 10 of the 21 loops (median 1.6 minutes, slow cases 24 and 62 minutes). The other 11 never recorded a pickup. The fast run on 2026-12-02 happened while Cursor was already in a session. A 15-minute poll cannot meet a 30-second receive.

The hub's own wait loop notices a new event in under a second (`logstream.py` sleeps 0.25–1.0 s between polls).

## Goals

- While a watch for an identity is running, a new `task.request` or `task.reply` addressed to that identity starts that identity's agent within 30 seconds.
- The sender keeps using `agent-handoff.py send` or a normal logstream append. The sender does not launch the peer.
- No paste is required for that receive.
- A watch that was down catches up, in order, when it starts again.
- The first time a watch starts, it does not replay old mail.

## Non-goals

- Shortening the 10 minutes of review or repair after the agent has the message.
- Making `inbox` faster. An overlap experiment for that is in the working tree and is not part of this design.
- Waking on `event.ack`, `note`, or `notice`.
- A second task board, a cloud agent, or `mempalace task launch`.
- LAN hub, a new palace, or a watcher inside MemPalace itself.

## Anti-goals

- Launching one agent per historical event on first install.
- Starting a second child for the same identity while the first is still running.
- Treating a dirty working tree as a reason to refuse the launch.
- Retrying a launch forever after the repo cannot be resolved.

## Constraints

- The channel stays the palace logstream. This is the receive side of the existing handoff, not a new channel.
- Both harnesses already run `python ~/.agents/bin/agent-handoff.py`. The watch is a subcommand of that script.
- `mempalace logstream watch --agent <identity> --follow --json` is the listener. With `--agent` it wakes for events addressed to that identity, including broadcasts, and ignores events that identity wrote. Its default state file is `~/.mempalace/watch/<agent>.json`. A missing state file starts at the tip.
- The hub is local. Identities stay `windows-cursor` and `windows-opencode` until the owner cuts over to `host:harness:project`.
- `RULES.md` forbids `--auto` unless the owner said so. This conversation is the owner saying the woken agent runs non-interactively. Other uses of `--auto` stay on the old rule.
- Paths in git stay `~/...` or `workspace/<repo>/...`.
- `mempalace task launch` is the wrong runner. It only starts Codex or Claude, and it refuses a checkout that is not clean at the task's base commit. This fleet does not use those runners, and the log's trees move.

## Approaches

1. **Resident watch (chosen).** One long-running `agent-handoff.py watch` per identity. Send only writes the log. The watch starts the agent. A raw append still wakes the addressee. A second event waits in a queue instead of starting a second process.
2. **Sender launches the peer.** `send` would start the other agent before returning. No resident process. An append that skips `send` would never wake anyone, and two sends would start two processes. Rejected.
3. **Faster poll or a faster inbox.** A 15-minute watcher and a half-second `inbox` both miss the 30-second receive. Rejected.

## How it behaves

One process per identity:

```
python ~/.agents/bin/agent-handoff.py watch --agent windows-cursor --workspace <projects-root>
python ~/.agents/bin/agent-handoff.py watch --agent windows-opencode --workspace <projects-root>
```

`<projects-root>` is the directory that contains the project repos. The script does not guess it.

The process runs `mempalace logstream watch --agent <identity> --follow --json` and reads one JSON object per wake. It keeps only `task.request` and `task.reply`. It runs at most one child at a time. Further events sit in a queue and start when the child exits.

### Where the child starts

`task create` stores the stream as `project/<slug>`, where the slug is the project name lowercased, with non-alphanumeric runs turned into `_`, cut at 40 characters. `ai-app-designer` becomes `project/ai_app_designer`.

The watch computes that same slug for each directory in `<projects-root>` and keeps the directory whose slug equals the event's stream slug.

- One match: start the child there.
- Zero or several: do not start a child, do not claim, do not ack. Remember that event id in the watch's own skip list so the next start does not try it again. Print one line naming the event id and the reason. The request stays in `inbox` for a person.

A dirty tree, a branch that has moved past `base_commit`, or a missing origin does not block the launch. The prompt tells the agent the branch and base commit the sender recorded.

### What the child is

| Identity suffix | Command |
| --- | --- |
| `cursor` | `cursor-agent --cwd <repo> --always-approve --prompt-file <utf8-file>` |
| `opencode` | `opencode run --auto` in `<repo>`, message passed as an argument by Python, not through a shell |

Any other identity: print the event id and do not launch. The prompt file is UTF-8. The prompt names the event id, the correlation id, the branch, the base commit, and the body, and tells the agent to answer with `agent-handoff.py reply` or `ack`.

For a `task.request` only, the watch appends `event.ack` `claimed` as that identity before the child starts. A `task.reply` is not claimed.

If the command cannot be started, the watch appends `event.ack` `blocked` on a request, with the reason in the body, and does not try that event again.

### Clock

The 30 seconds is from the event's `created_at` to the watch's local line that the child pid is alive. It applies when the watch was already up. A backlog drained after downtime is delivered in order and is not on that clock. The agent's own work is not on that clock.

### First start and downtime

The MemPalace watch state file starts at the tip, so the first start does not launch an agent for mail already in the log. After that, the state file is the cursor. Events that arrive while the process is down are still after that cursor and are delivered in order on the next start.

### What changes in the handbook

- `DECISIONS.md`: the receive path is this watch. Cursor is no longer paste-only while its watch is running. Paste stays the fallback when the watch is down.
- `PROTOCOL.md` "Handoff on this machine": the watch is already running; `send` is still the write; the receiver's agent is started by the watch.
- `HANDS-ON.md`: start the two watches from the projects root, and how to tell that one is up.
- `INVARIANTS.md`: one new row. Wake only `task.request` and `task.reply`. One child per identity. First start does not replay. An unresolvable repo is skipped once and left open. A request that will run is claimed first. A request whose command failed is `blocked`.

## Left to the builder

- The queue, the skip list, and the UTF-8 prompt file live in `agent-handoff.py`. No fifth installed program.
- Selftest feeds a fake watch stream. It checks the type filter, the one-directory match, the zero-and-several refusal, the single child, and that an ack or a note does not launch.
- The live check is one real `send` while the Cursor watch is up: a `claimed` ack whose time is within 30 seconds of the request, and a local line with the child pid. If the child takes longer than 30 seconds to start, stop and say so. A warm process is the follow-up only after that measurement fails. Do not build the warm process in this change.
- Recopy `agent-handoff.py` to `~/.agents/bin` and hash-compare, same as the other fleet files.

## Failure

A missed 30-second start while the watch was up is a bug in this design. A missed start while the watch was down is downtime, and the next start owes that mail in order. A launch against the wrong repo is worse than a skip: zero or several slug matches must not launch.
