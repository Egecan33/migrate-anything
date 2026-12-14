"""One self-contained HTML report of a comparison."""

from __future__ import annotations

import json
from html import escape
from typing import Any

STATUS = {"same": ("✓", "pass", "same"), "accepted": ("✓", "edge", "accepted change"), "different": ("✕", "fail", "different"),
          "stale": ("?", "fail", "stale")}

CSS = """
:root{--bg:#f6f6f4;--surface:#fff;--ink:#191919;--ink2:#666;--grid:#e7e7e7;--good:#0aac23;--goodink:#006c10;--warn:#fbb315;
--warnink:#8a5a00;--crit:#dc3c3d;--critink:#b3261e;--code:#f1f1ee;--old:#fdeceb;--new:#e8f6ea}
@media (prefers-color-scheme:dark){:root{--bg:#111;--surface:#191919;--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;
--goodink:#53c556;--warnink:#fbb315;--critink:#f0706f;--code:#222;--old:#3a1f1f;--new:#18331c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1040px;margin:0 auto;padding:32px 20px 64px}h1{font-size:28px;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:18px;margin:36px 0 12px}h3{font-size:15px;margin:0 0 8px}.sub{color:var(--ink2);margin:0}
.card{background:var(--surface);border:1px solid var(--grid);border-radius:12px;padding:16px 18px;margin-bottom:12px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-top:20px}.tiles .card{margin:0}
.tile b{display:block;font-size:26px;font-variant-numeric:tabular-nums;line-height:1.2}.tile span{color:var(--ink2);font-size:13px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
th{font-weight:500;color:var(--ink2);font-size:12.5px;text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid)}
td{padding:7px 8px;border-bottom:1px solid var(--grid);vertical-align:top}tr:last-child td{border-bottom:0}td.num,th.num{text-align:right}
code,pre{font:12.5px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace}
pre{margin:0;padding:8px 10px;border-radius:8px;background:var(--code);white-space:pre-wrap;word-break:break-word;max-height:260px;overflow:auto}
.pill{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;font-weight:600;white-space:nowrap}
.pill i{font-style:normal;display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;color:#fff;font-size:11px}
.pass{color:var(--goodink)}.pass i{background:var(--good)}.edge{color:var(--warnink)}.edge i{background:var(--warn);color:#0b0b0b}
.fail{color:var(--critink)}.fail i{background:var(--crit)}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:8px}.pair div>span,.lab{font-size:12px;color:var(--ink2);display:block;margin:6px 0 3px}
.o pre{background:var(--old)}.n pre{background:var(--new)}@media (max-width:640px){.pair{grid-template-columns:1fr}}
.bar{height:10px;border-radius:5px;background:var(--crit);overflow:hidden;margin-top:14px}.bar i{display:block;height:100%;background:var(--good)}
footer{margin-top:40px;color:var(--ink2);font-size:13px}.scroll{overflow-x:auto}.why{color:var(--ink2);font-size:13.5px;margin:6px 0 0}
"""


def show(v: Any) -> str:
    if v is None:
        return "(nothing)"
    if isinstance(v, dict) and v.get("unstable"):
        return "(unstable)"
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    s = s.replace("\n", "⏎\n") if isinstance(v, str) and s.endswith("\n") is False and "\n" in s else s
    return s if s != "" else "(empty)"


def show_input(case: dict[str, Any]) -> str:
    return json.dumps(case, ensure_ascii=False, indent=1) if case else "(no input)"


def _pill(status: str) -> str:
    mark, cls, label = STATUS[status]
    return f'<span class="pill {cls}"><i>{mark}</i>{label}</span>'


def _pair(d: dict[str, Any]) -> str:
    return (f'<div class="pair"><div class="o"><span>old · <code>{escape(d["field"])}</code></span><pre>{escape(show(d["old"]))}</pre></div>'
            f'<div class="n"><span>new · <code>{escape(d["field"])}</code></span><pre>{escape(show(d["new"]))}</pre></div></div>')


