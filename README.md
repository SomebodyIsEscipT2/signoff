# signoff

**An AI teammate that keeps working beside you. Tell it what you want and by when. It builds, has a second AI check the work, fixes what fails, asks you only when it has to, and suggests what's next. Nothing reaches your main branch without you.**

signoff is a Claude Code plugin with a small command-line tool. You queue tasks with a clear "done when" and an optional deadline. An always-on runner works through them, most urgent first. Each finished task is reviewed by a *different* AI (Claude builds, Codex reviews, or the other way round). Work that passes lands in a `signoff/staging` branch. When the queue is empty, it suggests the next tasks. When it needs a decision, it sends you a notification and keeps working on other tasks.

```
you: "X by Friday" ──► queue (most urgent first) ──► builder AI in its own git worktree ──► tests
                                                                                            │
   you ship ◄── signoff/staging ◄── PASS ◄── a different AI reviews ◄───────────────────────┘
                                    FAIL ──► fixes it and tries again (5 tries, then asks you)
   queue empty ──► suggests next tasks ──► you accept
   needs a decision ──► 🔔 notification ──► you answer ──► back to work
```

## Why
Memory plugins help agents remember. signoff makes them **keep going and finish work you can trust**:
- **Never waits for "continue".** `signoff daemon` keeps working, picks up again after usage limits, and survives restarts.
- **Asks only when it must.** A question pauses one task, not the whole queue.
- **Thinks ahead.** When it runs out of work, it proposes the next tasks from your goals.
- **Works on several tasks at once.** Each worker builds in its own git worktree on its own branch; if two tasks touch the same code, the second is rebuilt on top of the first. Steps split from one request run in order, each building on the last.
- **Cross-vendor review.** The AI that wrote the code never grades it.
- **You hold the last step.** Passing work collects in `signoff/staging`; `signoff ship` merges it into your branch, on your word only.
- **Plain files.** Tasks are Markdown files in `.signoff/` (git ignores it).

## Install
In Claude Code:
```
/plugin marketplace add SomebodyIsEscipT2/signoff
/plugin install signoff@signoff
```
Needs Python 3.9+ and git. For cross-review, install and sign in to both [Claude Code](https://claude.com/claude-code) and [Codex CLI](https://github.com/openai/codex).

## Use it
In any git repo, inside Claude Code:

| Say or type | What happens |
|---|---|
| "I want X by Friday" → `/signoff:add` | Turns it into tasks with a checkable *done when* and a deadline |
| "keep going on your own" → `/signoff:start` | Starts the always-on runner in the background |
| "what's waiting?" → `/signoff:inbox` | Questions to answer, suggestions to accept, finished work to ship |
| "continue" → `/signoff:work` | Builds the next task right here in the chat |
| `/signoff:night` | Works a fixed batch and stops |

When a session starts, signoff tells Claude what's waiting, so you never re-explain.

The CLI works without Claude Code too:
```bash
signoff init --test "npm test"
signoff add "Add dark mode toggle" --done "Settings has a toggle that switches the theme class on <html>; tests pass" --due friday
signoff add "Add a theme picker" --done "..." --after 3   # wait until task 3's work is in
signoff daemon             # keep working forever (Ctrl+C to stop); 2 tasks at once by default
signoff daemon --workers 3 # or more at once
signoff autostart on       # macOS: start the runner at login and restart it if it stops
signoff questions          # what the agents asked you
signoff answer 3 "Use the existing Button component"
signoff accept 7 8         # take the agent's suggested tasks
signoff ship               # merge everything in signoff/staging into your branch (your call only)
signoff plan "Add Grok support" --due friday   # the agent splits a request into tasks
signoff panel              # the floating window with a chat bar
```

### The app
`signoff app install` puts **Signoff** in `~/Applications`. Open it from Spotlight or the Dock: it opens the agent panel for your last project (or asks you to pick a folder), sets the project up if needed (finds your test command), and starts the runner. Switch projects from the panel's dropdown. `signoff open [folder]` does the same from a terminal.

### The panel
`signoff panel` opens a small floating window in the top-right corner (macOS; `--browser` elsewhere). It shows what the runner is doing, lets you answer questions, accept or skip suggestions and ship finished work, and has a chat bar: type what you want and by when, and the agent splits it into tasks. When an agent asks a question, the panel pops up by itself. The panel's data API is described in `panel/API.md`.

Write your bigger goals in `.signoff/goals.md`. The runner reads it when it suggests next work.
Prefer approving tasks one by one? `signoff init --no-auto-land`, then `signoff approve <id>`.

## Safety model
- The builder gets limited tools: Claude runs with `--permission-mode dontAsk` and an allow-list (read and edit files, read-only git, your test command); Codex runs in its `workspace-write` sandbox. Reviewers and the suggester are read-only.
- **Your test command runs outside those sandboxes.** signoff runs it itself, with your normal user permissions, on code an agent just wrote. Only queue work in repos where you'd be comfortable running an agent's changes, or run signoff in a container or VM.
- Agents never commit, push, or merge. signoff commits the builder's work to the task branch and merges passing work into `signoff/staging` only. Your base branch changes only when you run `signoff ship` (or `approve`), which refuses if your checkout has uncommitted changes. Nothing is ever pushed.
- **Work is tested together, not just alone.** Before a task lands, signoff merges it with everything else in a scratch copy and runs your tests on the result. If that fails, the task goes back to the builder with the failure. `ship` and `approve` do the same against your base branch, and merge exactly the commit that was tested. Without a test command (`signoff init --test`), only the reviewer checks the work.
- If a task overlaps work that landed first, it's rebuilt on the latest staging and reviewed again instead of leaving a conflict.
- Suggested tasks never run until you accept them.
- Every agent's full output is kept in `.signoff/logs/`; the runner's own log is `.signoff/runner.log` when autostarted.
- A reviewer that doesn't end with a clear `VERDICT: PASS` counts as not passed.
- Unattended runs use your Claude and Codex plan limits. When a limit hits, the internet drops or an agent is signed out, the runner waits (5 minutes, doubling up to an hour) and picks up again. No task loses an attempt.
- A test command or agent that runs past the time limit (45 minutes by default) is stopped, along with everything it started. Stopping the runner stops its agents too.
- The runner only works while your computer is awake.

## Good to know
- Python projects installed in editable mode (`pip install -e .`) import your main checkout, not the task's worktree, so tests would check the wrong code. With pytest, set `pythonpath = ["src"]` in your config.
- Agents also read your global `CLAUDE.md` / `AGENTS.md`, so instructions there apply to unattended runs too.

## Run the tests
```bash
python3 -m unittest discover -s tests
```
No dependencies and no AI accounts needed: the tests use fake agents.

## Status
v0.5, early. Tested on macOS with 66 automated tests (fake agents) plus real runs in both directions (Claude builds + Codex reviews, and the reverse). Notifications use macOS Notification Center (top right); Linux uses `notify-send`. Windows is untested.

MIT licensed. Made by [VPoint Industries](https://vpointindu.com).
