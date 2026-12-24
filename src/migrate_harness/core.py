"""Config, recording the old behaviour, comparing the new one, shrinking differences."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import gen, targets

TOP = {"title", "seed", "old", "new", "probes", "compare", "mask", "headers", "accept", "timeout", "float_tolerance", "repeats",
       "include", "env"}
PROBE = {"name", "args", "stdin", "env", "files", "method", "path", "headers", "body", "call", "kwargs", "fuzz", "cases", "compare", "steps"}
MODES = ("exact", "ignore", "json", "unordered", "trimmed")
MASKS = {
    "timestamps": (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<TIME>"),
    "dates": (re.compile(r"\b\d{4}-\d{2}-\d{2}\b"), "<DATE>"),
    "uuids": (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<UUID>"),
    "addresses": (re.compile(r"\b0x[0-9a-fA-F]{6,}\b"), "<ADDR>"),
    "durations": (re.compile(r"\b\d+(?:\.\d+)?\s?(?:ms|µs|us|ns|s|sec|seconds)\b"), "<DURATION>"),
    "epochs": (re.compile(r"\b1[5-9]\d{8}(?:\d{3})?\b"), "<EPOCH>"),
}
UNSTABLE = {"unstable": True}


class ConfigError(Exception):
    pass


# ---- config -------------------------------------------------------------------


def load(path: str | Path) -> dict[str, Any]:
    path = Path(path)
    if path.is_dir():
        path = path / "migrate.json"
    if not path.exists():
        raise ConfigError(f"{path} not found: run `mga init <folder>` to create a project")
    try:
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path}: not valid JSON ({e})") from e
    extra = sorted(set(cfg) - TOP)
    if extra:
        raise ConfigError(f"{path}: unknown key(s) {extra}; allowed: {sorted(TOP)}")
    if "include" in cfg:  # a roll-up of several services, each with its own migrate.json
        extra = sorted(set(cfg) - {"title", "include", "env"})
        if extra or not isinstance(cfg["include"], list) or not cfg["include"]:
            raise ConfigError(f"{path}: a roll-up holds only \"title\", \"include\" (a list of folders) and \"env\"")
        cfg["dir"] = str(path.parent.resolve())
        cfg.setdefault("title", path.parent.resolve().name)
        return cfg
    for side in ("old", "new"):
        if side not in cfg:
            raise ConfigError(f"{path}: \"{side}\" must describe how to run the {side} implementation")
        try:
            targets.kind(cfg[side])
        except targets.TargetError as e:
            raise ConfigError(f"{path}: {side}: {e}") from e
        if "fresh" in cfg[side] and "serve" not in cfg[side]:
            raise ConfigError(f"{path}: {side}: \"fresh\" restarts the server for every case, so it needs a serve target")
    if targets.family(cfg["old"]) != targets.family(cfg["new"]):
        raise ConfigError(f"{path}: old and new must be comparable: both command, both python, or each of them serve or url")
    cfg["dir"] = str(path.parent.resolve())
    cfg.setdefault("title", path.parent.resolve().name)
    cfg.setdefault("seed", 1)
    cfg.setdefault("timeout", 10)
    cfg.setdefault("repeats", 2)
    cfg.setdefault("float_tolerance", 0)
    cfg.setdefault("headers", [])
    cfg.setdefault("accept", [])
    cfg.setdefault("mask", [])
    cfg.setdefault("compare", {})
    bad = [m for m in cfg["mask"] if m not in MASKS]
    if bad:
        raise ConfigError(f"{path}: unknown mask(s) {bad}; available: {sorted(MASKS)}")
    for field, mode in cfg["compare"].items():
        if mode not in MODES:
            raise ConfigError(f"{path}: compare.{field} must be one of {list(MODES)}")
    if not cfg.get("probes"):
        raise ConfigError(f"{path}: \"probes\" must list at least one probe")
    names = set()
    for i, p in enumerate(cfg["probes"]):
        where = f"{path}: probe {i + 1}"
        if "name" not in p:
            raise ConfigError(f"{where} has no \"name\"")
        extra = sorted(set(p) - PROBE)
        if extra:
            raise ConfigError(f"{where} ({p['name']}): unknown key(s) {extra}")
        if p["name"] in names:
            raise ConfigError(f"{where}: the name {p['name']!r} is used twice")
        names.add(p["name"])
        for mode in p.get("compare", {}).values():
            if mode not in MODES:
                raise ConfigError(f"{where} ({p['name']}): compare modes are {list(MODES)}")
        try:
            for spec in p.get("fuzz", {}).values():
                gen.check(spec)
        except gen.SpecError as e:
            raise ConfigError(f"{where} ({p['name']}): {e}") from e
        if "steps" in p:
            _check_steps(cfg, p, where)
        if "fuzz" in p:
            p.setdefault("cases", 100)
    for a in cfg["accept"]:
        if not isinstance(a, dict) or "probe" not in a or not a.get("reason"):
            raise ConfigError(f"{path}: each accepted change needs \"probe\" and a \"reason\" (and optionally \"field\")")
        if a["probe"] not in names:
            raise ConfigError(f"{path}: accept names the unknown probe {a['probe']!r}")
    return cfg


def _check_steps(cfg: dict[str, Any], p: dict[str, Any], where: str) -> None:
    where = f"{where} ({p['name']})"
    if targets.family(cfg["old"]) != "http":
        raise ConfigError(f"{where}: \"steps\" are HTTP requests, so both sides must be serve or url")
    inside = sorted(set(p) & targets.STEP)
    if inside or set(p) & {"args", "stdin", "env", "files", "call", "kwargs"}:
        raise ConfigError(f"{where}: with \"steps\", put method, path, headers and body inside the steps")
    if not isinstance(p["steps"], list) or not p["steps"] or not all(isinstance(s, dict) for s in p["steps"]):
        raise ConfigError(f"{where}: \"steps\" must list at least one step (a request)")
    for i, step in enumerate(p["steps"], 1):
        extra = sorted(set(step) - targets.STEP)
        if extra:
            raise ConfigError(f"{where}: step {i} has unknown key(s) {extra}; allowed: {sorted(targets.STEP)}")
        for name, spec in step.get("save", {}).items():
            if not isinstance(spec, str) or not targets.SAVE.match(spec):
                raise ConfigError(f"{where}: step {i} save.{name} must be status, body, header:Name or json:path.to.value")
            if name in p.get("fuzz", {}):
                raise ConfigError(f"{where}: step {i} saves {name!r}, which is also a fuzz variable")


def expand(cfg: dict[str, Any], probe: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """The concrete cases of one probe, each with the fuzz values that made it."""
    body = {k: v for k, v in probe.items() if k not in ("name", "fuzz", "cases", "compare")}
    if "fuzz" not in probe:
        return [(body, {})]
    return [(gen.fill(body, values), values)
            for values in gen.cases(probe["fuzz"], probe["cases"], f"{cfg['seed']}:{probe['name']}")]


def observe(cfg: dict[str, Any], side: str, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        return targets.run(cfg[side], cases, Path(cfg["dir"]), cfg["timeout"], cfg["headers"])
    except targets.TargetError as e:
        raise ConfigError(f"{side}: {e}") from e


# ---- normalising and comparing --------------------------------------------------


def mask(value: Any, names: list[str]) -> Any:
    if isinstance(value, str):
        for n in names:
            pattern, token = MASKS[n]
            value = pattern.sub(token, value)
    return value


def mode_for(cfg: dict[str, Any], probe: dict[str, Any], field: str) -> str:
    """The most specific rule wins: ``2.header:etag``, ``2.header``, then the same without the step number."""
    plain = re.sub(r"^\d+\.", "", field)
    names = [field, field.split(":", 1)[0]] + ([plain, plain.split(":", 1)[0]] if plain != field else [])
    for table in (probe.get("compare", {}), cfg["compare"]):
        for name in names:
            if name in table:
                return table[name]
    return "exact"


def _loose(a: Any, b: Any, tol: float) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or abs(a - b) <= tol * max(1.0, abs(a), abs(b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_loose(a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_loose(x, y, tol) for x, y in zip(a, b))
    return a == b


def same(old: Any, new: Any, mode: str, tol: float = 0) -> bool:
    if mode == "ignore" or old == new:
        return True
    if old is None or new is None or not isinstance(old, str) or not isinstance(new, str):
        return False
    if mode == "trimmed":
        return [ln.rstrip() for ln in old.rstrip().split("\n")] == [ln.rstrip() for ln in new.rstrip().split("\n")]
    if mode == "unordered":
        return sorted(old.split("\n")) == sorted(new.split("\n"))
    if mode == "json":
        try:
            return _loose(json.loads(old), json.loads(new), tol)
        except ValueError:
            return False
    return False


# ---- record -------------------------------------------------------------------


def record(cfg: dict[str, Any]) -> dict[str, Any]:
    """Run the old implementation ``repeats`` times and keep what it does every time."""
    plan = [(p, expand(cfg, p)) for p in cfg["probes"]]
    flat = [case for _, cs in plan for case, _ in cs]
    runs = [observe(cfg, "old", flat) for _ in range(max(1, cfg["repeats"]))]
    baseline: dict[str, Any] = {"title": cfg["title"], "seed": cfg["seed"], "probes": {}}
    unstable: dict[str, dict[str, list[str]]] = {}
    at = 0
    for probe, cs in plan:
        rows = []
        for case, values in cs:
            seen = [r[at] for r in runs]
            at += 1
            obs = {}
            for field in sorted(set().union(*seen)):
                vals = [mask(o.get(field), cfg["mask"]) for o in seen]
                if all(v == vals[0] for v in vals):
                    obs[field] = vals[0]
                else:
                    obs[field] = UNSTABLE
                    raw = [o.get(field) for o in seen]
                    fixes = [m for m in MASKS if m not in cfg["mask"] and len({mask(v, [m]) for v in raw if isinstance(v, str)}) == 1
                             and all(isinstance(v, str) for v in raw)]
                    unstable.setdefault(probe["name"], {}).setdefault(field, [])
                    for m in fixes:
                        if m not in unstable[probe["name"]][field]:
                            unstable[probe["name"]][field].append(m)
            rows.append({"values": values, "case": case, "observed": obs})
        baseline["probes"][probe["name"]] = rows
    baseline["unstable"] = unstable
    return baseline


def baseline_path(cfg: dict[str, Any]) -> Path:
    return Path(cfg["dir"]) / ".migrate" / "baseline.json"


def save_baseline(cfg: dict[str, Any], baseline: dict[str, Any]) -> Path:
    path = baseline_path(cfg)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(baseline, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_baseline(cfg: dict[str, Any]) -> dict[str, Any]:
    path = baseline_path(cfg)
    if not path.exists():
        raise ConfigError(f"{path} not found: run `mga record` while the old implementation still works")
    return json.loads(path.read_text(encoding="utf-8"))


# ---- compare ------------------------------------------------------------------


def differing_fields(cfg, probe, old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    out = []
    for field in sorted(set(old) | set(new)):
        if old.get(field) == UNSTABLE:
            continue
        if not same(old.get(field), mask(new.get(field), cfg["mask"]), mode_for(cfg, probe, field), cfg["float_tolerance"]):
            out.append(field)
    return out


def compare(cfg: dict[str, Any], baseline: dict[str, Any], shrink: bool = True) -> dict[str, Any]:
    """Run the new implementation on the recorded cases and list every difference."""
    accepted = {(a["probe"], a.get("field")): a["reason"] for a in cfg["accept"]}
    results, totals = [], {"cases": 0, "fields": 0, "same": 0, "different": 0, "accepted": 0, "unstable": 0, "stale": 0}
    for probe in cfg["probes"]:
        name = probe["name"]
        rows = baseline["probes"].get(name)
        fresh = expand(cfg, probe)
        if rows is None or [r["case"] for r in rows] != [c for c, _ in fresh]:
            results.append({"probe": name, "status": "stale", "cases": len(fresh), "differences": [], "accepted": [],
                            "note": "the probe changed since `mga record`: record again"})
            totals["stale"] += 1
            continue
        observed = observe(cfg, "new", [r["case"] for r in rows])
        diffs, okd, n_fields, n_same, n_unstable = [], [], 0, 0, 0
        for i, (row, new) in enumerate(zip(rows, observed)):
            old = row["observed"]
            bad = differing_fields(cfg, probe, old, new)
            for field in sorted(set(old) | set(new)):
                if old.get(field) == UNSTABLE:
                    n_unstable += 1
                elif mode_for(cfg, probe, field) != "ignore":
                    n_fields += 1
                    n_same += field not in bad
            for field in bad:
                item = {"case": i, "field": field, "values": row["values"], "input": row["case"],
                        "old": old.get(field), "new": mask(new.get(field), cfg["mask"])}
                reason = accepted.get((name, field), accepted.get((name, None)))
                if reason:
                    okd.append({**item, "reason": reason})
                else:
                    diffs.append(item)
        entry = {"probe": name, "cases": len(rows), "fields": n_fields, "same": n_same, "unstable": n_unstable,
                 "differences": diffs, "accepted": okd,
                 "status": "different" if diffs else ("accepted" if okd else "same")}
        if diffs and shrink and "fuzz" in probe:
            entry["smallest"] = shrink_case(cfg, probe, diffs[0])
        results.append(entry)
        totals["cases"] += len(rows)
        totals["fields"] += n_fields
        totals["same"] += n_same
        totals["different"] += len(diffs)
        totals["accepted"] += len(okd)
        totals["unstable"] += n_unstable
    checked = totals["same"] + totals["different"]  # accepted changes are deliberate, so they are left out
    totals["parity"] = round(totals["same"] / checked, 6) if checked else 0.0
    return {"title": cfg["title"], "seed": cfg["seed"], "totals": totals, "probes": results}


def shrink_case(cfg: dict[str, Any], probe: dict[str, Any], diff: dict[str, Any], budget: int = 120) -> dict[str, Any] | None:
    """Make a failing fuzz input as small as it can be while old and new still disagree.

    Needs the old implementation to still run; returns None when it does not.
    """
    body = {k: v for k, v in probe.items() if k not in ("name", "fuzz", "cases", "compare")}
    field = diff["field"]

    def disagree(values: dict[str, Any]) -> tuple[bool, Any, Any]:
        case = gen.fill(body, values)
        old = observe(cfg, "old", [case])[0]
        new = observe(cfg, "new", [case])[0]
        o, n = mask(old.get(field), cfg["mask"]), mask(new.get(field), cfg["mask"])
        return (not same(o, n, mode_for(cfg, probe, field), cfg["float_tolerance"]), o, n)

    best = dict(diff["values"])
    try:
        still, old_v, new_v = disagree(best)
    except ConfigError:
        return None
    if not still:
        return None
    spent, progress = 1, True
    while progress and spent < budget:
        progress = False
        for name in sorted(best):
            for candidate in gen.simpler(probe["fuzz"][name], best[name]):
                if spent >= budget:
                    break
                spent += 1
                trial = {**best, name: candidate}
                still, o, n = disagree(trial)
                if still:
                    best, old_v, new_v, progress = trial, o, n, True
                    break
    return {"values": best, "input": gen.fill(body, best), "field": field, "old": old_v, "new": new_v, "runs": spent}
