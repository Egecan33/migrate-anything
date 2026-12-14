#!/usr/bin/env python3
"""Invoice summariser: a first, idiomatic port of invoice.js.

It reads well and passes a glance test. `mga compare` lists where it differs
from the JavaScript it replaces.
"""
import sys

args = sys.argv[1:]
top, currency, summary = 0, "$", False
i = 0
while i < len(args):
    if args[i] == "--top":
        i += 1
        top = int(args[i])
    elif args[i] == "--currency":
        i += 1
        currency = args[i]
    elif args[i] == "--summary":
        summary = True
    i += 1

rows, skipped = [], 0
for line in sys.stdin.read().split("\n"):
    if not line.strip():
        continue
    parts = line.split(",")
    try:
        qty, price = int(parts[1]), float(parts[2])
    except (IndexError, ValueError):
        skipped += 1
        continue
    name = parts[0].strip()
    if len(name) > 12:
        name = name[:11] + "~"
    rows.append({"name": name, "qty": qty, "total": round(qty * price, 2)})

if not rows:
    sys.exit("no valid lines")

rows.sort(key=lambda r: r["total"], reverse=True)
for r in rows[:top] if top > 0 else rows:
    print(f"{r['name']:<12} x{r['qty']}  {currency}{r['total']:.2f}")
total = round(sum(r["total"] for r in rows), 2)
print(f"TOTAL {currency}{total:.2f} ({len(rows)} lines, {skipped} skipped)")

if summary:
    with open("summary.txt", "w") as f:
        f.write("quantities: " + " ".join(str(q) for q in sorted(r["qty"] for r in rows)) + "\n")
