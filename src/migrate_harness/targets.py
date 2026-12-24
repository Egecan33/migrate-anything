"""Run probes against one implementation and return what was observed.

Three kinds of target cover most migrations:

- ``command``: a program run once per case (any language).
- ``serve``: a server started once, then sent HTTP requests.
- ``url``: a service that is already running somewhere (another platform, another region).
- ``python``: a Python function called once per case, in its own process.

An observation is a flat dict of named fields (``stdout``, ``exit``,
``status``, ``result``, ...) so that every kind is compared the same way.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

Observation = dict[str, Any]

PY_RUNNER = r"""
import importlib, json, sys
sys.path.insert(0, sys.argv[1])
module, _, name = sys.argv[2].partition(":")
fn = importlib.import_module(module)
for part in name.split("."):
    fn = getattr(fn, part)
for line in sys.stdin:
    case = json.loads(line)
    out = {"result": None, "raises": None}
    try:
        value = fn(*case.get("call", []), **case.get("kwargs", {}))
        try:
            out["result"] = json.dumps(value, sort_keys=True, ensure_ascii=False)
        except (TypeError, ValueError):
            out["result"] = repr(value)
    except BaseException as e:
        out["raises"] = type(e).__name__
    sys.stdout.write("\x1e" + json.dumps(out) + "\n")
    sys.stdout.flush()
