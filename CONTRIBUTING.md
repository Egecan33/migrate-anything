# Contributing

```bash
git clone https://github.com/Egecan33/migrate-anything && cd migrate-anything
pip install -e . pytest
pytest -q
python scripts/readme_numbers.py --check
```

The most useful contribution is an example migration: a folder under `examples/` with `old/`, `first_port/` (an honest first attempt, differences included), `new/` (the port after `mga compare` passes) and a `migrate.json`. Add it to `EXAMPLES` in `scripts/readme_numbers.py` and in the tests.

House rules:

- Standard library only.
- A number in the README comes from `scripts/readme_numbers.py`; a claim comes with a run listed in `docs/VALIDATION.md`.
- Nothing that prints or stores a secret value.
