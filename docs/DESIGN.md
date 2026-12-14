# Design notes

## The judge is the old system

A test suite written during a port checks what the author thought of. The old implementation encodes everything else: the rounding nobody documented, the header a client depends on, the error path. So the harness asks the old system first and treats its answers as the specification. This is characterization (or differential) testing, packaged so that a coding agent can run it without supervision.

## Record once, compare many times

`record` runs the old side and writes `.migrate/baseline.json`. `compare` never needs the old side again, so it works after the old system is switched off and it is fast enough to run after every slice of a port. The baseline is plain JSON and belongs in version control: a diff of it is a diff of behaviour.

Shrinking is the one feature that calls the old side again, because a smaller input needs a fresh answer from both. When the old side is gone, differences are still reported, unshrunk.

## Unstable outputs are found, not guessed

`record` runs every case twice (`"repeats"`). A field that differs between two runs of the same old code cannot be compared with anything, so it is marked unstable and left out of the score. If one of the built-in masks (timestamps, dates, UUIDs, addresses, durations, epochs) makes the two runs equal, `record` names it. Masks are opt-in: the tool never hides a difference on its own initiative.

## Generated inputs

Hand-written probes cover what you remember. For every input that takes free values, a fuzz probe draws cases from a generator. The sweep starts with edge values (bounds, zero, empty, a lone emoji, values at rounding halves) and continues with seeded random draws. Case `i` of a probe depends only on the seed and the probe name, so adding a probe does not reshuffle the others.

## Shrinking

For the first difference of a fuzz probe, each variable is replaced by simpler candidates (zero, bounds, shorter text, the first choice) while old and new still disagree on the same field, within a budget of 120 runs. The result is usually one or two characters, which is what makes a difference readable in one line.

## Comparators and accepted changes

Fields compare exactly by default. `json`, `unordered`, `trimmed` and `ignore` exist for outputs whose form is free. A deliberate change is recorded with `mga accept` and a reason; it stops failing the build, stays in the report, and is left out of the identical percentage instead of being counted as a match.

## Small outputs for agents

`status` reads two files and prints the next step. `compare --brief` prints one line per failing probe. `compare --probe` replays one probe. The full detail stays on disk in `results.json` and `report.html` for a person.

## Secrets

A target refers to a credential as `${env:NAME}`. The value is substituted in memory just before the run and replaced by `<SECRET:NAME>` in every observation before anything is stored or printed. `mga env` compares two environment files by value and prints names and statuses only.

## Why the standard library only

A migration tool gets installed into old, awkward environments. No dependencies means `pip install` works there.
