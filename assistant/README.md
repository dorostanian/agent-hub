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
  launchd/                  plist templates (__HOME__, __REPO__), macOS
  systemd/                  systemd user unit + timer templates (__HOME__, __REPO__), Linux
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

### Linux

launchd is macOS only. On Linux `./install.sh` renders `systemd/agent-hub-assistant-<name>.{service,timer}` into `~/.config/systemd/user`, runs `daemon-reload` and enables the timer (`enable --now`). Today only `compact` has a unit (every 5 min, same `_env.sh` and `assistant.env` loading as the launchd job), so the fresh restart instead of compaction runs on Linux too. The node installer runs `assistant/install.sh compact` on Linux for you. Safe to run again: unchanged units are skipped. It also runs `loginctl enable-linger $USER` so timers keep running after logout; if that fails, run `sudo loginctl enable-linger $USER`. The log is `~/.local/state/agent-hub-assistant/compact.err`. Check with `systemctl --user list-timers 'agent-hub-assistant-*'`.

To remove a Linux job: `./install.sh --remove compact` (disables the timer and deletes its units). The session itself is not a unit here yet: start it with `bin/assistant-session` or your own unit.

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
| `COMPACT_AT` | `220000` | Context tokens at which an idle session is compacted (the fallback when the fresh restart does not happen) |
| `ASSISTANT_RESTART_INSTEAD_OF_COMPACT` | `1` | Start a fresh chat instead of compacting (see below), Claude only; `0` turns it off for this host |
| `RESTART_AT` | `150000` | Context tokens at which the fresh restart runs |
| `RESTART_PREP_WAIT` | `300` | Seconds to wait for the session to finish saving its thread notes |
| `ASSISTANT_PATH_EXTRA` | unset | Extra PATH entries (prepended) |
| `ASSISTANT_WAIT_PORTS` | unset | Local ports (e.g. `"8080 8001"`) to wait for, max 120 s, before the agent starts, so MCP servers behind docker are up. Logged to `$ASSISTANT_STATE_DIR/session-wait.log` |

The scripts add `services/node/bin`, the newest nvm node, `~/.local/bin` and Homebrew to PATH, since launchd starts with a bare PATH.

Each compact run logs its outcome to `~/Library/Logs/agent-hub-assistant/compact.err`, one line per run: `2026-11-03 18:30:01 skipped: context 95k/120k below threshold` (also `not idle`, `no new activity`, `compact in progress`, `no session`), `compacted: context 124k/120k`, `restarted: ...` or `failed: ...`. The app's Jobs tab shows the newest one and the last real compaction, and counts runs as checks.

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
| check-in | 11, 14, 17, 20h | Next 3h, open tasks, urgent mail and chat, approvals; silent if nothing new |
| mail-watch | hourly :30 | Received and sent mail, last 3 days; new items only (told log) |

The web app can set a model and effort per job (Settings, Assistants, Jobs). `bin/assistant-prompt` then adds them to the line, e.g. `[scheduled] mail-watch [model sonnet] [effort medium]`, from `job-settings.json` (written by the node, gitignored), and the job's subagent uses them instead of the Subagents setting.

Change times in `launchd/*.plist` and run `./install.sh` again, or set them per job in the web app (Settings, Assistants, Jobs), which rewrites the installed plist from the node; a schedule from the app is applied again when the node reconnects after an `install.sh` run. To add a job, copy a plist, change the label, schedule and prompt, and describe the job in the rules. A shortcut command in the web app can send the same `[scheduled] ...` text on demand.

`assistant-compact` runs every 5 min. When the session is idle and its context is past `COMPACT_AT`, it types `/compact` with a hint to keep one line per active thread, so automatic compaction never starts mid-task. If "Compacting" stays on screen for 15+ min it posts an alert to the hub.

