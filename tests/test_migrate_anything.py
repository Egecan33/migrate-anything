import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from migrate_harness import core, envcheck, gen, targets
from migrate_harness.cli import main

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
FIRST = {
    "invoice-cli": {"command": ["python3", "first_port/invoice.py"]},
    "catalog-api": {"serve": ["python3", "first_port/server.py", "${port}"]},
    "shipping-lib": {"python": "shipping:quote", "path": "first_port"},
}
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def project(tmp_path, cfg, files=None):
    for name, text in (files or {}).items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    (tmp_path / "migrate.json").write_text(json.dumps(cfg))
    return tmp_path


def example(tmp_path, name):
    dest = tmp_path / name
    shutil.copytree(EXAMPLES / name, dest, ignore=shutil.ignore_patterns(".migrate", "__pycache__"))
    return dest


def run(d):
    cfg = core.load(d)
    base = core.record(cfg)
    core.save_baseline(cfg, base)
    return cfg, base


# ---- generators ---------------------------------------------------------------


def test_cases_repeat_for_a_seed_and_change_with_it():
    fuzz = {"n": {"int": [0, 1000]}, "s": {"text": {"max": 8}}}
    assert gen.cases(fuzz, 50, "a") == gen.cases(fuzz, 50, "a")
    assert gen.cases(fuzz, 50, "a") != gen.cases(fuzz, 50, "b")


def test_edge_values_come_first():
    first = [c["n"] for c in gen.cases({"n": {"int": [-5, 5]}}, 6, 1)]
    assert {-5, 0, 5} <= set(first)


def test_every_generator_stays_inside_its_spec():
    fuzz = {"i": {"int": [3, 9]}, "f": {"float": [0, 2]}, "c": {"choice": ["a", "b"]}, "b": {"bool": True},
            "t": {"text": {"max": 5, "alphabet": "digits"}}, "l": {"list": {"of": {"int": [0, 1]}, "max": 3}},
            "d": {"date": ["2024-01-01", "2024-12-31"]}}
    for c in gen.cases(fuzz, 300, 4):
        assert 3 <= c["i"] <= 9 and 0 <= c["f"] <= 2 and c["c"] in "ab" and isinstance(c["b"], bool)
        assert len(c["t"]) <= 5 and (c["t"] == "" or c["t"].isdigit())
        assert len(c["l"]) <= 3 and "2024-01-01" <= c["d"] <= "2024-12-31"


def test_a_bad_spec_is_refused():
    with pytest.raises(gen.SpecError):
        gen.check({"integer": [0, 1]})


def test_fill_keeps_the_type_of_a_lone_placeholder():
    assert gen.fill({"call": ["${n}", "x${n}"]}, {"n": 7}) == {"call": [7, "x7"]}


def test_simpler_values_are_simpler():
    assert 0 in gen.simpler({"int": [-10, 10]}, 9)
    assert all(len(s) < 4 or s != "abcd" for s in gen.simpler({"text": {"max": 9}}, "abcd"))


# ---- comparing ----------------------------------------------------------------


def test_compare_modes():
    assert core.same('{"a": 1, "b": 2}', '{"b": 2, "a": 1}', "json")
    assert not core.same('{"a": 1}', '{"a": 2}', "json")
    assert core.same('{"a": 1.0}', '{"a": 1.0000001}', "json", 1e-6)
    assert core.same("b\na", "a\nb", "unordered") and not core.same("b\na", "a\nb", "exact")
    assert core.same("x  \ny\n", "x\ny", "trimmed")
    assert core.same("anything", "else", "ignore")
    assert not core.same("1", 1, "exact")


def test_masks_replace_what_changes_between_runs():
    text = core.mask("at 2026-12-14T10:22:31.123Z id 3f2b8c1e-1a2b-4c3d-8e9f-0123456789ab took 12 ms", ["timestamps", "uuids", "durations"])
    assert text == "at <TIME> id <UUID> took <DURATION>"


# ---- the shipped examples -------------------------------------------------------


