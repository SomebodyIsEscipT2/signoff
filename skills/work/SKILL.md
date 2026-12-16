---
name: work
description: Take the next task from the signoff queue and build it in its own worktree, then hand it to a different AI for review. Use when the user says "continue", "keep going", "next task", or "work the queue".
---

# Work the next signoff task

1. `signoff claim --json` (or `signoff claim <id> --json` for a specific one). If it prints "Nothing queued", tell the user and stop.
2. Read `title`, `goal`, `done_when` and `history` (earlier review notes you must fix). Do all work inside the `worktree` path from the JSON: it's a separate checkout on the task's branch. Never edit the main checkout. Use absolute paths into the worktree.
3. Build the change. Run the project's tests from inside the worktree. Commit there with a clear message (`git -C <worktree> commit ...`). Never push, merge, or switch branches.
4. If you can't do it well (unclear, needs a decision, blocked), run `signoff block <id> --notes "<why>"` and tell the user.
5. Otherwise run `signoff submit <id> --summary "<what changed>"`, then `signoff review <id>`. That has a DIFFERENT AI (the configured reviewer, usually Codex) check your work and record PASS or FAIL. Don't review your own work.
6. Report the result in one or two lines. On FAIL the task is back in the queue with the reviewer's notes; offer to take it again. On PASS it's in the user's inbox (`/signoff:inbox`).

If the user said "keep going", repeat from step 1 until the queue is empty or a task needs them.
