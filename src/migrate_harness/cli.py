"""The ``mga`` command."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from importlib import resources
from pathlib import Path
from typing import Any

from . import __version__
from .core import ConfigError, compare, load, load_baseline, record, save_baseline
from . import envcheck, targets
from .report import render, render_rollup, show, show_input

MARK = {"same": "✓ same", "accepted": "✓ accepted", "different": "✕ different", "stale": "? stale"}


def _table(rows: list[list[Any]], head: list[str]) -> str:
    widths = [max(len(str(r[i])) for r in [head] + rows) for i in range(len(head))]
    line = lambda r: "  ".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip()
    return "\n".join([line(head), line(["-" * w for w in widths])] + [line(r) for r in rows])


def _clip(text: str, n: int = 300) -> str:
    return text if len(text) <= n else text[:n] + f"… ({len(text) - n} more characters)"


def _indent(text: str) -> str:
    return "\n".join("      " + ln for ln in text.split("\n"))


def cmd_init(a) -> int:
    dest = Path(a.dir)
    if (dest / "migrate.json").exists():
        raise ConfigError(f"{dest}/migrate.json already exists")
    with resources.as_file(resources.files("migrate_harness") / "templates") as src:
        shutil.copytree(src, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    print(f"Created {dest}/migrate.json with a small old/ and new/ to try it on\n\nNext:\n  mga record {dest}\n  mga compare {dest}")
    return 0


def _children(cfg: dict[str, Any]) -> list[Path]:
    return [Path(cfg["dir"]) / name for name in cfg["include"]]


def cmd_env(a) -> int:
    rows = envcheck.check(load(a.dir))
    failing = [r for r in rows if r["status"] in envcheck.FAILING]
    if a.json:
        print(json.dumps(rows))
    else:
        print(_table([[("✕ " if r["status"] in envcheck.FAILING else "✓ ") + envcheck.LABEL[r["status"]], r["name"]] for r in rows],
                     ["status", "variable"]))
        print(f"\n{len(rows)} variables compared by value; no value is printed or stored."
              + (f"\n{len(failing)} to fix before cutover." if failing else "\nThe new environment has everything the old one has."))
    return 1 if failing else 0


def cmd_record(a) -> int:
    cfg = load(a.dir)
    if "include" in cfg:
        codes = []
        for child in _children(cfg):
            a.dir = str(child)
            codes.append(cmd_record(a))
            print()
        return max(codes)
    began = time.time()
    baseline = record(cfg)
    path = save_baseline(cfg, baseline)
    cases = sum(len(rows) for rows in baseline["probes"].values())
    fields = sum(len(r["observed"]) for rows in baseline["probes"].values() for r in rows)
    print(f"{cfg['title']}: recorded {cases:,} cases ({fields:,} outputs) from the old implementation, "
          f"each run {cfg['repeats']} times ({time.time() - began:.1f}s)\nbaseline  {path}")
    if baseline["unstable"]:
        print("\nOutputs that changed between runs of the same old code (they cannot be compared):")
        for probe, fields_ in baseline["unstable"].items():
            for field, fixes in fields_.items():
                hint = f"add {fixes} to \"mask\" to compare it" if fixes else "set its compare mode to \"ignore\", or make the run repeatable"
                print(f"  {probe} · {field}: {hint}")
        return 1 if a.strict else 0
    print("Every output was the same on every run.")
    return 0


def _rollup(cfg: dict[str, Any], a) -> int:
    rows, code = [], 0
    for child in _children(cfg):
        sub_cfg = load(child)
        try:
            result = compare(sub_cfg, load_baseline(sub_cfg), shrink=not a.no_shrink)
        except ConfigError as e:
            rows.append({"service": child.name, "title": sub_cfg["title"], "error": str(e)})
            code = 1
            continue
        out = child / ".migrate"
        (out / "results.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
        (out / "report.html").write_text(render(result), encoding="utf-8")
        t = result["totals"]
        ready = t["different"] == 0 and t["stale"] == 0 and not (a.strict and t["unstable"])
        code = max(code, 0 if ready else 1)
        rows.append({"service": child.name, "title": result["title"], "ready": ready, "report": f"{child.name}/.migrate/report.html", **t})
    if "env" in cfg:
        env_rows = envcheck.check(cfg)
        bad = [r["name"] for r in env_rows if r["status"] in envcheck.FAILING]
        rows.append({"service": "environment", "title": "secrets and settings", "ready": not bad, "env": len(env_rows), "env_bad": bad})
        code = max(code, 1 if bad else 0)
    report = Path(a.report) if a.report else Path(cfg["dir"]) / ".migrate" / "report.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render_rollup(cfg["title"], rows), encoding="utf-8")
    if a.json:
        print(json.dumps(rows, ensure_ascii=False))
        return code
    body = []
    for r in rows:
        if "error" in r:
            body.append(["✕ not checked", r["service"], "", "", r["error"]])
        elif "env" in r:
            body.append(["✓ ready" if r["ready"] else "✕ not ready", r["service"], f"{r['env']:,} variables", "",
                         "" if r["ready"] else "to fix: " + ", ".join(r["env_bad"])])
        else:
            body.append(["✓ ready" if r["ready"] else "✕ not ready", r["service"], f"{r['cases']:,} cases",
                         f"{100 * r['parity']:.1f}%", f"{r['different']:,} difference(s), {r['accepted']:,} accepted"])
    print(f"{cfg['title']}\n\n" + _table(body, ["status", "service", "checked", "identical", "detail"]))
    print(f"\nreport  {report}\n\n" + ("Not ready to cut over." if code else "Every service behaves the same. Ready to cut over."))
    return code


def cmd_compare(a) -> int:
    cfg = load(a.dir)
    if "include" in cfg:
        return _rollup(cfg, a)
    if a.new:
        try:
            cfg["new"] = json.loads(a.new)
        except json.JSONDecodeError as e:
            raise ConfigError(f"--new must be JSON, e.g. '{{\"command\": [\"python3\", \"new/tool.py\"]}}' ({e})") from e
    out_dir = Path(cfg["dir"]) / ".migrate"
    if a.probe:
        unknown = [n for n in a.probe if n not in [p["name"] for p in cfg["probes"]]]
        if unknown:
            raise ConfigError(f"no probe named {unknown[0]!r}")
        part = compare({**cfg, "probes": [p for p in cfg["probes"] if p["name"] in a.probe]}, load_baseline(cfg), shrink=not a.no_shrink)
        result = _merge(out_dir / "results.json", part, cfg)
    else:
        result = compare(cfg, load_baseline(cfg), shrink=not a.no_shrink)
    (out_dir / "results.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    report = Path(a.report) if a.report else out_dir / "report.html"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(render(result), encoding="utf-8")
    t = result["totals"]
    failed = t["different"] > 0 or t["stale"] > 0 or (a.strict and t["unstable"] > 0)
    if a.json:
        print(json.dumps(result, ensure_ascii=False))
        return 1 if failed else 0
    if a.brief:
        for p in result["probes"]:
            if p["differences"] or p["status"] == "stale":
                d = p.get("smallest") or (p["differences"][0] if p["differences"] else None)
                tail = f" | {d['field']}: old {_clip(show(d['old']), 60)!r} new {_clip(show(d['new']), 60)!r} | input {_clip(json.dumps(d['input'], ensure_ascii=False), 120)}" if d else " | record again"
                print(f"✕ {p['probe']}: {len(p['differences'])} diff{tail}")
        print(f"{'FAIL' if failed else 'OK'} {100 * t['parity']:.1f}% identical, {t['different']} different, {t['accepted']} accepted, {t['unstable']} unstable")
        return 1 if failed else 0
    print(f"{cfg['title']}: {t['cases']:,} cases replayed on the new implementation\n")
    print(_table([[MARK[p["status"]], p["probe"], f"{p['cases']:,}", f"{len(p['differences']):,}", f"{len(p['accepted']):,}"]
                  for p in result["probes"]], ["status", "probe", "cases", "differences", "accepted"]))
    for p in result["probes"]:
        if p["status"] == "stale":
            print(f"\n{p['probe']}: {p['note']}")
        if not p["differences"]:
            continue
        d = p.get("smallest") or p["differences"][0]
        label = "smallest input that still differs" if p.get("smallest") else "first differing case"
        print(f"\n{p['probe']}: {len(p['differences'])} difference(s); {label}:")
        print(_indent(_clip(show_input(d["input"]))))
        print(f"    old {d['field']}:\n{_indent(_clip(show(d['old'])))}\n    new {d['field']}:\n{_indent(_clip(show(d['new'])))}")
    print(f"\nidentical  {100 * t['parity']:.1f}% of {t['same'] + t['different']:,} compared outputs"
          f"\naccepted   {t['accepted']:,}\nunstable   {t['unstable']:,} skipped\nreport     {report}")
    print("\nMigration check failed." if failed else "\nNothing broke.")
    return 1 if failed else 0


def _merge(path: Path, part: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    """Fold a run of a few probes into the last full result, so status stays whole."""
    if not path.exists():
        return part
    full = json.loads(path.read_text(encoding="utf-8"))
    fresh = {p["probe"]: p for p in part["probes"]}
    order = [p["name"] for p in cfg["probes"]]
    kept = {p["probe"]: p for p in full["probes"] if p["probe"] in order}
    kept.update(fresh)
    probes = [kept[n] for n in order if n in kept]
    t = {"cases": 0, "fields": 0, "same": 0, "different": 0, "accepted": 0, "unstable": 0, "stale": 0}
    for p in probes:
        if p["status"] == "stale":
            t["stale"] += 1
            continue
        t["cases"] += p["cases"]
        t["fields"] += p["fields"]
        t["same"] += p["same"]
        t["unstable"] += p["unstable"]
        t["different"] += len(p["differences"])
        t["accepted"] += len(p["accepted"])
    checked = t["same"] + t["different"]
    t["parity"] = round(t["same"] / checked, 6) if checked else 0.0
    return {**part, "totals": t, "probes": probes}


def _status(cfg: dict[str, Any]) -> dict[str, Any]:
    """Where a migration stands, read from files only: nothing is run."""
    d = Path(cfg["dir"])
    name = d.name
    base, res = d / ".migrate" / "baseline.json", d / ".migrate" / "results.json"
    out: dict[str, Any] = {"service": name, "ask": [], "phase": "", "next": ""}
    if not base.exists():
        out.update(phase="not recorded", next=f"mga record {d}")
        return out
    baseline = json.loads(base.read_text(encoding="utf-8"))
    for probe, fields in baseline.get("unstable", {}).items():
        for field, fixes in fields.items():
            if field in cfg["compare"] or any(field in p.get("compare", {}) for p in cfg["probes"] if p["name"] == probe):
                continue
            out["ask"].append(f"{probe} · {field} changes between runs of the old code: "
                              + (f"mask it with {fixes}?" if fixes else "may it be ignored?"))
    names = [p["name"] for p in cfg["probes"]]
    missing = [n for n in names if n not in baseline["probes"]]
    if missing:
        out.update(phase="probes added since the recording", next=f"mga record {d}")
        return out
    if not res.exists() or res.stat().st_mtime < base.stat().st_mtime:
        out.update(phase="recorded, not compared", next=f"mga compare {d} --brief")
        return out
    result = json.loads(res.read_text(encoding="utf-8"))
    t = result["totals"]
    out["parity"] = t["parity"]
    out["differences"] = t["different"]
    done = {p["probe"] for p in result["probes"]}
    stale = [p["probe"] for p in result["probes"] if p["status"] == "stale"] + [n for n in names if n not in done]
    failing = [p for p in result["probes"] if p["differences"]]
    if stale:
        out.update(phase=f"{len(stale)} probe(s) changed since the recording", next=f"mga record {d}")
    elif failing:
        p = failing[0]
        dd = p.get("smallest") or p["differences"][0]
        out.update(phase=f"{t['different']} difference(s) in {len(failing)} probe(s)",
                   next=f"make the new code match on probe {p['probe']!r} ({dd['field']}: old {_clip(show(dd['old']), 50)!r}, "
                        f"new {_clip(show(dd['new']), 50)!r}; input {_clip(json.dumps(dd['input'], ensure_ascii=False), 100)}), "
                        f"then mga compare {d} --probe {p['probe']} --brief")
    else:
        out.update(phase="nothing broke", next="")
    return out


def cmd_status(a) -> int:
    cfg = load(a.dir)
    cfgs = [load(c) for c in _children(cfg)] if "include" in cfg else [cfg]
    rows = [_status(c) for c in cfgs]
    env_bad: list[str] = []
    if "env" in cfg:
        try:
            env_bad = [f"{r['name']} ({envcheck.LABEL[r['status']]})" for r in envcheck.check(cfg) if r["status"] in envcheck.FAILING]
        except ConfigError as e:
            env_bad = [str(e)]
    try:
        for c in cfgs:
            for side in ("old", "new"):
                targets.secrets_in(c[side])
    except targets.TargetError as e:
        env_bad.append(str(e))
    asks = [f"{r['service']}: {q}" for r in rows for q in r["ask"]] + [f"environment: {b}" for b in env_bad]
    nxt = next((r["next"] for r in rows if r["next"]), "")
    if not nxt and env_bad:
        nxt = "get the missing settings from a person, then mga env"
    done = not nxt and not asks
    if a.json:
        print(json.dumps({"services": rows, "ask": asks, "next": nxt, "done": done}, ensure_ascii=False))
        return 0 if done else 1
    for r in rows:
        par = f" · {100 * r['parity']:.1f}% identical" if "parity" in r else ""
        print(f"{'✓' if r['phase'] == 'nothing broke' else '•'} {r['service']}: {r['phase']}{par}")
    if asks:
        print("\nNeeds a person:")
        for q in asks:
            print(f"  - {q}")
    print("\nNext: " + (nxt or ("answer the points above" if asks else "nothing; the migration is verified")))
    return 0 if done else 1


def cmd_accept(a) -> int:
    cfg = load(a.dir)
    path = Path(cfg["dir"]) / "migrate.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if a.probe not in [p["name"] for p in raw["probes"]]:
        raise ConfigError(f"no probe named {a.probe!r}")
    entry = {"probe": a.probe, **({"field": a.field} if a.field else {}), "reason": a.reason}
    raw.setdefault("accept", []).append(entry)
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Recorded in {path}: {a.probe}{' · ' + a.field if a.field else ''} may differ, because {a.reason}")
    return 0


def cmd_skill(a) -> int:
    text = (resources.files("migrate_harness") / "skill" / "SKILL.md").read_text(encoding="utf-8")
    if not a.install:
        print(text)
        return 0
    dest = Path(a.install) / ".claude" / "skills" / "migrate-anything"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "SKILL.md").write_text(text, encoding="utf-8")
    print(f"Installed {dest}/SKILL.md")
    agents = Path(a.install) / "AGENTS.md"
    block = (resources.files("migrate_harness") / "skill" / "AGENTS_BLOCK.md").read_text(encoding="utf-8")
    existing = agents.read_text(encoding="utf-8") if agents.exists() else ""
    if "migrate-anything" not in existing:
        agents.write_text((existing.rstrip() + "\n\n" if existing else "") + block, encoding="utf-8")
        print(f"Added the Migrate-Anything block to {agents}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mga", description="Migrate-Anything: migrate anything, prove nothing broke.")
    p.add_argument("--version", action="version", version=f"migrate-anything {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="create a starter project with a tiny migration to try")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("record", help="run the old implementation on every probe and save what it does")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--strict", action="store_true", help="exit 1 when an output is unstable")
    s.set_defaults(fn=cmd_record)

    s = sub.add_parser("compare", help="replay the recorded cases on the new implementation; exit 1 on any difference")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--new", metavar="JSON", help="compare this target instead of \"new\" in migrate.json")
    s.add_argument("--report", metavar="FILE", help="where to write the HTML report")
    s.add_argument("--strict", action="store_true", help="also fail on unstable outputs")
    s.add_argument("--no-shrink", action="store_true", help="do not search for the smallest failing input")
    s.add_argument("--probe", action="append", metavar="NAME", help="replay only this probe (repeatable)")
    s.add_argument("--brief", action="store_true", help="one line per failing probe, for agents and logs")
    s.add_argument("--json", action="store_true", help="print results as JSON")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("status", help="where the migration stands and the one next step; reads files, runs nothing")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("env", help="compare the old and new environment variables without showing values; exit 1 if any is missing")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_env)

    s = sub.add_parser("accept", help="record a deliberate change, with the reason")
    s.add_argument("dir", nargs="?", default=".")
    s.add_argument("probe")
    s.add_argument("--field", help="only this output (stdout, status, file:name, ...); default: the whole probe")
    s.add_argument("--reason", required=True)
    s.set_defaults(fn=cmd_accept)

    s = sub.add_parser("skill", help="print the coding-agent skill, or install it into a project")
    s.add_argument("--install", metavar="DIR", help="write .claude/skills/migrate-anything and an AGENTS.md block")
    s.set_defaults(fn=cmd_skill)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
