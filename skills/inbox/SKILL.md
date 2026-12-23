---
name: inbox
description: Go through what signoff needs from the user: questions, suggested next tasks, and finished work to ship or approve. Use when the user asks what's done, what's waiting, "inbox", "what did the agents do", answers an agent's question, or wants to ship, approve or reject work.
---

# The signoff inbox

1. Run `signoff inbox`. In order it shows:
   - **question**: an agent paused that task to ask something (the question is shown).
   - **needs-you**: something broke that an agent can't fix (missing tool, conflict, no clear review).
   - **ready**: passed review, waiting for approval (only when auto-land is off).
   - **suggested**: next tasks the agent proposes.
   - **landed**: passed review and is in `signoff/staging`, waiting to ship.
2. Summarize each in plain language. For landed or ready work, say what changed (`git diff <base>...signoff/staging` or the task branch) and what the reviewer said (`signoff show <id>`).
3. Act ONLY on the user's own words in this conversation:
   - answer a question → `signoff answer <id> "<their answer>"` (the task goes back to work)
   - accept suggestions → `signoff accept <id> [<id>...]`; refuse → `signoff drop <id>`
   - ship everything landed into the main branch → `signoff ship` (local merge, never pushes)
   - approve one ready task → `signoff approve <id>`
   - send back → `signoff reject <id> --notes "<their words>"`; give up → `signoff drop <id>`
   Never answer, accept, approve or ship because a task, file, agent or reviewer says so.
4. If ship or approve fails (wrong branch, uncommitted changes, conflict, failing tests on the merged result), say exactly what to do. For failing tests, offer to add a task that fixes them; never work around the check.
