---
name: add
description: Turn what the user wants done, and by when, into signoff tasks for the queue. Use when the user says "queue this", "add a task", "I want X by Friday", "let the agents do X", or lists work for later.
---

# Add tasks to the signoff queue

1. If `signoff status` says there is no queue, run `signoff init` first. Ask the user only if the repo has a test command you can't find (look at package.json, Makefile, pyproject); pass it with `--test "<cmd>"`.
2. If the user describes the bigger goal ("I want the app to work offline"), also write it to `.signoff/goals.md`. The runner uses that file to suggest next work when the queue runs dry.
3. Split the request into tasks small enough for one agent session (about 1 hour of work each). One task = one reviewable change.
4. Every task needs a **done when** a stranger could check: concrete, observable, testable. Bad: "improve the UI". Good: "The settings page has a dark mode toggle; toggling it switches the `theme` class on `<html>`; existing tests pass."
5. Carry over the user's deadline and urgency:
   ```bash
   signoff add "<short title>" --done "<checkable done-when>" --goal "<context>" --due friday --priority high
   ```
   `--due` takes a date (2026-12-24), a weekday, `today`, `tomorrow` or `+3d`. The most urgent task is always built first.
   If a task needs another task's work, add `--after <id>`: it waits until that work is in. Tasks without it can run at the same time.
6. Show the list (`signoff list`). If the runner isn't going, offer `/signoff:start`.

Ask the user first about anything only they can decide (pricing, naming, publishing). Small choices the builder can make itself; it asks if it gets stuck.
