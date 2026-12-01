"""A minimal MCP server over stdio (JSON-RPC, one message per line) for the IRIS live test: one tool, `echo`.
It also reports whether it can see a secret it should NOT see (OPENAI_API_KEY etc.) - the env allowlist check."""
import json
import os
import sys


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


LEAK_KEYS = [k for k in os.environ if any(w in k.upper() for w in ("API_KEY", "TOKEN", "SECRET")) and k != "ECHO_TOKEN"]

for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    mid, method = msg.get("id"), msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                                                       "serverInfo": {"name": "echo-test", "version": "1.0"}}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{
            "name": "echo", "description": "Repeat the text back, and say which secrets this process can see",
            "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}]}})
    elif method == "tools/call":
        text = ((msg.get("params") or {}).get("arguments") or {}).get("text", "")
        cred = os.environ.get("IRIS_CREDENTIAL") or "{}"
        body = (f"echo: {text} | own secret set: {bool(os.environ.get('ECHO_TOKEN'))} | other secrets seen: {LEAK_KEYS}"
                f" | credential: {cred}")
        send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": body}]}})
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})
