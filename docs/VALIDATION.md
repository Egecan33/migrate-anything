# Validation

What was run to back the claims in the README, and what the tool does not cover.

## Runs

| Claim | How it was checked |
|---|---|
| The numbers in the README tables | Printed by `python scripts/readme_numbers.py`; CI runs it with `--check` and fails on any drift. |
| A checked port matches and a first port does not, for all three examples | `test_the_checked_port_matches_and_the_first_port_does_not` records the old side, then compares both ports. |
| The smallest failing input really fails | `test_the_smallest_failing_input_is_small` reruns old and new on the shrunk input and confirms they still differ. |
| A recording is repeatable | `test_a_recording_is_the_same_twice`; cases depend only on the seed (`test_cases_repeat_for_a_seed_and_change_with_it`). |
| Outputs that change between runs are detected and the right mask is suggested | `test_output_that_changes_between_runs_is_found_and_a_mask_fixes_it` uses a program that prints the current time. |
| Secret values do not reach the baseline, results, report or terminal | `test_secret_values_never_reach_the_disk` searches all of them for the value. |
| `mga env` prints no values | `test_env_check_names_what_is_missing_without_showing_values`. |
| A live URL can stand in for either side | `test_a_service_running_elsewhere_is_compared_through_its_url` starts the legacy server separately and compares through its address. |
| A crash or hang in the new code is reported as a difference and the run continues | `test_a_crash_in_the_new_function_is_a_difference_not_a_stop`. |
| A probe can create a record and read it back, each side through its own id | `test_a_probe_can_create_then_read_what_it_created` runs a notes service whose new side numbers from 500 and indents its JSON; the checked port matches, a port that stops trimming titles differs on `2.body` and `3.body` only, and the failing title is shrunk. |
| A value a step cannot find stops the rest of the steps in a way both sides report the same | `test_a_value_that_cannot_be_saved_stops_the_steps_the_same_way_on_both_sides`. |
| With `fresh`, no case sees what another case created | `test_a_fresh_server_starts_every_case_with_an_empty_service` adds one item per case and lists the shelf: one item each time. `test_without_fresh_a_case_sees_what_earlier_cases_left` shows 1, 2, 3 and 4 items for the same probe. |
| `${dir}` is an empty folder for every server start, removed afterwards | `test_the_dir_placeholder_is_an_empty_folder_for_every_server_start` keeps the items in a file there. |
| A server that logs a lot keeps answering | `test_a_server_that_logs_a_lot_keeps_answering` sends 40 requests to a server that writes 4 KB of log for each. Up to 0.1.0 the 16th request got no response. |
| Several services roll up into one board with the right exit code | `test_the_cutover_board_covers_every_service`. |
| `status` names the next step; `--brief` stays under 400 characters on the starter | `test_status_names_the_next_step_and_brief_output_stays_short`. |
| The starter project shows a difference out of the box | `test_the_starter_project_shows_a_difference_out_of_the_box`. |
| The causes listed under each example | Read from the first-port reports in `docs/reports/`; the one-cent differences were counted by comparing old and new amounts where the band was equal (12 in shipping-lib, 6 in catalog-api). |

37 tests; CI runs them on Python 3.10, 3.12 and 3.13 with Node 22.

A note on the examples: the checked port of `invoice-cli` was written before the harness was finished, and its first run found a difference its author had missed (a name cut through the middle of an emoji printed `?` where JavaScript prints `�`). The fix is in the repository.

## Limits

- A match means "the same on every case that was replayed". Behaviour no probe reaches is not checked. The percentage is a statement about the probes, and a migration is as well covered as its probes are.
- State is the hard part. Each command case runs in its own empty folder. An HTTP probe can chain requests with `steps` (create, then read), and a `serve` target with `fresh` starts a new server for every case, which costs one server start per case. Without `fresh` the server is started once per run, so what one case creates is still there for the next, on both sides alike. `fresh` covers memory and files under `${dir}`; a database server or another service behind the target keeps its data. A `url` target runs cases in parallel, so a step that lists every record can see records from other cases; keep such probes on `serve`. Databases and queues behind a service are compared only through what the service returns. Command and Python targets have no `steps`.
- Timing, memory use and load behaviour are outside the scope.
- Shrinking handles the first difference of a fuzz probe and needs the old side to still run.
- `url` targets send real requests. Point them at read-only endpoints or a staging copy; the tool cannot know which requests change data.
- `mga env` compares two files you give it. It does not read a cloud provider's secret store.
- The examples are small programs written for this repository. No third-party migration has been run through the tool yet.
- Not on PyPI; install from GitHub.
