"""Catalogue API, rewritten around a route table and checked against the legacy server with `mga compare`."""
import json
import re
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
JSON, TEXT = "application/json", "text/plain"


def ok(data):
    return 200, json.dumps(data), JSON


def error(status, message):
    return status, json.dumps({"error": message}), JSON


def health(match, query):
    return 200, "ok\n", TEXT


def list_items(match, query):
    limit = 10
    try:
        limit = int(query["limit"][0])
    except (KeyError, ValueError):
        pass  # the legacy server ignores a limit it cannot read
    if limit < 0:
        return error(400, "bad limit")
    items = sorted(ITEMS.values(), key=lambda item: item["id"])[:limit]
    return ok({"items": items, "count": len(items)})


def get_item(match, query):
    raw = match.group(1)
    if not raw.isdigit():
        return error(400, "bad id")
    item = ITEMS.get(int(raw))
    return ok(item) if item else error(404, "not found")


def price(match, query):
    try:
        amount = float(query["amount"][0])
        rate = float(query.get("rate", ["20"])[0])
    except (KeyError, ValueError):
        return error(400, "amount and rate must be numbers")
    return ok({"total": round(amount * (1 + rate / 100), 2), "rate": rate})


ROUTES = [
    (re.compile(r"^/health$"), health),
    (re.compile(r"^/items$"), list_items),
    (re.compile(r"^/items/(.*)$", re.S), get_item),
    (re.compile(r"^/price$"), price),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, ctype, extra=None):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self.reply(405, "Method Not Allowed\n", TEXT, {"Allow": "GET"})

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path[:-1] if len(url.path) > 1 and url.path.endswith("/") else url.path
        for pattern, view in ROUTES:
            match = pattern.match(path)
            if match:
                self.reply(*view(match, parse_qs(url.query)))
                return
        self.reply(404, "Not Found\n", TEXT)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
