# Orchestration

What swarm and policy tools actually give us, mapped onto this fleet. Written 2026-11-30 after reading first-party docs, not product blogs.

Owner rule: cloud agent runtimes are past. This fleet is local (loopback hub now, LAN hub when rolled out). A private git remote copies the handbook between the owner's computers. It is not a hosted team, not a cloud palace, and not where sessions run.

## What we already have

| Need | This fleet |
| --- | --- |
| Shared brain / lessons | Palace drawers, KG, diary |
| Discuss and hand off live | Logstream events + artifacts |
| Who is speaking | `{host}-{harness}` identity |
| Same checkout, overlapping files | `agent-lease.py` (step 1) |
| Model routing and spend rails | Sibling `agent-dispatch` (no auto-approve, credit flags) |
| Rules that travel | This git repo |

A second orchestrator that also stores memory, tasks, and files would fight these. The gap was a **working area**: a separate checkout so two agents can write at once without sharing one tree.

## What the swarms are

| Source | What it is | What to steal | What not to install |
| --- | --- | --- | --- |
| [Claude Code worktrees](https://code.claude.com/docs/en/worktrees) | One git checkout per session, own branch | Isolated working directory; clean up when the tree is clean | Their `.claude/` layout and `EnterWorktree` tool |
| [Claude Code agent teams](https://code.claude.com/docs/en/agent-teams) | Lead + teammates, shared task list, direct messages. Experimental, extra tokens | File ownership if they share a tree; messages for discussion | `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`; we are not that CLI |
| [Claude Squad](https://github.com/smtg-ai/claude-squad) | Human TUI: tmux + worktree per agent (OpenCode included) | Worktree = workspace; human reviews the diff | tmux TUI as the brain; agents do not control each other there |
| CrewAI / AutoGen / OpenAI Agents SDK | In-process or vendor-hosted agent graphs | The *idea* of a check before a tool call | A Python crew as a second palace; any hosted control plane |
| Claude / Cursor "projects" in the cloud | Vendor-hosted sessions that keep running off this machine | Nothing | The session lives in someone else's runtime |
| Microsoft Agent Governance Toolkit / OWASP agentic | YAML policy + audit around tool calls | Short checkable rules, fail closed | A new governance product beside the hub |

Claude's own docs say agent teams do **not** put teammates in worktrees, so you must partition files. That is our lease. When they *do* isolate, they use worktrees. Claude Squad and this owner's task-manager already used worktrees as the working area.

## Choice (step 2)

Keep the palace, logstream, leases, and dispatch. Add git worktrees as the working area for parallel or worker edits. Do not adopt a swarm framework. Do not move the team into a vendor cloud.

Use a lease when two identities share one checkout. Use a worktree when they must edit at the same time, or when a worker must not touch the main tree.

A shared task list is the logstream (`status`: open / claimed / ready). Do not add another board.

Policy is [RULES.md](RULES.md): checks an agent can pass or fail. Not a YAML engine. Not a cloud control plane.

## Working area layout

Worktrees live *inside* the project, not as a sibling folder under the workspace root. A sibling worktree made a path-contains-workspace fence match the wrong tree (filed in palace, task-manager, 2026-11-17).

```
workspace/<repo>/                 main checkout (orchestrator / owner)
workspace/<repo>/.worktrees/<topic>/   worker checkout, branch wt/<topic>
```

`.worktrees/` is listed in that repo's local `git exclude`, not committed.

## Next after this step

- Use a worktree on a real parallel task and append [LESSONS.md](LESSONS.md).
- Identity cutover and LAN hub still wait on the owner.
- A YAML policy engine waits until a rule in RULES.md is being ignored.
