#!/usr/bin/env node
// Legacy invoice summariser. Reads "name,quantity,unit price" lines on stdin.
//   node invoice.js [--top N] [--currency SYMBOL] [--summary]
const fs = require("fs");

const args = process.argv.slice(2);
let top = 0, currency = "$", summary = false;
for (let i = 0; i < args.length; i++) {
  if (args[i] === "--top") top = parseInt(args[++i]) || 0;
  else if (args[i] === "--currency") currency = args[++i];
  else if (args[i] === "--summary") summary = true;
}

const rows = [];
let skipped = 0;
for (const line of fs.readFileSync(0, "utf8").split("\n")) {
  if (line.trim() === "") continue;
  const parts = line.split(",");
  const qty = parseInt(parts[1]);
  const price = parseFloat(parts[2]);
  if (parts.length < 3 || isNaN(qty) || isNaN(price)) { skipped++; continue; }
  let name = parts[0].trim();
  if (name.length > 12) name = name.slice(0, 11) + "~";
  rows.push({ name, qty, total: Math.round(qty * price * 100) / 100 });
}

if (rows.length === 0) {
  console.error("no valid lines");
  process.exit(1);
}

rows.sort((a, b) => b.total - a.total);
const shown = top > 0 ? rows.slice(0, top) : rows;
for (const r of shown) {
  console.log(r.name.padEnd(12) + " x" + r.qty + "  " + currency + r.total.toFixed(2));
}
const sum = rows.reduce((s, r) => s + r.total, 0);
console.log("TOTAL " + currency + (Math.round(sum * 100) / 100).toFixed(2) + " (" + rows.length + " lines, " + skipped + " skipped)");

if (summary) {
  // Quantities, "sorted" (as text: 10 comes before 9).
  fs.writeFileSync("summary.txt", "quantities: " + rows.map(r => r.qty).sort().join(" ") + "\n");
}
