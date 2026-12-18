#!/usr/bin/env python3
"""Charlie Buckets: local Markdown agent coordination. Python 3.10+, macOS/Linux."""
import argparse
import contextlib
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

STATES = {'proposed', 'ready', 'in_progress', 'blocked', 'review', 'done', 'cancelled'}
PRIORITIES = {'urgent': 0, 'high': 1, 'normal': 2, 'low': 3}
SECTIONS = ['Objective', 'Completion criteria', 'Context and constraints',
            'Working location and scope', 'Checkpoint / next action', 'Evidence', 'History']
TERMINAL = {'done', 'cancelled'}
ID = re.compile(r'AT-\d{4,}')
SID = re.compile(r'S-[a-f0-9]{12}')
SECRETS = re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|'
                     r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|'
                     r'\bgh[pousr]_[A-Za-z0-9]{30,}\b|'
                     r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b')

class Error(Exception):
    pass

def fail(message):
    raise Error(message)

def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='microseconds')

def age(stamp):
    try:
        value = dt.datetime.fromisoformat(stamp)
        if value.tzinfo is None:
            fail('Timestamps must include a timezone.')
        return (dt.datetime.now(dt.timezone.utc) - value).total_seconds()
    except (TypeError, ValueError):
        fail('Invalid timestamp.')

def required(value, label):
    if not isinstance(value, str) or not value.strip():
        fail(f'{label} must be nonempty.')
    return value

def read_md(text):
    lines = text.splitlines()
    if not lines or lines[0] != '---':
        fail('Markdown must start with --- frontmatter.')
    try:
        end = lines.index('---', 1)
    except ValueError:
        fail('Unterminated frontmatter.')
    meta = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        key, sep, value = line.partition(':')
        if not sep or not re.fullmatch(r'[a-z_]+', key) or key in meta:
            fail(f'Invalid or duplicate frontmatter field: {key}')
        value = value.strip()
        try:
            meta[key] = json.loads(value)
        except json.JSONDecodeError:
            if not value or value[0] in '[{"\'':
                fail(f'Use JSON-compatible values for frontmatter field {key}.')
            meta[key] = value
    sections = {}
    current = None
    for line in lines[end + 1:]:
        if line.startswith('## '):
            current = line[3:]
            if current in sections:
                fail(f'Duplicate section: {current}')
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
        elif line.strip():
            fail('Body content must belong to a ## section.')
    return meta, {key: '\n'.join(value).strip() for key, value in sections.items()}

def render(meta, sections):
    front = '\n'.join(f'{key}: {json.dumps(value, ensure_ascii=False)}' for key, value in meta.items())
    body = '\n\n'.join(f'## {key}\n\n{value}' for key, value in sections.items())
    return f'---\n{front}\n---\n\n{body}\n'

