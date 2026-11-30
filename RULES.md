# Rules

Checkable. Fail closed. If a line cannot be answered yes/no, it does not belong here.

1. Speak as the identity you are (`{host}-{harness}`). Do not impersonate.
2. Memory and lessons go to the canonical palace. Live handoff goes to the logstream. Protocol that must leave the machine goes to this git repo.
3. Same checkout, overlapping files: acquire a lease before edit, release after. Exit 1 means stop.
4. Parallel edits, or a worker that must not touch main: create a worktree (`agent-worktree.py add`), work only there, merge back through git. Do not share the main tree.
5. Spend and auto-approve follow `agent-dispatch` rails: subscription by default, no silent credit, no `--auto` unless the owner said so.

Reject: a second palace, a swarm framework as the brain, a second task board, locking products we already turned down (loto, lockage).