def render(result: dict[str, Any], limit: int = 3) -> str:
    t = result["totals"]
    bad = t["different"] + t["stale"]
    verdict = "Nothing broke" if not bad else f"{t['different']} difference{'s' if t['different'] != 1 else ''} to resolve"
    tiles = [(f"{100 * t['parity']:.1f}%", "of compared outputs identical"), (f"{t['cases']:,}", "cases replayed"),
             (f"{t['different']:,}", "differences"), (f"{t['accepted']:,}", "accepted changes"), (f"{t['unstable']:,}", "unstable outputs skipped")]
    body = [f"<h1>{escape(result['title'])}</h1><p class='sub'>{verdict} · seed {escape(str(result['seed']))} · "
            "the old implementation's recorded behaviour, replayed against the new one</p>",
            '<div class="tiles">' + "".join(f'<div class="card tile"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for v, k in tiles) + "</div>",
            f'<div class="bar" role="img" aria-label="{100 * t["parity"]:.1f}% identical"><i style="width:{100 * t["parity"]:.2f}%"></i></div>']
    rows = "".join(f"<tr><td>{_pill(p['status'])}</td><td><code>{escape(p['probe'])}</code></td><td class='num'>{p['cases']:,}</td>"
                   f"<td class='num'>{len(p['differences']):,}</td><td class='num'>{len(p['accepted']):,}</td></tr>" for p in result["probes"])
    body.append('<h2>Probes</h2><div class="card scroll"><table><tr><th>Status</th><th>Probe</th><th class="num">Cases</th>'
                f'<th class="num">Differences</th><th class="num">Accepted</th></tr>{rows}</table></div>')
    diffs = [p for p in result["probes"] if p["differences"] or p["status"] == "stale"]
    if diffs:
        body.append("<h2>Differences</h2>")
        for p in diffs:
            card = [f"<h3><code>{escape(p['probe'])}</code> · {len(p['differences'])} difference(s) in {p['cases']} case(s)</h3>"]
            if p["status"] == "stale":
                card.append(f"<p class='why'>{escape(p['note'])}</p>")
            if p.get("smallest"):
                s = p["smallest"]
                card.append("<span class='lab'>Smallest input that still differs</span>"
                            f"<pre>{escape(show_input(s['input']))}</pre>{_pair(s)}")
            for d in p["differences"][:0 if p.get("smallest") else limit]:
                card.append(f"<span class='lab'>Input</span><pre>{escape(show_input(d['input']))}</pre>{_pair(d)}")
            more = len(p["differences"]) - (0 if p.get("smallest") else limit)
            if more > 0 and not p.get("smallest"):
                card.append(f"<p class='why'>and {more} more</p>")
            elif p.get("smallest") and len(p["differences"]) > 1:
                fields = sorted({d["field"] for d in p["differences"]})
                card.append(f"<p class='why'>{len(p['differences'])} differing outputs across fields: {escape(', '.join(fields))}</p>")
            body.append('<div class="card">' + "".join(card) + "</div>")
    acc = [(p["probe"], d) for p in result["probes"] for d in p["accepted"]]
    if acc:
        body.append("<h2>Accepted changes</h2>")
        seen = set()
        for name, d in acc:
            if (name, d["field"]) in seen:
                continue
            seen.add((name, d["field"]))
            body.append(f'<div class="card"><h3><code>{escape(name)}</code></h3><p class="why">{escape(d["reason"])}</p>{_pair(d)}</div>')
    body.append("<footer>Made with Migrate-Anything. The baseline was recorded from the old implementation; every case was "
                "run again on the new one and compared field by field.</footer>")
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(result['title'])} · migration report</title><style>{CSS}</style><main>{''.join(body)}</main></html>")


def render_rollup(title: str, rows: list[dict[str, Any]]) -> str:
    """The cutover board: one line per service."""
    ready = sum(1 for r in rows if r.get("ready"))
    body = [f"<h1>{escape(title)}</h1><p class='sub'>{ready} of {len(rows)} ready to cut over</p>"]
    trs = []
    for r in rows:
        if "error" in r:
            trs.append(f"<tr><td>{_pill('stale')}</td><td>{escape(r['service'])}</td><td colspan='3'>{escape(r['error'])}</td></tr>")
        elif "env" in r:
            note = "all present" if r["ready"] else "to fix: " + ", ".join(r["env_bad"])
            trs.append(f"<tr><td>{_pill('same' if r['ready'] else 'different')}</td><td>{escape(r['service'])}</td>"
                       f"<td class='num'>{r['env']:,} variables</td><td class='num'></td><td>{escape(note)}</td></tr>")
        else:
            trs.append(f"<tr><td>{_pill('same' if r['ready'] else 'different')}</td><td><a href='{escape(r['report'])}' style='color:inherit'>"
                       f"{escape(r['service'])}</a><br><span class='sub' style='font-size:12.5px'>{escape(r['title'])}</span></td>"
                       f"<td class='num'>{r['cases']:,} cases</td><td class='num'>{100 * r['parity']:.1f}%</td>"
                       f"<td>{r['different']:,} difference(s), {r['accepted']:,} accepted, {r['unstable']:,} unstable</td></tr>")
    body.append('<h2>Services</h2><div class="card scroll"><table><tr><th>Status</th><th>Service</th><th class="num">Checked</th>'
                f'<th class="num">Identical</th><th>Detail</th></tr>{"".join(trs)}</table></div>')
    body.append("<footer>Made with Migrate-Anything. Environment variables are compared by value and never shown.</footer>")
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)} · cutover board</title><style>{CSS}</style><main>{''.join(body)}</main></html>")
