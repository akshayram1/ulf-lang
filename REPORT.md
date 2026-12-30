# Phase 2 checkpoint

All work is in the separate ulf-python copy. The untouched snapshot is `7c62293`.
The frozen sample and first measurement are in `124e45b`. Phase 3, REAL fallback and the final full-suite pass are pending.

## Coverage

| 100 Python functions | Native and output matched | Proved and terminates |
|---|---:|---:|
| Base | 37 | 26 |
| Phase 2 | 81 | 56 |

[Cases](bench/coverage_cases.py) · [Base](bench/base.tsv) · [Phase 2](bench/phase2.tsv)

The sample consists of ten groups of ten short Python functions written before implementation. The results apply to that fixed sample.
Run `python3 bench/measure_coverage.py` to repeat it. Each sample must compile and match Python on its supplied call before it counts as native. All 37 baseline native cases and 26 baseline proofs were retained. The proof column also requires the named function to have status `proved` and `ends` true. A safety proof without a postcondition makes no claim about the intended answer. The benchmark table below checks all functions and main code together.

The 19 cases still refused are `initials`, `reverse`, `flatten`, `extent`, `histogram`, `invert`, `has_vowel`, `gcd`, `hex_id`, `round_price`, `binary`, `chunk`, `rank`, `present`, `all_positive`, `last`, `drop`, `running` and `sum_squares`. The per-case file records each diagnostic. Some need annotations or an explicit comparison. Generator reductions, general slicing and some collection methods remain unsupported.

## Try the features

Start with `bin/ulf compare examples/native_python.ulf` and `bin/ulf check --native examples/native_python.ulf`.
Use the following commands for runnable examples, refusals and proof tests.

| Command | Features |
|---|---|
| `python3 tests/pynative_tests.py` | Literal defaults, keyword calls, decimal rounding, integer padding and grouping, missing annotations, eight-version cap, stable aliases and loop bounds |
| `python3 tests/py_collections_tests.py` | Stable merge sort, reverse and simple keys, tuples, unpacking, set operations and order refusals |
| `python3 tests/py_functions_tests.py` | Static callbacks, lambdas, wrapping decorators, local closures and direct generator loops |
| `python3 tests/py_classes_tests.py` | Initializers, single inheritance, literal match, context managers and properties |

