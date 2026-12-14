"""Compare the environment of the old and the new deployment without showing a single value."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core import ConfigError

ORDER = ["missing", "empty", "differs", "only_in_new", "may_differ", "same", "ignored"]
LABEL = {"missing": "missing in new", "empty": "empty in new", "differs": "value differs", "only_in_new": "only in new",
         "may_differ": "differs (expected)", "same": "same", "ignored": "ignored"}
FAILING = ("missing", "empty", "differs")


def read_env(path: Path) -> dict[str, str]:
    """Read ``KEY=value`` lines (dotenv, with optional ``export`` and quotes) or a JSON object."""
    if not path.exists():
        raise ConfigError(f"{path} not found")
    text = path.read_text(encoding="utf-8")
    if text.lstrip().startswith("{"):
        try:
            return {str(k): "" if v is None else str(v) for k, v in json.loads(text).items()}
        except (json.JSONDecodeError, AttributeError) as e:
            raise ConfigError(f"{path}: expected a JSON object of names and values ({e})") from e
    out = {}
    for n, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ConfigError(f"{path}: line {n} is not NAME=value")
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def check(cfg: dict[str, Any]) -> list[dict[str, str]]:
    """One row per variable name: its status, never its value."""
    spec = cfg.get("env")
    if not isinstance(spec, dict) or "old" not in spec or "new" not in spec:
        raise ConfigError("migrate.json needs \"env\": {\"old\": \"<file>\", \"new\": \"<file>\"} for this command")
    extra = sorted(set(spec) - {"old", "new", "ignore", "may_differ"})
    if extra:
        raise ConfigError(f"env: unknown key(s) {extra}; allowed: old, new, ignore, may_differ")
    base = Path(cfg["dir"])
    old, new = read_env(base / spec["old"]), read_env(base / spec["new"])
    ignore, may = set(spec.get("ignore", [])), set(spec.get("may_differ", []))
    rows = []
    for name in sorted(set(old) | set(new)):
        if name in ignore:
            status = "ignored"
        elif name not in new:
            status = "missing"
        elif name not in old:
            status = "only_in_new"
        elif new[name] == "" and old[name] != "":
            status = "empty"
        elif old[name] == new[name]:
            status = "same"
        else:
            status = "may_differ" if name in may else "differs"
        rows.append({"name": name, "status": status})
    return sorted(rows, key=lambda r: (ORDER.index(r["status"]), r["name"]))
