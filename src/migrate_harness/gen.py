"""Input generators for fuzzed probes: edge cases first, then seeded random values.

Each generator also knows how to make a value *simpler*, which is what lets a
failing case be shrunk to the smallest input that still shows the difference.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Iterator

WORDS = ["apple", "Banana", "cherry", "delta", "Echo", "fig", "grape", "a", "I", "zebra", "10", "9", "x-ray", "naïve"]
ALPHABETS = {
    "ascii": "abcXYZ019 _-.,",
    "digits": "0123456789",
    "letters": "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "unicode": "aZ9 éßİıçñ日本😀́",
}
KINDS = ("int", "float", "choice", "text", "list", "date", "bool")


class SpecError(ValueError):
    pass


def kind_of(spec: Any) -> tuple[str, Any]:
    if not isinstance(spec, dict) or len(spec) != 1 or next(iter(spec)) not in KINDS:
        raise SpecError(f"a generator is one of {list(KINDS)} with its settings, e.g. {{\"int\": [0, 10]}}; got {spec!r}")
    return next(iter(spec.items()))


def check(spec: Any) -> None:
    """Raise SpecError when ``spec`` is not a usable generator."""
    kind, arg = kind_of(spec)
    if kind in ("int", "float"):
        if not (isinstance(arg, list) and len(arg) == 2 and arg[0] <= arg[1]):
            raise SpecError(f"{kind} needs [low, high], got {arg!r}")
    elif kind == "choice":
        if not (isinstance(arg, list) and arg):
            raise SpecError("choice needs a non-empty list")
    elif kind == "text":
        if not isinstance(arg, dict) or arg.get("alphabet", "ascii") not in (*ALPHABETS, "words"):
            raise SpecError(f"text needs {{\"max\": N, \"alphabet\": one of {[*ALPHABETS, 'words']}}}")
    elif kind == "list":
        if not isinstance(arg, dict) or "of" not in arg:
            raise SpecError("list needs {\"of\": <generator>, \"max\": N}")
        check(arg["of"])
    elif kind == "date":
        try:
            if date.fromisoformat(arg[0]) > date.fromisoformat(arg[1]):
                raise ValueError
        except Exception as e:  # noqa: BLE001
            raise SpecError(f"date needs [\"YYYY-MM-DD\", \"YYYY-MM-DD\"], got {arg!r}") from e


def edges(spec: Any) -> list[Any]:
    """The values most likely to expose a difference, tried before anything random."""
    kind, arg = kind_of(spec)
    if kind == "int":
        lo, hi = arg
        return _unique([v for v in (0, 1, -1, lo, hi, 10, 9, 100) if lo <= v <= hi])
    if kind == "float":
        lo, hi = arg
        return _unique([v for v in (0.0, 0.5, 1.5, 2.5, 0.005, 1.005, 2.675, 0.1, -0.5, float(lo), float(hi), 1e-9) if lo <= v <= hi])
    if kind == "choice":
        return list(arg)
    if kind == "bool":
        return [False, True]
    if kind == "text":
        cap = arg.get("max", 20)
        alpha = arg.get("alphabet", "ascii")
        if alpha == "words":
            out = ["", "a", "a a", "b a", "10 9", "Banana apple", "a  a", " a", "a\n", "a b a c b a"]
        elif alpha == "unicode":
            out = ["", "a", " ", "é", "İ", "ß", "😀", "é", "日本", "a😀b"]
        elif alpha == "digits":
            out = ["", "0", "7", "10", "007", "9" * min(cap, 12)]
        else:
            out = ["", "a", " ", "A", "a b", " a ", "a.b", "-1", "0", "a" * cap]
        return _unique([s for s in out if len(s) <= cap])
    if kind == "list":
        inner = edges(arg["of"])
        cap = arg.get("max", 6)
        out: list[Any] = [[]] + [[v] for v in inner[:3]]
        if cap >= 2 and len(inner) >= 2:
            out += [[inner[0], inner[0]], inner[:min(cap, 4)], list(reversed(inner[:min(cap, 4)]))]
        return out
    if kind == "date":
        lo, hi = date.fromisoformat(arg[0]), date.fromisoformat(arg[1])
        picks = [lo, hi, date(2024, 2, 29), date(2023, 12, 31), date(2024, 1, 1), date(2000, 2, 29)]
        return _unique([d.isoformat() for d in picks if lo <= d <= hi])
    raise SpecError(kind)


def sample(spec: Any, rng: random.Random) -> Any:
    kind, arg = kind_of(spec)
    if kind == "int":
        return rng.randint(arg[0], arg[1])
    if kind == "float":
        lo, hi = arg
        v = rng.uniform(lo, hi)
        r = rng.random()
        if r < 0.35:
            v = round(v) + rng.choice([0.5, 0.25, 0.125, 0.005, 0.045, 0.675])  # values that sit on a rounding boundary
        elif r < 0.7:
            v = round(v, rng.choice([0, 1, 2, 3]))
        return float(min(hi, max(lo, v)))
    if kind == "choice":
        return rng.choice(arg)
    if kind == "bool":
        return rng.random() < 0.5
    if kind == "text":
        cap = arg.get("max", 20)
        alpha = arg.get("alphabet", "ascii")
        if alpha == "words":
            n = rng.randint(0, max(1, cap // 5))
            text = rng.choice([" ", " ", "\n", "  "]).join(rng.choice(WORDS) for _ in range(n))
            return text[:cap]
        chars = ALPHABETS[alpha]
        return "".join(rng.choice(chars) for _ in range(rng.randint(0, cap)))
    if kind == "list":
        return [sample(arg["of"], rng) for _ in range(rng.randint(0, arg.get("max", 6)))]
    if kind == "date":
        lo, hi = date.fromisoformat(arg[0]), date.fromisoformat(arg[1])
        return (lo + timedelta(days=rng.randint(0, (hi - lo).days))).isoformat()
    raise SpecError(kind)


def cases(fuzz: dict[str, Any], count: int, seed: str) -> list[dict[str, Any]]:
    """``count`` assignments of the fuzz variables. The same seed gives the same cases."""
    names = sorted(fuzz)
    edge = {n: edges(fuzz[n]) for n in names}
    out, seen = [], set()
    # First: every edge value of every variable, the others held at their first edge.
    for n in names:
        for v in edge[n]:
            case = {m: (v if m == n else edge[m][0]) for m in names}
            key = repr(case)
            if key not in seen and len(out) < count:
                seen.add(key)
                out.append(case)
    i = 0
    while len(out) < count and i < count * 20:
        rng = random.Random(f"{seed}:{i}")
        i += 1
        case = {n: (rng.choice(edge[n]) if rng.random() < 0.25 else sample(fuzz[n], rng)) for n in names}
        key = repr(case)
        if key not in seen:
            seen.add(key)
            out.append(case)
    return out


def simpler(spec: Any, value: Any) -> Iterator[Any]:
    """Values simpler than ``value`` that the generator could also have produced, simplest first."""
    kind, arg = kind_of(spec)
    if kind == "int":
        lo, hi = arg
        zero = min(hi, max(lo, 0))
        for v in (zero, value // 2, value - 1 if value > zero else value + 1):
            if lo <= v <= hi and abs(v - zero) < abs(value - zero):
                yield v
    elif kind == "float":
        lo, hi = arg
        zero = min(hi, max(lo, 0.0))
        for v in (zero, float(round(value)), round(value, 1), round(value, 2), round(value, 3), value / 2):
            if lo <= v <= hi and v != value and (abs(v - zero) < abs(value - zero) or len(repr(v)) < len(repr(value))):
                yield v
    elif kind == "choice":
        yield from arg[:arg.index(value)] if value in arg else []
    elif kind == "bool":
        if value:
            yield False
    elif kind == "text":
        if value:
            yield ""
            half = len(value) // 2
            if half:
                yield value[:half]
                yield value[half:]
            for i in range(min(len(value), 12)):
                yield value[:i] + value[i + 1:]
            plain = "".join("a" if c.isalpha() and c != "a" else c for c in value)
            if plain != value:
                yield plain
    elif kind == "list":
        if value:
            yield []
            half = len(value) // 2
            if half:
                yield value[:half]
                yield value[half:]
            for i in range(min(len(value), 8)):
                yield value[:i] + value[i + 1:]
            for i in range(min(len(value), 8)):
                for v in simpler(arg["of"], value[i]):
                    yield value[:i] + [v] + value[i + 1:]
                    break


def fill(template: Any, values: dict[str, Any]) -> Any:
    """Put fuzz values into a probe. ``"${n}"`` alone keeps the value's type; inside text it is formatted."""
    if isinstance(template, str):
        if template.startswith("${") and template.endswith("}") and template[2:-1] in values:
            return values[template[2:-1]]
        for name, v in values.items():
            token = "${" + name + "}"
            if token in template:
                template = template.replace(token, v if isinstance(v, str) else _plain(v))
        return template
    if isinstance(template, list):
        return [fill(t, values) for t in template]
    if isinstance(template, dict):
        return {k: fill(v, values) for k, v in template.items()}
    return template


def _plain(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, list):
        return "\n".join(_plain(x) for x in v)
    return str(v)


def _unique(xs: list[Any]) -> list[Any]:
    out, seen = [], set()
    for x in xs:
        k = repr(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out
