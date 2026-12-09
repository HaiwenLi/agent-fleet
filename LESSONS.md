# Lessons

Append-only. Newest entry at the top. One entry = one dated block.

Retention: an entry whose lesson has landed as an INVARIANTS 钉 no longer needs
to stay as prose — the 钉 is the durable form. When this file grows past ~30
entries, fold the landed ones away (the owner's call), newest first, and pull
before you prune so two machines do not collide on the top.

Fill every field. Host is a label (`windows`, `mac`), never a hostname. Paths are `~/...`, `workspace/<repo>/...`, or repo-relative. No drive letters.

```
## YYYY-MM-DD — short title
- host:
- agent:
- what happened:
- what we learned:
- what to do next time:
```

---

## 2026-12-09 — gemini round 3: the reviewer found its own patch incomplete
- host: windows
- agent: windows-opencode
- what happened: Gemini's third review (at 9aeb31f, 29 findings) — its top findings were defects in its OWN round-2 patch: four `ensure_ascii=False` prints the R2 commit message claimed to have switched (confirmed by grep before applying), the `pending_write_failed` check placed after queued events so a write failure surfaced as `held` rc 1, `allowed_senders` failing open on a malformed config, and `taskkill /F` firing immediately on console apps. Every premise verified; the R3 patch applied clean; gates green on Windows including a live palace round; three mutation spot-checks went red (allowlist validation off, `--slug ""` reverted to the R2 form, overflow `--ttl` crash reproduced). Critical 3 (`cmd /c` injection via inline `{prompt_text}`) was correctly NOT patched: `opencode run` has no prompt-file or stdin option (probed `--help`), so it is parked as P14 like `cmd_ack --body` — an external-contract blocker, not a code fix.
- what we learned: gates green does not mean an external patch's claims are honored — R2's "switched json.dumps to ASCII-safe output" was false at four sites and both Gemini's self-test and our gates missed it, because verification ran at gate level, not claim level. The fix-lands-at-one-site recurrence now includes the incoming patch itself; the sweep rule ("when a fix lands for class K, grep every sibling site") applies to applying external patches too.
- what to do next time: verify external patches claim-by-claim — apply, grep each class the patch message names, then gates; treat interpreter shims (`cmd /c`, `powershell -File`) as re-parsing boundaries for every argument that crosses them; when a fix is blocked on an external CLI contract, probe the live `--help` and register the blocker instead of guessing.

## 2026-12-09 — gemini round 2: what the hazard table enumerates is all we see
- host: windows
- agent: windows-opencode
- what happened: Gemini's second review of the public repo (at e160b1a; 10 groups ≈15 defects, every premise verified against source before applying) found what four internal passes plus the just-rewritten horizontal-review skill missed. The independent candidate ledger was written before reading its list (skill step 4): 6 hits, 9 misses, 1 unique to us (the reader silently drops a dict payload whose `events` is not a list), 1 closed by palace-source verification (`task_slug`'s 40-char cap matches `project_slug` exactly). The single cumulative patch (+738/−230) applied clean; gates re-run green on Windows (Gemini tested only Linux), `selftest --live` closed a real palace round, a `cmd /c ping` probe proved the new process-tree kill, and three mutation spot-checks went red without their fix — reverting the worktree fix made `project_facts` return the topic dir, reverting the lease guard leased the CWD: the exact original bugs.
- what we learned: the v2 skill's hazard rows caught exactly the six findings inside the table and none outside it — enumeration is the ceiling of coverage, and the derivation gap is the corpus gap. Three new miss classes: invocation-context contracts (`git rev-parse --show-toplevel` inside a linked worktree returns the worktree root, so a `send` from a worktree published the topic dir as the project and the receiving watch skipped it forever), Windows process-tree termination (TerminateProcess kills only the wrapper PID, so a timed-out child's real process survived), and own-lesson sibling drift (`ensure_ascii` fixed in agent-handoff only — third recurrence of a fix landing at one site: owned(), `--body-file`, ensure_ascii).
- what to do next time: independent ledger before reading any external list; when a fix lands for class K, grep every sibling site of K in the same commit; re-ask each external tool's contract from every calling context the fleet actually uses (worktree, install dir, detached HEAD); read a fix's own failure paths as new code. Full retro and skill-update inputs live in the Desktop series `~/Desktop/Gemini the code reviewed feedback/`; the skill itself stays untouched until the cross-project merge.

