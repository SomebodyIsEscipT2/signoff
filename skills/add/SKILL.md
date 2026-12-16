---
name: add
description: Turn what the user wants done into well-formed signoff tasks for the queue. Use when the user says "queue this", "add a task", "for tonight", "let the agents do X", or lists work for later.
---

# Add tasks to the signoff queue

1. If `signoff status` says there is no queue, run `signoff init` first. Ask the user only if the repo has a test command you can't find (look at package.json, Makefile, pyproject); pass it with `--test "<cmd>"`.
2. Split the request into tasks small enough for one agent session (about 1 hour of work each). One task = one reviewable change.
3. Every task needs a **done when** a stranger could check: concrete, observable, testable. Bad: "improve the UI". Good: "The settings page has a dark mode toggle; toggling it switches the `theme` class on `<html>`; existing tests pass."
4. Add each one:
   ```bash
   signoff add "<short title>" --done "<checkable done-when>" --goal "<context the builder needs>"
   ```
5. Show the user the list (`signoff list`) and say how to run it: "continue" works the next task now; `/signoff:night` works through the queue unattended.

Don't add tasks that need decisions only the user can make (pricing, naming, publishing). Ask those first.
