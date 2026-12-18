"""Exercise the installed command without accessing the user's home or live vault."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Installation(unittest.TestCase):
    def test_installed_entry_point_and_repeat_install(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            config = home / '.codex/AGENTS.md'
            config.parent.mkdir()
            original = '# Existing instructions\nPreserve this text.\n'
            config.write_text(original)
            command = [sys.executable, str(ROOT / 'install.py'), '--home', directory, '--configure-agents']
            subprocess.run(command, check=True, capture_output=True, text=True)
            cli = home / '.local/bin/tickets'
            vault = home / '.local/share/agent-tickets'

            def run(*args):
                result = subprocess.run([str(cli), '--vault', str(vault), '--json', *args],
                                        check=True, capture_output=True, text=True)
                return json.loads(result.stdout)

            session = run('--actor', 'human', 'session-start', '--agent', 'example',
                          '--project', 'demo', '--note', 'Synthetic installer test')['id']
            ticket = run('--session', session, 'create', '--project', 'demo', '--title', 'Synthetic task',
                         '--objective', 'Exercise installed CLI', '--criteria', 'Record can be completed',
                         '--context', 'Temporary test only', '--next', 'Run the test')['id']
            run('--session', session, 'ready', ticket, '--note', 'Within test scope')
            run('--session', session, 'claim', ticket)
            result = run('--session', session, 'complete', ticket, '--note', 'Finished', '--evidence', 'Installed wrapper executed')
            self.assertEqual(result['status'], 'done')
            before = (vault / 'tickets' / f'{ticket}.md').read_bytes()
            subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual((vault / 'tickets' / f'{ticket}.md').read_bytes(), before)
            self.assertEqual(run('validate')['git_status'], '')
            self.assertTrue(config.read_text().startswith(original.rstrip()))
            self.assertEqual(config.read_text().count('<!-- agent-tickets:start -->'), 1)
            backups = list((home / '.local/share/agent-tickets-cli/backups').glob('codex-*.md'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(), original)
            self.assertEqual((home / '.local/share/agent-tickets-cli/LICENSE').read_bytes(), (ROOT / 'LICENSE').read_bytes())

    def test_installer_refuses_unrelated_command(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            cli = home / '.local/bin/tickets'
            cli.parent.mkdir(parents=True)
            cli.write_text('unrelated program\n')
            result = subprocess.run([sys.executable, str(ROOT / 'install.py'), '--home', directory],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(cli.read_text(), 'unrelated program\n')
            self.assertFalse((home / '.local/share/agent-tickets').exists())


if __name__ == '__main__':
    unittest.main()
