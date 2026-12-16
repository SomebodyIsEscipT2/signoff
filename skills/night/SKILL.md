---
name: night
description: Run the signoff queue unattended (overnight or while the user is away), and explain how to schedule it. Use when the user says "work while I'm gone", "run overnight", "night shift", or asks to schedule the queue.
---

# Run the queue unattended

1. Check the queue: `signoff list`. Make sure every queued task has a clear done-when; fix vague ones with the user first (unattended agents can't ask).
2. Preview: `signoff run --max <N> --dry-run`.
3. Start it in the background so this session stays free:
   ```bash
   signoff run --max 3
   ```
   Each task: the builder agent works in its own worktree with limited permissions → tests run (if configured) → a different agent reviews → PASS goes to the inbox, FAIL goes back to the queue with notes (3 tries max). Nothing is merged or pushed.
4. The run writes a report to `.signoff/reports/`. Show it when done, and point the user to `/signoff:inbox`.

## Scheduling (tell the user, don't install without their yes)
- macOS/Linux cron, every night at 1am:
  `0 1 * * * cd /path/to/repo && /path/to/signoff run --max 3 >> .signoff/cron.log 2>&1`
- Or a Claude Code scheduled task that runs `signoff run --max 3` in the repo.
Remind the user that each run uses their Claude and Codex plan limits.
