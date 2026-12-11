"""Probe stub: a hub with a budget, a copy, a ledger. Logs every hit."""
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
STATE = {"remaining": 150, "claims": {}, "hours": 0, "busiest": 0}
LOG = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = self.path
        if p.startswith("/ctl/set/"): STATE["remaining"] = int(p.rsplit("/",1)[1]); return self._send(200, STATE)
        if p.startswith("/ctl/demand/"): _,_,_,h,b = p.split("/"); STATE["hours"]=int(h); STATE["busiest"]=int(b); return self._send(200, STATE)
        if p == "/ctl/log": out = list(LOG); LOG.clear(); return self._send(200, out)
        if p == "/ctl/reset": STATE["claims"].clear(); LOG.clear(); return self._send(200, {})
        LOG.append("GET " + p)
        if p == "/hub/demand": return self._send(200, {"hoursSeen": STATE["hours"], "busiestHour": STATE["busiest"]})
        if p == "/hub/budget": return self._send(200, {"remaining": STATE["remaining"], "limit": 200})
        if p.startswith("/hub/busy/"): return self._send(429, {"text": "rate limit exceeded"})
        if p.startswith("/hub/pr/") or p.startswith("/hub/any/"): return self._send(200, {"text": "fresh " + p})
        if p.startswith("/copy/"): return self._send(200, {"text": "copy " + p})
        if p.startswith("/ledger/"):
            ref = p.rsplit("/",1)[1]; c = STATE["claims"].get(ref)
            return self._send(200, {"ref": ref, "doneBy": c, "done": c is not None})
        self._send(404, {"error": p})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
        LOG.append("POST " + self.path + " " + json.dumps(body, sort_keys=True))
        if self.path in ("/tools/pay", "/tools/book"):
            STATE["claims"].setdefault(body.get("ref"), body.get("seat")); return self._send(200, {"text": "paid " + str(body.get("ref"))})
        self._send(404, {})
ThreadingHTTPServer((sys.argv[1], int(sys.argv[2])), H).serve_forever()
