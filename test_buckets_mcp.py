import asyncio
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import tickets


async def test_server(path, write):
    vault = tickets.Vault(path)

    def run(*args):
        return tickets.execute(tickets.parser().parse_args(list(args)), vault)

    run('init')
    sid = run('--actor', 'human', 'session-start', '--agent', 'test',
              '--project', 'demo', '--note', 'Disposable fixture')['id']
    for project in ('demo', 'other'):
        run('--actor', 'human', 'create', '--project', project, '--title', 'Example',
            '--objective', 'Exercise MCP', '--criteria', 'Test passes', '--context',
            'Temporary fixture', '--next', 'Run test', '--reviewer', 'human')
    run('--session', sid, 'ready', 'AT-0001', '--note', 'Test fixture')
    params = StdioServerParameters(command=sys.executable,
        args=[str(Path(__file__).with_name('buckets_mcp.py'))],
        env=dict(os.environ, TICKETS_SESSION=sid, TICKETS_VAULT=path,
                 CB_MCP_WRITE=str(int(write))))
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        names = {t.name for t in (await client.list_tools()).tools}
        assert ('claim' in names) == write
        assert 'AT-0001' in str((await client.call_tool('eligible')).content)
        for ticket in ['AT-0002', '--help', '../x']:
            assert (await client.call_tool('show', {'ticket': ticket})).isError
        args = {'ticket': 'AT-0001'}
        assert not (await client.call_tool('show', args)).isError
        if write:
            assert not (await client.call_tool('claim', args)).isError
            assert not (await client.call_tool('heartbeat')).isError
            args['note'] = 'Ran fixture'
            assert not (await client.call_tool('checkpoint', args)).isError
            args['evidence'] = 'MCP test passed'
            assert not (await client.call_tool('complete', args)).isError
            assert run('show', 'AT-0001')['status'] == 'review'


if __name__ == '__main__':
    for mode in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(test_server(tmp, mode))
