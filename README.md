# Charlie Buckets

A local Markdown ticket vault shared by humans and CLI agents. Python 3.10+ and Git
are the only dependencies. Runs on macOS and Linux; uses POSIX file locks.

## Install

```sh
git clone https://github.com/tjspinks/charlie-buckets.git
cd charlie-buckets
python3 install.py --configure-agents
~/.local/bin/tickets --help
```

Omit `--configure-agents` if you want to add agent instructions yourself. Put
`~/.local/bin` on your PATH or use the absolute command path.

Charlie Buckets was previously called Agent Tickets. The command, environment
variables, record IDs, and installation paths retain their original names so
existing installations can keep using the same vault. This release does not
migrate or rename live data.

## Installed layout

- CLI: `~/.local/bin/tickets`
- Program, docs, and tests: `~/.local/share/agent-tickets-cli/`
- Shared vault: `~/.local/share/agent-tickets/`
- Tickets: `tickets/AT-0001.md`, etc.
- Session assignments: `sessions/S-<unique-id>.md`
- Local Git history: vault `.git/`

Run `python3 install.py --configure-agents` to install. It appends a marked instruction
block to `~/.codex/AGENTS.md`, `~/.claude/CLAUDE.md`, and `~/.gemini/GEMINI.md`, preserving
existing content and backing up changed files in the installed program's `backups/`.
Without `--configure-agents`, it installs the CLI and vault only. The installer refuses
to overwrite an unrelated `tickets` executable or program directory.

Use the absolute command path if `~/.local/bin` is not on your PATH. Restart existing
agent sessions to pick up changed instruction files. Agents need filesystem permission
to write the shared vault and run Git; their own sandboxes may require approval.

## First real ticket

Register a session for the assignment the human has actually authorized:

```sh
tickets --actor human session-start --agent claude --project my-app \
  --note 'Implement the approved reconnect fix'
export TICKETS_SESSION=S_RETURNED_ID

tickets create --project my-app --title 'Fix reconnect handling' \
  --objective 'Restore connection after a brief network interruption' \
  --criteria 'Reconnect test passes without duplicate messages' \
  --context 'See reconnect code and failing test in the repository' \
  --next 'Inspect the failing test and identify the cause' \
  --repo /absolute/path/my-app --worktree /absolute/path/my-app-fix \
  --scope src/reconnect --reviewer human

tickets ready AT-0001 --note 'Covered by the human assignment'
tickets claim AT-0001
tickets checkpoint AT-0001 --note 'Cause found; test added; implementation remains'
tickets handoff AT-0001 --to codex \
  --note 'Failing test in tests/reconnect; guard required in src/reconnect; no background commands'
```

Codex registers its own authorized session, reads `tickets show AT-0001`, claims it,
and finishes with evidence:

```sh
tickets complete AT-0001 --evidence 'Reconnect regression test passes; commit <actual-id>' \
  --note 'Implementation complete; awaiting human review'
tickets --actor human review AT-0001 --decision accept --note 'Verified the behavior'
```

The review command records a real human decision. Agents must not manufacture it.
If no reviewer is configured, completion directly marks the ticket done.

## Common operations

Global options (`--vault`, `--session`, `--actor`, `--json`, `--stale-after`) come
**before** the subcommand. `TICKETS_SESSION` and `TICKETS_VAULT` provide defaults.

| Need | Command |
|---|---|
| Eligible authorized work | `tickets list --eligible` |
| Project queue | `tickets list --project my-app` |
| Human attention | `tickets needs-me` |
| Read full context | `tickets show AT-0001` |
| Ask a human | `tickets block AT-0001 --on human --note 'Concrete question'` |
| Record human answer | `tickets --actor human unblock AT-0001 --note 'Actual answer'` |
| Keep session alive | `tickets heartbeat` |
| Acknowledge changed requirements | `tickets acknowledge AT-0001 --note 'Read and understood changes'` |
| Recover stale claim | `tickets takeover AT-0001 --note 'Verified previous session exited; resuming checkpoint'` |
| Request stop | `tickets --actor human cancel AT-0001 --note 'Reason'` |
| Owner confirms stop | `tickets stop-ack AT-0001 --note 'Stopped; partial diff retained; no running operations'` |
| Human verifies absent owner's stop | `tickets --actor human stop-confirm AT-0001 --note 'Verified process exited; partial changes at ...'` |
| Reopen | `tickets --actor human reopen AT-0001 --note 'New reason and next action'` |
| Reroute unclaimed work | `tickets route AT-0001 --to gemini --note 'Needs independent analysis'` |
| Return to pool | `tickets route AT-0001 --to pool --note 'Any eligible agent can take this'` |
| Change priority | `tickets priority AT-0001 --value high --note 'Reason'` |
| Reconcile human edits | `tickets reconcile` |
| Check records | `tickets validate` |
| Machine output | `tickets --json list --eligible` |

