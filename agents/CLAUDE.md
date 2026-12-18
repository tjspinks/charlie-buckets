<!-- agent-tickets:start -->
## Charlie Buckets local tickets

For project work using local tickets, read `~/.local/share/agent-tickets/PROTOCOL.md`.
Use `~/.local/bin/tickets` (shared vault: `~/.local/share/agent-tickets`); agent label: `claude`.
At session start, check relevant project tickets and `needs-me`. Do not execute
backlog work unless the human's assignment authorizes it. Register a distinct
session with project/root scope matching that assignment and use its returned ID
via `TICKETS_SESSION`. Never reuse another session's identity or fabricate human
approval with `--actor human`. Use the CLI for claims, transitions, and handoffs.
Check for changes/stop requests and write checkpoints at work boundaries; leave
self-contained context for the next agent. See the shared protocol for commands.
<!-- agent-tickets:end -->
