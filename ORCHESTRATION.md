# Orchestration

Mapped onto this fleet. Written 2026-11-30. Corrected the same day: this owner does not use Claude Code. Harnesses in use are OpenCode (primary), Cursor, Grok, Kimi, and Pi.

Owner rules: agents stay on these machines (loopback hub now, LAN later). Claude Code is not a harness here. A public git remote copies this handbook between computers. It is not a hosted team and not a palace.

## What we already have

| Need | This fleet |
| --- | --- |
| Shared brain / lessons | Palace drawers, KG, diary |
| Discuss and hand off live | Logstream events + artifacts, run as `agent-handoff.py` |
| Who is speaking | `{host}-{harness}` identity |
| Same checkout, overlapping files | `agent-lease.py` (step 1) |
| Isolated working area | `agent-worktree.py` (step 2) — [git worktree](https://git-scm.com/docs/git-worktree) |
| Model routing and spend rails | Sibling `agent-dispatch` |
| Rules that travel | This git repo |

A second orchestrator that also stores memory, tasks, and files would fight these.

## What to take, what to leave

| Source | Take | Leave |
| --- | --- | --- |
| git worktree | One checkout per topic, own branch, remove when clean | Putting the tree as a sibling under the workspace root (path-contains fences matched the wrong tree, task-manager 2026-11-17) |
| This fleet (palace + logstream) | Discussion and handoff | A second palace or a second task board |
| This owner's task-manager | Worktree as the worker's cwd, named in the dispatch file | Copying that product's fence bugs |
| CrewAI / AutoGen / hosted SDKs | The *idea* of a check before a tool call | Installing them as the brain |
| Claude Code, Claude Squad, experimental Agent Teams | Nothing to run | The CLI, `~/.claude` as a live skill root, their TUI, their cloud projects |

Same-tree overlap uses a lease. Parallel or worker edits use a worktree. Talk uses the logstream. Policy is [RULES.md](RULES.md).

## Working area layout

```
workspace/<repo>/                      main checkout (orchestrator / owner)
workspace/<repo>/.worktrees/<topic>/   worker checkout, branch wt/<topic>
```

`.worktrees/` is listed in that repo's local `git exclude`, not committed.

## Next after this step

- Use a worktree on a real parallel task and append [LESSONS.md](LESSONS.md).
- Identity cutover and LAN hub still wait on the owner.
- A YAML policy engine waits until a rule in RULES.md is being ignored.