@pytest.mark.parametrize("name", [pytest.param("invoice-cli", marks=needs_node), "catalog-api", "shipping-lib"])
def test_the_checked_port_matches_and_the_first_port_does_not(tmp_path, name):
    d = example(tmp_path, name)
    cfg, base = run(d)
    assert not base["unstable"]
    good = core.compare(cfg, base)
    assert good["totals"]["different"] == 0 and good["totals"]["parity"] == 1.0
    cfg["new"] = FIRST[name]
    bad = core.compare(cfg, base, shrink=False)
    assert bad["totals"]["different"] > 0 and bad["totals"]["parity"] < 1.0


def test_the_smallest_failing_input_is_small(tmp_path):
    d = example(tmp_path, "shipping-lib")
    cfg, base = run(d)
    cfg["new"] = FIRST["shipping-lib"]
    probe = next(p for p in core.compare(cfg, base)["probes"] if p["probe"] == "any-quote")
    s = probe["smallest"]
    assert s["old"] != s["new"]
    assert abs(s["values"]["weight"]) <= 5 and s["values"]["zone"] in ("TR", "USA")
    again_old = targets.run(cfg["old"], [s["input"]], d)[0]
    again_new = targets.run(cfg["new"], [s["input"]], d)[0]
    assert again_old[s["field"]] != again_new.get(s["field"])


def test_a_recording_is_the_same_twice(tmp_path):
    d = example(tmp_path, "shipping-lib")
    cfg = core.load(d)
    assert core.record(cfg) == core.record(cfg)


@needs_node
def test_an_accepted_change_is_listed_and_does_not_fail(tmp_path):
    d = example(tmp_path, "invoice-cli")
    cfg, base = run(d)
    result = core.compare(cfg, base)
    assert result["totals"]["accepted"] == 1 and result["probes"][3]["status"] == "accepted"
    cfg["accept"] = []
    assert core.compare(cfg, base)["totals"]["different"] == 1


# ---- behaviour of the harness ---------------------------------------------------

CLOCK = "import datetime, sys\nprint('started', datetime.datetime.now().isoformat())\nprint('sum', int(sys.argv[1]) + 1)\n"


def test_output_that_changes_between_runs_is_found_and_a_mask_fixes_it(tmp_path):
    cfg = {"old": {"command": [sys.executable, "tool.py"]}, "new": {"command": [sys.executable, "tool.py"]},
           "probes": [{"name": "sum", "args": ["4"]}]}
    d = project(tmp_path, cfg, {"tool.py": CLOCK})
    _, base = run(d)
    assert base["unstable"] == {"sum": {"stdout": ["timestamps"]}}
    assert core.compare(core.load(d), base)["totals"]["unstable"] == 1
    cfg["mask"] = ["timestamps"]
    d = project(tmp_path, cfg)
    loaded, base = run(d)
    assert not base["unstable"] and "<TIME>" in base["probes"]["sum"][0]["observed"]["stdout"]
    assert core.compare(loaded, base)["totals"]["different"] == 0


def test_a_changed_probe_is_reported_as_stale(tmp_path):
    cfg = {"old": {"command": [sys.executable, "-c", "print(1)"]}, "new": {"command": [sys.executable, "-c", "print(1)"]},
           "probes": [{"name": "p", "args": ["a"]}]}
    loaded, base = run(project(tmp_path, cfg))
    loaded["probes"][0]["args"] = ["b"]
    result = core.compare(loaded, base)
    assert result["probes"][0]["status"] == "stale" and result["totals"]["stale"] == 1


def test_files_exit_codes_and_stderr_are_observed(tmp_path):
    tool = "import sys\nopen('out.txt','w').write(open(sys.argv[1]).read().upper())\nsys.stderr.write('warn\\n')\nsys.exit(3)\n"
    d = project(tmp_path, {"old": {"command": [sys.executable, "tool.py"]}, "new": {"command": [sys.executable, "tool.py"]},
                           "probes": [{"name": "p", "args": ["in.txt"], "files": {"in.txt": "abc"}}]}, {"tool.py": tool})
    _, base = run(d)
    assert base["probes"]["p"][0]["observed"] == {"exit": 3, "stdout": "", "stderr": "warn\n", "file:out.txt": "ABC"}


