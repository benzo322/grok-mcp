#!/usr/bin/env python3
"""End-to-end smoke test: speak real MCP over stdio to server.py."""
import json
import subprocess
import sys

SERVER = ["python3", "server.py"]
BIN = "grok-mcp"


def send(p, obj):
    p.stdin.write(json.dumps(obj) + "\n")
    p.stdin.flush()


def recv(p):
    line = p.stdout.readline()
    if not line:
        raise RuntimeError("server closed stdout")
    return json.loads(line)


def main():
    p = subprocess.Popen(
        SERVER,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    send(p, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "smoke", "version": "0"}}})
    init = recv(p)
    print("initialize:", init["result"]["serverInfo"], init["result"]["protocolVersion"])
    assert init["result"]["protocolVersion"] == "2024-11-05"

    send(p, {"jsonrpc": "2.0", "method": "notifications/initialized"})

    send(p, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = recv(p)
    names = [t["name"] for t in tools["result"]["tools"]]
    print("tools/list:", names)
    assert names == ["grok_ask", "grok_agent"]

    send(p, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "grok_ask",
                        "arguments": {"prompt": "Reply with exactly: MCP_ROUNDTRIP_OK"}}})
    call = recv(p)
    text = call["result"]["content"][0]["text"]
    meta = call["result"].get("_meta", {})
    print("tools/call ->", repr(text), "| model:", meta.get("model"),
          "| turns:", meta.get("num_turns"), "| cost:", meta.get("cost_usd"),
          "| isError:", call["result"]["isError"])
    assert "MCP_ROUNDTRIP_OK" in text, text

    send(p, {"jsonrpc": "2.0", "id": 4, "method": "bogus/method"})
    err = recv(p)
    print("unknown method ->", err["error"]["code"])

    p.stdin.close()
    p.wait(timeout=10)
    print("stderr tail:", p.stderr.read()[-300:])
    print("PASS")


if __name__ == "__main__":
    sys.exit(main())
