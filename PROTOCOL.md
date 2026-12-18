# Charlie Buckets shared agent protocol

This vault coordinates work explicitly authorized by the human. A ticket, recipient,
priority, or ready status does not grant new authority. This is a workflow contract,
not a security sandbox: anyone with filesystem access can bypass it.

## Starting a session

Use `tickets --help`. Global options precede the command. The shared vault defaults
to `~/.local/share/agent-tickets`; override with `TICKETS_VAULT` or `--vault`.

Register a new session only after receiving a human assignment:

```sh
tickets --actor human session-start --agent codex --project my-project \
  --note 'Human requested implementation of the approved my-project backlog'
export TICKETS_SESSION=S-REPLACE_WITH_RETURNED_ID
tickets list --eligible
```

Use `--root AT-0001` to constrain a session to one ticket and its descendants.
Project scope without a root explicitly allows that project's ready queue. Agent
names are arbitrary stable labels (e.g. claude, codex, gemini). Session IDs distinguish
multiple instances. Never reuse another session's identity. Never impersonate the
human to answer a question or grant yourself broader authority. The `--actor human`
flag records who made a decision; it is not authentication.

## Every work cycle

1. Check eligible work at session start and after completing or handing off work.
2. Read the complete ticket and references, then claim it with the CLI. Proceed only
   if the claim succeeds. Honor recipient, scope, dependencies, and completion criteria.
3. For code work, record repository, worktree, and expected file/module scope. Prefer
   separate worktrees. Overlap checks are conservative hints, not protection against
   arbitrary filesystem edits. Coordinate before using `--coordination-note`.
4. Check the ticket at meaningful checkpoints and before consequential operations.
   Send `tickets heartbeat` periodically during long work (default stale threshold:
   30 minutes). Stale is a warning, not proof that a process stopped.
5. Use `checkpoint --note` for current findings, changes, running operations, and next
   action. Preserve important evidence and artifact paths; do not dump transcripts.
6. When requirements change, read them and use `acknowledge --note` before proceeding.
7. Use `block --on human --note 'Concrete question and choices'` when a human decision
   is required. Do not guess the answer. Only the named respondent or human unblocks it.
8. Use `handoff --to gemini --note 'Findings, changed files, uncertainties, next action'`
   for the same deliverable. The receiver must claim it. `--to pool` removes reservation.
9. Create linked proposed tickets for independently testable deliverables. New scope
   remains proposed until the human authorizes it. Agents may ready work already
   explicitly covered by their registered assignment; they cannot infer new permission.
10. Complete only with evidence matching completion criteria. Review, if required,
    must come from the named reviewer, never the executing session.

Read `tickets needs-me` to surface proposals, human blockers/reviews, stale owners,
and outstanding stop requests. It does not launch agents or notify another app.

## Recovery and cancellation

A missing heartbeat never releases ownership automatically. Before a `takeover`,
inspect the checkpoint, worktree, and running operations and coordinate with the old
session if possible. Supply a reason. Takeover retains the entire history.

Cancellation of owned work records a stop request. The owner checks and uses
`stop-ack --note` to describe partial changes and remaining operations before the
record becomes cancelled. A human can use `stop-confirm --note` only after independently
verifying execution has stopped when the original session is unavailable. Neither
command kills processes. Never imply that a status change stopped an external action.

## Markdown editing

Frontmatter uses one key per line and JSON-compatible values (a YAML subset): quoted
strings, null, booleans, numbers, and JSON arrays. Plain scalar strings also work.
Do not use multiline YAML, aliases, or inline YAML comments. Body content belongs
under `##` sections; use `###` for subsections. Unknown frontmatter fields and body
sections are retained. IDs and filenames are immutable.

Humans may edit title, project, parent, dependencies, reviewer, priority, repository,
worktree, scope, and prose sections except History. Use the CLI for state, owner,
recipient, blockers, stop requests, approval, acknowledgment, and session records.
Do not delete records; cancel them. Run `tickets reconcile` after editing. All CLI
mutations reconcile valid edits first. Invalid changes are preserved and reported,
not discarded. Use Git to inspect and manually repair them.

Objective, criteria, context, working location, title, project, parent, dependencies,
reviewer, repository, worktree, and scope changes invalidate the owner's acknowledgment.
Changes to checkpoints/evidence do not change requirements. Human edits made by an
editor concurrently with a CLI command cannot be locked by the CLI: finish editing
and reconcile before requesting mutations. All participating agents must use the CLI.

## History and privacy

Successful mutations are committed locally. Git history and ticket History preserve
claims, decisions, blockers, and evidence. Basic checks reject common token/private-key
patterns, but are not comprehensive secret detection. Keep credentials, environment
dumps, and sensitive raw logs outside the vault. Store redacted excerpts or references.
No remote backup, network service, automatic dispatch, or background watcher is enabled.