def test_a_crash_in_the_new_function_is_a_difference_not_a_stop(tmp_path):
    files = {"old/m.py": "def f(x):\n    return x * 2\n", "new/m.py": "import os\ndef f(x):\n    if x == 3:\n        os._exit(1)\n    return x * 2\n"}
    d = project(tmp_path, {"old": {"python": "m:f", "path": "old"}, "new": {"python": "m:f", "path": "new"},
                           "probes": [{"name": "p", "call": ["${x}"], "fuzz": {"x": {"choice": [1, 2, 3, 4, 5]}}, "cases": 5}]}, files)
    cfg, base = run(d)
    result = core.compare(cfg, base, shrink=False)
    assert result["totals"]["different"] >= 1 and result["totals"]["cases"] == 5
    assert all(x["values"]["x"] == 3 for x in result["probes"][0]["differences"])


def test_config_mistakes_get_a_clear_message(tmp_path):
    with pytest.raises(core.ConfigError, match="mga init"):
        core.load(tmp_path)
    for bad, word in [({"old": {"command": ["a"]}, "new": {"python": "m:f"}, "probes": [{"name": "p"}]}, "comparable"),
                      ({"old": {"command": ["a"]}, "new": {"command": ["a"]}, "probes": [{"name": "p"}], "colour": 1}, "unknown key"),
                      ({"old": {"command": ["a"]}, "new": {"command": ["a"]}, "probes": [{"name": "p"}, {"name": "p"}]}, "twice"),
                      ({"old": {"command": ["a"]}, "new": {"command": ["a"]}, "probes": [{"name": "p"}], "mask": ["x"]}, "unknown mask")]:
        with pytest.raises(core.ConfigError, match=word):
            core.load(project(tmp_path, bad))


# ---- platforms, secrets, several services ---------------------------------------


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_service_running_elsewhere_is_compared_through_its_url(tmp_path):
    d = example(tmp_path, "catalog-api")
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(d / "old" / "server.py"), str(port)])
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        raw = json.loads((d / "migrate.json").read_text())
        raw["old"] = {"url": f"http://127.0.0.1:{port}"}
        (d / "migrate.json").write_text(json.dumps(raw))
        cfg, base = run(d)
        assert core.compare(cfg, base)["totals"]["different"] == 0
        cfg["new"] = FIRST["catalog-api"]
        assert core.compare(cfg, base, shrink=False)["totals"]["different"] > 0
    finally:
        proc.kill()