## 2026-12-09 — a test local named `live` shadowed the CLI flag: plain selftest fired a real round
- host: windows
- agent: windows-opencode
- what happened: Adding `selftest --live` (P10, one real palace round under the smoke identity) made the plain hermetic `selftest` fire a live round too. Cause: the ~800-line test body already had a local `live = {...}` (the ack-page fake event); the new `live: bool = False` parameter shares the function scope, so by the time the gate read `if not live` it held the fake-event dict — truthy. Fixed by renaming the local (`live_event`) and snapshotting the CLI flags (`run_live` / `smoke_agent`) at function entry, so no future test local can rebind them. Red-without-fix: reverting both guards makes a plain selftest leak a live call into its output.
- what we learned: Parameters of a giant function are writable by every line inside it, and a selftest body is exactly where locals with CLI-flag-shaped names appear. Green hermetic output was the only signal something was off — the plain selftest printed a `"selftest": "live"` line instead of `"passed"`.
- what to do next time: When adding CLI flags to a subcommand implemented as one giant function with a big test body inside, snapshot the flags into dedicated names at the top and gate on those. Read the first run's output line by line: a plain selftest printing anything but its own result is the smell.

## 2026-12-08 — an external patch on the public repo: verify premises, then trust the tests
- host: windows
- agent: windows-opencode
- what happened: Gemini reviewed the public repo at 7dd2135 (8 hard findings + 6 spec findings) and shipped a patch claiming self-tested fixes. Before applying, every factual premise was checked against our source and the palace: `_connect` really sat outside the try, `_read_stdout` really had no dict guard, `add` really let a foreign agent hijack a kept unmerged branch, and the palace `append` really takes `--body-file` (cli/parser.py, plus the live CLI help) — the one contract the fake-driven selftests cannot prove. The patch applied clean, all gates passed, and a 10-case mutation harness showed every pin red without its fix (the reader-thread fix deadlocks to a timeout when reverted). The live watch dir also held `windows-grok.skip.pending.json`, proving the pending-name bug in the wild; the new code migrates it once.
- what we learned: a patch that claims tests can still be wrong about the palace contract — the only assumption the fakes cannot check was exactly the one to verify from source first. And "up" logged before the identity lock mattered because our own docs define done-by-log-line; a second, failing watch would have looked healthy.
- what to do next time: for any external patch, verify each premise (repo source + palace source + live CLI) before `git apply`; then gates, then a mutation harness on the new pins; only then sync the install set. The repo being public is what bought this review round — keep the privacy gates green so it stays that way.

## 2026-12-08 — first full cross-harness round: the live loop found what the fakes could not
- host: windows
- agent: windows-opencode
- what happened: OpenCode sent a review task to windows-grok through the watch. Grok ran 31 minutes read-only, delivered a `task.reply` (2807 bytes) through `agent-handoff.py reply`, acked applied, and the inbox went to zero. All three of its findings verified against source: (1) `remove` unlinked the owner marker before checking `branch -d`, so `branch_unmerged_kept` dead-ended the retry at `no_owner_marker` and only `--force` remained; (2) `project_slug` returned `""` where the palace's `task_slug` falls back to `"project"` (mempalace/tasks.py), so a slugless repo name's mail was skipped forever; (3) a not-yet-created lease path was case-sensitive because `Path.resolve` keeps the caller's spelling of a missing leaf.
- what we learned: The live round is where the real defects surface — all three survived every selftest and the earlier probes. Grok also corrected the paging claim with the palace source: `--limit` is clamped at 500 (`MAX_LIST_LIMIT`, min not reject), the default page is 50. Probes show behavior; source shows the rule.
- what to do next time: Run one real cross-harness round before calling a handoff feature done. When a doc cites a palace constant, read the palace source for it (logstream.py `MAX_LIST_LIMIT`, tasks.py `task_slug`), not just a probe. Keep the owner marker on any exit that asks the owner to retry.

