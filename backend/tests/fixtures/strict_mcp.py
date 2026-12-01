"""A stdio MCP server that behaves like the official SDKs: every request before `notifications/initialized` is
refused. backend/tests/contract/test_mcp_builder_contract.py proves the client completes the handshake."""
import json
import sys

ready = False
for line in sys.stdin:
    msg = json.loads(line)
    mid, method = msg.get("id"), msg.get("method")
    if method == "initialize":
        out = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "strict"}}
    elif method == "notifications/initialized":
        ready = True
        continue
    elif not ready:
        out = None
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {
            "code": -32600, "message": "Received request before initialization was complete"}}) + "\n")
        sys.stdout.flush()
        continue
    elif method == "tools/list":
        out = {"tools": [{"name": "hello", "description": "say hello", "inputSchema": {"type": "object"}}]}
    else:
        out = {}
    if mid is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": out}) + "\n")
        sys.stdout.flush()