def test_secret_values_never_reach_the_disk(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MGA_TEST_TOKEN", "s3cr3t-value-42")
    echo = [sys.executable, "-c", "import sys; print('token is', sys.argv[1])", "${env:MGA_TEST_TOKEN}"]
    d = project(tmp_path, {"old": {"command": echo}, "new": {"command": echo}, "probes": [{"name": "p"}]})
    assert main(["record", str(d)]) == 0 and main(["compare", str(d)]) == 0
    written = "".join(p.read_text() for p in (d / ".migrate").iterdir()) + capsys.readouterr().out
    assert "s3cr3t-value-42" not in written and "<SECRET:MGA_TEST_TOKEN>" in written
    monkeypatch.delenv("MGA_TEST_TOKEN")
    assert main(["record", str(d)]) == 2
    assert "MGA_TEST_TOKEN is not set" in capsys.readouterr().err


def test_env_check_names_what_is_missing_without_showing_values(tmp_path, capsys):
    d = project(tmp_path, {"title": "t", "include": ["a"], "env": {"old": "old.env", "new": "new.env", "may_differ": ["DB"]}},
                {"old.env": "export API_KEY='hunter2-old'\nDB=one\nSMTP=mail\nEMPTY=x\nSAME=1\n# note\n",
                 "new.env": '{"DB": "two", "SMTP": "other", "EMPTY": "", "SAME": "1", "EXTRA": "y"}'})
    rows = {r["name"]: r["status"] for r in envcheck.check(core.load(d))}
    assert rows == {"API_KEY": "missing", "DB": "may_differ", "SMTP": "differs", "EMPTY": "empty", "SAME": "same", "EXTRA": "only_in_new"}
    assert main(["env", str(d)]) == 1
    out = capsys.readouterr().out
    assert "API_KEY" in out and "hunter2" not in out and "mail" not in out


def test_the_cutover_board_covers_every_service(tmp_path, capsys):
    for name in ("catalog-api", "shipping-lib"):
        example(tmp_path, name)
    shutil.copytree(EXAMPLES / "env", tmp_path / "env")
    raw = json.loads((EXAMPLES / "migrate.json").read_text())
    raw["include"] = ["catalog-api", "shipping-lib"]
    (tmp_path / "migrate.json").write_text(json.dumps(raw))
    assert main(["status", str(tmp_path)]) == 1
    assert "mga record" in capsys.readouterr().out
    assert main(["record", str(tmp_path)]) == 0
    assert main(["compare", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Ready to cut over." in out and (tmp_path / ".migrate" / "report.html").exists()
    assert main(["status", str(tmp_path)]) == 0
    ship = json.loads((tmp_path / "shipping-lib" / "migrate.json").read_text())
    ship["new"] = FIRST["shipping-lib"]
    (tmp_path / "shipping-lib" / "migrate.json").write_text(json.dumps(ship))
    assert main(["compare", str(tmp_path), "--no-shrink"]) == 1
    assert "Not ready to cut over." in capsys.readouterr().out


# ---- the command ----------------------------------------------------------------


def test_the_starter_project_shows_a_difference_out_of_the_box(tmp_path, capsys):
    d = tmp_path / "m"
    assert main(["init", str(d)]) == 0
    assert main(["record", str(d)]) == 0
    assert main(["compare", str(d)]) == 1
    out = capsys.readouterr().out
    assert "smallest input that still differs" in out and "Migration check failed." in out
    report = (d / ".migrate" / "report.html").read_text()
    assert "Smallest input that still differs" in report and "<script" not in report


def test_status_names_the_next_step_and_brief_output_stays_short(tmp_path, capsys):
    d = tmp_path / "m"
    main(["init", str(d)])
    capsys.readouterr()
    assert main(["status", str(d)]) == 1
    assert "mga record" in capsys.readouterr().out
    main(["record", str(d)])
    capsys.readouterr()
    assert main(["status", str(d)]) == 1
    assert "mga compare" in capsys.readouterr().out
    assert main(["compare", str(d), "--brief"]) == 1
    brief = capsys.readouterr().out
    assert len(brief) < 400 and brief.splitlines()[-1].startswith("FAIL")
    assert main(["status", str(d), "--json"]) == 1
    status = json.loads(capsys.readouterr().out)
    assert "any-title" in status["next"] and not status["done"]
    assert main(["compare", str(d), "--probe", "plain-title", "--brief"]) == 1  # the other probes still fail
    assert main(["compare", str(d), "--probe", "nope"]) == 2


def test_accept_records_the_reason_and_the_check_then_passes(tmp_path, capsys):
    d = tmp_path / "m"
    main(["init", str(d)])
    main(["record", str(d)])
    assert main(["accept", str(d), "any-title", "--field", "result", "--reason", "slugs are ASCII only from now on"]) == 0
    assert main(["compare", str(d)]) == 0
    out = capsys.readouterr().out
    assert "Nothing broke." in out
    assert json.loads((d / "migrate.json").read_text())["accept"][0]["reason"] == "slugs are ASCII only from now on"


def test_the_skill_installs_into_a_project(tmp_path, capsys):
    assert main(["skill", "--install", str(tmp_path)]) == 0
    assert (tmp_path / ".claude" / "skills" / "migrate-anything" / "SKILL.md").read_text().startswith("---\nname: migrate-anything")
    assert "mga status" in (tmp_path / "AGENTS.md").read_text()
    main(["skill", "--install", str(tmp_path)])
    assert (tmp_path / "AGENTS.md").read_text().count("## Migrations (migrate-anything)") == 1


# ---- probes with several steps ----------------------------------------------------

NOTES = r'''
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
FIRST_ID, BUG, SPACE = int(sys.argv[2]), sys.argv[3] == "bug", sys.argv[3] == "spaced"
NOTES = {}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, status, obj, extra=None):
        data = json.dumps(obj, indent=2 if SPACE else None).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        nid = FIRST_ID + len(NOTES)
        NOTES[nid] = {"title": body["title"] if BUG else body["title"].strip(), "done": False}
        self.send(201, {"id": nid}, {"Location": f"/notes/{nid}"})
    def do_GET(self):
        raw = self.path.rsplit("/", 1)[-1]
        if raw.isdigit() and int(raw) in NOTES:
            self.send(200, NOTES[int(raw)])
        else:
            self.send(404, {"error": "not found"})
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def notes_project(tmp_path, probes):
    cfg = {"old": {"serve": ["python3", "notes.py", "${port}", "1", "-"]},
           "new": {"serve": ["python3", "notes.py", "${port}", "500", "spaced"]},
           "compare": {"body": "json"}, "probes": probes}
    return project(tmp_path, cfg, {"notes.py": NOTES})


def test_a_probe_can_create_then_read_what_it_created(tmp_path):
    def create_then_read(title):
        return [{"method": "POST", "path": "/notes", "body": {"title": title}, "save": {"id": "json:id", "where": "header:Location"}},
                {"path": "/notes/${id}"},
                {"path": "${where}"}]
    d = notes_project(tmp_path, [
        {"name": "create-then-read", "steps": create_then_read(" Milk "), "compare": {"1.body": "ignore", "1.header:location": "ignore"}},
        {"name": "any-title", "steps": create_then_read("${title}"), "compare": {"1.body": "ignore", "1.header:location": "ignore"},
         "fuzz": {"title": {"choice": ["a", " padded ", "", "é "]}}, "cases": 4},
    ])
    cfg = core.load(d)
    cfg["headers"] = ["Location"]
    base = core.record(cfg)
    first = base["probes"]["create-then-read"][0]["observed"]
    assert first["1.status"] == 201 and first["2.status"] == 200 and first["3.status"] == 200
    assert first["1.header:location"] == "/notes/1"
    # The new side numbers its notes from 500 and indents its JSON; each side reads back its own note.
    good = core.compare(cfg, base)
    assert good["totals"]["different"] == 0 and good["totals"]["same"] > 0
    cfg["new"] = {"serve": ["python3", "notes.py", "${port}", "500", "bug"]}
    bad = core.compare(cfg, base)
    fields = {d["field"] for p in bad["probes"] for d in p["differences"]}
    assert fields == {"2.body", "3.body"}
    assert next(p for p in bad["probes"] if p["probe"] == "any-title")["smallest"]["values"]["title"] in (" padded ", "é ")


def test_a_value_that_cannot_be_saved_stops_the_steps_the_same_way_on_both_sides(tmp_path):
    d = notes_project(tmp_path, [{"name": "p", "steps": [
        {"method": "POST", "path": "/notes", "body": {"title": "x"}, "save": {"id": "json:missing.0"}},
        {"path": "/notes/${id}"}], "compare": {"1.body": "ignore"}}])
    cfg = core.load(d)
    obs = core.record(cfg)["probes"]["p"][0]["observed"]
    assert obs["2.status"] == "not sent: step 1 gave no value for id (json:missing.0)" and obs["2.body"] == ""
    assert core.compare(cfg, core.record(cfg))["totals"]["different"] == 0


def test_steps_are_checked_when_the_config_loads(tmp_path):
    serve = {"serve": ["python3", "s.py"]}
    for probe, word in [({"name": "p", "steps": []}, "at least one step"),
                        ({"name": "p", "path": "/a", "steps": [{"path": "/a"}]}, "inside the steps"),
                        ({"name": "p", "steps": [{"path": "/a", "args": ["x"]}]}, "unknown key"),
                        ({"name": "p", "steps": [{"path": "/a", "save": {"id": "xml:id"}}]}, "save"),
                        ({"name": "p", "steps": [{"path": "/a", "save": {"n": "status"}}], "fuzz": {"n": {"int": [0, 1]}}}, "fuzz")]:
        with pytest.raises(core.ConfigError, match=word):
            core.load(project(tmp_path, {"old": serve, "new": serve, "probes": [probe]}))
    with pytest.raises(core.ConfigError, match="HTTP"):
        core.load(project(tmp_path, {"old": {"command": ["a"]}, "new": {"command": ["a"]},
                                     "probes": [{"name": "p", "steps": [{"path": "/a"}]}]}))


def test_saved_values_are_read_from_json_headers_status_and_body():
    obs = {"status": 201, "body": '{"items": [{"id": 7}]}', "header:location": "/x/7"}
    assert targets.pick(obs, "json:items.0.id") == 7
    assert targets.pick(obs, "header:Location") == "/x/7"
    assert targets.pick(obs, "status") == 201
    assert targets.pick(obs, "body") == obs["body"]
    assert targets.pick(obs, "json:items.3.id") is None and targets.pick({"body": "no"}, "json:id") is None


# ---- a service started fresh for every case ----------------------------------------

SHELF = r'''
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
STORE = sys.argv[2]  # "-" keeps the items in memory, anything else is a file
ITEMS = []
def items():
    if STORE == "-":
        return ITEMS
    return json.load(open(STORE)) if os.path.exists(STORE) else []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, status, obj):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(obj).encode())
    def do_POST(self):
        now = items() + [json.loads(self.rfile.read(int(self.headers["Content-Length"])))["title"]]
        if STORE == "-":
            ITEMS[:] = now
        else:
            json.dump(now, open(STORE, "w"))
        self.send(201, {})
    def do_GET(self):
        self.send(200, items())
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def shelf_lists(tmp_path, target):
    """What each of four add-then-list cases sees on the shelf."""
    side = {"serve": ["python3", "shelf.py", "${port}", "-"], **target}
    probe = {"name": "add-then-list", "fuzz": {"title": {"choice": ["a", "b", "c", "d"]}}, "cases": 4, "steps": [
        {"method": "POST", "path": "/items", "body": {"title": "${title}"}}, {"path": "/items"}]}
    cfg = core.load(project(tmp_path, {"old": side, "new": side, "probes": [probe]}, {"shelf.py": SHELF}))
    rows = core.record(cfg)["probes"]["add-then-list"]
    return [(r["values"]["title"], json.loads(r["observed"]["2.body"])) for r in rows]


def test_a_fresh_server_starts_every_case_with_an_empty_service(tmp_path):
    lists = shelf_lists(tmp_path, {"fresh": True})
    assert len(lists) == 4 and all(seen == [title] for title, seen in lists)


def test_without_fresh_a_case_sees_what_earlier_cases_left(tmp_path):
    assert [len(seen) for _, seen in shelf_lists(tmp_path, {})] == [1, 2, 3, 4]


def test_the_dir_placeholder_is_an_empty_folder_for_every_server_start(tmp_path):
    lists = shelf_lists(tmp_path, {"serve": ["python3", "shelf.py", "${port}", "${dir}/shelf.json"], "fresh": True})
    assert len(lists) == 4 and all(seen == [title] for title, seen in lists)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["migrate.json", "shelf.py"]


def test_fresh_is_refused_where_there_is_no_server_to_restart(tmp_path):
    url = {"url": "http://127.0.0.1:9", "fresh": True}
    with pytest.raises(core.ConfigError, match="fresh"):
        core.load(project(tmp_path, {"old": url, "new": url, "probes": [{"name": "home", "path": "/"}]}))


CHATTY = r'''
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        sys.stderr.write("x" * 4096 + "\n")
        sys.stderr.flush()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
'''


def test_a_server_that_logs_a_lot_keeps_answering(tmp_path):
    (tmp_path / "chatty.py").write_text(CHATTY)
    seen = targets.run({"serve": ["python3", "chatty.py", "${port}"]}, [{"path": "/"}] * 40, tmp_path, timeout=1)
    assert [o["status"] for o in seen] == [200] * 40


def test_a_server_that_dies_at_the_start_says_why(tmp_path):
    (tmp_path / "broken.py").write_text("raise SystemExit('no database')")
    with pytest.raises(targets.TargetError, match="no database"):
        targets.run({"serve": ["python3", "broken.py", "${port}"]}, [{"path": "/"}], tmp_path)
