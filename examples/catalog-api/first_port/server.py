"""Catalogue API, rewritten around a route table. A first port: tidy, and not yet checked."""
import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

ITEMS = {
    1: {"id": 1, "name": "Lamp", "price": 24.5},
    2: {"id": 2, "name": "Desk", "price": 180.0},
    3: {"id": 3, "name": "Chair", "price": 75.25},
    4: {"id": 4, "name": "Shelf", "price": 49.99},
    5: {"id": 5, "name": "Rug", "price": 120.0},
}


def ok(data):
    return 200, json.dumps(data, sort_keys=True), "application/json; charset=utf-8"


def error(status, message):
    return status, json.dumps({"error": message}), "application/json; charset=utf-8"


def health(match, query):
    return 200, "ok", "text/plain"


def list_items(match, query):
    limit = int(query.get("limit", ["10"])[0]) or 10
    items = sorted(ITEMS.values(), key=lambda item: item["id"])[:limit]
    return ok({"items": items, "count": len(items)})


def get_item(match, query):
    item = ITEMS.get(int(match.group(1)))
    return ok(item) if item else error(404, "not found")


def price(match, query):
    if "amount" not in query:
        return error(400, "amount and rate must be numbers")
    amount = Decimal(query["amount"][0])
    rate = Decimal(query.get("rate", ["20"])[0])
    total = (amount * (1 + rate / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return ok({"total": float(total), "rate": float(rate)})


ROUTES = [
    (re.compile(r"^/health$"), health),
    (re.compile(r"^/items$"), list_items),
    (re.compile(r"^/items/(\d+)$"), get_item),
    (re.compile(r"^/price$"), price),
]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        status, body, ctype = 404, "Not Found\n", "text/plain"
        for pattern, view in ROUTES:
            match = pattern.match(url.path)
            if match:
                try:
                    status, body, ctype = view(match, parse_qs(url.query))
                except Exception:
                    status, body, ctype = error(500, "internal error")
                break
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
