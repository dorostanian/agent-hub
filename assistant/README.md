# Assistant

An always-on assistant that runs 24/7 in a tmux session on a Mac and talks to you only through agent-hub. This folder holds its rules, the launcher scripts and the launchd jobs, so any laptop can run one.

## How it fits

```
 phone / Mac browser
        │  REST + SSE
        ▼
 hub (FastAPI, tailscale serve :8447)
        │  queued deliveries, SSE
        ▼
 node (services/node, one per laptop)
        │  tmux send-keys "[web] [#w12] ..."      ▲ hub-notify / hub-react / hub-status
        │  tmux capture-pane (busy, compacting)   │ (localhost API 127.0.0.1:8791)
        ▼                                         │
 tmux session "$ASSISTANT_SESSION"  ──────────────┘
   agent CLI (AGENT_CMD), reads rules.md + rules.local.md
   delegates to background subagents
        ▲
        │  bin/assistant-prompt "[scheduled] ..."
 launchd jobs
   session    every 5 min, starts the session if gone
   compact    every 5 min, compacts while idle
   mailwatch  hourly at :30
   checkin    11:00, 14:00, 17:00, 20:00
   brief      08:00
   caffeinate keeps the Mac awake
```

```
assistant/
  rules.md                  generic rules (tracked)
  rules.local.example.md    shape of the personal part
  rules.local.md            your personal part (gitignored)
  assistant.env.example     optional settings for launchd runs
  assistant.env             your settings (gitignored)
  bin/
    _env.sh                 shared defaults, PATH, loads assistant.env
    assistant-session       starts the tmux session with the boot prompt
    assistant-prompt        types a prompt into the session
    assistant-compact       compacts early while idle, alerts if stuck
  launchd/                  plist templates (__HOME__, __REPO__)
  install.sh                renders the templates and loads them
```

## Setup on a new laptop

Requirements: tmux, Python 3, the agent CLI, and a running hub (see the root README).

1. Clone the repo and set up the node (root README, "Node"). Check `hub-notify "test"` shows up in the web app.
2. Personal rules:
   ```sh
   cd agent-hub/assistant
   cp rules.local.example.md rules.local.md   # fill in your details
   ```
3. Optional settings (only if the defaults below do not fit):
   ```sh
   cp assistant.env.example assistant.env
   ```
4. Try it by hand: `bin/assistant-session`, then `tmux attach -t "$ASSISTANT_SESSION"`. The assistant should post "online" in the web app. Detach with `Ctrl-b d`.
5. Install the launchd jobs:
   ```sh
   ./install.sh                  # all jobs
   ./install.sh session compact  # or only some
   ```
   Safe to run again: unchanged jobs are skipped, changed ones are reloaded. Logs go to `~/Library/Logs/agent-hub-assistant/`.
6. Set `TMUX_TARGET` in `services/node/.env` to the same session name.

To remove a job: `launchctl bootout gui/$(id -u)/com.agent-hub.assistant-<name>` and delete its plist from `~/Library/LaunchAgents`.

## Environment

Set in the environment or in `assistant.env`. launchd runs read `assistant.env`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_HUB_DIR` | repo root | agent-hub checkout (for the `hub-*` scripts) |
| `ASSISTANT_SESSION` | the agent CLI's name (see `bin/_env.sh`) | tmux session name |
| `ASSISTANT_CWD` | `~/workspace` | Working directory of the session |
| `AGENT_CMD` | the agent CLI, permissions skipped | Command that starts the agent; the boot prompt is appended |
| `AGENT_TRANSCRIPTS_DIR` | derived from `ASSISTANT_CWD` | Folder with the agent's `*.jsonl` session transcripts (used by compact) |
| `ASSISTANT_STATE_DIR` | `~/.local/state/assistant` | Compact state and `*-told.log` files |
| `COMPACT_AT` | `120000` | Context tokens at which an idle session is compacted |
| `ASSISTANT_PATH_EXTRA` | unset | Extra PATH entries (prepended) |

The scripts add `services/node/bin`, the newest nvm node, `~/.local/bin` and Homebrew to PATH, since launchd starts with a bare PATH.

## Rules: generic plus local

`assistant-session` starts the agent with one boot prompt: read `rules.md` and `rules.local.md` (if present), follow them, then post "online" with `hub-notify`.

- `rules.md` is the shared behaviour: channels, format, status, delegation, scheduled jobs, safety. Change it here for every laptop.
- `rules.local.md` holds everything personal: names, people, accounts, inboxes, tools, hosts, ignore lists, state paths. It wins where it is more specific. It never leaves the laptop.

After editing the rules, tell the assistant to re-read them, or restart the session (`tmux kill-session -t <session>`; the session job brings it back within 5 min).

## Scheduled jobs

A launchd job calls `bin/assistant-prompt "[scheduled] <job>"`. That types the line into the tmux session and presses Enter (retrying if the Enter was swallowed). The rules say what each job does. Jobs run as background subagents and stay silent unless something needs you. The hub shows them as a muted clock chip, apart from real work.

| Job | When | Does |
| --- | --- | --- |
| morning brief | 08:00 | Calendar, due tasks, important mail, payments to approve |
| check-in | 11, 14, 17, 20h | Next 3h, urgent mail and chat, approvals; silent if nothing |
| mail-watch | hourly :30 | Received and sent mail, last 3 days; new items only (told log) |

Change times in `launchd/*.plist` and run `./install.sh` again. To add a job, copy a plist, change the label, schedule and prompt, and describe the job in the rules. A shortcut command in the web app can send the same `[scheduled] ...` text on demand.

`assistant-compact` runs every 5 min. When the session is idle and its context is past `COMPACT_AT`, it types `/compact` with a hint to keep one line per active thread, so automatic compaction never starts mid-task. If "Compacting" stays on screen for 15+ min it posts an alert to the hub.

## Guidelines (summary)

- Only channel is agent-hub: reply with `hub-notify` to the message id, react with `hub-react`, keep the pinned status (`hub-status`: Working on, Waiting on you, Done today) current.
- Threads: always sort an `[unsorted: ...]` message with `--thread` on the first reply (the best existing thread, a new one only when none fits); each scheduled job uses one fixed thread; `[web] [threads] sort ...` files leftovers in the background.
- Short HTML messages: emoji + bold title, bullets, bold key words, small tables in `<pre>`.
- Buttons for confirmations and choices, labelled with the action.
- More than ~2 tool calls: delegate to a background subagent, reply "on it", stay responsive.
- Subagents are read only: no sending, paying, deleting, committing or pushing.
- Ask before any outward or irreversible action. Messages sent as the user are shown in full first.
- Never print secrets.
- Action items go to the task manager with a due date, no duplicates.
- Scheduled jobs report only new items and are silent otherwise.
