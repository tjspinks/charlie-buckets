#!/usr/bin/env python3
"""Install the standalone CLI, initialize its vault, and optionally add agent instructions."""
import argparse
import datetime
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

START = '<!-- agent-tickets:start -->'
END = '<!-- agent-tickets:end -->'

def snippet(agent, cli, vault):
    return f'''{START}
## Charlie Buckets local tickets

For project work using local tickets, read `{vault / 'PROTOCOL.md'}`.
Use `{cli}` (shared vault: `{vault}`); agent label: `{agent}`.
At session start, check relevant project tickets and `needs-me`. Do not execute
backlog work unless the human's assignment authorizes it. Register a distinct
session with project/root scope matching that assignment and use its returned ID
via `TICKETS_SESSION`. Never reuse another session's identity or fabricate human
approval with `--actor human`. Use the CLI for claims, transitions, and handoffs.
Check for changes/stop requests and write checkpoints at work boundaries; leave
self-contained context for the next agent. See the shared protocol for commands.
{END}'''

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home(), help='installation home (also used by tests)')
    parser.add_argument('--configure-agents', action='store_true')
    args = parser.parse_args()
    home = args.home.expanduser().resolve()
    source = Path(__file__).resolve().parent
    program = home / '.local/share/agent-tickets-cli'
    vault = home / '.local/share/agent-tickets'
    cli = home / '.local/bin/tickets'
    marker = program / '.agent-tickets-install'
    if program.exists() and not marker.exists():
        parser.error(f'Refusing to overwrite unrecognized program directory: {program}')
    if cli.exists() and (cli.is_symlink() or '# agent-tickets managed wrapper' not in cli.read_text()):
        parser.error(f'Refusing to overwrite existing command: {cli}')
    if vault.exists() and any(vault.iterdir()) and not (vault / '.git').is_dir():
        parser.error(f'Refusing to initialize nonempty directory: {vault}')
    configs = [('codex', home / '.codex/AGENTS.md'), ('claude', home / '.claude/CLAUDE.md'),
               ('gemini', home / '.gemini/GEMINI.md')]
    if args.configure_agents:
        for _, config in configs:
            old = config.read_text() if config.exists() else ''
            if old.count(START) != old.count(END) or old.count(START) > 1:
                parser.error(f'Malformed existing managed block: {config}')
    program.mkdir(parents=True, exist_ok=True)
    marker.write_text('Charlie Buckets local installation\n')
    for name in ['tickets.py', 'PROTOCOL.md', 'README.md', 'install.py', 'LICENSE']:
        if source != program:
            shutil.copy2(source / name, program / name)
    for name in ['agents', 'tests']:
        if source != program:
            shutil.copytree(source / name, program / name, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__'))
    cli.parent.mkdir(parents=True, exist_ok=True)
    cli.write_text('#!/bin/sh\n# agent-tickets managed wrapper\nexec ' + shlex.quote(sys.executable) + ' ' +
                   shlex.quote(str(program / 'tickets.py')) + ' "$@"\n')
    cli.chmod(0o755)
    if not (vault / '.git').is_dir():
        subprocess.run([str(cli), '--vault', str(vault), 'init'], check=True)
    if args.configure_agents:
        backups = program / 'backups'
        backups.mkdir(mode=0o700, exist_ok=True)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        for agent, config in configs:
            old = config.read_text() if config.exists() else ''
            block = snippet(agent, cli, vault)
            if START in old:
                begin = old.index(START)
                end = old.index(END, begin) + len(END)
                updated = old[:begin] + block + old[end:]
            else:
                updated = old.rstrip() + ('\n\n' if old.strip() else '') + block + '\n'
            if updated != old:
                if config.exists():
                    backup = backups / f'{agent}-{stamp}.md'
                    backup.write_text(old)
                    backup.chmod(0o600)
                config.parent.mkdir(parents=True, exist_ok=True)
                config.write_text(updated)
            print(f'Agent instructions: {config}')
    print(f'CLI: {cli}\nVault: {vault}\nGuide: {program / "README.md"}')

if __name__ == '__main__':
    main()
