---
name: migrate-anything
description: Carry out a migration, port or rewrite and prove the behaviour did not change. Use when moving code between languages, frameworks, libraries, platforms, regions or servers, when replacing a legacy implementation, or when asked whether a rewrite is safe to ship. Records what the old system does, replays it against the new one, and reports every difference with the smallest input that shows it.
---

# Migrate-Anything

`mga` records what the old implementation does and replays the same cases against the new one. A migration is finished when `mga status` says "nothing broke", never when the new code looks right.

## The loop

Run `mga status <dir>` first, and again whenever you are unsure what to do. It reads files only, prints a few lines and names the one next step. Follow it.

1. **Install.** `pip install git+https://github.com/Egecan33/migrate-anything` (Python 3.10+, no dependencies). `mga init migration/` writes a working example to copy from.
2. **Describe both sides in `migrate.json`.** `old` and `new` are one of:
   - `{"command": ["node", "old/tool.js"]}`: a program run once per case, any language.
   - `{"serve": ["python3", "old/server.py", "${port}"]}`: a server started for the test. Add `"fresh": true` when cases must not see each other's records (lists, counts, unique names): every case gets a new server, and `${dir}` in the command or `env` is an empty folder for its database file.
   - `{"url": "https://old.example.com", "headers": {"Authorization": "Bearer ${env:OLD_TOKEN}"}}`: a service already running on another platform or region. `serve` and `url` can be mixed.
   - `{"python": "module:function", "path": "old"}`: a Python function.
3. **Write probes before touching the new code.** One probe per behaviour: `args`/`stdin`/`files` for commands, `method`/`path`/`body` for HTTP, `call`/`kwargs` for functions. For state (create, then read), an HTTP probe takes `"steps"`: a list of requests where `"save": {"id": "json:id"}` keeps a value and `${id}` uses it in a later step; fields become `1.status`, `2.body`. Add a fuzz probe for every input that takes free values:
   `{"name": "any-amount", "path": "/price?amount=${amount}", "fuzz": {"amount": {"float": [0, 1000]}}, "cases": 300}`.
   Generators: `int`, `float`, `choice`, `text` (`alphabet`: ascii, letters, digits, unicode, words), `list`, `date`, `bool`. Cover error paths, empty input and odd input, not only the happy path.
4. **Record while the old side still works.** `mga record <dir>`. If it reports unstable outputs, add the suggested name to `"mask"` (timestamps, dates, uuids, addresses, durations, epochs) or set that field to `"ignore"` under `"compare"`, then record again.
5. **Migrate in slices.** After each slice: `mga compare <dir> --brief`. For a failing probe it prints the smallest input that still differs; fix the new code for that input, then `mga compare <dir> --probe <name> --brief`. Finish with a full `mga compare <dir>`.
6. **Settings and secrets.** With `"env": {"old": "old.env", "new": "new.env"}`, `mga env <dir>` lists variables that are missing, empty or different in the new environment. Values are never printed; never print them yourself.
7. **Several services.** A parent `migrate.json` with `"include": ["api", "worker"]` makes `record`, `compare` and `status` cover all of them and print one cutover board.

## When to ask a person

Work on your own until one of these comes up, then ask one short question and continue with the rest meanwhile:

- `mga status` lists something under "Needs a person" (a missing secret or setting, an output that changes between runs).
- A difference looks like a bug in the old code that the new code should not copy. Ask whether to keep the old behaviour or change it. If they choose to change it: `mga accept <dir> <probe> --field <field> --reason "<their reason>"`.
- A probe needs access you do not have (credentials, a private network, a production URL).

Do not ask about anything the tool output already answers.

## Rules

- Never edit `.migrate/baseline.json`, and never record from the new implementation.
- Never loosen a comparison (`ignore`, masks, `float_tolerance`, `accept`) to make a check pass. Each one needs a reason a person agreed to.
- Compare modes: `exact` (default), `json` (key order free), `unordered` (line order free), `trimmed` (trailing space free), `ignore`.
- Secrets go in environment variables and are referenced as `${env:NAME}`; they are replaced by `<SECRET:NAME>` in everything written to disk.
- Report with the tool's numbers: cases replayed, percent identical, differences left, accepted changes with their reasons, and what the probes do not cover.
