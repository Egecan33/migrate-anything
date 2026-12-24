<h1 align="center">Migrate-Anything</h1>
<p align="center"><b>Migrate anything. Prove nothing broke.</b></p>
<p align="center">
Record what the old code does, replay it against the new code,<br>
and fail the build on any difference, with the smallest input that shows it.
</p>
<p align="center">
<a href="https://github.com/Egecan33/migrate-anything/actions/workflows/ci.yml"><img src="https://github.com/Egecan33/migrate-anything/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<img src="https://img.shields.io/badge/python-3.10%2B-blue" alt="Python 3.10+">
<img src="https://img.shields.io/badge/dependencies-0-brightgreen" alt="No dependencies">
<img src="https://img.shields.io/badge/license-MIT-green" alt="MIT">
</p>

<p align="center"><a href="https://egecan33.github.io/migrate-anything/"><img src="assets/report.png" alt="A migration report: 162 differences found in a first port, with the smallest failing input" width="820"></a></p>

A coding agent can port a service in an afternoon. The port reads well, the tests it wrote for itself pass, and three weeks later an invoice is off by a cent because JavaScript and Python round halves differently. Migrate-Anything gives the agent, and you, a harder judge: the old system itself.

```bash
pip install git+https://github.com/Egecan33/migrate-anything
mga init demo && mga record demo && mga compare demo
```

```text
status       probe        cases  differences  accepted
-----------  -----------  -----  -----------  --------
✓ same       plain-title  1      0            0
✓ same       long-title   1      0            0
✕ different  any-title    300    283          0

any-title: 283 difference(s); smallest input that still differs:
      { "call": ["é"] }
    old result:  "é"
    new result:  ""

Migration check failed.
```

Two hand-written checks pass. The 300 generated ones find that the rewrite drops every non-ASCII letter, and the answer comes back as one character.

## What it found in three ordinary ports

Each example ships the old code, a first port written the way a careful person or agent would write it, and the port after `mga compare` had its say. Every number below is printed by [`scripts/readme_numbers.py`](scripts/readme_numbers.py); CI fails if the table drifts from a fresh run.

<!-- numbers:start -->
| Example | Migration | Cases replayed | Differences in the first port | First port identical | Checked port identical |
|---|---|---|---|---|---|
| [invoice-cli](examples/invoice-cli) | JavaScript CLI → Python | 404 | 162 in 1 of 5 probes | 86.6% | 100.0%, 1 accepted |
| [catalog-api](examples/catalog-api) | if/else HTTP handler → route table | 332 | 363 in 10 of 11 probes | 72.7% | 100.0%, 0 accepted |
| [shipping-lib](examples/shipping-lib) | float branches → Decimal rate table | 1,503 | 1,113 in 1 of 4 probes | 63.0% | 100.0%, 0 accepted |
<!-- numbers:end -->

What was behind those differences:

- **invoice-cli**: `Math.round` sends halves up and Python's `round` sends them to the even neighbour; `parseInt("3 units")` is 3 and `int("3 units")` is an error; `"😀".length` is 2 in JavaScript, so padding and truncation shift; one sort was accidentally alphabetical (`10` before `9`), which the team chose to fix and [recorded as an accepted change](examples/invoice-cli/migrate.json).
- **catalog-api**: a trailing slash stopped matching, `POST` lost its `405` and `Allow` header, the content type grew a charset, a bad `limit` became a `500`, and half-up decimal rounding disagreed with the float rounding clients had been receiving.
- **shipping-lib**: `>` became `>=` at two weight boundaries, zero weight stopped raising, `" eu "` and `"USA"` stopped being understood, `express` came back as `0`/`1` where callers got `true`/`false`, and exact decimals moved some amounts by a cent.