"""


class TargetError(Exception):
    pass


def kind(target: dict[str, Any]) -> str:
    found = [k for k in ("command", "serve", "url", "python") if k in target]
    if len(found) != 1:
        raise TargetError(f"a target needs exactly one of \"command\", \"serve\", \"url\" or \"python\"; got {sorted(target)}")
    return found[0]


def family(target: dict[str, Any]) -> str:
    """Targets of one family give the same kind of observation, so they can be compared."""
    k = kind(target)
    return "http" if k in ("serve", "url") else k


ENV_REF = re.compile(r"\$\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def secrets_in(target: dict[str, Any]) -> dict[str, str]:
    """Environment variables a target refers to as ``${env:NAME}``, with their values."""
    out = {}
    for name in ENV_REF.findall(json.dumps(target)):
        if name not in os.environ:
            raise TargetError(f"the environment variable {name} is not set (the target refers to ${{env:{name}}})")
        out[name] = os.environ[name]
    return out


def _resolve(value: Any, secrets: dict[str, str]) -> Any:
    if isinstance(value, str):
        return ENV_REF.sub(lambda m: secrets[m.group(1)], value)
    if isinstance(value, dict):
        return {k: _resolve(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, secrets) for v in value]
    return value


def _redact(obs: Observation, secrets: dict[str, str]) -> Observation:
    """Keep secret values out of everything that gets written to disk."""
    for field, v in obs.items():
        if isinstance(v, str):
            for name, secret in secrets.items():
                if secret and secret in v:
                    v = v.replace(secret, f"<SECRET:{name}>")
            obs[field] = v
    return obs


def run(target: dict[str, Any], cases: list[dict[str, Any]], base: Path, timeout: float = 10.0,
        headers: list[str] | None = None) -> list[Observation]:
    """Observe ``target`` on every case, in order."""
    k = kind(target)
    secrets = secrets_in(target)
    if secrets:
        target = _resolve(target, secrets)
        return [_redact(o, secrets) for o in _run(k, target, cases, base, timeout, headers)]
    return _run(k, target, cases, base, timeout, headers)


def _run(k: str, target: dict[str, Any], cases: list[dict[str, Any]], base: Path, timeout: float,
         headers: list[str] | None) -> list[Observation]:
    if k == "command":
        with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as pool:
            return list(pool.map(lambda c: _run_command(target, c, base, timeout), cases))
    if k == "serve":
        return _run_server(target, cases, base, timeout, headers or [])
    if k == "url":
        from urllib.parse import urlsplit
        u = urlsplit(target["url"])
        if u.scheme not in ("http", "https") or not u.hostname:
            raise TargetError(f"url must start with http:// or https://, got {target['url']!r}")
        where = (u.scheme, u.hostname, u.port, u.path.rstrip("/"), target.get("headers", {}))
        with ThreadPoolExecutor(target.get("parallel", 4)) as pool:
            return list(pool.map(lambda c: _request(where, c, timeout, headers or []), cases))
    return _run_python(target, cases, base, timeout)


# ---- command ------------------------------------------------------------------


def _argv(parts: list[str], base: Path) -> list[str]:
    """Make file arguments absolute, so the program can run from a scratch folder."""
    return [str((base / p).resolve()) if (base / p).is_file() else p for p in parts]


def _run_command(target: dict[str, Any], case: dict[str, Any], base: Path, timeout: float) -> Observation:
    with tempfile.TemporaryDirectory(prefix="mga-") as tmp:
        box = Path(tmp).resolve()
        given = case.get("files", {})
        for name, content in given.items():
            path = box / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        argv = _argv(target["command"], base) + [str(a) for a in case.get("args", [])]
        env = {**os.environ, "TZ": "UTC", "PYTHONHASHSEED": "0", **target.get("env", {}), **case.get("env", {})}
        obs: Observation = {}
        try:
            p = subprocess.run(argv, input=case.get("stdin", "").encode("utf-8"), capture_output=True, cwd=box,
                               env=env, timeout=timeout)
            obs["exit"] = p.returncode
            obs["stdout"] = _text(p.stdout, box)
            obs["stderr"] = _text(p.stderr, box)
        except subprocess.TimeoutExpired:
            obs.update(exit="timeout", stdout="", stderr="")
        except OSError as e:
            raise TargetError(f"could not run {argv[0]!r}: {e}") from e
        for path in sorted(box.rglob("*")):
            if path.is_file():
                name = path.relative_to(box).as_posix()
                data = path.read_bytes()
                if name in given and data == given[name].encode("utf-8"):
                    continue  # an input the program left alone
                obs[f"file:{name}"] = _text(data, box)
        return obs


def _text(data: bytes, box: Path | None = None) -> str:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return f"<{len(data)} bytes, sha256 {hashlib.sha256(data).hexdigest()[:16]}>"
    return text.replace(str(box), "<DIR>") if box else text


# ---- serve --------------------------------------------------------------------


_ports_lock = threading.Lock()
_ports_given: set[int] = set()


def _free_port() -> int:
    """A port nothing listens on, and that no other server of this run was given."""
    with _ports_lock:
        while True:
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            if port not in _ports_given:
                _ports_given.add(port)
                return port


def _run_server(target: dict[str, Any], cases: list[dict[str, Any]], base: Path, timeout: float,
                headers: list[str]) -> list[Observation]:
    def serve(group: list[dict[str, Any]]) -> list[Observation]:
        with _server(target, base) as port:
            where = ("http", "127.0.0.1", port, "", target.get("headers", {}))
            return [_request(where, c, timeout, headers) for c in group]

    if not target.get("fresh"):
        return serve(cases)
    with ThreadPoolExecutor(min(4, os.cpu_count() or 2)) as pool:  # a server per case, so no case sees another's data
        return [obs for group in pool.map(lambda c: serve([c]), cases) for obs in group]


@contextmanager
def _server(target: dict[str, Any], base: Path) -> Iterator[int]:
    """Start the server, wait until it listens, give its port, stop it."""
    port = _free_port()
    # The log goes to a file: a pipe nobody reads fills up and blocks a server that logs a lot.
    with tempfile.TemporaryDirectory(prefix="mga-", ignore_cleanup_errors=True) as tmp, tempfile.TemporaryFile() as log:
        def fill(value: str) -> str:
            return value.replace("${port}", str(port)).replace("${dir}", tmp)

        argv = [fill(a) for a in _argv(target["serve"], base)]
        env = {**os.environ, "TZ": "UTC", "PYTHONHASHSEED": "0", "PORT": str(port),
               **{k: fill(v) for k, v in target.get("env", {}).items()}}
        proc = subprocess.Popen(argv, cwd=base / target.get("cwd", "."), env=env, stdout=subprocess.DEVNULL, stderr=log)
        try:
            deadline = time.time() + target.get("startup", 10)
            while True:
                if proc.poll() is not None:
                    log.seek(0)
                    raise TargetError(f"the server exited at once: {log.read().decode('utf-8', 'replace')[-400:]}")
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    if time.time() > deadline:
                        raise TargetError(f"the server did not open port {port} within {target.get('startup', 10)}s") from None
                    time.sleep(0.05)
            yield port
        finally:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


STEP = {"method", "path", "headers", "body", "save"}
SAVE = re.compile(r"^(status|body|json:.+|header:.+)$")


def _request(where: tuple, case: dict[str, Any], timeout: float, headers: list[str]) -> Observation:
    if "steps" not in case:
        return _send(where, case, timeout, headers)[0]
    # Several requests in order, against the same running service. A value saved from one
    # response (an id, a Location) fills ``${name}`` in later steps, so each side reads back
    # what it created itself even when the two sides number things differently.
    from . import gen
    obs: Observation = {}
    saved: dict[str, Any] = {}
    stop = None
    for i, step in enumerate(case["steps"], 1):
        if stop:
            obs.update({f"{i}.status": stop, f"{i}.body": ""})
            continue
        got, raw = _send(where, gen.fill({k: v for k, v in step.items() if k != "save"}, saved), timeout, headers)
        obs.update({f"{i}.{k}": v for k, v in got.items()})
        for name, spec in step.get("save", {}).items():
            value = pick(raw, spec)
            if value is None:
                stop = f"not sent: step {i} gave no value for {name} ({spec})"
            else:
                saved[name] = value
    return obs


def pick(obs: Observation, spec: str) -> Any:
    """The value a step saves: ``status``, ``body``, ``header:Name`` or ``json:a.0.b``. None if absent."""
    if spec in ("status", "body"):
        return obs.get(spec)
    if spec.startswith("header:"):
        return obs.get("header:" + spec[7:].lower())
    try:
        value = json.loads(obs.get("body") or "")
    except ValueError:
        return None
    for part in spec[5:].split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.lstrip("-").isdigit() and -len(value) <= int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def _send(where: tuple, case: dict[str, Any], timeout: float, headers: list[str]) -> tuple[Observation, Observation]:
    """One request: the observation, and the same with every response header (for saving values)."""
    scheme, host, port, prefix, always = where
    body = case.get("body")
    if body is not None and not isinstance(body, str):
        body = json.dumps(body)
    conn = (http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection)(host, port, timeout=timeout)
    try:
        from urllib.parse import quote
        conn.request(case.get("method", "GET"), prefix + quote(case.get("path", "/"), safe="/?&=%+,;:@-._~"),
                     body=body.encode("utf-8") if body is not None else None, headers={**always, **case.get("headers", {})})
        r = conn.getresponse()
        obs: Observation = {"status": r.status, "body": _text(r.read())}
        raw = {**obs, **{f"header:{k.lower()}": v for k, v in r.getheaders()}}
        for h in headers:
            obs[f"header:{h.lower()}"] = r.getheader(h)
        return obs, raw
    except (OSError, http.client.HTTPException) as e:
        obs = {"status": f"no response ({type(e).__name__})", "body": ""}
        return obs, obs
    finally:
        conn.close()


# ---- python -------------------------------------------------------------------


def _run_python(target: dict[str, Any], cases: list[dict[str, Any]], base: Path, timeout: float) -> list[Observation]:
    exe = target.get("executable", sys.executable)
    root = str((base / target.get("path", ".")).resolve())
    out: list[Observation] = []
    todo = list(cases)
    while todo:  # one process handles many cases; a crash or hang costs only the case that caused it
        proc = subprocess.Popen([exe, "-c", PY_RUNNER, root, target["python"]], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=root,
                                env={**os.environ, "TZ": "UTC", "PYTHONHASHSEED": "0"})
        try:
            stdout, stderr = proc.communicate("".join(json.dumps(c) + "\n" for c in todo).encode("utf-8"),
                                              timeout=timeout * max(1, len(todo)) if len(todo) > 1 else timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            stdout, stderr = proc.communicate()
        lines = [ln[1:] for ln in stdout.decode("utf-8", "replace").split("\n") if ln.startswith("\x1e")]
        done = [json.loads(ln) for ln in lines]
        out.extend(done)
        todo = todo[len(done):]
        if todo and (proc.returncode != 0 or len(done) < len(lines) + 1):
            if not done and b"Error" in stderr and len(out) == 0:
                raise TargetError(f"could not call {target['python']}: {stderr.decode('utf-8', 'replace').strip()[-400:]}")
            out.append({"result": None, "raises": "<process died or hung>"})
            todo = todo[1:]
    return out