def atomic(path, text):
    fd, temp = tempfile.mkstemp(prefix='.write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def event(meta, sections, actor, action, note=''):
    stamp = now()
    entry = f'- {stamp} | {actor} | {action}'
    if note:
        entry += ' | ' + ' '.join(note.splitlines())
    sections['History'] = (sections.get('History', '') + '\n' + entry).strip()
    meta['updated'] = stamp

def fingerprint(meta, sections):
    fields = ['title', 'project', 'parent', 'depends_on', 'reviewer', 'repo', 'worktree', 'scope']
    data = {key: meta.get(key) for key in fields}
    data['sections'] = {key: sections.get(key) for key in SECTIONS[:4]}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

class Vault:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()

    def git(self, *args, check=True):
        result = subprocess.run(['git', '-C', str(self.path), *args], text=True, capture_output=True)
        if check and result.returncode:
            fail(f'Git failed: {result.stderr.strip()}')
        return result

    @contextlib.contextmanager
    def locked(self):
        if not (self.path / '.git').is_dir():
            fail('Vault is not initialized. Run tickets init.')
        with (self.path / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def file(self, ident):
        pattern, directory = (SID, 'sessions') if ident.startswith('S-') else (ID, 'tickets')
        if not pattern.fullmatch(ident):
            fail(f'Invalid identifier: {ident}')
        path = self.path / directory / (ident + '.md')
        if path.is_symlink():
            fail('Symlinked records are not supported.')
        return path

    def read(self, ident):
        path = self.file(ident)
        if not path.exists():
            fail(f'Unknown record: {ident}')
        return read_md(path.read_text())

    def all(self):
        result = {}
        for path in sorted((self.path / 'tickets').glob('*.md')):
            result[path.stem] = self.read(path.stem)
        return result

    def head(self, ident):
        result = self.git('show', f'HEAD:{self.file(ident).relative_to(self.path)}', check=False)
        return read_md(result.stdout) if result.returncode == 0 else None

    def validate(self, records=None):
        records = self.all() if records is None else records
        for ident, (meta, sections) in records.items():
            if meta.get('id') != ident:
                fail(f'{ident}: id must match filename.')
            for field in ['title', 'project', 'created', 'updated']:
                required(meta.get(field), f'{ident}: {field}')
            age(meta['created']); age(meta['updated'])
            if meta.get('status') not in STATES or meta.get('priority') not in PRIORITIES:
                fail(f'{ident}: invalid status or priority.')
            if any(section not in sections for section in SECTIONS):
                fail(f'{ident}: missing required Markdown section.')
            if not isinstance(meta.get('depends_on'), list) or not isinstance(meta.get('scope'), list):
                fail(f'{ident}: depends_on and scope must be arrays.')
            if any(not isinstance(x, str) for x in meta['depends_on'] + meta['scope']):
                fail(f'{ident}: dependencies and scope must contain strings.')
            for field in ['recipient', 'reviewer', 'repo', 'worktree', 'parent', 'ack', 'last_executor', 'approved_by']:
                if meta.get(field) is not None:
                    required(meta[field], f'{ident}: {field}')
            for ref in meta['depends_on'] + ([meta['parent']] if meta.get('parent') else []):
                if ref not in records or ref == ident:
                    fail(f'{ident}: invalid reference {ref}.')
            owner = meta.get('owner')
            if owner is not None and (not isinstance(owner, str) or not SID.fullmatch(owner) or not self.file(owner).exists()):
                fail(f'{ident}: invalid owner.')
            if (meta['status'] in {'in_progress', 'review'}) and not owner:
                fail(f'{ident}: active/review ticket must have an owner.')
            if meta['status'] in {'proposed', 'ready', 'done', 'cancelled'} and owner:
                fail(f'{ident}: this status cannot have an owner.')
            if not isinstance(meta.get('stop_requested'), bool):
                fail(f'{ident}: stop_requested must be boolean.')
            if meta['stop_requested'] and not owner:
                fail(f'{ident}: stop request requires an owner.')
            if meta['status'] not in {'proposed', 'cancelled'}:
                for section in ['Objective', 'Completion criteria', 'Context and constraints', 'Checkpoint / next action']:
                    required(sections.get(section), f'{ident}: {section}')
            if meta['status'] == 'blocked':
                required(meta.get('blocker'), f'{ident}: blocker')
                required(meta.get('blocked_on'), f'{ident}: blocked_on')
            if meta['status'] in {'review', 'done'}:
                required(sections.get('Evidence'), f'{ident}: Evidence')
            if SECRETS.search(render(meta, sections)):
                fail(f'{ident}: potential secret detected; redact before checkpointing.')
        for edge in ['depends_on', 'parent']:
            visited, active = set(), set()
            def visit(ident):
                if ident in active:
                    fail(f'Cycle detected in {edge} at {ident}.')
                if ident in visited:
                    return
                active.add(ident)
                value = records[ident][0].get(edge)
                for ref in (value if isinstance(value, list) else [value] if value else []):
                    visit(ref)
                active.remove(ident)
                visited.add(ident)
            for ident in records:
                visit(ident)
        for path in (self.path / 'sessions').glob('*.md'):
            meta, sections = self.read(path.stem)
            if meta.get('id') != path.stem:
                fail('Session ID must match filename.')
            for key in ['agent', 'project', 'created', 'heartbeat']:
                required(meta.get(key), f'{path.stem}: {key}')
            age(meta['heartbeat'])
            if meta.get('root') and meta['root'] not in records:
                fail(f'{path.stem}: invalid scope root.')
            if SECRETS.search(render(meta, sections)):
                fail(f'{path.stem}: potential secret detected.')
        return records

    def reconcile(self):
        self.recover()
        records = self.validate()
        tracked = self.git('ls-tree', '-r', '--name-only', 'HEAD', check=False).stdout.splitlines()
        for name in tracked:
            if name.startswith(('tickets/', 'sessions/')) and not (self.path / name).exists():
                fail(f'Record deleted: {name}. Restore it; use cancel instead.')
        controlled = ['status', 'owner', 'recipient', 'stop_requested', 'blocker', 'blocked_on',
                      'ack', 'last_executor', 'created', 'id', 'approved_by']
        for ident, (meta, sections) in records.items():
            old = self.head(ident)
            if not old:
                fail(f'{ident}: create new tickets with the CLI.')
            om, os_ = old
            if sections['History'] != os_['History']:
                fail(f'{ident}: History is append-only through the CLI; restore manual changes.')
            if any(meta.get(k) != om.get(k) for k in controlled):
                fail(f'{ident}: coordination fields changed manually; restore them and use the CLI.')
        for path in (self.path / 'sessions').glob('*.md'):
            old = self.head(path.stem)
            if old != self.read(path.stem):
                fail(f'{path.stem}: change session authorization through the CLI.')
        changed = []
        for ident, (meta, sections) in records.items():
            if (meta, sections) != self.head(ident):
                event(meta, sections, 'human', 'manual edit reconciled')
                atomic(self.file(ident), render(meta, sections))
                changed.append(ident)
        if changed:
            self.commit('Reconcile human edits: ' + ', '.join(changed))
        else:
            self.commit('Recover validated pending checkpoint')

    def commit(self, message):
        self.git('add', '--', 'tickets', 'sessions', 'PROTOCOL.md', '.gitignore')
        if self.git('diff', '--cached', '--quiet', check=False).returncode:
            self.git('-c', 'user.name=Charlie Buckets', '-c', 'user.email=tickets@localhost',
                     '-c', 'core.hooksPath=/dev/null', 'commit', '-m', message)

    def save(self, meta, sections, actor, action, note=''):
        event(meta, sections, actor, action, note)
        if meta['id'].startswith('AT-'):
            records = self.all()
            records[meta['id']] = (meta, sections)
            self.validate(records)
        if SECRETS.search(render(meta, sections)):
            fail('Potential secret detected; redact before checkpointing.')
        path = self.file(meta['id'])
        before = path.read_text() if path.exists() else None
        after = render(meta, sections)
        journal = self.path / '.pending.json'
        atomic(journal, json.dumps({'id': meta['id'], 'before': before, 'after': after}))
        atomic(path, after)
        self.commit(f"{meta['id']}: {action}")
        journal.unlink()

    def recover(self):
        journal = self.path / '.pending.json'
        if not journal.exists():
            return
        try:
            pending = json.loads(journal.read_text())
            path = self.file(pending['id'])
            current = path.read_text() if path.exists() else None
            before, after = pending['before'], pending['after']
        except (ValueError, KeyError, TypeError):
            fail('Invalid pending transaction journal; inspect .pending.json before proceeding.')
        if current == before:
            journal.unlink()
            return
        if current != after:
            fail('Pending transaction conflicts with a subsequent edit. Preserve both versions and repair .pending.json.')
        self.validate()
        if SECRETS.search(after):
            fail('Potential secret in pending transaction; repair before recovery.')
        self.commit('Recover interrupted transaction: ' + pending['id'])
        journal.unlink()

    def session(self, ident):
        if not ident or not SID.fullmatch(ident):
            fail('Provide --session S-... or set TICKETS_SESSION.')
        return self.read(ident)[0]

    def scoped(self, session, meta):
        if session['project'] != meta['project']:
            return False
        root = session.get('root')
        current = meta
        while root:
            if current['id'] == root:
                return True
            if not current.get('parent'):
                return False
            current = self.read(current['parent'])[0]
        return True

    def actor(self, args, meta=None, own=False):
        if args.actor == 'human':
            if own:
                fail('Execution changes require the owning session, not --actor human.')
            return 'human'
        session = self.session(args.session)
        if meta and not self.scoped(session, meta):
            fail('Ticket is outside this session’s authorized scope.')
        if own and meta.get('owner') != session['id']:
            fail('Only the owning session may perform this action.')
        return session['id']

    def heartbeat(self, ident):
        meta, sections = self.read(ident)
        meta['heartbeat'] = now()
        self.save(meta, sections, ident, 'heartbeat')

    def stale(self, meta, seconds):
        return bool(meta.get('owner') and age(self.session(meta['owner'])['heartbeat']) > seconds)

    def dependencies_done(self, meta):
        waiting = [x for x in meta['depends_on'] if self.read(x)[0]['status'] != 'done']
        if waiting:
            fail('Unfinished dependencies: ' + ', '.join(waiting))

    def check_ack(self, meta, sections):
        if meta.get('ack') != fingerprint(meta, sections):
            fail('Ticket requirements changed. Read the ticket and run acknowledge --note ... first.')
        if meta.get('stop_requested'):
            fail('Stop requested. Record remaining work with stop-ack.')


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vault', default=os.environ.get('TICKETS_VAULT', '~/.local/share/agent-tickets'))
    p.add_argument('--session', default=os.environ.get('TICKETS_SESSION'))
    p.add_argument('--actor', choices=['agent', 'human'], default='agent')
    p.add_argument('--json', action='store_true', help='machine-readable output')
    p.add_argument('--stale-after', type=int, default=1800, help='heartbeat age in seconds (default: 1800)')
    subs = p.add_subparsers(dest='command', required=True)
    subs.add_parser('init')
    subs.add_parser('validate')
    subs.add_parser('reconcile')
    subs.add_parser('needs-me')
    subs.add_parser('heartbeat')
    s = subs.add_parser('session-start')
    s.add_argument('--agent', required=True)
    s.add_argument('--project', required=True)
    s.add_argument('--root', help='restrict authorization to this ticket and its descendants')
    s.add_argument('--note', required=True, help='record the human-authorized assignment')
    s = subs.add_parser('list')
    s.add_argument('--project')
    s.add_argument('--status', choices=sorted(STATES))
    s.add_argument('--eligible', action='store_true')
    s = subs.add_parser('create')
    for name in ['title', 'project', 'objective']:
        s.add_argument('--' + name, required=True)
    for name in ['criteria', 'context', 'next', 'repo', 'worktree', 'recipient', 'reviewer', 'parent']:
        s.add_argument('--' + name)
    s.add_argument('--scope', action='append', default=[])
    s.add_argument('--depends-on', action='append', default=[])
    s.add_argument('--priority', choices=list(PRIORITIES), default='normal')
    for name in ['show', 'ready', 'claim', 'takeover', 'checkpoint', 'acknowledge', 'handoff',
                 'block', 'unblock', 'complete', 'review', 'cancel', 'stop-ack', 'stop-confirm', 'reopen', 'priority', 'route']:
        s = subs.add_parser(name)
        s.add_argument('id')
        if name not in ['show', 'claim']:
            s.add_argument('--note', required=True)
        if name in ['handoff', 'route']:
            s.add_argument('--to', required=True, help='agent name, session ID, or pool')
        if name in ['claim', 'takeover']:
            s.add_argument('--coordination-note', help='acknowledge overlap with concurrent coding work')
        if name == 'block':
            s.add_argument('--on', required=True, help='human, agent name, session ID, or dependency')
        if name == 'complete':
            s.add_argument('--evidence', required=True)
        if name == 'review':
            s.add_argument('--decision', choices=['accept', 'changes'], required=True)
        if name == 'priority':
            s.add_argument('--value', choices=list(PRIORITIES), required=True)
    return p


def execute(args, vault):
    command = args.command
    if args.stale_after < 1:
        fail('--stale-after must be positive.')
    if command == 'init':
        if vault.path.exists() and any(vault.path.iterdir()):
            fail('Init requires an empty directory; existing contents were preserved.')
        vault.path.mkdir(parents=True, exist_ok=True)
        vault.path.chmod(0o700)
        (vault.path / 'tickets').mkdir()
        (vault.path / 'sessions').mkdir()
        (vault.path / '.gitignore').write_text('.lock\n.pending.json\n.write-*\n.DS_Store\n')
        protocol = Path(__file__).resolve().with_name('PROTOCOL.md')
        (vault.path / 'PROTOCOL.md').write_text(protocol.read_text() if protocol.exists() else '# Charlie Buckets\nUse tickets --help.\n')
        vault.git('init', '-q')
        vault.commit('Initialize local Markdown ticket vault')
        return {'vault': str(vault.path), 'initialized': True}
    with vault.locked():
        if command in ['show', 'list', 'needs-me', 'validate']:
            records = vault.validate()
            if command == 'validate':
                return {'valid': True, 'tickets': len(records), 'git_status': vault.git('status', '--short').stdout.strip()}
            if command == 'show':
                meta, sections = vault.read(args.id)
                return {**meta, 'stale': vault.stale(meta, args.stale_after),
                        'acknowledgment_required': bool(meta.get('owner') and meta.get('ack') != fingerprint(meta, sections)),
                        'sections': sections, 'path': str(vault.file(args.id))}
            result = []
            session = vault.session(args.session) if getattr(args, 'eligible', False) else None
            for meta, sections in records.values():
                stale = vault.stale(meta, args.stale_after)
                if command == 'needs-me':
                    if not (stale or meta.get('stop_requested') or meta['status'] == 'proposed' or
                            (meta['status'] == 'blocked' and meta.get('blocked_on') == 'human') or
                            (meta['status'] == 'review' and meta.get('reviewer') == 'human')):
                        continue
                else:
                    if args.project and args.project != meta['project']:
                        continue
                    if args.status and args.status != meta['status']:
                        continue
                    if session and not (meta['status'] == 'ready' and vault.scoped(session, meta) and
                                        meta.get('recipient') in [None, session['agent'], session['id']] and
                                        all(records[x][0]['status'] == 'done' for x in meta['depends_on'])):
                        continue
                result.append({**meta, 'stale': stale, 'path': str(vault.file(meta['id']))})
            return sorted(result, key=lambda m: (PRIORITIES[m['priority']], m['created']))
        vault.reconcile()
        if command == 'reconcile':
            return {'reconciled': True}
        if command == 'session-start':
            if args.actor != 'human':
                fail('Session authorization requires --actor human and a recorded assignment.')
            required(args.agent, 'agent'); required(args.project, 'project'); required(args.note, 'note')
            if args.root and vault.read(args.root)[0]['project'] != args.project:
                fail('Scope root belongs to another project.')
            ident = 'S-' + uuid.uuid4().hex[:12]
            meta = dict(id=ident, agent=args.agent, project=args.project, root=args.root, created=now(), heartbeat=now())
            sections = {'Assignment': args.note, 'History': ''}
            vault.save(meta, sections, 'human', 'session authorized', args.note)
            return meta
        if command == 'heartbeat':
            session = vault.session(args.session)
            vault.heartbeat(session['id'])
            return {'session': session['id'], 'heartbeat': 'updated'}
        if command == 'create':
            stamp = now()
            ident = f"AT-{max([int(x[3:]) for x in vault.all()] or [0]) + 1:04d}"
            meta = dict(id=ident, title=args.title, project=args.project, status='proposed', priority=args.priority,
                        recipient=args.recipient, owner=None, parent=args.parent, depends_on=args.depends_on,
                        reviewer=args.reviewer, repo=args.repo, worktree=args.worktree, scope=args.scope,
                        created=stamp, updated=stamp, stop_requested=False, blocker=None, blocked_on=None,
                        ack=None, last_executor=None, approved_by=None)
            actor = vault.actor(args, meta)
            sections = dict(zip(SECTIONS, [args.objective, args.criteria or '', args.context or '',
                            f"Repository: {args.repo or 'n/a'}\nWorktree: {args.worktree or 'n/a'}\nScope: {', '.join(args.scope) or 'n/a'}",
                            args.next or '', '', '']))
            vault.save(meta, sections, actor, 'created as proposal')
            return meta
        meta, sections = vault.read(args.id)
        actor = vault.actor(args, meta)
        status = meta['status']
        note = getattr(args, 'note', '')
        if hasattr(args, 'note'):
            required(note, 'note')
        if command == 'ready':
            if status != 'proposed':
                fail('Only proposed tickets can be marked ready.')
            meta['status'] = 'ready'
        elif command in ['claim', 'takeover']:
            if args.actor == 'human':
                fail('Claim using an authorized agent session.')
            session = vault.session(actor)
            if command == 'claim' and status != 'ready':
                fail('Ticket is not ready or is already claimed.')
            if command == 'takeover' and (status not in ['in_progress', 'blocked'] or not vault.stale(meta, args.stale_after)):
                fail('Takeover requires a stale in-progress or blocked owner.')
            if meta['stop_requested']:
                fail('Resolve the outstanding stop request before taking over.')
            if command == 'claim' and meta.get('recipient') not in [None, session['agent'], actor]:
                fail('Ticket is reserved for another recipient; reroute explicitly.')
            vault.dependencies_done(meta)
            overlap = []
            for other, _ in vault.all().values():
                if other['id'] == meta['id'] or not other['owner'] or not meta['repo'] or other['repo'] != meta['repo']:
                    continue
                shared = not meta['scope'] or not other['scope'] or any(
                    x == y or x.startswith(y.rstrip('/') + '/') or y.startswith(x.rstrip('/') + '/') or
                    any(c in x + y for c in '*?[') for x in meta['scope'] for y in other['scope'])
                if shared or (meta['worktree'] and meta['worktree'] == other['worktree']):
                    overlap.append(other['id'])
            if overlap and not args.coordination_note:
                fail('Potential coding overlap: ' + ', '.join(overlap) + '. Coordinate, then supply --coordination-note.')
            note = (note + ' ' + (args.coordination_note or '')).strip()
            if command == 'takeover':
                note = f"Previous owner {meta['owner']}. {note}"
            meta.update(owner=actor, recipient=session['agent'], status='in_progress', last_executor=actor,
                        ack=fingerprint(meta, sections), blocker=None, blocked_on=None)
        elif command in ['checkpoint', 'acknowledge', 'handoff', 'block', 'complete', 'stop-ack']:
            vault.actor(args, meta, own=True)
            if status not in ['in_progress', 'blocked', 'review']:
                fail('Ticket is not active.')
            if command == 'stop-ack':
                if not meta['stop_requested']:
                    fail('No stop request is pending.')
                sections['Checkpoint / next action'] = note
                meta.update(status='cancelled', owner=None, stop_requested=False)
            elif command == 'acknowledge':
                if meta['stop_requested']:
                    fail('A stop request is pending; use stop-ack.')
                meta['ack'] = fingerprint(meta, sections)
            else:
                vault.check_ack(meta, sections)
                if command == 'checkpoint':
                    sections['Checkpoint / next action'] = note
                elif command == 'handoff':
                    if status != 'in_progress':
                        fail('Unblock or resolve review before handing off.')
                    sections['Checkpoint / next action'] = note
                    meta.update(status='ready', owner=None, recipient=None if args.to == 'pool' else required(args.to, 'recipient'), ack=None)
                elif command == 'block':
                    if status != 'in_progress':
                        fail('Only in-progress work can be blocked.')
                    meta.update(status='blocked', blocker=note, blocked_on=required(args.on, 'blocked_on'))
                elif command == 'complete':
                    if status != 'in_progress':
                        fail('Only in-progress work can be completed.')
                    vault.dependencies_done(meta)
                    sections['Evidence'] = required(args.evidence, 'evidence')
                    sections['Checkpoint / next action'] = note
                    meta['status'] = 'review' if meta['reviewer'] else 'done'
                    if meta['status'] == 'done':
                        meta['owner'] = None
        elif command == 'unblock':
            if status != 'blocked':
                fail('Ticket is not blocked.')
            session = vault.session(actor) if actor != 'human' else None
            if actor != 'human' and meta['blocked_on'] not in [actor, session['agent']]:
                fail('Only the named respondent or human may resolve this blocker.')
            meta.update(status='in_progress' if meta['owner'] else 'ready', blocker=None, blocked_on=None)
            sections['Checkpoint / next action'] += '\n\nBlocker resolved: ' + note
        elif command == 'review':
            if status != 'review':
                fail('Ticket is not awaiting review.')
            reviewer = meta['reviewer']
            session = vault.session(actor) if actor != 'human' else None
            if actor == meta['last_executor'] or not (reviewer == actor or (session and reviewer == session['agent'])):
                fail('Only the designated reviewer may review; executors cannot approve themselves.')
            vault.check_ack(meta, sections)
            if args.decision == 'accept':
                vault.dependencies_done(meta)
                meta.update(status='done', owner=None, approved_by=actor)
            else:
                meta['status'] = 'in_progress'
                sections['Checkpoint / next action'] = 'Review changes requested: ' + note
        elif command == 'cancel':
            if status in TERMINAL:
                fail('Ticket is already terminal.')
            if actor != 'human' and meta['owner'] not in [None, actor]:
                fail('Only the owner or human may cancel active work.')
            if meta['owner']:
                meta['stop_requested'] = True
            else:
                meta['status'] = 'cancelled'
        elif command == 'stop-confirm':
            if actor != 'human' or not meta['stop_requested']:
                fail('Human confirmation requires an outstanding stop request.')
            sections['Checkpoint / next action'] = note
            meta.update(status='cancelled', owner=None, stop_requested=False)
        elif command == 'reopen':
            if status not in TERMINAL:
                fail('Only terminal tickets can be reopened.')
            meta.update(status='proposed', owner=None, ack=None, approved_by=None, blocker=None, blocked_on=None)
            sections['Checkpoint / next action'] = note
        elif command == 'priority':
            meta['priority'] = args.value
        elif command == 'route':
            if status not in ['proposed', 'ready']:
                fail('Only unclaimed proposed/ready tickets can be rerouted.')
            meta['recipient'] = None if args.to == 'pool' else required(args.to, 'recipient')
        else:
            fail('Unknown command.')
        vault.save(meta, sections, actor, command, note)
        if actor != 'human':
            vault.heartbeat(actor)
        return meta


def main():
    args = parser().parse_args()
    try:
        result = execute(args, Vault(args.vault))
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        elif isinstance(result, list):
            for item in result:
                flags = (' STALE' if item['stale'] else '') + (' STOP REQUESTED' if item.get('stop_requested') else '')
                print(f"{item['id']}  {item['status']:<12} {item['priority']:<6} {item['project']}  {item['title']}{flags}")
            if not result:
                print('No matching tickets.')
        elif args.command == 'show':
            print(render({k: v for k, v in result.items() if k != 'sections'}, result['sections']))
        else:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0
    except (Error, OSError) as exc:
        if args.json:
            print(json.dumps({'error': str(exc)}), file=sys.stderr)
        else:
            print(f'Error: {exc}', file=sys.stderr)
        return 1

if __name__ == '__main__':
    sys.exit(main())
