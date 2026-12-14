#!/usr/bin/env python3
"""Invoice summariser, ported from invoice.js and checked against it with `mga compare`.

Where JavaScript and Python disagree, this port follows the JavaScript, because
that is what the invoices in the wild were made with. One difference is
deliberate and recorded in migrate.json: quantities in summary.txt now sort as
numbers.
"""
import math
import re
import sys

LEADING_INT = re.compile(r"\s*([+-]?\d+)")
LEADING_FLOAT = re.compile(r"\s*([+-]?(?:Infinity|(?:\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)))")
JS_SPACE = " \t\n\v\f\r                 　﻿"


def parse_int(text):
    """JavaScript parseInt: leading digits count, the rest is ignored. None stands for NaN."""
    m = LEADING_INT.match(text.lstrip(JS_SPACE))
    return int(m.group(1)) if m else None


def parse_float(text):
    m = LEADING_FLOAT.match(text.lstrip(JS_SPACE))
    if not m:
        return None
    return float(m.group(1).replace("Infinity", "inf"))


def js_round(x):
    """JavaScript Math.round: halves go up (towards +infinity)."""
    return x if math.isinf(x) else math.floor(x + 0.5)


def utf16_len(text):
    return len(text.encode("utf-16-le")) // 2


def utf16_slice(text, n):
    # Cutting through an emoji leaves half of it; JavaScript prints that half as U+FFFD.
    return text.encode("utf-16-le")[:2 * n].decode("utf-16-le", "replace")


def to_fixed2(x):
    if math.isinf(x):
        return "Infinity" if x > 0 else "-Infinity"
    return f"{x:.2f}"


def main(argv):
    top, currency, summary = 0, "$", False
    i = 0
    while i < len(argv):
        if argv[i] == "--top":
            i += 1
            top = (parse_int(argv[i]) if i < len(argv) else None) or 0
        elif argv[i] == "--currency":
            i += 1
            currency = argv[i] if i < len(argv) else "undefined"
        elif argv[i] == "--summary":
            summary = True
        i += 1

    rows, skipped = [], 0
    for line in sys.stdin.read().split("\n"):
        if line.strip(JS_SPACE) == "":
            continue
        parts = line.split(",")
        qty = parse_int(parts[1]) if len(parts) > 1 else None
        price = parse_float(parts[2]) if len(parts) > 2 else None
        if len(parts) < 3 or qty is None or price is None:
            skipped += 1
            continue
        name = parts[0].strip(JS_SPACE)
        if utf16_len(name) > 12:
            name = utf16_slice(name, 11) + "~"
        rows.append({"name": name, "qty": qty, "total": js_round(qty * price * 100) / 100})

    if not rows:
        print("no valid lines", file=sys.stderr)
        return 1

    rows.sort(key=lambda r: -r["total"])
    for r in rows[:top] if top > 0 else rows:
        pad = " " * max(0, 12 - utf16_len(r["name"]))
        print(f"{r['name']}{pad} x{r['qty']}  {currency}{to_fixed2(r['total'])}")
    total = js_round(sum(r["total"] for r in rows) * 100) / 100
    print(f"TOTAL {currency}{to_fixed2(total)} ({len(rows)} lines, {skipped} skipped)")

    if summary:
        with open("summary.txt", "w") as f:
            f.write("quantities: " + " ".join(str(q) for q in sorted(r["qty"] for r in rows)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
