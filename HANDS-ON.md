# Hands-on — another computer

Do this on every machine that will run OpenCode, Cursor, Grok, Kimi, or Pi. Done when the selftests print `"selftest": "passed"`, your identity is a `{host}-{harness}` label, and `git remote -v` shows `HaiwenLi/agent-fleet`.

This repo is the handbook. Agents and the palace stay on the machine. GitHub is a public copy, not a cloud team.

## 1. Clone

Needs GitHub CLI logged in as the owner (`gh auth status` shows `HaiwenLi`).

```
gh repo clone HaiwenLi/agent-fleet workspace/agent-fleet
cd workspace/agent-fleet
```

The parent folder must be named `workspace`. Portable keys use that name, even if the clone sits under home.

Done when you are inside the clone, `git remote -v` contains `HaiwenLi/agent-fleet.git`, and `git status` is clean.

## 2. Install the scripts

Python 3.10+ and `git` on PATH. Run these from **inside the clone**. Four files go to `~/.agents/bin/`: `agent-lease.py`, `agent-worktree.py`, `agent-handoff.py`, and `fleet_common.py` (the shared portable-key module the first two import). `agent-handoff.py` also needs the `mempalace` command on PATH. Leases and worktrees still run without it. Handoff does not.

Windows (PowerShell):

```
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.agents\bin" | Out-Null
Copy-Item .\bin\agent-lease.py, .\bin\agent-worktree.py, .\bin\agent-handoff.py, .\bin\fleet_common.py "$env:USERPROFILE\.agents\bin\"
python "$env:USERPROFILE\.agents\bin\agent-lease.py" selftest
python "$env:USERPROFILE\.agents\bin\agent-worktree.py" selftest
python "$env:USERPROFILE\.agents\bin\agent-handoff.py" selftest
```

macOS / Linux:

```
mkdir -p ~/.agents/bin
cp ./bin/agent-lease.py ./bin/agent-worktree.py ./bin/agent-handoff.py ./bin/fleet_common.py ~/.agents/bin/
python3 ~/.agents/bin/agent-lease.py selftest
python3 ~/.agents/bin/agent-worktree.py selftest
python3 ~/.agents/bin/agent-handoff.py selftest
```

Done when each command prints `"selftest": "passed"`. Exit non-zero means stop; do not skip.

A plain `selftest` is hermetic (fakes only), so it runs anywhere — including
CI with no palace. When a change touches anything palace-facing — an argv
builder, a response shape, the paging, the inbox join — also run one real
round (P10):

```
python ./bin/agent-handoff.py selftest --live
```

It sends, reads the inbox join, replies through `--body-file`, acks
applied, and asserts the request closes — all through the production
`cmd_*` paths, under the `windows-smoke` identity so real inboxes are
never polluted. It prints `"selftest": "live"` with the round's event id,
and skips with rc 0 where no palace is installed.

Then verify the installed copies are byte-identical to the repo (selftest green does not prove this — a copied script can drift). Windows:

```
foreach ($n in "agent-lease.py","agent-worktree.py","agent-handoff.py","fleet_common.py") { "$n: $( (Get-FileHash ".\bin\$n").Hash -eq (Get-FileHash "$env:USERPROFILE\.agents\bin\$n").Hash )" }
```

macOS / Linux:

```
for n in agent-lease.py agent-worktree.py agent-handoff.py fleet_common.py; do cmp -s "./bin/$n" "$HOME/.agents/bin/$n" && echo "$n: identical" || echo "$n: DIFFER"; done
```

Done when all four report identical (True). The same check is built into the handoff
script: `python bin/agent-handoff.py install-check` (from inside the clone)
compares all four installed hashes to the repo bin and exits 1 on a mismatch.

After a `git pull` that changes `bin/`, copy the four files again, re-run the selftests, and re-verify the hashes.

## 3. Palace hub (this machine)

