"""A tiny OpenAI-style server with scripted replies, for tests/run_e2e.sh.

Usage: fake_api.py <port> <request log>. It is not a model: it checks the
network path (hook_url, url_cb, the tool loop, apply, follow-up).
"""
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
LOG = sys.argv[2]
def tool(cmd):
    return {"role": "assistant", "content": None, "tool_calls": [{"id": "c", "type": "function", "function": {
        "name": "propose_commands", "arguments": json.dumps({"commands": [{"command": cmd, "explanation": "x"}]})}}]}
REPLIES = [tool("/set irc.look.smart_filter off"), {"role": "assistant", "content": "Hid smart-filtered joins."},
           tool("/set irc.look.nick_completion_smart off"), {"role": "assistant", "content": "Tightened."}]
class H(BaseHTTPRequestHandler):
    n = 0
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with open(LOG, "a") as f: f.write(json.dumps(body) + "\n")
        msg = REPLIES[min(H.n, len(REPLIES) - 1)]; H.n += 1
        data = json.dumps({"choices": [{"message": msg}]}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