By default (`ASSISTANT_RESTART_INSTEAD_OF_COMPACT=1`) it starts a fresh chat instead, once the context is past `RESTART_AT`: it asks the node whether a restart may go (`POST 127.0.0.1:8791/restart` `{"fresh": true, "check": true}`: the pane is idle, no messages queued, no background tasks, no subagents or hub-work jobs running), types `[restart-prep] update the note of every active thread (hub-thread note), reply nothing`, waits until the session is idle again (at most `RESTART_PREP_WAIT` seconds), then calls the same endpoint without `check`. The node respawns the pane with its own start command, no `--resume`, and a boot prompt that reads `rules.md` and `rules.local.md`, rebuilds the pinned status and waiting items from `hub-thread list`, `hub-thread note` and `hub-checklist list`, and sends one short "back online" message. It logs `restarted: context 152k/150k`. When the node says no, the prep never goes idle or the restart fails, it falls back to `/compact` if the context is past `COMPACT_AT`, else waits for a later run.

Daily cap: at most 3 compactions plus fresh restarts per local day for the main session. The node counts every compaction it sees on the pane and every fresh restart in `<state dir>/daily-cap.json`; past the cap it refuses `POST /restart`, skips the `[rules] re-read` after a compaction and posts one alert that day, and `assistant-compact` logs `skipped: ..., daily cap 3 reached` instead of typing `/compact`.

## Guidelines (summary)

- Only channel is agent-hub: reply with `hub-notify` to the message id, react with `hub-react`, keep the pinned status (`hub-status`: Working on, Waiting on you, Done today) current.
- Threads: always sort an `[unsorted: ...]` message with `--thread` on the first reply (the best existing thread, a new one only when none fits); each scheduled job uses one fixed thread; `[web] [threads] sort ...` files leftovers in the background.
- Short HTML messages: emoji + bold title, bullets, bold key words, comparisons in `<table>`, key numbers and status in colored highlights.
- Buttons for confirmations and choices, labelled with the action; never ask the user to type a keyword to approve.
- Asks are short and self-contained: one decision per item, plain words, with the context needed to answer (facts, ids, links, what each option does, recommended option first), since the user may only see that message or the Needs you popup.
- More than ~2 tool calls: delegate to a background subagent, reply "on it", stay responsive.
- No foreground wait or poll loops (sleep, CI or merge watches): run them in a background subagent or timer.
- Timed requests ("at 13", "this afternoon") wait for that time: confirm it, store it with `hub-later` (the node types `[later] <task>` then, also after restarts), show `⏰ 13:00 <task>` in Working on. A ` ↵ ` in a message is a typed line break, not a cut-off.
- Independent pieces run as parallel subagents and go all the way to merged and deployed, within what the user approved; a blocker or human step is asked one at a time with buttons and holds only its own piece.
- Batches are ranked first: several unrelated items get one ranked order (what first, why, effort) with "Order is good" / "Change order" buttons, and work starts only after the user signs off the order.
- Checklist sweep: on `[web] [checklist] sweep`, which the node types at most once a day when the session is idle (`<state dir>/last-sweep`), `hub-checklist list` across all threads; items 2+ days old (marked `(4d)`) are checked against git, PRs, the thread and tasks, then ticked, removed, merged or reworded. UI- or hub-only pushes need no peer node:update.
- Goal check: verify the user's goal was met (the result, not just the steps), report it, and ask follow-ups with buttons if unmet or unclear; on long silent work, check in once it looks done or stalled.
- Subagents are read only: no sending, paying, deleting, committing or pushing.
- Subagents never message the user: they send their result to the main session, which formats it into one readable reply and posts it.
- Ask before any outward or irreversible action. Messages sent as the user are shown in full first.
- Never print secrets.
- Action items go to the task manager with a due date, no duplicates.
- Scheduled jobs report only new items and are silent otherwise.

## Provider choice

In **Settings → Assistants → Chat → Session → Provider**, choose **Claude Code**,
**OpenCode**, **Codex** or **GitHub Copilot**. The node lists installed CLIs; unavailable choices are disabled.
Switching stops the current turn and starts the chosen provider in the same working directory,
with the same hub tools and assistant rules. Claude remains the default. Sign into each CLI
on the host first (`codex login`, for example).