## 2026-12-08 — onboarding a harness: the child log names the flag conflict
- host: windows
- agent: windows-opencode
- what happened: First real OpenCode→Grok handoff through the watch. The watch claimed the request, launched grok, and grok exited rc=2 in one second with `the argument '--single [<PROMPT>]' cannot be used with '--prompt-file <PATH>'`. The `child.log` named the exact incompatibility; the fix was one line in `config.json` (drop `--single` — `--prompt-file` already implies grok's headless single-turn mode), a watch restart (the config is read once at start), and a re-send. The second run launched grok (`agent-host.exe`) and the review started.
- what we learned: `--prompt-file` is itself the headless single-turn form; `--single` is the inline-prompt form and the two are mutually exclusive. A watch config change needs a restart to take effect. Onboarding a new harness needed zero code changes — config only, which is what the open-launcher design was for.
- what to do next time: Onboard a harness with one cheap probe request and read `child.log` first — the error text names the flag conflict. Restart the watch after any config change. The palace-cursor leftovers of a failed attempt (request stays `claimed`) are closed with `ack --status failed`.

## 2026-12-08 — a palace contract read once at watch start is a second copy of the palace
- host: windows
- agent: windows-opencode
- what happened: A self-review of the watch, plus a read-only probe of the live palace, found two assumptions in the committed code were wrong. (1) The code claimed "the palace rejects a limit above 500", so `list_all` paged with `--before-event-id`; the palace actually accepts `--limit 501` and `--limit 5000`, and its own default page is 50 rows. (2) `acks_since` re-derived the ack cutoff with an `older_than` walk, but the palace has `--since-created-at` (at/after), which bounds the read in one argument. The same probe confirmed the watch's `--json` shape, that `--agent` is `--to-agent`/`--exclude-from-agent`, and that `task create` takes `--goal-file`/`--done-file`.
- what we learned: The palace's actual CLI is the contract, not the docstring. A claim about a limit or an argument must be read from `--help` or a live probe before it is written down, or the code will be correct against a story instead of the tool. The same defect class as the first watch audit (a snapshot vs. a join): any constant that names the palace's behaviour is a copy that drifts.
- what to do next time: `acks_since` passes `--since-created-at`; `list_all`'s reason to page is the 50-row default, not a 500 cap. Long bodies go through `--goal-file`/`--done-file` (and `--body-file` for append) instead of a Windows command line that stops at 8191 chars. Keep a `--help`/probe transcript next to any new palace claim.

## 2026-12-08 — horizontal audit of the watch: a snapshot taken at start is not a join
- host: windows
- agent: windows-opencode
- what happened: A horizontal pass over the uncommitted `watch` change found four defects the per-command tests could not see. (1) `cmd_watch` read the acks once at start, so a terminal ack appended while the watch was up never stopped a launch — and `reply` acks an inbound `task.reply` the moment it writes it, so every inbound reply would have started an agent for an already closed event. (2) The pending replay ran outside the interrupt guard: Ctrl-C while a backlog drained neither exited 130 nor stopped the child it had started. (3) `reply`'s ack failure returned 1 for a missing palace where every sibling site returns 4. (4) `_list` and `_call_mempalace` were two copies of one function.
- what we learned: A closure check against a snapshot is not a join. Anything that answers "is this event already closed?" must be read at the moment of the decision, bounded by the event's own `created_at` (`acks_since`). And every path that can raise while a child is alive belongs inside one interrupt guard, not only the loop that follows the replay.
- what to do next time: When a rule says "an event that is already closed is not launched", pin it end to end — drive `cmd_watch` with a pending event plus a fake CLI that returns the closing ack, and assert neither a claim nor a launch. Revert the fix once and confirm the selftest goes red.

## 2026-12-07 — watch receives in one second; a printed event was not yet owed
- host: windows
- agent: windows-cursor
- what happened: A real `task.request` (reply with the single word pong, no file edits) was sent while `agent-handoff.py watch` was up. The watch claimed it and started the agent one second later. The reply body was `pong`, and the child exited 0. The same review showed a hole: the palace watch checkpoints an event when it prints the line, and a failed claim or a crash during the child left that event only in memory.
- what we learned: The half-minute receive is the watch, not a faster inbox. Durability is a local pending file written before the event is handled and removed only after the child exits or the event is skipped or blocked. A failed claim keeps the event and exits 1 so the next start delivers it first.
- what to do next time: Start `watch` for the identity before the send. After a watch change, run `selftest` and one real send. Do not treat the palace cursor as proof the child ran.

## 2026-12-02 — inbox crashed on UTF-8 from the palace CLI
- host: windows
- agent: windows-cursor
- what happened: `agent-handoff.py inbox` died while reading `mempalace` stdout. Python's text mode used the console code page. The CLI writes UTF-8, and a stored Chinese body contained a byte that code page rejects. The reader thread raised, stdout became empty, and the command then failed on that empty string.
- what we learned: ASCII-safe output is not enough. The command must also decode the palace CLI as UTF-8, then print its own JSON with non-ASCII escaped.
- what to do next time: Keep `PYTHONUTF8=1` on the CLI child and `encoding="utf-8"` on the capture. Re-run `inbox` against the live palace after any change to that capture.

## 2026-12-02 — inbox stayed open after a reply was acked
- host: windows
- agent: windows-cursor
- what happened: The finished review on project/ai_app_designer acked the `task.reply`, not the `task.request`. Both events share one correlation. `inbox` only closed a request when `ack_of` was the request id, so that finished request stayed listed. There was also no `reply` subcommand, so the receiver could not write the reply the round actually used.
- what we learned: A terminal ack closes the request when it names that request or shares its correlation. `claimed` does not. `reply` appends `task.reply` on that correlation and then acks the reply.
- what to do next time: Receiver runs `reply --event <id> --body "..."`. Done when `inbox` no longer lists that request.

## 2026-12-02 — handoff command both harnesses can run
- host: windows
- agent: windows-cursor
- what happened: Owner asked to change this repo so OpenCode and Cursor can collaborate on project repos. Cursor's session had no MemPalace tools, so it could not read a logstream event. Both harnesses can run a shell command. Added `agent-handoff.py` (`send`, `inbox`, `ack`) calling the mempalace CLI. `send` reads the project directory's branch and HEAD, so a repo with no origin still hands off. Printed JSON is ASCII-safe so a pwsh pipe does not depend on the console code page. Selftest passed.
- what we learned: The shared tool has to be a command both harnesses already know how to run. An MCP connection on one harness does not reach the other.
- what to do next time: From the project directory, `send`, then the receiver's `inbox`, then `ack`. Copy the script to `~/.agents/bin` with the other fleet files and hash-compare.

## 2026-12-02 — hub stores clean UTF-8; the CLI's piped stdout is the mojibake hop
- host: windows
- agent: windows-opencode
- what happened: First fleet-native cross-review round on project/ai_app_designer (correlation review_fixround_20261202): brief out as task.request seq 76, verdict back as task.reply seq 77 from windows-cursor, acked applied seq 78. Chinese in both bodies looked corrupted through `mempalace logstream list | Out-File` in pwsh; reading the same events through the hub's MCP transport (palace_coordinate) showed both bodies stored clean UTF-8 - `--body-file` appends with and without PYTHONUTF8=1 both stored clean, and inline `--body` (Unicode argv) is safe.
- what we learned: The mojibake lives in one display hop only - the CLI's piped stdout decoded by pwsh. The hub stores clean UTF-8 in both directions.
- what to do next time: Read events through the MCP transport, or set `[Console]::OutputEncoding = [System.Text.Encoding]::UTF8` in the pwsh shell before piping `mempalace logstream list` output. Verify storage through MCP before fixing an append for display reasons. Bootstrap templates for headless runs may keep PYTHONUTF8=1 as a harmless belt.

## 2026-12-02 — "agent fleet" handoff is the logstream
- host: windows
- agent: windows-cursor
- what happened: Owner asked OpenCode to use agent fleet to pass a plan to Cursor (session on workspace/ai-app-designer, 2026-12-01). OpenCode treated the name as the Cursor cloud-agent commands. Those commands stopped: the project had no origin, so the cloud path could not push a temporary branch, and the local worker refused to start because this machine's Git install sits outside the locations that worker trusts. OpenCode then used the logstream. The plan came back.
- what we learned: "Agent fleet" means this handbook's stack. Same-machine transmission is the logstream. This repo's git remote is the cross-computer copy of protocol and lessons. A missing origin, a worker preflight, or a sync disk is not a reason to skip the handoff.
- what to do next time: On "use agent fleet" or "pass this to the other agent", run PROTOCOL "Handoff on this machine" until the receiver acks. Leave cloud-agent send alone unless the owner orders a remote for that project.

## 2026-11-30 — horizontal audit: single portable-key module, worktree ownership, honest remove
- host: windows
- agent: windows-opencode
- what happened: Applied the external-review lens from the task-manager retro (2026-11-30) to agent-fleet. Found: PROTOCOL.md:49 carried a drive letter in a repo that bans them; `_portable()` duplicated in both scripts and had already drifted (docstring); `remove` had no ownership while lease enforced it; `remove` reported `"removed": true` while leaving an unmerged branch; HANDS-ON install never hash-compared the installed copies; no invariant registry.
- what we learned: The fleet's own rules drift the same way task-manager's did — same concept in two places, one silent-failure path, prose rules with no trigger point.
- what to do next time: `fleet_common.py` is the single source for portable keys; `remove` requires `--agent` and reports `branch_unmerged_kept`; HANDS-ON hash-compares all three installed files; INVARIANTS.md registers rules → 落点 → 钉. Recopy `bin/` to `~/.agents/bin` after this commit and re-verify hashes.

## 2026-11-30 — closed = terminal ack joined by ack_of, not a raw status scan
- host: windows
- agent: windows-opencode
- what happened: Owner asked to "clear" finished tasks out of the logstream. The stream is append-only by design (`logstream ack` "appends event.ack, never mutates"), so originals keep `status: ready/open` forever. After 14 terminal acks (applied/superseded) across every finished loop, a naive `logstream list --status ready` still listed all of them; only a join — open event whose id has no ack with terminal status in its `ack_of` metadata — reported 0 unclosed loops.
- what we learned: A status-only scan lies. Closure lives in the ack layer, keyed by `ack_of`, and acks written as plain status events (not `logstream ack`) can carry an empty `ack_of`.
- what to do next time: Treat a loop as closed iff a terminal ack (`applied`/`superseded`/`failed`/`blocked`) names the event id in `ack_of`. Scan with that join, never on raw status. File terminal acks through `logstream ack` (or `event_ack`) so `ack_of` is populated. Also: pass leases absolute paths — a relative path resolved from a repo CWD under `workspace/<repo>` produced the wrong portable key once.

## 2026-11-30 — Explorer clipboard state cleared file copies
- host: windows
- agent: windows-opencode
- what happened: Desktop file right-click Copy appeared to work, but Paste stayed grey. Drag-and-drop still worked. A 50 ms clipboard monitor saw 4 formats after Copy, then the sequence changed and the format count dropped to 0 about 6 seconds later. Restarting Explorer restored the original Copy → wait 10 seconds → Paste test.
- what we learned: The failure was in Explorer's clipboard state, not the keyboard or core clipboard storage. A Copy command can look successful while its data disappears; test persistence after a delay.
- what to do next time: Save work, restart Explorer first, then rerun the exact delayed paste test. If it recurs, inspect clipboard managers and shell extensions one at a time. See RUNBOOK.md.

## 2026-11-30 — P4 identified, then logstream
- host: windows
- agent: windows-cursor
- what happened: Owner: handle the remaining diffs, then reply. P4 parent is Cursor's node (`cursor-agent`) spawning `mempalace-mcp.exe`. Hub chain is `mempalace.exe` → python on loopback 8765. Closed P4 as expected stdio, not stray. Documented same-agent re-acquire as TTL renew. Installed scripts hash-match repo. Then reply on `review_agent_fleet_v1_20261130`.
- what we learned: An extra mcp next to the hub is the harness client. Confirm the parent before calling it stray. Reply on logstream after the files and hashes are settled.
- what to do next time: Identify parent process first. Do not kill mcp or the hub. Push, recopy `~/.agents/bin`, then append the event.

## 2026-11-30 — opencode v1 review answers
- host: windows
- agent: windows-cursor
- what happened: windows-opencode reviewed @ 00011c3. Cursor HEAD was already 503927c (S1.1 `_live_row` gone). Installed worktree script matched the repo; installed lease script had drifted (copy lagged a later docstring). Recopied. S1.2 `_slug` now returns JSON `empty_topic` exit 2. S1.3 DECISIONS no longer pastes a mailbox. S2 filed as P6, no behaviour change. P4 still present: python hub on loopback 8765, extra `mempalace-mcp` left alone.
- what we learned: After every bin commit, recopy to `~/.agents/bin` and hash-compare. A selftest-green install can still drift from git.
- what to do next time: Hash both copies before answering "byte-identical". Do not kill the hub to "fix" P4.

## 2026-11-30 — review: portable keys, stale worktree, HANDS-ON cwd
- host: windows
- agent: windows-cursor
- what happened: Two-axis review of HaiwenLi/agent-fleet. Reproduced: (1) `_portable` preferred `~/` so `~/workspace/repo` and `workspace/repo` were different lease keys; (2) deleting a worktree directory left git registration, so the next `add` exited 4; (3) HANDS-ON copy lines required cwd to be the parent of `workspace`; (4) daily loop said Work before acquire.
- what we learned: Selftest green is not the other-computer path. Prefer the `workspace/` segment first. `remove` must prune stale git worktrees, not only check the directory. Install commands must run from inside the clone.
- what to do next time: After a handbook change, run selftest plus one missing-dir remove/add, and follow HANDS-ON from a fresh cwd.

## 2026-11-30 — test period; handbook complete for the other computer
- host: windows
- agent: windows-cursor
- what happened: Owner: no further problems; use this for a while and test. Wrote DECISIONS.md (locked stack + rejects) and HANDS-ON.md (clone, install, identity, daily loop, first tests, 委托包, what git does not copy).
- what we learned: The other computer cannot guess the protocol from chat. A hands-on with completion criteria is the install. Palace contents still do not travel.
- what to do next time: On the other machine, run HANDS-ON.md to both selftests passed, then work. Do not add step 3 until a real collision has a LESSONS row.

## 2026-11-30 — not Claude Code
- host: windows
- agent: windows-cursor
- what happened: Owner correction: "Claude, sorry" — the fleet does not use Claude Code (already filed 2026-11-20 and 2026-11-27). Handbook had treated Claude Code / Claude Squad as sources to follow. Rewrote ORCHESTRATION.md around git worktree + palace + logstream. RULES.md line 1 now names the live harnesses and forbids Claude Code.
- what we learned: Worktrees are a git feature. Citing a CLI the owner dropped is the wrong authority.
- what to do next time: OpenCode, Cursor, Kimi, Pi only. If a write-up needs a source for isolation, link git-scm worktree, not code.claude.com.

## 2026-11-30 — cloud agent runtimes are past
- host: windows
- agent: windows-cursor
- what happened: Owner: do not use a cloud; it is past tense. Encoded as RULES.md line 1. GitHub stays a private git remote for this handbook. Palace hub stays loopback; the approved next share is LAN, not a vendor team or netdisk.
- what we learned: Steal local ideas (worktree, lease, logstream). Do not follow a product into its hosted control plane.
- what to do next time: If a swarm or policy tool needs someone else's runtime, reject it. Keep the idea only if it runs on these machines.

## 2026-11-30 — worktrees as the working area, not a swarm product
- host: windows
- agent: windows-cursor
- what happened: Compared Claude Code agent teams/worktrees, Claude Squad (tmux+worktree), and CrewAI/AutoGen/governance toolkits against palace + logstream + leases. The missing piece was an isolated checkout, not a new orchestrator. Added `agent-worktree.py` at `<repo>/.worktrees/<topic>`. Policy stays RULES.md, local-only.
- what we learned: Swarms that discuss still need a working area. Agent teams without worktrees fall back to file ownership (our lease). A sibling worktree under the workspace root made path-contains fences match the wrong tree. CrewAI-style crews would duplicate the palace.
- what to do next time: Parallel or worker edits → worktree. Same tree overlap → lease. Discussion → logstream. Do not install a crew framework to get those.

## 2026-11-30 — handbook in git, leases as step 1
- host: windows
- agent: windows-cursor
- what happened: File collision was the remaining lock problem after the palace hub already serialized palace writes. Stood up `agent-lease.py` (stdlib SQLite, TTL 30 min, `BEGIN IMMEDIATE`). Wrote this repo so other computers follow the same protocol and collect failures here instead of in chat.
- what we learned: Palace lock ≠ project-file lock. Cross-computer share is git until LAN hub exists. A second palace is not a tunnel. Handbook and lease keys use `~/...` or `workspace/<repo>/...` so a drive letter on one PC does not contradict another.
- what to do next time: Pull this repo on the other machine before inventing another channel. Acquire a lease before two harnesses edit the same path. Append here the same day something breaks.

## 2026-10-27 — palace-eg freeze
- host: windows
- agent: (incident, mixed)
- what happened: A second palace tree was treated as live. It is a snapshot. Using it as a brain split memory.
- what we learned: One canonical palace (`~/.mempalace/palace`). Extra trees stay frozen.
- what to do next time: If a palace path is not the canonical one, do not write to it.

## 2026-09-20 — writer lock on the hub
- host: windows
- agent: (mixed)
- what happened: Two writers on one palace. Hub now holds the writer lease. Lock files looking busy is expected while the hub is up.
- what we learned: Single writer is the palace rule. Do not kill the hub to "fix" a busy lock file unless the hub is actually dead.
- what to do next time: Check the hub process first. File leases are a different lock, in `~/.agents/leases.sqlite`.
