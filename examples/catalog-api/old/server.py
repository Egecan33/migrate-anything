"""Legacy catalogue API: one handler, one long if/else. Run: python server.py PORT"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ITEMS = {
    1: {"id": 1, "name": "Lamp", "price": 24.5},
    2: {"id": 2, "name": "Desk", "price": 180.0},
    3: {"id": 3, "name": "Chair", "price": 75.25},
    4: {"id": 4, "name": "Shelf", "price": 49.99},
    5: {"id": 5, "name": "Rug", "price": 120.0},
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, ctype="application/json", extra=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.send(405, "Method Not Allowed\n", "text/plain", {"Allow": "GET"})

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path
        if len(path) > 1 and path.endswith("/"):
            path = path[:-1]
        query = parse_qs(url.query)
        if path == "/health":
            self.send(200, "ok\n", "text/plain")
        elif path == "/items":
            limit = 10
            if "limit" in query:
                try:
                    limit = int(query["limit"][0])
                except ValueError:
                    pass
            if limit < 0:
                self.send(400, json.dumps({"error": "bad limit"}))
                return
            items = [ITEMS[k] for k in sorted(ITEMS)][:limit]
            self.send(200, json.dumps({"items": items, "count": len(items)}))
        elif path.startswith("/items/"):
            raw = path[len("/items/"):]
            if not raw.isdigit():
                self.send(400, json.dumps({"error": "bad id"}))
            elif int(raw) not in ITEMS:
                self.send(404, json.dumps({"error": "not found"}))
            else:
                self.send(200, json.dumps(ITEMS[int(raw)]))
        elif path == "/price":
            try:
                amount = float(query["amount"][0])
                rate = float(query.get("rate", ["20"])[0])
            except (KeyError, ValueError):
                self.send(400, json.dumps({"error": "amount and rate must be numbers"}))
                return
            self.send(200, json.dumps({"total": round(amount * (1 + rate / 100), 2), "rate": rate}))
        else:
            self.send(404, "Not Found\n", "text/plain")


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
