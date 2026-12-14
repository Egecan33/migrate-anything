## Migrations (migrate-anything)

Ports, rewrites and platform moves in this project are checked with `mga` (https://github.com/Egecan33/migrate-anything).

- `mga status <dir>` says where a migration stands and the one next step. Run it before and after working on one.
- The old behaviour is recorded in `.migrate/baseline.json`; never edit it and never record it from the new code.
- A migration is done when `mga compare <dir>` exits 0. Deliberate changes are recorded with `mga accept ... --reason`.
- `mga env <dir>` compares old and new settings without printing values. Do not print secret values either.
