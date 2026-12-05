#!/usr/bin/env python3
"""grok-mcp — expose a Grok Build subscription (OAuth) as MCP tools.

Why this exists: the xAI API is billed per token even on a paid plan, but the
Grok Build CLI draws from the subscription's weekly usage pool. Wrapping the
CLI in MCP lets any agent (Claude Desktop, Cursor, Hermes, ...) call Grok
without a separate API key or per-token bill.

Transport: stdio, newline-delimited JSON-RPC 2.0 (MCP 2024-11-05).
No third-party dependencies.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "grok-mcp", "version": "0.1.0"}

DEFAULT_TIMEOUT = int(os.environ.get("GROK_MCP_TIMEOUT", "600"))
GROK_BIN = os.environ.get("GROK_BIN") or shutil.which("grok") or os.path.expanduser("~/apps/grok/grok")

TOOLS: list[dict[str, Any]] = [
    {
        "name": "grok_ask",
        "description": (
            "Ask Grok one question and get the answer. Runs headless with read-only "
            "tools only, so it cannot modify files. Use for analysis, review, or a "
            "second opinion on a codebase. Usage bills to your Grok subscription "
            "pool, not the xAI API."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "The question or task."},
                "cwd": {
                    "type": "string",
                    "description": "Directory Grok may read. Defaults to the server's cwd.",
                },
                "model": {"type": "string", "description": "Model id, e.g. grok-4.7."},
                "effort": {
                    "type": "string",
                    "enum": ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
                    "description": "Reasoning effort.",
                },
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "grok_agent",
        "description": (
            "Hand a coding task to Grok Build with file-editing and shell tools "
            "enabled. Use for changes you actually want applied to a working tree. "
            "Requires the caller to have already chosen a directory you own."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "The task to perform."},
                "cwd": {"type": "string", "description": "Working directory to operate in."},
                "model": {"type": "string"},
                "effort": {
                    "type": "string",
                    "enum": ["none", "minimal", "low", "medium", "high", "xhigh", "max"],
                },
                "max_turns": {"type": "integer", "description": "Cap on agentic turns."},
                "allow_writes": {
                    "type": "boolean",
                    "description": (
                        "Must be true. Headless Grok cannot prompt for approval, so "
                        "without this the edit is refused; with it the agent runs with "
                        "bypassPermissions and can modify the given cwd."
                    ),
                },
            },
            "required": ["prompt", "cwd", "allow_writes"],
        },
    },
]


def log(msg: str) -> None:
    """Diagnostics go to stderr so stdout stays a clean JSON-RPC channel."""
    print(f"[grok-mcp] {msg}", file=sys.stderr, flush=True)


def run_grok(
    prompt: str,
    *,
    cwd: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    max_turns: int | None = None,
    read_only: bool = False,
    allow_writes: bool = False,
) -> dict[str, Any]:
    if not os.path.exists(GROK_BIN):
        raise RuntimeError(
            f"grok binary not found at {GROK_BIN}. Install it with "
            "`curl -fsSL https://x.ai/cli/install.sh | bash` or set GROK_BIN."
        )

    cmd = [GROK_BIN, "-p", prompt, "--output-format", "json", "--no-auto-update"]
    if cwd:
        cmd += ["--cwd", cwd]
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    if max_turns:
        cmd += ["--max-turns", str(max_turns)]
    if read_only:
        # Headless cannot prompt for approval, so anything outside this allowlist
        # simply fails instead of blocking.
        cmd += ["--tools", "read_file,grep,list_dir"]
    if allow_writes and not read_only:
        # There is no human to approve an Edit in headless mode; without this
        # every write is silently refused.
        cmd += ["--permission-mode", "bypassPermissions"]

    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=DEFAULT_TIMEOUT,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"grok timed out after {DEFAULT_TIMEOUT}s")

    if proc.stderr.strip():
        log(proc.stderr.strip()[-800:])

    out = proc.stdout.strip()
    if not out:
        raise RuntimeError(f"grok produced no output (exit {proc.returncode})")

    try:
        payload = json.loads(out)
    except json.JSONDecodeError:
        # Fall back to raw text rather than losing an otherwise valid answer.
        return {"text": out, "is_error": proc.returncode != 0, "duration_s": round(time.time() - started, 2)}

    text = payload.get("result") or payload.get("text") or ""
    return {
        "text": text,
        "is_error": bool(payload.get("is_error")) or not text,
        "session_id": payload.get("session_id"),
        "model": next(iter(payload.get("modelUsage", {})), None),
        "num_turns": payload.get("num_turns"),
        "cost_usd": payload.get("total_cost_usd"),
        "duration_s": round(time.time() - started, 2),
    }


def handle_tools_call(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    args = params.get("arguments") or {}

    if name == "grok_ask":
        result = run_grok(
            args["prompt"],
            cwd=args.get("cwd"),
            model=args.get("model"),
            effort=args.get("effort"),
            read_only=True,
        )
    elif name == "grok_agent":
        result = run_grok(
            args["prompt"],
            cwd=args["cwd"],
            model=args.get("model"),
            effort=args.get("effort"),
            max_turns=args.get("max_turns"),
            allow_writes=bool(args.get("allow_writes")),
        )
    else:
        raise ValueError(f"unknown tool: {name}")

    return {
        "content": [{"type": "text", "text": result["text"]}],
        "isError": result["is_error"],
        "_meta": {k: v for k, v in result.items() if k != "text"},
    }


def respond(msg_id: Any, result: Any) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()


def respond_error(msg_id: Any, code: int, message: str) -> None:
    sys.stdout.write(
        json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}) + "\n"
    )
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            respond_error(None, -32700, "parse error")
            continue

        method = msg.get("method")
        msg_id = msg.get("id")

        if method == "initialize":
            respond(
                msg_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )
        elif method in ("notifications/initialized", "initialized"):
            continue
        elif method == "tools/list":
            respond(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            try:
                respond(msg_id, handle_tools_call(msg.get("params") or {}))
            except Exception as exc:  # noqa: BLE001 - surface every failure to the client
                respond_error(msg_id, -32603, str(exc))
        elif method == "ping":
            respond(msg_id, {})
        elif msg_id is not None:
            respond_error(msg_id, -32601, f"method not found: {method}")


if __name__ == "__main__":
    main()
