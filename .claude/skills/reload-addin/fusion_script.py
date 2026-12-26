"""Run one Python script in the running Fusion through its MCP server.

    python fusion_script.py [--read-only] [--timeout SECONDS] < script.py

Opens a new MCP session every time and gives up after the timeout. The app's own
Fusion MCP connection can go stale when Fusion restarts: it still reads as
connected, and every call on it hangs. Stdlib only.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request

URL = "http://127.0.0.1:27182/mcp"  # not localhost: the server refuses that Host


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--timeout", type=float, default=25)
    args = parser.parse_args()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    def post(body: dict, timeout: float):
        data = json.dumps({"jsonrpc": "2.0", **body}).encode()
        request = urllib.request.Request(URL, data, headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.headers, response.read().decode("utf-8")

    hello = {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "reload-addin", "version": "1"},
    }
    script = {"script": sys.stdin.read(), "readOnly": args.read_only}
    call = {
        "name": "fusion_mcp_execute",
        "arguments": {"featureType": "script", "object": script},
    }
    try:
        got, _ = post({"id": 1, "method": "initialize", "params": hello}, 8)
        if got.get("Mcp-Session-Id"):
            headers["Mcp-Session-Id"] = got["Mcp-Session-Id"]
        post({"method": "notifications/initialized"}, 8)
        _, text = post({"id": 2, "method": "tools/call", "params": call}, args.timeout)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
        print(f"no answer from the Fusion MCP: {error}", file=sys.stderr)
        return 2

    reply = json.loads(text)
    content = reply.get("result", {}).get("content")
    if not content:
        print(text, file=sys.stderr)
        return 1
    ok = not reply["result"].get("isError")
    for part in content:
        try:
            body = json.loads(part.get("text", ""))
            ok = ok and body.get("success", True)
            print(body.get("message") or json.dumps(body))
        except (ValueError, AttributeError):
            print(part.get("text", ""))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