The palace is not this repo. If this computer already has MemPalace, the hub is `http://127.0.0.1:8765/mcp` and the tree is `~/.mempalace/palace`. One writer. Do not write to `palace-eg`.

Done when the hub answers on loopback, or when you record in [PROBLEMS.md](PROBLEMS.md) that this machine has no palace yet. Leases and worktrees still work without it. Logstream handoff does not.

Do not stand up a second palace. Do not use a netdisk or a vendor cloud as the brain. LAN hub is approved and not rolled out — do not start it on this install.

## 4. Name yourself

Host label is `windows` or `mac` (or `linux`), never a hostname.

| Harness | Identity on Windows | Identity on Mac |
| --- | --- | --- |
| OpenCode | `windows-opencode` | `mac-opencode` |
| Cursor | `windows-cursor` | `mac-cursor` |
| Grok | `windows-grok` | `mac-grok` |
| Kimi | `windows-kimi` | `mac-kimi` |
| Pi | `windows-pi` | `mac-pi` |

OpenCode owns project work. While that identity's watch is running, a logstream `task.request` or `task.reply` starts the agent. A pasted 委托包 remains the fallback when the watch is down. Not Claude Code. Do not install it. Do not follow `~/.claude` as a live skill root.

Done when you can say the identity you will pass to `--agent` and it matches the table.

## 5. Daily loop

1. `git pull` in this repo. Done when fast-forward completes or already up to date.
2. Read [RULES.md](RULES.md). Then [PROTOCOL.md](PROTOCOL.md) if the task is a handoff, a lease, or a worktree.
3. Same checkout, overlapping files — acquire **before** edit:

   `python ~/.agents/bin/agent-lease.py acquire <path> --agent <identity> --intent "<why>"`

   Done when `"ok": true`. Exit 1: stop.

4. Parallel writes, or a worker that must not touch main — add the worktree **before** edit:

   `python ~/.agents/bin/agent-worktree.py add <repo> <topic> --agent <identity>`

   Done when `"ok": true`. Work only under `workspace/<repo>/.worktrees/<topic>` on branch `wt/<topic>`.

5. Then work. To receive mail without a paste, one watch per identity stays running, started from a login session:

   `python ~/.agents/bin/agent-handoff.py watch --agent windows-cursor --workspace <projects-root>`

   `python ~/.agents/bin/agent-handoff.py watch --agent windows-opencode --workspace <projects-root>`

   `<projects-root>` is the directory that contains the project repos. Done when the log prints `"action": "up"`. Stop the process to stop receiving.
6. If something broke or a workaround worked: append [LESSONS.md](LESSONS.md) (newest at top). If it is still open: a row in [PROBLEMS.md](PROBLEMS.md).
7. `git add` those files, commit, `git push` the same day. Paths in those files are `~/...` or `workspace/<repo>/...`. No drive letters, no account folders, no hostnames, no `*.sqlite`.

Owner voice input has STT errors. Correct from context. If the correction changes what you do, name the intended word once and continue.

## 6. First tests (this computer, no product repo required)

Lease:

```
python ~/.agents/bin/agent-lease.py selftest
```

Worktree (uses a temp git repo, then deletes it):

```
python ~/.agents/bin/agent-worktree.py selftest
```

Handoff (temp git repo, no palace call):

```
python ~/.agents/bin/agent-handoff.py selftest
```

Two identities on one sentinel (optional, when two harnesses are on this machine):

```
python ~/.agents/bin/agent-lease.py acquire ~/.agents/leases.sentinel --agent <you> --intent "handshake"
python ~/.agents/bin/agent-lease.py acquire ~/.agents/leases.sentinel --agent <other> --intent "should block"
python ~/.agents/bin/agent-lease.py release ~/.agents/leases.sentinel --agent <you>
```

Done when the second acquire exits 1 with `"reason": "blocked"`, and release prints `"released": true`.

Do not create a worktree of a product repo until a real parallel task needs one. When it does, append LESSONS the same day.

## 7. Wake Cursor (owner)

