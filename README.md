# signoff

**Your AI agents keep working while you're away. A second AI checks every result. Nothing lands without your approval.**

signoff is a Claude Code plugin with a small command-line tool. You queue up tasks with a clear "done when". Agents work through them one by one, even overnight. Each finished task is reviewed by a *different* AI (Claude builds, Codex reviews, or the other way round), and only what passes reaches your inbox. In the morning you approve, send back, or drop each one.

```
you queue tasks ──► builder AI works in its own git worktree ──► tests run
                                                                    │
        you approve ◄── inbox ◄── PASS ◄── a different AI reviews ◄─┘
                                  FAIL ──► back in the queue with notes (3 tries)
```

## Why
Memory plugins help agents remember. signoff makes them **finish work you can trust**:
- **Keeps going without you typing.** Say "continue", or let it run the whole queue overnight.
- **Every task is isolated.** Work happens in a separate git worktree on its own branch. Your checkout is never touched while agents work.
- **Cross-vendor review.** The AI that wrote the code never grades it.
- **You hold the merge button.** Agents can't approve, merge, or push. Approval merges locally, and only on your word.
- **Plain files.** Tasks are Markdown files in `.signoff/` (git ignores it). Read them, edit them, grep them.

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
| "queue these for tonight: …" → `/signoff:add` | Turns your request into tasks, each with a checkable *done when* |
| "continue" → `/signoff:work` | Takes the next task, builds it, sends it to the other AI for review |
| `/signoff:night` | Works through the queue unattended and writes a report |
| "what's done?" → `/signoff:inbox` | Shows ready work with a summary; you approve, send back, or drop |

When a session starts, signoff tells Claude what's waiting, so you never re-explain.

The CLI works without Claude Code too:
```bash
signoff init --test "npm test"
signoff add "Add dark mode toggle" --done "Settings has a toggle that switches the theme class on <html>; tests pass"
signoff run --max 3        # unattended: build → test → cross-review
signoff inbox              # what's waiting for you
signoff approve 1          # merge it (your call only)
signoff reject 2 --notes "use the existing Button component"
```

Run it nightly with cron: `0 1 * * * cd /path/to/repo && signoff run --max 3`

## Safety model
- The builder gets limited tools: Claude runs with `--permission-mode dontAsk` and an allow-list (read and edit files, read-only git, your test command); Codex runs in its `workspace-write` sandbox. Reviewers are read-only.
- Agents never commit, push, or merge. signoff commits the builder's work to the task branch, and only `signoff approve` merges into your base branch, refusing if your checkout has uncommitted changes.
- If a task overlaps work you approved after it was built, approving it doesn't create a conflict in your code: it goes back in the queue, gets rebuilt on the latest code, and is reviewed again.
- Every agent's full output is kept in `.signoff/logs/`.
- A reviewer that doesn't end with a clear `VERDICT: PASS` counts as not passed.
- Unattended runs use your Claude and Codex plan limits. Start with `--max 1`.

## Status
v0.1, early. Tested on macOS with 20 automated tests and real runs in both directions (Claude builds + Codex reviews, and the reverse), including an overlapping-task rebuild. Windows is untested.

MIT licensed. Made by [VPoint Industries](https://vpointindu.com).
