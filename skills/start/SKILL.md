---
name: start
description: Start the always-on signoff runner so agents keep working in the background without the user checking in. Use when the user says "start working", "keep going on your own", "work alongside me", "don't stop", or asks how to run signoff continuously.
---

# Start the always-on runner

The runner keeps going on its own: it builds the most urgent task, has a different AI review it, fixes what fails, and lands passing work in the `signoff/staging` branch. When it needs the user, it shows a notification and pauses only that task. When the queue is empty, it suggests the next tasks. When a usage limit hits, it waits and picks up again.

1. Check `signoff status`. If there's no queue, use the add skill first.
2. Start it in the background so this session stays free:
   ```bash
   signoff daemon
   ```
   (Use your background-command option. Output also goes to the terminal; Ctrl+C stops it.)
3. To have it start at every login and restart if it crashes (macOS), first show the user what would be installed with `signoff autostart show`. Turn it on with `signoff autostart on` **only after the user says yes**; `signoff autostart off` removes it.
4. Offer the panel: `signoff panel` opens a floating window (top right) with questions, suggestions, progress and a chat bar for new requests. It also pops up by itself when an agent asks something.
5. Tell the user how they'll hear from it: notifications for questions, new suggestions, usage-limit pauses and a daily summary. Then point them to `/signoff:inbox` to answer questions, accept suggestions and ship.

Each task uses the user's Claude and Codex plan limits.