Paste a 委托包. Five fields, then three checks:

- 目标
- 范围
- 完成标准
- 禁止事项
- 回传格式

Checks: 上下文是否足够 / 边界是否清楚 / 成功能否验收.

Until that paste (or a logstream `task.request` to Cursor), Cursor does not claim OpenCode's project work.

## 8. What git does not copy

| Stays on the machine | Travels in this repo |
| --- | --- |
| Palace drawers, KG, diary, logstream | PROTOCOL, RULES, ORCHESTRATION, DECISIONS |
| `~/.agents/leases.sqlite` | `bin/agent-lease.py`, `bin/agent-worktree.py`, `bin/fleet_common.py`, `bin/agent-handoff.py` |
| Worktree directories | How to create them |
| `agent-dispatch` spend state | Pointer that spend rails exist |

After install, the next machine still has an empty palace. Pull lessons from git; do not expect the other computer's drawers to be here until LAN hub exists.

## 9. Watch operations

One watch per identity stays running (daily loop step 5). It owns files under
`~/.mempalace/watch/` (or wherever `--log-dir` / `--skip-file` point):

| File | Purpose |
| --- | --- |
| `<agent>.skip.json` | Event ids this watch will not deliver again, as `{id: {reason, at}}` |
| `<agent>.pending.json` | Events owed but not yet delivered; written before handling, removed after |
| `<agent>.lock` | Advisory lock; a second watch for the same identity exits 1 `watch_locked` |
| `logs/watch.log` | One JSON line per action (`up`, `claimed`, `launch`, `child_exit`, `held`, `give_up`, `watch_locked`, …) |
| `logs/<stem>.prompt.txt` | The prompt the woken agent reads |
| `logs/<stem>.child.log` | The woken agent's stdout and stderr |

Exit codes: 1 `held` (a delivery failed; the event stays pending and the watch
exits so the next start retries), 1 `watch_locked` (another watch owns this
identity), 130 interrupt (Ctrl-C stops the child it started).

A held event is retried on each start. After `--hold-limit` (default 3) holds it
is moved to the skip file and dropped, which breaks a boot loop against a
persistently failing palace. `--child-timeout` (default 3600 s) kills a child
that overruns and leaves its request open (claimed) for inspection.

### Configuration

Launcher commands, wake types, and the defaults are read from
`~/.mempalace/watch/config.json` (override with `--config`). Missing keys fall
back to the built-in defaults, and `launchers` merge per key, so adding a
harness does not restate the others. A file that cannot be parsed, or an
`allowed_senders` value that is not a list of non-blank strings, refuses to
start (`bad_config`, exit 2) — the watch fails closed rather than silently
running with defaults:

```json
{
  "launchers": {
    "-cursor": ["cursor-agent", "--cwd", "{repo}", "--always-approve", "--prompt-file", "{prompt_file}"],
    "-opencode": ["opencode", "run", "--auto", "{prompt_text}"],
    "-kimi": ["kimi", "run", "{prompt_text}"]
  },
  "wake_types": ["task.request", "task.reply"],
  "allowed_senders": [],
  "child_timeout": 3600,
  "hold_limit": 3
}
```

Placeholders are `{repo}`, `{prompt_file}`, `{prompt_text}`. `--child-timeout`
and `--hold-limit` on the command line still win over the config. The `up` log
line reports the config path, the resolved launchers/wake types, and the
resolved `allowed_senders`, so a misconfigured harness is visible in
`logs/watch.log` before any mail arrives. `allowed_senders` is optional: empty
keeps the watch open to every sender; a non-empty list rejects events whose
`from_agent` is not on it (`untrusted_sender`, checked before repo matching).

## If stuck

1. [RULES.md](RULES.md) — fail closed.
2. [PROBLEMS.md](PROBLEMS.md) — is this already open?
3. [DECISIONS.md](DECISIONS.md) — did we already reject the tool you are about to add?
4. Append LESSONS. Push. That is the handoff to the other computer.