Reports: [invoice first port](https://egecan33.github.io/migrate-anything/reports/invoice-cli-first-port.html) · [API first port](https://egecan33.github.io/migrate-anything/reports/catalog-api-first-port.html) · [library first port](https://egecan33.github.io/migrate-anything/reports/shipping-lib-first-port.html) · [all three after the fixes](https://egecan33.github.io/migrate-anything/reports/cutover.html)

## How it works

```text
 old system ──► mga record ──► .migrate/baseline.json      (run twice: anything that changes between runs is flagged)
                                        │
 new system ──► mga compare ◄───────────┘   every case replayed, field by field
                     │
                     ├─ exit 0: nothing broke
                     └─ exit 1: differences, each shrunk to the smallest input that still shows it
```

You describe both sides and the probes in one `migrate.json`:

```json
{
  "old": {"command": ["node", "old/invoice.js"]},
  "new": {"command": ["python3", "new/invoice.py"]},
  "probes": [
    {"name": "plain", "stdin": "Widget,2,3.50\n"},
    {"name": "any-line", "stdin": "${name},${qty},${price}\n", "cases": 400,
     "fuzz": {"name": {"text": {"max": 16, "alphabet": "unicode"}},
              "qty": {"int": [-3, 40]}, "price": {"float": [0, 500]}}}
  ]
}
```

| A side can be | Written as | Observed |
|---|---|---|
| a program in any language | `{"command": ["node", "tool.js"]}` | stdout, stderr, exit code, files it writes |
| a server started for the test | `{"serve": ["python3", "server.py", "${port}"]}` | status, body, chosen headers |
| a service already running on another platform, cloud or region | `{"url": "https://old.example.com"}` | status, body, chosen headers |
| a Python function | `{"python": "module:function", "path": "old"}` | return value, exception |

`serve` and `url` mix freely, so the old side can be the box in the old data centre and the new side a container on your laptop.

An HTTP probe can be several requests in a row, for behaviour that needs state: create a record, then read it back. `save` takes a value from a response (`json:id`, `header:Location`, `status` or `body`) and `${id}` puts it into later steps. Each side reads back what it created itself, so an old service that numbers from 1 and a new one that hands out other ids still compare. Fields are numbered by step (`1.status`, `2.body`), and a `compare` rule for `body` covers `2.body` too.

```json
{"name": "create-then-read", "compare": {"1.body": "ignore"}, "steps": [
  {"method": "POST", "path": "/notes", "body": {"title": "${title}"}, "save": {"id": "json:id"}},
  {"path": "/notes/${id}"}],
 "fuzz": {"title": {"text": {"max": 20, "alphabet": "unicode"}}}, "cases": 50}
```

A probe that lists or counts records needs a service that starts empty. `"fresh": true` on a `serve` target starts a new server for every case, and `${dir}` in its command or environment is an empty folder made for that server, a place for its database file:

```json
{"serve": ["python3", "server.py", "${port}", "--db", "${dir}/app.db"], "fresh": true}
```

## Built for an agent that works alone

A migration is long, and an agent that rereads everything each turn burns its context before the work is done. Three commands keep the loop small:

- `mga status` reads files, runs nothing, and prints where things stand and the one next step. It also lists what only a person can answer, so the agent asks one precise question and keeps working on the rest.
- `mga compare --brief` prints one line per failing probe: the field, old value, new value and the smallest input.
- `mga compare --probe NAME` replays one probe while the agent fixes it.

<!-- agent:start -->
| What the agent runs | Characters it reads |
|---|---|
| `mga status` | 256 |
| `mga compare --brief` | 164 |
| the same result as full JSON | 246,540 |
<!-- agent:end -->

Install the skill and the agent follows this loop without being told:

```bash
mga skill --install .     # writes .claude/skills/migrate-anything/SKILL.md and an AGENTS.md block
```

It works with Claude Code, Codex, Cursor, Gemini CLI and anything else that reads `AGENTS.md` or skills. The skill tells the agent to write probes before touching the new code, never to edit the baseline, never to loosen a comparison to get a pass, and when to stop and ask.

## Many services, many secrets

Large moves are rarely one program. A parent `migrate.json` rolls any number of services into one cutover board, and compares the settings of both environments by name:

```json
{
  "title": "Move to the new platform",
  "include": ["billing-api", "catalog-api", "worker"],
  "env": {"old": "env/old.env", "new": "env/new.env", "may_differ": ["DATABASE_URL", "REGION"]}
}
```

```text
status   service       checked      identical  detail
-------  ------------  -----------  ---------  ---------------------------
✓ ready  invoice-cli   404 cases    100.0%     0 difference(s), 1 accepted
✓ ready  catalog-api   332 cases    100.0%     0 difference(s), 0 accepted
✓ ready  shipping-lib  1,503 cases  100.0%     0 difference(s), 0 accepted
✓ ready  environment   7 variables

Every service behaves the same. Ready to cut over.
```

- `mga env` reports variables that are missing, empty or different in the new environment. It prints names and statuses only.
- Credentials for a live target are written as `${env:NAME}` and read from the environment at run time. In the baseline, results and reports each value appears as `<SECRET:NAME>`.
- Outputs that legitimately vary (timestamps, UUIDs, durations, memory addresses) are detected during `record`, and the matching mask is suggested by name.

## Commands

| Command | What it does |
|---|---|
| `mga init DIR` | a starter project with a small migration that fails in an instructive way |
| `mga record [DIR]` | run the old side on every case, twice, and save what it does |
| `mga compare [DIR]` | replay on the new side; exit 1 on any difference; write `.migrate/report.html` |
| `mga status [DIR]` | where the migration stands and the next step |
| `mga accept DIR PROBE --reason "..."` | record a deliberate change so it stops failing and stays visible in the report |
| `mga env [DIR]` | compare old and new settings without showing values |
| `mga skill [--install DIR]` | print or install the agent skill |

Comparison per field: `exact` (default), `json` (key order free, optional float tolerance), `unordered` (line order free), `trimmed` (trailing whitespace free), `ignore`.
Generators: `int`, `float` (biased towards rounding boundaries), `choice`, `text` (ascii, letters, digits, unicode, words), `list`, `date`, `bool`. Cases depend only on the seed, so a run on your machine and in CI replays the same inputs.

In CI:

```yaml
- run: pip install git+https://github.com/Egecan33/migrate-anything
- run: mga compare migration/ --strict
```

## How this was checked

[docs/VALIDATION.md](docs/VALIDATION.md) lists every run behind the claims on this page, and what the tool does not cover. [docs/DESIGN.md](docs/DESIGN.md) explains the choices.

## Related

[Balance-Anything](https://github.com/Egecan33/balance-anything) tunes game balance by simulation and [Puzzle-Anything](https://github.com/Egecan33/puzzle-anything) proves puzzle levels solvable, in the same spirit: give the agent a judge it cannot talk its way past. The name follows [Game-Anything](https://github.com/HKUDS/Game-Anything).

MIT licensed. Issues and example migrations are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
