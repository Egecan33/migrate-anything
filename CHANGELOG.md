# Changelog

## 0.2.0

- HTTP probes can chain requests with `steps`, for behaviour that needs state (create, then read). A step can `save` a value from its response (`json:path`, `header:Name`, `status`, `body`) and later steps use it as `${name}`, so each side reads back its own ids.
- `"fresh": true` on a `serve` target starts a new server for every case, so lists and counts compare. `${dir}` in the command or `env` is an empty folder for that server's files.
- Fixed: a `serve` target that wrote more than about 64 KB to stderr stopped answering, and the rest of its cases were recorded as "no response". If you recorded a baseline from a server that logs every request, record it again.

## 0.1.0

First release.

- `mga record`, `mga compare`, `mga status`, `mga accept`, `mga env`, `mga init`, `mga skill`.
- Targets: `command`, `serve`, `url`, `python`.
- Seeded input generators with edge values first, and shrinking of a failing input.
- Detection of outputs that change between runs, with mask suggestions.
- Roll-up of several services into one cutover board; environment comparison that shows names only.
- Agent skill and `AGENTS.md` block.
- Three example migrations, each with the old code, a first port and the checked port.
