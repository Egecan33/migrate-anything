"""Regenerate the numbers in README.md and the reports in docs/ from a fresh run.

    python scripts/readme_numbers.py          # rewrite README.md and docs/reports
    python scripts/readme_numbers.py --check  # exit 1 if README.md is out of date
"""
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from migrate_harness import core, envcheck  # noqa: E402
from migrate_harness.cli import main  # noqa: E402
from migrate_harness.report import render, render_rollup  # noqa: E402

EXAMPLES = [
    ("invoice-cli", "JavaScript CLI → Python", {"command": ["python3", "first_port/invoice.py"]}),
    ("catalog-api", "if/else HTTP handler → route table", {"serve": ["python3", "first_port/server.py", "${port}"]}),
    ("shipping-lib", "float branches → Decimal rate table", {"python": "shipping:quote", "path": "first_port"}),
]


def quiet(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(argv)
    return code, out.getvalue()


def build():
    if shutil.which("node") is None:
        sys.exit("node is needed to run the invoice-cli example")
    work = Path(tempfile.mkdtemp()).resolve()
    shutil.copytree(ROOT / "examples", work / "examples", ignore=shutil.ignore_patterns(".migrate", "__pycache__"))
    rows, board, reports = [], [], {}
    for name, what, first in EXAMPLES:
        d = work / "examples" / name
        cfg = core.load(d)
        base = core.record(cfg)
        core.save_baseline(cfg, base)
        good = core.compare(cfg, base)
        bad = core.compare({**cfg, "new": first, "title": cfg["title"] + " (first port)"}, base)
        reports[f"{name}.html"] = render(good)
        reports[f"{name}-first-port.html"] = render(bad)
        g, b = good["totals"], bad["totals"]
        failing = sum(1 for p in bad["probes"] if p["differences"])
        rows.append(f"| [{name}](examples/{name}) | {what} | {g['cases']:,} | {b['different']:,} in {failing} of {len(bad['probes'])} probes "
                    f"| {100 * b['parity']:.1f}% | {100 * g['parity']:.1f}%, {g['accepted']} accepted |")
        board.append({"service": name, "title": good["title"], "ready": g["different"] == 0, "report": f"{name}.html", **g})
        (d / ".migrate" / "results.json").write_text(json.dumps(good))
    root_cfg = core.load(work / "examples")
    env_rows = envcheck.check(root_cfg)
    board.append({"service": "environment", "title": "secrets and settings", "ready": True, "env": len(env_rows), "env_bad": []})
    reports["cutover.html"] = render_rollup(root_cfg["title"], board)

    # What an agent reads: the size of the two commands it runs in a loop.
    d = work / "examples" / "shipping-lib"
    raw = json.loads((d / "migrate.json").read_text())
    raw["new"] = EXAMPLES[2][2]
    (d / "migrate.json").write_text(json.dumps(raw))
    _, brief = quiet(["compare", str(d), "--brief"])
    _, full = quiet(["compare", str(d), "--json"])
    _, status = quiet(["status", str(d)])
    rel = lambda s: s.replace(str(d), "shipping-lib")
    agent = ["| What the agent runs | Characters it reads |", "|---|---|",
             f"| `mga status` | {len(rel(status)):,} |", f"| `mga compare --brief` | {len(rel(brief)):,} |",
             f"| the same result as full JSON | {len(full):,} |"]
    head = ["| Example | Migration | Cases replayed | Differences in the first port | First port identical | Checked port identical |",
            "|---|---|---|---|---|---|"]
    shutil.rmtree(work)
    return "\n".join(head + rows), "\n".join(agent), reports


def splice(text, name, body):
    pattern = re.compile(rf"(<!-- {name}:start -->\n).*?(\n<!-- {name}:end -->)", re.S)
    if not pattern.search(text):
        sys.exit(f"README.md has no {name} markers")
    return pattern.sub(lambda m: m.group(1) + body + m.group(2), text)


def run(check):
    table, agent, reports = build()
    readme = ROOT / "README.md"
    old = readme.read_text(encoding="utf-8")
    new = splice(splice(old, "numbers", table), "agent", agent)
    if check:
        if new != old:
            import difflib
            print("\n".join(difflib.unified_diff(old.split("\n"), new.split("\n"), "README.md", "fresh run", lineterm="", n=0)))
            print("README.md is out of date: run python scripts/readme_numbers.py")
            return 1
        print("README.md tables match a fresh run.")
        return 0
    readme.write_text(new, encoding="utf-8")
    out = ROOT / "docs" / "reports"
    out.mkdir(parents=True, exist_ok=True)
    for name, html in reports.items():
        (out / name).write_text(html, encoding="utf-8")
    print(table + "\n\n" + agent)
    return 0


if __name__ == "__main__":
    raise SystemExit(run("--check" in sys.argv))
