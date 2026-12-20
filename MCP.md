# Charlie Buckets over MCP

Keep the vault and locks on one trusted Linux or Mac host. Use a separate
checkout of this revision on the Dell. The normal installer omits the adapter.
From the checkout, with Python 3.11 or newer and Git installed, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install mcp==1.29.0
.venv/bin/python test_buckets_mcp.py
```

The test launches real stdio clients against temporary vaults. For deployment,
use an existing human-authorized session. Put a private executable wrapper
outside the checkout under the service account, with absolute paths.

```sh
#!/bin/sh
set -eu
export TICKETS_VAULT=/absolute/path/to/vault
export TICKETS_SESSION=S_REPLACE_WITH_ASSIGNED_ID
export CB_MCP_WRITE=0
exec /absolute/path/to/checkout/.venv/bin/python /absolute/path/to/checkout/buckets_mcp.py
```

Give each agent a separate wrapper and restrict who can launch it. Anyone who
can invoke it acts as that session. A project-wide assignment can read the whole
project. Use a root-scoped assignment to limit reads. Returned ticket text,
local paths and evidence can leave the host. Check for sensitive data first.

* Local MCP clients can launch the wrapper directly. For a tailnet client,
  use SSH with -T and a dedicated restricted key forced to that wrapper with
  forwarding disabled. Verify the host key and limit network access to the intended peer.
* For supported hosted clients, configure the Dell's outbound
  [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
  with the wrapper as its stdio command. Associate the target workspace and
  restrict tunnel use to that session's operator. Keep credentials outside Git.
  If clients share access, keep writes disabled and use a dedicated test vault.

Verify eligible and show from the actual client before enabling writes.
Set CB_MCP_WRITE=1 in the private wrapper and restart to add claim, heartbeat,
checkpoint, complete and stop_ack. No background heartbeat or automatic retries.
Use the CLI for blocked work, changed requirements, handoffs and human actions.
Stop the wrapper and revoke its launcher access to disconnect.

This adapter invokes Charlie Buckets directly. It does not enforce Wonka gates.
Keep projects coordinated through GitHub Issues on their existing queue.
