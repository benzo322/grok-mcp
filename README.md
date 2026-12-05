# grok-mcp

Turn a **Grok Build subscription** into MCP tools any agent can call — no API key, no per-token bill.

The Grok Build CLI draws from your subscription's weekly usage pool. The xAI API bills per token on top. This server wraps the CLI in the Model Context Protocol, so Claude Desktop, Cursor, Hermes, or any other MCP client can use Grok through the subscription you already pay for.

```jsonc
// claude_desktop_config.json
{
  "mcpServers": {
    "grok": {
      "command": "python3",
      "args": ["/absolute/path/to/grok-mcp/server.py"],
      "env": { "GROK_BIN": "/home/you/apps/grok/grok" }
    }
  }
}
```

## Tools

| Tool | What it does | Writes files? |
|---|---|---|
| `grok_ask` | One question, one answer. Read-only tools (`read_file`, `grep`, `list_dir`). | No |
| `grok_agent` | Full agent loop: edits, shell, multi-turn. Requires `allow_writes: true`. | Yes |

Both return the answer as MCP text content plus a `_meta` block with `session_id`, `model`, `num_turns`, and `cost_usd` so the caller can account for usage.

## Why headless, and why `--permission-mode`

A headless run has nobody to approve a tool call. Left at defaults, every `Edit` is silently refused — the agent reports success while the file is untouched. `grok_agent` therefore sends `--permission-mode bypassPermissions` only when the caller passes `allow_writes: true`. That flag is a deliberate speed bump: it is the one setting that lets a remote model modify your working tree.

`grok_ask` goes the other way and narrows the toolset to readers, so a prompt-injected instruction cannot reach the filesystem.

## Requirements

- `grok` CLI (Grok Build), signed in — `grok login`, or `grok login --device-auth` on a headless box
- Python 3.10+ (stdlib only, nothing to install)

```sh
curl -fsSL https://x.ai/cli/install.sh | bash
grok login
grok -p "hello"   # confirm it answers
```

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `GROK_BIN` | `grok` on `PATH` | Path to the CLI binary |
| `GROK_MCP_TIMEOUT` | `600` | Per-call timeout in seconds |

## Verify it yourself

```sh
GROK_BIN=/path/to/grok python3 smoke_test.py
```

Speaks real JSON-RPC over stdio: `initialize` → `tools/list` → `tools/call`, then asserts the model actually answered and that an unknown method returns `-32601`.

## Notes

- **Subscription, not API.** Calls bill to the plan's usage pool. `cost_usd` in `_meta` is the CLI's own accounting, useful for comparison but not an invoice.
- **Single model on a free account.** A free plan exposes `grok-4.7` only; paid tiers list more.
- **One process per call.** Every invocation spawns `grok`. Fine for interactive use; for batch work, keep a session with `--resume` instead.
- **stdio only.** No HTTP transport. If you need remote access, put it behind your own wrapper.

## License

MIT