Exit codes: 0 success, 1 workflow or filesystem error, 2 invalid command arguments.
JSON mode emits results to stdout and errors to stderr. No command waits for a task
or launches an agent. Agents poll at work boundaries, not continuously.

## Markdown and coordination guarantees

The [shared protocol](PROTOCOL.md) defines editable fields, authorization, ownership,
handoffs, reviews, recovery, and privacy. Frontmatter is a documented YAML subset:
one field per line, with JSON values. Markdown prose is human-editable. Use `###`
headings within sections. Unsupported YAML syntax fails validation.

The CLI serializes mutations with `flock` and writes records using atomic replacement.
Claims from concurrent CLI processes have one winner. A pending transaction journal
allows the next mutation to complete a write interrupted before its Git commit.
If an editor changes that same file before recovery, the CLI stops and preserves both
versions in the file and journal for manual repair. Never delete the journal blindly.

Git commits are local checkpoints, not remote backups. The log is auditable but not
cryptographically tamper-proof. All participants have the same filesystem privileges.
Editing `.git`, session authorization files, or the CLI can bypass workflow checks.
Direct editor writes cannot participate in the CLI lock: finish edits and reconcile
before asking an agent to mutate the same record. Simultaneous direct edits are not a
supported coordination mechanism.

A session is stale after 30 minutes without a heartbeat; override with `--stale-after`
(seconds) before the subcommand. Staleness is advisory. Takeover is explicit and does
not stop the former process. Cancellation likewise does not kill any process.

Coding overlap checks compare exact repository identifiers, worktrees, and scope
prefixes; wildcard scopes trigger conservative warnings. Use consistent absolute paths.
The system does not create worktrees or inspect actual edits, so it cannot guarantee
conflict-free code changes. Supply `--coordination-note` only after resolving the overlap.

Requirement edits invalidate acknowledgment. Read-only `show` and `list` reflect the
current files; mutations first reject unauthorized coordination edits and reconcile
valid prose/metadata edits. `validate` checks structure, references, dependencies, and
secrets; `reconcile` additionally checks changes against Git history. A dirty validation
result means there are changes still to reconcile.

## Agent setup

The `agents/` snippets carry the same shared protocol for Claude, Codex, and Gemini.
They are plain instructions, not provider-specific hooks. Existing sessions may need
to reload their instructions. This release tests the common CLI contract, not live
provider launches. MCP is not required.

For other agents, point their instructions to the installed `PROTOCOL.md`, give them
the absolute CLI/vault locations, and require distinct session identities.

## Optional T3 Code adapter

Keep ticket state here. A future adapter can pass the ticket ID/path and protocol to a
T3 thread, then store its returned thread ID as an external reference. Thread completion
alone must not mark a ticket done: evidence, acknowledgment, and review still apply.
No T3 integration or dispatch is installed in this release.

## Verification and maintenance

```sh
python3 -m unittest discover -s tests -v
```

Tests use temporary isolated vaults. They cover concurrent subprocess claims, handoff
context, stale recovery, human blockers, human/agent reviews, scope, dependencies,
requirement edits, cancellation, interrupted writes, overlap, secrets, and Git history.

Re-run the installer after editing this source. The shared vault is preserved.
To disable an agent's integration, remove only its marked `agent-tickets` block.
To uninstall the CLI, remove the installed program directory and the marked `tickets`
wrapper. Keep or back up the vault separately; uninstalling code need not delete tickets.

## Release scope and license

This repository contains the standalone CLI, installer, shared protocol, generic
agent snippets, and synthetic tests. It contains no live vault, ticket records,
session records, logs, configuration backups, or dashboard. It uses Python's
standard library and the separately installed Git executable; no third-party
code or media is bundled.

Released under the [MIT License](LICENSE).
