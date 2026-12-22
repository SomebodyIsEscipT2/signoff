---
name: night
description: Run a fixed number of signoff tasks unattended and stop (a one-off batch, overnight or while the user is away). Use when the user says "do a few tonight", "run the queue once", or asks to schedule a batch. For continuous work use the start skill instead.
---

# Run a batch of tasks unattended

1. Check the queue: `signoff list`. Make sure every queued task has a clear done-when.
2. Preview: `signoff run --max <N> --dry-run`.
3. Start it in the background: `signoff run --max 3`. It stops early if a usage limit hits.
4. The run writes a report to `.signoff/reports/`. Show it when done and point the user to `/signoff:inbox`.

For "keep going and don't stop", use `/signoff:start` (the always-on runner) instead.
Don't install cron jobs or login items without the user's yes.
