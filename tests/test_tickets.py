import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'tickets.py'
spec = importlib.util.spec_from_file_location('tickets', CLI)
tickets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tickets)

class Workflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.vault = Path(self.temp.name) / 'vault'
        self.run_cli('init')
        self.claude = self.session('claude')
        self.codex = self.session('codex')
        self.gemini = self.session('gemini')

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *args, session=None, human=False, ok=True, stale=None):
        cmd = [sys.executable, str(CLI), '--vault', str(self.vault), '--json']
        if session:
            cmd += ['--session', session]
        if human:
            cmd += ['--actor', 'human']
        if stale:
            cmd += ['--stale-after', str(stale)]
        result = subprocess.run(cmd + list(args), text=True, capture_output=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        return result.stderr

    def session(self, agent, project='demo', root=None):
        args = ['session-start', '--agent', agent, '--project', project, '--note', 'Human authorized this project queue']
        if root:
            args += ['--root', root]
        return self.run_cli(*args, human=True)['id']

    def create(self, *extra, ready=True):
        ticket = self.run_cli('create', '--title', 'Repair thing', '--project', 'demo',
                              '--objective', 'Repair behavior', '--criteria', 'Example passes',
                              '--context', 'Reference: example.py', '--next', 'Inspect example.py',
                              *extra, session=self.claude)['id']
        if ready:
            self.run_cli('ready', ticket, '--note', 'Within authorized assignment', session=self.claude)
        return ticket

    def edit(self, ident, change):
        path = self.vault / 'tickets' / (ident + '.md')
        meta, sections = tickets.read_md(path.read_text())
        change(meta, sections)
        path.write_text(tickets.render(meta, sections))

    def claim(self, ident, session=None):
        return self.run_cli('claim', ident, session=session or self.codex)

    def test_handoff_without_copying_context(self):
        ident = self.create('--recipient', 'claude')
        self.claim(ident, self.claude)
        self.run_cli('handoff', ident, '--to', 'codex', '--note', 'Root cause in example.py:12; implement guard', session=self.claude)
        record = self.run_cli('show', ident)
        self.assertIn('implement guard', record['sections']['Checkpoint / next action'])
        self.claim(ident)
        done = self.run_cli('complete', ident, '--evidence', 'example test passes; commit abc123', '--note', 'Finished', session=self.codex)
        self.assertEqual(done['status'], 'done')
        history = self.run_cli('show', ident)['sections']['History']
        self.assertIn('handoff', history)
        self.assertIn(self.claude, history)
        self.assertIn(self.codex, history)

    def test_concurrent_claim_has_one_winner(self):
        ident = self.create()
        def claim(session):
            return subprocess.run([sys.executable, str(CLI), '--vault', str(self.vault), '--session', session,
                                   'claim', ident], capture_output=True).returncode
        with concurrent.futures.ThreadPoolExecutor() as pool:
            results = list(pool.map(claim, [self.codex, self.gemini]))
        self.assertEqual(sorted(results), [0, 1])

    def test_stale_recovery_keeps_checkpoint(self):
        ident = self.create()
        self.claim(ident)
        self.run_cli('checkpoint', ident, '--note', 'Guard added; tests remain; no background processes', session=self.codex)
        path = self.vault / 'sessions' / (self.codex + '.md')
        meta, sections = tickets.read_md(path.read_text())
        meta['heartbeat'] = '2000-01-01T00:00:00+00:00'
        path.write_text(tickets.render(meta, sections))
        # Test fixture: commit an old heartbeat to model a genuinely abandoned session.
        v = tickets.Vault(self.vault)
        v.commit('Fixture: historical heartbeat')
        self.assertTrue(self.run_cli('show', ident)['stale'])
        self.run_cli('takeover', ident, '--note', 'Verified previous process exited', session=self.gemini)
        record = self.run_cli('show', ident)
        self.assertEqual(record['owner'], self.gemini)
        self.assertIn('tests remain', record['sections']['Checkpoint / next action'])

    def test_human_block_and_review(self):
        ident = self.create('--reviewer', 'human')
        self.claim(ident)
        self.run_cli('block', ident, '--on', 'human', '--note', 'Should timeout be 30 seconds?', session=self.codex)
        self.assertEqual(len(self.run_cli('needs-me')), 1)
        self.run_cli('unblock', ident, '--note', 'Assume yes', session=self.codex, ok=False)
        self.run_cli('complete', ident, '--evidence', 'pass', '--note', 'done', session=self.codex, ok=False)
        self.run_cli('unblock', ident, '--note', 'Use 30 seconds', human=True)
        self.run_cli('complete', ident, '--evidence', 'Timeout test passes', '--note', 'Ready for review', session=self.codex)
        self.run_cli('review', ident, '--decision', 'accept', '--note', 'Self approval', session=self.codex, ok=False)
        done = self.run_cli('review', ident, '--decision', 'accept', '--note', 'Verified output', human=True)
        self.assertEqual(done['status'], 'done')

    def test_requirement_edit_requires_acknowledgment(self):
        ident = self.create()
        self.claim(ident)
        self.edit(ident, lambda m, s: s.update({'Completion criteria': 'New acceptance criterion'}))
        self.run_cli('complete', ident, '--evidence', 'pass', '--note', 'done', session=self.codex, ok=False)
        self.run_cli('acknowledge', ident, '--note', 'Read and implemented new criterion', session=self.codex)
        self.run_cli('complete', ident, '--evidence', 'New criterion verified', '--note', 'done', session=self.codex)

    def test_scope_and_recipient_enforced(self):
        ident = self.create('--recipient', 'gemini')
        self.run_cli('claim', ident, session=self.codex, ok=False)
        outsider = self.session('codex', project='elsewhere')
        self.run_cli('claim', ident, session=outsider, ok=False)
        root = self.create()
        bounded = self.session('codex', root=root)
        self.run_cli('claim', ident, session=bounded, ok=False)
        child = self.create('--parent', root)
        self.claim(child, bounded)

    def test_dependencies_cycles_and_cancelled_prerequisite(self):
        first = self.create()
        second = self.create('--depends-on', first)
        self.run_cli('claim', second, session=self.codex, ok=False)
        self.run_cli('cancel', first, '--note', 'No longer needed', human=True)
        self.run_cli('claim', second, session=self.codex, ok=False)
        self.edit(first, lambda m, s: m.update(depends_on=[second]))
        self.assertIn('Cycle', self.run_cli('validate', ok=False))

    def test_stop_request_requires_acknowledgment(self):
        ident = self.create()
        self.claim(ident)
        record = self.run_cli('cancel', ident, '--note', 'Stop this work', human=True)
        self.assertEqual(record['status'], 'in_progress')
        self.assertTrue(record['stop_requested'])
        self.run_cli('complete', ident, '--evidence', 'pass', '--note', 'done', session=self.codex, ok=False)
        record = self.run_cli('stop-ack', ident, '--note', 'Stopped; partial diff remains; no running commands', session=self.codex)
        self.assertEqual(record['status'], 'cancelled')
        self.run_cli('reopen', ident, '--note', 'Resume under original constraints', human=True)
        self.assertEqual(self.run_cli('show', ident)['status'], 'proposed')

    def test_manual_coordination_and_history_changes_rejected(self):
        ident = self.create()
        self.edit(ident, lambda m, s: m.update(status='cancelled'))
        self.assertIn('coordination fields', self.run_cli('reconcile', ok=False))
        self.assertEqual(self.run_cli('show', ident)['status'], 'cancelled')  # preserved, not erased

    def test_secret_rejected_before_write(self):
        self.run_cli('create', '--title', 'Secret', '--project', 'demo', '--objective',
                     '-----BEGIN PRIVATE KEY-----', session=self.codex, ok=False)
        self.assertEqual(self.run_cli('list'), [])

    def test_overlap_requires_recorded_coordination(self):
        first = self.create('--repo', '/repo', '--worktree', '/tree-a', '--scope', 'src')
        second = self.create('--repo', '/repo', '--worktree', '/tree-b', '--scope', 'src/file.py')
        self.claim(first)
        self.assertIn('overlap', self.run_cli('claim', second, session=self.gemini, ok=False))
        self.run_cli('claim', second, '--coordination-note', 'Agreed file ownership with Codex', session=self.gemini)

    def test_cli_mutations_leave_clean_git_history(self):
        self.create()
        self.assertEqual(self.run_cli('validate')['git_status'], '')
        log = subprocess.check_output(['git', '-C', str(self.vault), 'log', '--oneline'], text=True)
        self.assertIn('created as proposal', log)

    def test_human_can_confirm_stop_after_owner_disappears(self):
        ident = self.create()
        self.claim(ident)
        self.run_cli('cancel', ident, '--note', 'Stop requested', human=True)
        self.run_cli('stop-confirm', ident, '--note', 'Not my decision', session=self.gemini, ok=False)
        result = self.run_cli('stop-confirm', ident, '--note', 'Verified process exited; partial diff retained', human=True)
        self.assertEqual(result['status'], 'cancelled')

    def test_interrupted_write_recovers_before_next_mutation(self):
        ident = self.create()
        path = self.vault / 'tickets' / (ident + '.md')
        before = path.read_text()
        meta, sections = tickets.read_md(before)
        meta['priority'] = 'high'
        tickets.event(meta, sections, 'human', 'priority', 'Urgent follow-up')
        after = tickets.render(meta, sections)
        (self.vault / '.pending.json').write_text(json.dumps({'id': ident, 'before': before, 'after': after}))
        path.write_text(after)
        self.run_cli('reconcile')
        self.assertEqual(self.run_cli('show', ident)['priority'], 'high')
        self.assertFalse((self.vault / '.pending.json').exists())
        self.assertEqual(self.run_cli('validate')['git_status'], '')

    def test_agent_review_and_changes_requested(self):
        ident = self.create('--reviewer', 'gemini')
        self.claim(ident)
        self.run_cli('complete', ident, '--evidence', 'First pass', '--note', 'Please review', session=self.codex)
        self.run_cli('review', ident, '--decision', 'changes', '--note', 'Cover the empty input', session=self.gemini)
        self.assertEqual(self.run_cli('show', ident)['status'], 'in_progress')
        self.run_cli('complete', ident, '--evidence', 'Empty input verified', '--note', 'Ready', session=self.codex)
        done = self.run_cli('review', ident, '--decision', 'accept', '--note', 'Verified', session=self.gemini)
        self.assertEqual(done['approved_by'], self.gemini)

    def test_missing_readiness_context_blocks_ready(self):
        ident = self.run_cli('create', '--title', 'Incomplete', '--project', 'demo', '--objective', 'Something', session=self.codex)['id']
        self.run_cli('ready', ident, '--note', 'Not sufficient', session=self.codex, ok=False)
        self.assertEqual(self.run_cli('show', ident)['status'], 'proposed')

if __name__ == '__main__':
    unittest.main()