The app saves its selection and each provider's resume command in the gitignored
`assistant/provider-state.json`, which also survives launchd restarts. Claude resumes its
recorded session ID. Codex uses a dedicated `assistant/.codex` home and private runtime,
so resume cannot select your desktop or CLI conversations. It copies your initial config
and shares the existing login through an auth-file link. OpenCode resumes its latest session
in the working directory; avoid unrelated OpenCode sessions in that directory.
A session started through a shell (`zsh -ic 'exec <cli> ... "$0"' '<boot>'`, to load the
shell's rc files) is read through the wrapper and resumes in the same shell:
`zsh -ic 'exec "$0" "$@"' <cli> ... --resume <id> <prompt>`.
Chat history in the hub remains visible across providers; their private reasoning contexts
are separate. Codex starts with `workspace-write`, network access for hub tools, and approvals disabled; commands outside
its sandbox fail rather than waiting for a terminal approval.

For initial setup without the UI, set `AGENT_PROVIDER=codex` (or `opencode`) in
`assistant/assistant.env`. `AGENT_CMD` may override the default startup command. An app selection
in `provider-state.json` takes precedence; remove that file to return to the env default.
Keep `ASSISTANT_SESSION` and the node's `TMUX_TARGET` pointing to the same tmux session.

### Trimming the MCP tool list

Every connected MCP server adds its tool names to each request. To start the assistant with
only the servers it uses, put deny rules for the others in a local settings file (gitignored),
for example `assistant/assistant-settings.local.json`:

```json
{"permissions": {"deny": ["mcp__plugin_small-business_*", "mcp__claude_ai_Notion"]}}
```

and add `--settings $ASSISTANT_DIR/assistant-settings.local.json` to `AGENT_CMD` in
`assistant/assistant.env`. Denied tools are removed from the session and from its subagents;
account connectors you still need keep working. Restarts from the app reuse the pane's own
command line, and `provider-state.json` overrides `AGENT_CMD`, so add the same flag to its
`commands.claude` and `command` entries too. It applies once the pane is started again from that
command (the tmux session is recreated by `assistant-session`). Rollback: drop the flag from
both places and start the session again.
`CODEX_BIN` / `OPENCODE_BIN` / `COPILOT_BIN` can override binary discovery in the node environment.

Codex supports hub messages, files, scheduled prompts, interrupt, manual compact and restart.
Claude-specific account failover, plan usage, transcript/subagent inspection,
effort commands and early automatic compaction are not applied to other providers.
Codex controls its own automatic compaction and reads its own model/MCP configuration.
See the [official Codex CLI reference](https://learn.chatgpt.com/docs/developer-commands?surface=cli).

### Codex models and effort

**Settings → Assistants → (Codex host) → Effort** has separate Codex model selectors
for the main assistant and subagents. Defaults: GPT-6 Luna / low for the coordinator,
GPT-6.1 Sol / xhigh for delegated work. GPT-6 Astra is also selectable.
Model choice and reasoning effort are independent. Saving resumes the Codex conversation
with the new settings and stops the current turn. Changes survive provider switches and
restarts and apply only to the hub's isolated Codex runtime. Claude/OpenCode model choices
are unaffected. Explicit subagent model overrides or custom agent definitions can override
Codex's configured defaults; the coordinator is instructed to use those defaults.

### GitHub Copilot

Install the CLI on the host (`npm i -g @github/copilot`) and sign in once (`copilot login`; an
existing `gh` login also works). The hub's Copilot runs with its own home,
`assistant/.copilot` (gitignored): on first use it copies `config.json` (the signed-in users; the
token stays in the keychain), `mcp-config.json` and `settings.json` from `~/.copilot`, never the
sessions, so resume cannot pick your own Copilot chats. To sign in for the hub only:
`COPILOT_HOME=assistant/.copilot copilot login`. A `COPILOT_GITHUB_TOKEN`, `GH_TOKEN` or
`GITHUB_TOKEN` in the session env wins over the stored login.

Launch: `env COPILOT_HOME=<assistant>/.copilot COPILOT_ALLOW_ALL=true copilot --model <main>
--reasoning-effort <main level> --yolo --no-ask-user --no-auto-update -i "<boot>"`.
`COPILOT_ALLOW_ALL=true` trusts the working directory, so no folder-trust dialog blocks the
start; `--yolo` allows all tools, paths and URLs; `--no-ask-user` keeps it from waiting on a
question in the terminal. Restart and provider switches resume with `--resume=<id>`: the id is
the session whose `session-state/<id>/inuse.<pid>.lock` the running process holds, else the
newest one. The transcript is `session-state/<id>/events.jsonl`; the node reads the busy,
compacting or idle state and the model and effort in use from it.

Models and effort (**Settings → Assistants → (Copilot host) → Effort**): a Copilot model picker
per row, with the 31 model ids the Copilot CLI `/model` picker lists (the same ids as the
hub's list in `services/node/node/copilot.py`), plus the effort levels. Defaults: Sonnet 5.5 / low for the
main session, Opus 5.5 / xhigh for subagents. The main model and level are launch flags, so a
change there resumes the conversation with the new flags (the current turn stops). The
subagent model and level go to `assistant/.copilot/settings.json` as
`subagents.agents.general-purpose` (`model`, `effortLevel`), which the `task` tool reads at each
spawn, and to the assistant as `[web] [model] agents <id>` / `[web] [effort] agents <level>`; no
restart.

Copilot supports hub messages, files, scheduled prompts, interrupt, manual compact
(`/compact`), restart and the model pickers. Typed messages are not confirmed against the
transcript (typed once, as on Codex). Account failover, plan usage, subagent chips,
connector switches and early automatic compaction are not applied. Hooks and MCP
servers are Copilot's own (`assistant/.copilot/mcp-config.json`, `hooks/`).
See the [Copilot CLI reference](https://docs.github.com/copilot/how-tos/copilot-cli).

### Assistant rules on OpenCode and Copilot

`rules.md` is written for Claude Code. These replace its subagent steps on the other CLIs.

OpenCode: the task tool blocks the main turn, so never use it in the main session. Step (2) of
Stay responsive is `hub-work "<3-5 word title>" --reply-to <id> - <<'EOF'`, the full
self-contained prompt (ids, paths, what to return, any outward action the user approved), then
`EOF`. It prints `j<id>` at once and the node runs the job in the background with its own effort;
leave out the progress-update line (the job chips show progress). `[work j<id> done] [re #w<id>]
<summary> (full: <path>)` (or `failed`) = a job ended: one Bash call with `hub-notify` to the
original id plus `hub-status`; read the full file first when the summary is not enough.
`[web] stop agent j<id>` = `hub-work stop j<id>`; `hub-work list` shows the jobs.

GitHub Copilot: the Agent tool is `task`: step (2) is `task` with `agent_type: "general-purpose"`,
`mode: "background"` and the full prompt; it returns an agent id at once. `read_agent <id>` reads
its output so far, `write_agent <id>` sends it a message (`[web] tell agent <id>: ...`),
`list_agents` lists them; `[web] stop agent <id>` = `write_agent <id>` telling it to stop now and
return what it has. Copilot subagents cannot message the main session, so their prompt says: "At
least every minute, end your latest output with one line `progress: <what you did, what's
next>`" and "end with your final result" instead of SendMessage. When a message arrives while
subagents run, `read_agent` each (within the 2 calls) and refresh `hub-status` from their last
progress line. The node sets both effort levels and models: `task` has no `effort` parameter, so
leave it out. After `[web] [model] agents <id>` (a Copilot id such as `claude-opus-5.5`) pass
`model: "<id>"` on every `task` spawn; with `auto` leave it out. A scheduled job's `[model]`
alias maps to haiku `claude-haiku-5.5`, sonnet `claude-sonnet-5.5`, opus `claude-opus-5.5`,
fable `claude-fable-5.1`; ignore `[effort]`. On Codex ignore both job tags.

## Thread backfill (one-off)

When the user asks to sort the chat history into threads:

1. Reply "on it" and start one background subagent at the agents effort. It only reads:
   `hub-thread unsorted --limit 300`, then the next page with `--after w<last id>` while it prints
   a "more" line (at most ~4 pages). It groups messages into topics following the
   `(reply to w<id>)` chains, puts each scheduled job's messages in its fixed thread (reuse the
   titles in `hub-thread list`), and leaves one-offs and chit-chat in the Inbox. It writes the
   plan to `<state dir>/threads-plan.json` as `[{"title": "<2-5 words>", "ids": ["w12", "w13"]}]`
   and returns one line per thread (title, message count, date range).
2. Send that summary with buttons `"✅ Apply|❌ Cancel"`. Nothing moves before the user taps Apply.
3. On ✅ Apply: `hub-thread apply <state dir>/threads-plan.json` and reply with the counts. On
   ❌ Cancel: delete the plan file and say so.

`hub-thread unsorted` lists only the messages in the Inbox, so a second backfill only touches what
is left.