[Supported forms and limits](docs/guide.md#native-python). Ordinary `use python` stays native in this phase. Unsupported constructs are still refused. No new section header was added.
The Python frontend expands supported constructs to the existing checked core. The solver verifies the same loops, calls and assignments as the emitter. Integer formatting has an explicit length model. The exact text remains unknown to the solver for general formatted values. Inferred loop bounds must hold before and after each iteration.
The existing prover reports counterexamples when available. When it cannot decide, the CLI also prints suggestions for safety warnings.

## Tests run at this checkpoint

944/944 checks passed across 16 suites on their last runs. Only two suites were scheduled concurrently. No downloads or installs were performed.

| Suite | Passed |
|---|---:|
| args_tests.py | 95/95 |
| cache_tests.py | 16/16 |
| data_tests.py | 88/88 |
| error_tests.py | 102/102 |
| io_tests.py | 81/81 |
| pkg_tests.py | 64/64 |
| project_tests.py | 34/34 |
| proof_tests.py | 52/52 |
| py_classes_tests.py | 26/26 |
| py_collections_tests.py | 21/21 |
| py_functions_tests.py | 23/23 |
| pynative_tests.py | 26/26 |
| run_tests.py | 99/99 |
| text_proof_tests.py | 50/50 |
| touch_tests.py | 91/91 |
| type_rule_tests.py | 76/76 |

Earlier failures included newly accepted alias, formatting and keyword cases, the default-argument diagnostic and an import mismatch while the compiler was changing. The library case passed on rerun. No existing assertion was deleted.

Existing test edits

- `tests/run_tests.py` retains the list-alias diagnostic and compares the program with Python. Adds proof cases for bounded additions and width.
- `tests/data_tests.py` retains the object-alias diagnostic and compares Python output.
- `tests/pkg_tests.py` retains the keyword and format diagnostics and compares both programs.
- `tests/touch_tests.py` retains the second-list-name diagnostic, checks the parameter effect and compares the mutation with Python.

These five newly native cases need an explicit compatibility precheck, `--native --legacy-python`, to reproduce the original errors. `--native` alone accepts the new native forms. The compiler still refuses an effectful default with the original diagnostic category.

## Measurements

Run `python3 bench/time_python.py` then `python3 bench/time_python.py --measure`. Timings include process startup and exclude building. Each pair ran once to warm up and five more times in alternating order, checking stdout and exit success every time. Times are medians in milliseconds. All our test suites had finished before timing. The shared Mac was still busy. The one-minute load average at launch was 103.15 and two CPU samples during timing showed 0% idle. These measurements do not establish quiet-machine speed.
The route benchmark measures a discount handler directly. Its rules constrain the price range but would also accept a function that always returned zero. HTTP transport and worker isolation belong to the server phase. The REAL bridge is also pending, so there is no call cost measurement yet.

| Program | Python | ulf | Mode | Whole program |
|---|---:|---:|---|---|
| classes | 113.668 | 11.25 | native | open |
| dictionaries | 66.357 | 14.036 | native | open |
| formatting | 57.016 | 16.088 | native | open |
| json_read | 110.393 | 11.173 | native | open |
| lambda_map | 81.36 | 11.97 | native | open |
| loops | 217.613 | 18.291 | native | open |
| route | 55.931 | 11.581 | native | open |
| sets | 64.684 | 11.72 | native | proved |
| sort | 56.184 | 10.447 | native | proved |
| text | 71.905 | 19.543 | native | open |
| tuples | 52.709 | 12.018 | native | proved |
| untyped | 53.677 | 10.165 | native | proved |

Open includes any unresolved check or concrete risk. In particular the class getter and the generated squaring function can overflow on arbitrary inputs. Both discount functions prove their rules and safety, while the main code's dictionary lookup is open. The set and sort proofs concern safety, not ordering or functional equivalence.

### Existing native benchmarks

All 12 emitted Blood sources and all 12 pairs of native executables compared byte for byte equal against the baseline. The timing difference below is the observed variation between those separate files.

| Program | Base | Phase 2 | Change |
|---|---:|---:|---:|
| fib_c | 413.404 | 400.394 | -3.15% |
| fib_cs | 342.798 | 363.604 | 6.07% |
| fib_js | 392.931 | 397.541 | 1.17% |
| fib_py | 410.25 | 420.179 | 2.42% |
| mandel_c | 172.017 | 166.531 | -3.19% |
| mandel_cs | 179.781 | 167.373 | -6.9% |
| mandel_js | 175.705 | 176.749 | 0.59% |
| mandel_py | 178.979 | 182.543 | 1.99% |
| sieve_c | 294.044 | 279.986 | -4.78% |
| sieve_cs | 292.308 | 312.414 | 6.88% |
| sieve_js | 330.76 | 307.136 | -7.14% |
| sieve_py | 325.467 | 281.829 | -13.41% |

Measured increases over 5% occurred for fib_cs, sieve_cs. Identical binaries rule out a code-generation change, but the measured target was missed.

## Changed files

The following stat excludes this report itself. Run `git diff --stat 7c62293 HEAD` for the full list.

```text
 CONTRIBUTING.md               |   4 +
 README.md                     |   8 +-
 bench/base.tsv                | 101 +++++++++
 bench/coverage_cases.py       | 115 ++++++++++
 bench/measure_coverage.py     |  24 +++
 bench/phase2.tsv              | 101 +++++++++
 bench/phase2_times.tsv        |  26 +++
 bench/python/classes.py       |  17 ++
 bench/python/dictionaries.py  |   8 +
 bench/python/formatting.py    |   7 +
 bench/python/json_read.py     |  14 ++
 bench/python/lambda_map.py    |   8 +
 bench/python/loops.py         |   8 +
 bench/python/route.py         |  12 ++
 bench/python/sets.py          |   7 +
 bench/python/sort.py          |   6 +
 bench/python/text.py          |   7 +
 bench/python/tuples.py        |   7 +
 bench/python/untyped.py       |   4 +
 bench/time_python.py          |  64 ++++++
 docs/guide.md                 |  23 +-
 examples/native_python.ulf    |  12 ++
 skills/ulf/SKILL.md           |   6 +-
 tests/data_tests.py           |   7 +-
 tests/pkg_tests.py            |   7 +-
 tests/py_classes_tests.py     | 172 +++++++++++++++
 tests/py_collections_tests.py | 105 +++++++++
 tests/py_functions_tests.py   | 210 ++++++++++++++++++
 tests/pynative_tests.py       |  97 +++++++++
 tests/run_tests.py            |  21 +-
 tests/touch_tests.py          |  11 +-
 ulf/cli.py                    |  17 ++
 ulf/emit.py                   |  23 ++
 ulf/lower.py                  |  33 ++-
 ulf/py_classes.py             | 356 +++++++++++++++++++++++++++++++
 ulf/py_collections.py         | 484 ++++++++++++++++++++++++++++++++++++++++++
 ulf/py_front.py               |  26 ++-
 ulf/py_functions.py           | 423 ++++++++++++++++++++++++++++++++++++
 ulf/py_infer.py               | 289 +++++++++++++++++++++++++
 ulf/py_native.py              |  69 ++++++
 ulf/touch.py                  |   2 +-
 ulf/verify.py                 |  29 +++
 42 files changed, 2953 insertions(+), 17 deletions(-)
```
