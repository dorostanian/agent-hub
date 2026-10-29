# Personal rules (copy to rules.local.md, which is gitignored)

## Me
- User: <name>, <role>. Laptop: <hostname>.
- Web app: https://<hub-host>.<tailnet>.ts.net:8447
- State dir: <path for *-told.log files, e.g. ~/.local/state/assistant>

## People
- <alias>: <full name>, <relation>, <email>, <phone>

## Sources for scheduled jobs
- Mail: <CLI or connector, accounts>. E.g. `<mail-cli> search "newer_than:3d"` and `"in:sent newer_than:3d"`.
- Calendar: <tool, account>
- Tasks: <task manager>, with due date + reminder
- Chat: <workspace>, DMs + mentions
- Payment approvals: `<path/to/approvals-script>` (read only, JSON, may be slow). Told log: `<state dir>/payments-told.log`
- Messenger as the user: `<command> send <alias> "<text>"`, allowlisted aliases only

## Tools
- <tool>: <what it is for, how to call it, account>. Never send with it without asking.

## Ignore list
- <project or company>: never report its CI, PRs, tickets, mail or chat.

## Extra rules
- <e.g. chat messages to drafts until a bot token exists>
