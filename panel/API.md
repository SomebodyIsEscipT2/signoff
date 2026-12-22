# Panel API (the contract between design and function)

The panel page (`index.html`) is free to look however you like. It only has to talk to the
local server like this. Every API call sends the header `X-Signoff-Token: <token>`; the token
comes from the page URL's hash (`#t=<token>`).

Open it for design work: `signoff panel --browser` in any repo with a queue (prints the URL),
or `signoff panel` for the real floating window. Edit `index.html`, then reload.

## GET /api/state  (poll every ~2 s)
```json
{
  "project": "demo",
  "today": "2026-12-18",
  "auto_land": true,
  "runner": {
    "on": true,
    "paused_until": "",            // ISO time when a usage limit pause ends, else ""
    "active": TASK or null,        // first task being worked on (kept for simple designs)
    "active_all": [TASK],          // every task being built or reviewed right now (parallel workers)
    "workers": 2                   // how many tasks the runner works on at once
  },
  "goals": [GOAL],                 // tasks grouped by the request they came from, most relevant first
  "planning": ["Add a greeting"],  // chat-bar requests the agent is still splitting into tasks
  "questions": [TASK],             // status "question" (agent asked) or "needs-you" (something broke)
  "suggested": [TASK],             // agent's ideas, waiting for Do it / Skip
  "queued":    [TASK],             // up next, most urgent first
  "landed":    [TASK]              // done and reviewed, waiting for Ship
}
```
TASK:
```json
{ "id": "5", "title": "Add power", "status": "question", "due": "2026-12-25",
  "priority": "high|normal|low", "done_when": "...", "last": "latest history line",
  "question": "Should power() accept negative exponents?" }   // "" if none
```

GOAL (one request, e.g. something typed in the chat bar, and its tasks):
```json
{ "goal": "Project build", "title": "Project build", "due": "2026-12-18",   // earliest deadline
  "done": 2, "total": 5, "tasks": [TASK] }                                    // tasks in build order
```

## Native window messages (the page → the window)
`window.webkit.messageHandlers.signoff.postMessage(...)` with `{type: "close"}`, `{type: "minimize"}`,
`{type: "pin", value: true|false}` (keep on top), `{type: "height", value: <px>}` (window fits the page).
The header's top 52 px drag the window, except the leftmost 90 px and rightmost 120 px (buttons).

## POST actions (JSON body; reply `{"ok": true}` or `{"error": "..."}` with 400)
| Endpoint | Body | Does |
|---|---|---|
| `/api/answer` | `{"id": "5", "text": "..."}` | Answers a question; `"drop"` gives up on the task. Starts the runner. |
| `/api/accept` | `{"id": "2"}` | Suggestion → queue. Starts the runner. |
| `/api/drop` | `{"id": "2"}` | Skip a suggestion / give up a task. |
| `/api/plan` | `{"text": "...", "due": "friday"}` | Chat bar: agent splits it into tasks in the background (shows in `planning`). `due` may be empty, a date, a weekday, `tomorrow`, `+3d`. |
| `/api/ship` | `{}` | Merges everything landed into main. Reply has `message`. |
| `/api/start` | `{}` | Starts the runner if it's off. |
| `/api/switch` | `{}` or `{"path": "..."}` | Opens another project (folder picker if no path). Reply `{"close": true}` means a new panel is opening; close this one. |

Need a field or action that isn't here? Ask; that's on the function side.
