# Native Python, HTTP and mixed execution

The measurements below were collected in the separate ulf-python repository before integration onto upstream main at `f4626d8`. The linked commit identifiers in this paragraph refer to that original checkout. The untouched snapshot is `7c62293` and the frozen sample precedes implementation in `124e45b`. The implementation checkpoints are `022506a` (native language features), `805468b` (server) and `4ed7990` (automatic fallback). The last commit includes integration fixes, tests and documentation.

## Try it

| Command | What to inspect |
|---|---|
| `bin/ulf compare examples/native_python.ulf` | Output agreement with Python |
| `bin/ulf check --native examples/native_python.ulf` | Native checks including open obligations |
| `bin/ulf run examples/full_python.ulf` | Calls in both directions, with a single stderr note |
| `bin/ulf check --json examples/full_python.ulf` | Backend, source line, proof state, reason and effects per part |
| `bin/ulf compare examples/full_python.ulf` | Compare exit status, stdout and the last error line on failure |
| `bin/ulf build examples/full_python.ulf -o mixed` then `bin/ulf receipt mixed examples/full_python.ulf` | Mixed executable and repeatable receipt |
| `bin/ulf run --native examples/api.ulf` | Native HTTP on loopback, port 8000 |
| `curl -sS 'http://127.0.0.1:8000/items/42?q=hello'` | Path and query decoding |
| `python3 tests/fuzz_full.py 1 5` | Repeat the mixed differential test |

Recorded output of `bin/ulf run examples/full_python.ulf` with stderr first

```text
note: 2 of 4 parts run in real Python: slower, and not proved (see: ulf check examples/full_python.ulf)
(3, 5) 12
```

## Coverage on the original 100 functions

| Stage | Native and output matched | Proved and terminates |
|---|---:|---:|
| Baseline | 37 | 26 |
| Phase 2 | 81 | 56 |
| Phase 3 | 81 | 56 |
| Phase 1 | 81 | 56 |
| Phase 4 | 81 | 56 |

[Cases](bench/coverage_cases.py) · [Base](bench/base.tsv) · [Phase 2](bench/phase2.tsv) · [Phase 3](bench/phase3.tsv) · [Phase 1](bench/phase1.tsv) · [Phase 4](bench/phase4.tsv)

These are ten groups of ten short functions. The figures apply only to this fixed sample. Each program must produce the same stdout as Python on its supplied call to count as native. The proof column further requires the named function to have status `proved` and `ends` true. Without a result rule this is a safety claim. All 37 baseline native cases and all 26 baseline proofs were retained. After Phase 3, measurement uses `--native` to keep fallback from inflating the counts. Repeat with `python3 bench/measure_coverage.py --also-default`. It also tries previously refused cases in default mode and reports them on stderr.

Default execution matched CPython for 19 of the 19 remaining cases. The cases needing a helper were `initials`, `reverse`, `flatten`, `extent`, `histogram`, `invert`, `has_vowel`, `gcd`, `hex_id`, `round_price`, `binary`, `chunk`, `rank`, `present`, `all_positive`, `last`, `drop`, `running`, `sum_squares`. The TSVs give the native refusal details.

## Native subset

| Command | Features |
|---|---|
| `python3 tests/pynative_tests.py` | Literal defaults, keyword calls, decimal rounding, integer padding and grouping, missing annotations, eight-version cap, stable aliases and loop bounds |
| `python3 tests/py_collections_tests.py` | Stable merge sort, reverse and simple keys, tuples, unpacking, set operations and order refusals |
| `python3 tests/py_functions_tests.py` | Static callbacks, lambdas, wrapping decorators, local closures and direct generator loops |
| `python3 tests/py_classes_tests.py` | Initializers, single inheritance, literal match, context managers and properties |

[Supported forms and limits](docs/guide.md#native-python). Use `--native` to reproduce strict refusals.
The Python frontend expands supported constructs to the existing checked core. The solver verifies the same loops, calls and assignments as the emitter. Integer formatting has an explicit length model. The exact text remains unknown to the solver for general formatted values. Inferred loop bounds must hold before and after each iteration.
The existing prover reports counterexamples when available. When it cannot decide, the CLI also prints suggestions for safety warnings.

## Remaining boundaries

- The final comparison had 81 native programs and 19 that needed a helper. Native coverage is measured on complete programs. A helper-backed program can also contain native functions.
- In one earlier collection test, a native function returned a private record to Python instead of a tuple. The boundary now reconstructs the scalar tuple before checking its fields. Both unpacking and subscript failures are tested against CPython.

- The [guide](docs/guide.md#native-python) describes supported forms. Inference uses direct calls and body constraints with at most eight specializations. Alias analysis accepts simple stable bindings. The supported decorators, generators, context managers, pattern matching and inheritance are restricted static forms. More complex Python can remain dynamic.
- A mixed build is a Python executable archive. It embeds a shared Blood library for eligible closed calculations and can include C callbacks compiled against CPython's object API. Python owns module order, classes and dynamic state in the mixed module. The planner groups top-level statements conservatively. Some definitions remain Python even if they could compile independently. It does not optimize every possible boundary.
- Bridge callbacks retain live references and are always open. Unbridged objects stay in Python. Types are checked at the boundary. Integer values outside signed 64-bit range stop native execution even when CPython would continue. Native traps can produce library errors. Arbitrary introspection, rebinding and traceback formatting are not guaranteed to match CPython. The static name check cannot fully interpret names created dynamically.
- A mixed build needs a compatible local runtime and its packages. Multi-file ulf projects and files combining languages retain the native diagnostics. REAL calls across a language section are refused. Wildcard imports, dynamic proof contracts, mixed library builds, cross targets, trusted-check removal and mixed baseline comparisons are restricted. Existing explicit package calls keep their earlier helper behavior.
- Native routes require fresh safety checks. A supported app never divides its routes between servers. Unsupported framework features require the entire real app and its dependencies. Contracts that cannot be kept in that mode are errors. The [HTTP guide](docs/guide.md#native-http-server) lists request and response limits, IPv4, validation differences and restart behavior. Route proofs cover handler code, not HTTP parsing, the supervisor, external tools or dependent packages.

## Server and boundary measurements

`FASTAPI_PYTHON=../laya/.venv/bin/python python3 tests/server_tests.py --crash-worker` used the existing FastAPI 0.141.1 and Pydantic 2.13.5 environment. The tests compare status and decoded JSON on 31 requests, exercise invalid and oversized input, slow clients, unsafe handlers, worker death, and a whole-app fallback. The serial loopback rate includes the client. Two RSS samples do not establish a leak bound.

```text
10000 serial GETs in 4.655s, 2148.0 requests/s including the Python client
RSS KiB before/after: supervisor 1216/1200, worker 1024/1024, total 2240/2224
56 of 56 server tests passed
```

`python3 bench/boundary.py` compares five paired rounds of 10,000 calls after warm-up, subtracting the inline increment loop. The measured overhead includes the return path. The C callback uses the CPython API within the helper. There is no per-call process launch. Independent medians are sensitive to system load.

```text
path	calls_per_round	rounds	median_ns_per_iteration	median_extra_ns_per_call
real->native	10000	5	4951.7	4914.0
native->real	10000	5	163.0	44.9
native->real->native	10000	5	5295.9	5171.7
```

## Final test runs

Tests used Python 3.9, local compilers and existing runtimes. At most two heavy suites ran concurrently. The approved install checks used a localhost mirror of temporary test packages. For the browser run, the installed Rust toolchain needed its LLVM library directory. A temporary wasm-ld launcher set DYLD_LIBRARY_PATH to the Rust lib directory and called rust-lld -flavor wasm. No outside packages were downloaded.

**2037 of 2037 checks passed across 29 suites.** The UI total includes its ten additional macOS checks. The Phase 2 checkpoint also ran 944 checks across 16 suites.

| Suite | Passed / total |
|---|---:|
| add_tests.py | 8/8 |
| args_tests.py | 95/95 |
| browser_tests.py | 417/417 |
| cache_tests.py | 16/16 |
| data_tests.py | 88/88 |
| error_tests.py | 102/102 |
| full_tests.py | 26/26 |
| io_tests.py | 81/81 |
| lib_tests.py | 29/29 |
| mix_tests.py | 25/25 |
| model_tests.py | 78/78 |
| names_tests.py | 57/57 |
| net_tests.py | 92/92 |
| parallel_tests.py | 73/73 |
| pkg_tests.py | 64/64 |
| project_tests.py | 34/34 |
| proof_tests.py | 52/52 |
| py_classes_tests.py | 26/26 |
| py_collections_tests.py | 21/21 |
| py_functions_tests.py | 23/23 |
| pynative_tests.py | 26/26 |
| rebuild_tests.py | 35/35 |
| run_tests.py | 99/99 |
| server_tests.py | 56/56 |
| testing_tests.py | 121/121 |
| text_proof_tests.py | 50/50 |
| touch_tests.py | 91/91 |
| type_rule_tests.py | 76/76 |
| ui_tests.py | 76/76 |

### Random programs

The fuzz suites use seed 1. Counts are small and do not establish general correctness. For generators that distinguish native refusals or runtime stops, a successful harness exit may include these outcomes.

`python3 tests/fuzz.py 1 2`  passed

```text
same output as the real language: {'same': 8}
verifier answers: {'proved': 5, 'broken': 4, 'open': 1}
```

`python3 tests/fuzz_data.py 1 2`  passed

```text
0 problem(s)
    28 same
    12 both stopped
    11 functions checked
     7 false rules not proved
     5 functions refused
     4 only ulf stopped
     2   refused: two names for one object (_). Build a new object for the second place, or use the first pl
     2   refused: changing _ while _ is a second name for part of _ (loop over the positions and use ps[i])
     1   refused: _ was stored in an item on line _, and one object cannot have two names in ulf. Use the ne
     1 functions said to be safe
```

`python3 tests/fuzz_error_proofs.py 1 8`  passed

```text
27 rules proved in 64 functions, 0 of them wrong
```

`python3 tests/fuzz_errors.py 1 2`  passed

```text
6 of 6 random programs (14 functions each) did the same as the real language
```

`python3 tests/fuzz_full.py 1 5`  passed

```text
5 of 5 mixed Python programs matched CPython, seed 1
```

`python3 tests/fuzz_json.py 1 2`  passed

```text
0 problem(s)
   180 same
    45 both stopped
     3 only ulf stopped: js: and a whole number here cannot
     2 only ulf stopped: python: value must be a whole number
     1 only ulf stopped: python: item: an item must be text
     1 only ulf stopped: python: T3 with the fields you want
     1 only ulf stopped: python: a value must be a number
     1 only ulf stopped: python: T0 with the fields you want
     1 only ulf stopped: python: T1 with the fields you want
     1 only ulf stopped: js: T1.a must be a whole number
     1 only ulf stopped: js: T1 needs a value for 'a'
     1 only ulf stopped: js: T0 needs a value for 'kind'
     1 only ulf stopped: js: an item must be an object
     1 only ulf stopped: js: T1 with the fields you want
```

`python3 tests/fuzz_net.py 3 1`  passed

```text
3 programs, 0 different (first seed 1)
```

`python3 tests/fuzz_proofs.py 1 2`  passed

```text
real   agrees: 2
same   different: 2
same   not proved: 1
same   same, and no input disagreed: 7
trust  same, checks removed: 2
trust  same, nothing to remove: 2
inputs run to check the answers 'same': 227441
```

`python3 tests/fuzz_text.py 1 2`  passed

```text
   607 same
   121 both stopped
    80 functions checked
    33 functions said to be safe
    28 only ulf stopped: js ulf_s_toint
    26 only ulf stopped: python ulf_case
     9 only ulf stopped: js ulf_near
     7 only ulf stopped: js ulf_s_split
     1 only ulf stopped: python ulf_s_tofloat
     1 only ulf stopped: js ulf_w_at
```

### Changes to tests

| File | Change | Coverage |
|---|---|---|
| `tests/args_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. |
| `tests/data_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. Includes compatibility checks for newly native examples. |
| `tests/error_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. |
| `tests/fallback_cases.py` | Added | Shared offline Python comparisons and original diagnostic flags. |
| `tests/full_tests.py` | Added | Mixed programs, receipts, errors, I/O, effects and rule attacks. |
| `tests/fuzz_data.py` | Updated | Run the proof subset with --native and compare rejected Python functions in the complete module before dropping them. |
| `tests/fuzz_full.py` | Added | Generated native and dynamic nested calls. |
| `tests/io_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. |
| `tests/names_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. |
| `tests/net_tests.py` | Updated | Preserve native refusal assertions. |
| `tests/parallel_tests.py` | Updated | Preserve native refusal assertions. |
| `tests/pkg_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. Includes compatibility checks for newly native examples. |
| `tests/py_classes_tests.py` | Added | Static classes, match, context managers and proof tests. |
| `tests/py_collections_tests.py` | Added | Sorting, tuples, sets, native errors and default execution. |
| `tests/py_functions_tests.py` | Added | Callbacks, decorators, generators, closures and dynamic comparisons. |
| `tests/pynative_tests.py` | Added | Inference, arguments, formatting, alias and invariant checks. |
| `tests/run_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. Includes compatibility checks for newly native examples. |
| `tests/server_tests.py` | Added | Native HTTP, real framework comparison, worker recovery and whole-app fallback. |
| `tests/testing_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. |
| `tests/touch_tests.py` | Updated | Preserve native refusal assertions and add offline differential cases. Includes compatibility checks for newly native examples. |
| `tests/type_rule_tests.py` | Updated | Preserve native refusal assertions. |
| `tests/ui_tests.py` | Updated | Preserve native refusal assertions. |

The original diagnostic assertions remain. The five forms that became native in Phase 2 use `--native --legacy-python` to reproduce their old refusals. The new default accepts those cases. `tests/fallback_cases.py` lists the named finite offline examples checked against Python. The differential pass excludes unsafe or unbounded inputs, live network and UI actions, invalid syntax and examples that the reference interpreter cannot run. The native-only fuzz harness still removes unsupported functions before making proof claims.

### Failure logs and reruns

Earlier integration runs are included below. Changes during the rebuild test invalidated the compiler cache. One earlier --since check lost a signature diagnostic. The initial browser process lacked wasm-ld on PATH. Several formerly refused valid cases needed explicit native mode. The suite table uses the latest run.

#### browser-lld

<details><summary>Earlier run</summary>

```text
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/browser_tests.py", line 262, in <module>
    build(d)
  File "/Users/akshaychame/personal_exp/ulf-python/tests/browser_tests.py", line 246, in build
    assert r[0] == 0, r[1]
AssertionError: /var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmp0g28btcr/calc.ulf: error: ulf made Blood code that Blood refused. This is a bug in ulf, please report it:
error: native link failed for ulfapp -> /var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/ulf-qoachqyi/libcalc.wasm
link /var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/ulf-qoachqyi/.b2-link-54714-17443445048399348269/libcalc.wasm: exited 134
dyld[54769]: Library not loaded: @rpath/libLLVM.dylib
  Referenced from: <2442F359-EAEC-394D-B79A-DADEA4B0B7D8> /Users/akshaychame/.rustup/toolchains/stable-aarch64-apple-darwin/lib/rustlib/aarch64-apple-darwin/bin/rust-lld
  Reason: tried: '/Users/akshaychame/.rustup/toolchains/stable-aarch64-apple-darwin/lib/rustlib/aarch64-apple-darwin/bin/../lib/libLLVM.dylib' (no such file), '/Users/runner/work/rust/rust/build/aarch64-apple-darwin/llvm/lib/libLLVM.dylib' (no such file), '/System/Volumes/Preboot/Cryptexes/OS/Users/runner/work/rust/rust/build/aarch64-apple-darwin/llvm/lib/libLLVM.dylib' (no such file), '/Users/akshaychame/.rustup/toolchains/stable-aarch64-apple-darwin/lib/rustlib/aarch64-apple-darwin/bin/../lib/libLLVM.dylib' (no such file), '/Users/runner/work/rust/rust/build/aarch64-apple-darwin/llvm/lib/libLLVM.dylib' (no such file), '/System/Volumes/Preboot/Cryptexes/OS/Users/runner/work/rust/rust/build/aarch64-apple-darwin/llvm/lib/libLLVM.dylib' (no such file)
```

</details>

#### browser

<details><summary>Earlier run</summary>

```text
skipped: wasm-ld is not installed
```

</details>

#### fuzz_data

<details><summary>Earlier run</summary>

```text
seed 1 python: check failed
{"file": "/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/ulf-data-nzoutsd8/a.ulf", "ok": false, "all_proved": false, "proofs_ran": false, "problems": [{"code": "contract", "line": 148, "message": "'f3' has a ensures rule and must be native: function 'mk' does not exist or is not supported yet", "severity": "error"}], "functions": [], "touches": [], "notes": []}

1 problem(s)
    32 same
    20 both stopped
     6 functions checked
     5 false rules not proved
     4 only ulf stopped
     2 functions refused
     1   refused: _ was stored in an item on line _, and one object cannot have two names in ulf. Use the ne
     1   refused: two names for one object (_). Build a new object for the second place, or use the first pl
     1 functions said to be safe
```

</details>

#### proof

<details><summary>Earlier run</summary>

```text
ok    endless_loop_is_visible
ok    inputs_and_ids
ok    loose_never_guesses
ok    loose_rules
ok    messages
ok    nothing_to_run
ok    real_inputs
ok    receipt_edited
ok    receipt_good
ok    receipt_keeps_other_files
ok    receipt_no_verify
ok    receipt_wrong_files
ok    rules_are_never_lost
FAIL  rules_cannot_be_weakened
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/proof_tests.py", line 403, in one
    t(d)
  File "/Users/akshaychame/personal_exp/ulf-python/tests/proof_tests.py", line 127, in t_rules_cannot_be_weakened
    assert not j["ok"] and any(want in x for x in m), (new, j)
AssertionError: ('def total(n: int, m: int) -> int', {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmpbpbzrx3j/new.ulf', 'ok': False, 'all_proved': False, 'proofs_ran': True, 'rules_compared': False, 'problems': [{'line': 1, 'severity': 'error', 'code': 'unsupported', 'message': '--since cannot compare mixed Python modules yet', 'id': '129a111650', 'code_line': 'use python'}, {'line': 11, 'severity': 'warning', 'code': 'may_stop_broken', 'function': 'risky', 'message': "this can overflow in '+'  Example: a = 9223372036854775807", 'inputs': {'a': 9223372036854775807}, 'returned': None, 'hint': "Handle this case in the code, or limit the inputs with a 'requires'. If the rules are agreed, ask first.", 'id': '73bc8cd6ac', 'code_line': 'return a + 1'}], 'notes': ["total: the rules leave the answer open: for n = 0, m = 0 they allow 0 and 1. Even 'return 0' would be proved"], 'functions': [{'status': 'proved', 'ends': True, 'rules': ['requires: n >= 0 and n <= 1000', 'ensures: result >= 0', 'invariant: t >= 0 and t <= i * 1000 and i >= 0 and i <= n'], 'not_proved': [], 'depends_on': [], 'answer': 'loose', 'name': 'total', 'line': 4, 'classification': 'native, proved', 'kind': 'function', 'backend': 'blood', 'reason': ''}, {'status': 'broken', 'ends': True, 'rules': [], 'not_proved': [{'line': 11, 'what': "this can overflow in '+'", 'verdict': 'broken', 'inputs': {'a': 9223372036854775807}}], 'depends_on': [], 'answer': 'no rule', 'name': 'risky', 'line': 10, 'classification': 'native, not proved', 'kind': 'function', 'backend': 'blood', 'reason': ''}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'main code', 'line': 12, 'kind': 'main', 'backend': 'real', 'reason': "'total' takes 2 value(s), but got 1; preserve module order and shared state", 'classification': 'real Python, not proved'}], 'touches': [{'name': 'total', 'line': 4, 'touches': [], 'allowed': None}, {'name': 'risky', 'line': 10, 'touches': [], 'allowed': None}, {'name': 'main code', 'line': 12, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]})

ok    rules_may_be_improved
ok    same_explains
ok    trust
ok    trust_keeps_needed_checks
ok    trust_needs_every_rule
ok    same: max
ok    same: overflow counts
ok    same: overflow ignored
ok    same: division rounds differently
ok    same: requires is honoured
ok    same: both stop
ok    same: new refuses more
ok    same: wrap
ok    same: wrap copied
ok    same: gcd
ok    same: prime
ok    same: one round less
ok    same: rare difference
ok    same: rare difference in a loop
ok    same: new never ends
ok    same: both may never end, at different inputs
ok    same: only new stops, deep in a loop
ok    same: false invariant
ok    same: impossible requires
ok    same: huge numbers in a rule
ok    same: ring
ok    same: remainder by any number
ok    same: division by any number
ok    same: division by any number, wrong
ok    same: calls
ok    same: decimals
ok    same: printing
ok    same: bits
ok    same: other bits
ok    prover alone: limit
ok    prover alone: break
ok    prover alone: return
ok    prover alone: stop
51 of 52 proof checks passed
```

</details>

#### py_classes

<details><summary>Earlier run</summary>

```text
FAIL inherited default {
  "file": "/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmp34kd9pjo/test.ulf",
  "ok": true,
  "all_proved": false,
  "proofs_ran": false,
  "rules_compared": false,
  "problems": [],
  "notes": [],
  "functions": [
    {
      "status": "open",
      "ends": false,
      "rules": [],
      "not_proved": [],
      "depends_on": [],
      "answer": "unknown",
      "name": "Base",
      "line": 4,
      "kind": "class",
      "backend": "real",
      "reason": "Python owns class identity and initialization",
      "classification": "real Python, not proved"
    },
    {
      "status": "open",
      "ends": false,
      "rules": [],
      "not_proved": [],
      "depends_on": [],
      "answer": "unknown",
      "name": "Child",
      "line": 9,
      "kind": "class",
      "backend": "real",
      "reason": "Python owns class identity and initialization",
      "classification": "real Python, not proved"
    },
    {
      "status": "open",
      "ends": false,
      "rules": [],
      "not_proved": [],
      "depends_on": [],
      "answer": "unknown",
      "name": "main code",
      "line": 2,
      "kind": "main",
      "backend": "real",
      "reason": "Python feature not supported yet: a required field after a default in a dataclass subclass; preserve module order and shared state",
      "classification": "real Python, not proved"
    }
  ],
  "touches": [
    {
      "name": "Base",
      "line": 4,
      "touches": [
        "read files",
        "write files",
        "network",
        "environment",
        "packages",
        "input",
        "arguments",
        "clock",
        "print",
        "window",
        "exit",
        "parameters"
      ],
      "allowed": null
    },
    {
      "name": "Child",
      "line": 9,
      "touches": [
        "read files",
        "write files",
        "network",
        "environment",
        "packages",
        "input",
        "arguments",
        "clock",
        "print",
        "window",
        "exit",
        "parameters"
      ],
      "allowed": null
    },
    {
      "name": "main code",
      "line": 2,
      "touches": [
        "read files",
        "write files",
        "network",
        "environment",
        "packages",
        "input",
        "arguments",
        "clock",
        "print",
        "window",
        "exit",
        "parameters"
      ],
      "allowed": null
    }
  ]
}

25 of 26 class and pattern checks passed
```

</details>

#### py_collections-interop

<details><summary>Earlier run</summary>

```text
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/py_collections_tests.py", line 107, in <module>
    main()
  File "/Users/akshaychame/personal_exp/ulf-python/tests/py_collections_tests.py", line 100, in main
    assert compared.returncode == 0, (source, compared.stdout, compared.stderr)
AssertionError: ('def p() -> tuple[int,int]: return 1,2\na,b,c = p()', b"DIFFERENT: /var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmpk7umpiwk/test.ulf\noriginal (1, b'', [b'ValueError: not enough values to unpack (expected 3, got 2)'])\nulf (1, b'', [b'TypeError: /var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmpk7umpiwk/test.ulf:2 p result: expected tuple[int,int], got ulf_collection_2_1'])\n", b'')
```

</details>

#### py_collections

<details><summary>Earlier run</summary>

```text
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/py_collections_tests.py", line 105, in <module>
    main()
  File "/Users/akshaychame/personal_exp/ulf-python/tests/py_collections_tests.py", line 99, in main
    assert not report["ok"] and any(expected in p["message"] and p["line"] > 1 for p in report["problems"]), report
AssertionError: {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmpl0s1b0hi/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'main code', 'line': 3, 'kind': 'main', 'backend': 'real', 'reason': 'Python feature not supported yet: set printing order is unspecified (use sorted(s)); preserve module order and shared state', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'main code', 'line': 3, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
```

</details>

#### py_functions

<details><summary>Earlier run</summary>

```text
dynamic callback {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'apply', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'missing parameter types in a dynamic module; annotate parameters', 'classification': 'real Python, not proved'}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'choose', 'line': 4, 'kind': 'function', 'backend': 'real', 'reason': 'generator, nested scope or shared state requires Python', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'apply', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'choose', 'line': 4, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
effect while decorating {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'log', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'missing parameter types in a dynamic module; annotate parameters', 'classification': 'real Python, not proved'}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'tick', 'line': 8, 'kind': 'function', 'backend': 'real', 'reason': 'dynamic signature or decorator; use a direct typed function', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'log', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'tick', 'line': 8, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
generator object {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'nums', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'generator, nested scope or shared state requires Python', 'classification': 'real Python, not proved'}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'main code', 'line': 5, 'kind': 'main', 'backend': 'real', 'reason': 'Python feature not supported yet: no statically known use of nums; preserve module order and shared state', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'nums', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'main code', 'line': 5, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
multiple yields {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'nums', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'generator, nested scope or shared state requires Python', 'classification': 'real Python, not proved'}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'main code', 'line': 6, 'kind': 'main', 'backend': 'real', 'reason': 'Python feature not supported yet: a generator needs one for loop with a single yield; preserve module order and shared state', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'nums', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'main code', 'line': 6, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
invalid callback type {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': True, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'apply', 'line': 3, 'kind': 'function', 'backend': 'real', 'reason': 'Python feature not supported yet: no statically known use of apply', 'classification': 'real Python, not proved'}, {'status': 'proved', 'ends': True, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'no rule', 'name': 'gt', 'line': 5, 'classification': 'native, proved', 'kind': 'function', 'backend': 'blood', 'reason': ''}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'main code', 'line': 7, 'kind': 'main', 'backend': 'real', 'reason': 'wrong return type for this callback; preserve module order and shared state', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'apply', 'line': 3, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'gt', 'line': 5, 'touches': [], 'allowed': None}, {'name': 'main code', 'line': 7, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
shadowed callback {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': True, 'rules_compared': False, 'problems': [{'line': 5, 'severity': 'warning', 'code': 'may_stop_broken', 'function': 'plus', 'message': "this can overflow in '+'  Example: n = 9223372036854775807", 'inputs': {'n': 9223372036854775807}, 'returned': None, 'hint': "Handle this case in the code, or limit the inputs with a 'requires'. If the rules are agreed, ask first.", 'id': '12fbc4137d', 'code_line': 'return n + 1'}], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'apply', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'missing parameter types in a dynamic module; annotate parameters', 'classification': 'real Python, not proved'}, {'status': 'broken', 'ends': True, 'rules': [], 'not_proved': [{'line': 5, 'what': "this can overflow in '+'", 'verdict': 'broken', 'inputs': {'n': 9223372036854775807}}], 'depends_on': [], 'answer': 'no rule', 'name': 'plus', 'line': 4, 'classification': 'native, not proved', 'kind': 'function', 'backend': 'blood', 'reason': ''}, {'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'call', 'line': 6, 'kind': 'function', 'backend': 'bridge', 'reason': 'native callback using live Python objects', 'classification': 'native, not proved'}], 'touches': [{'name': 'apply', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}, {'name': 'plus', 'line': 4, 'touches': [], 'allowed': None}, {'name': 'call', 'line': 6, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
rebind {'file': '/var/folders/8w/xry3l60110b_bxp4wcq58ntw0000gp/T/tmppa5l_okj/test.ulf', 'ok': True, 'all_proved': False, 'proofs_ran': False, 'rules_compared': False, 'problems': [], 'notes': [], 'functions': [{'status': 'open', 'ends': False, 'rules': [], 'not_proved': [], 'depends_on': [], 'answer': 'unknown', 'name': 'test', 'line': 2, 'kind': 'function', 'backend': 'real', 'reason': 'generator, nested scope or shared state requires Python', 'classification': 'real Python, not proved'}], 'touches': [{'name': 'test', 'line': 2, 'touches': ['read files', 'write files', 'network', 'environment', 'packages', 'input', 'arguments', 'clock', 'print', 'window', 'exit', 'parameters'], 'allowed': None}]}
16 of 23 Python function tests passed
```

</details>

#### rebuild

<details><summary>Earlier run</summary>

```text
ok    rebuild: nothing
ok    rebuild: lines move
ok    rebuild: the code of a function
ok    rebuild: the code becomes wrong
ok    rebuild: its requires
ok    rebuild: its ensures
FAIL  rebuild: the requires of a called function
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/rebuild_tests.py", line 344, in one
    t(d)
  File "/Users/akshaychame/personal_exp/ulf-python/tests/rebuild_tests.py", line 190, in t
    assert prove(home, p)[:2] == [[], []]
AssertionError

FAIL  rebuild: the ensures of a called function
Traceback (most recent call last):
  File "/Users/akshaychame/personal_exp/ulf-python/tests/rebuild_tests.py", line 344, in one
    t(d)
  File "/Users/akshaychame/personal_exp/ulf-python/tests/rebuild_tests.py", line 190, in t
    assert prove(home, p)[:2] == [[], []]
AssertionError

ok    rebuild: a called function loses its rules
ok    rebuild: a called function changes its list no more
ok    rebuild: a called function makes its list longer
ok    rebuild: the rule of a type
ok    rebuild: the rule of a type goes away
ok    rebuild: a field of a type
ok    rebuild: a field of a type inside a type
ok    rebuild: a type that one function uses
ok    rebuild: a new type that nobody uses
ok    rebuild: a new function
ok    rebuild: a constant
ok    rebuild: an invariant
ok    rebuild: a wrong invariant
ok    rebuild: the type of an input
ok    rebuild: the name of a function
ok    rebuild: a type of number in the main code
ok    rebuild: changes_own_list
ok    rebuild: check_and_run_share
ok    rebuild: forgotten_type
ok    rebuild: open_runs_called_code
ok    rebuild: random_changes
ok    rebuild: rule_of_items
ok    rebuild: shape
ok    rebuild: throws
ok    rebuild: time_limit
ok    rebuild: tools
ok    rebuild: used_file
33 of 35 rebuild checks passed
```

</details>

## Measurements

Run `python3 bench/time_python.py` then `python3 bench/time_python.py --measure`. Timings include process startup and exclude building. Each pair ran once to warm up and five more times in alternating order, checking stdout and exit success every time. Times are medians in milliseconds. All our test suites had finished before timing. The shared Mac was still busy. The one-minute load average at launch was 103.15 and two CPU samples during timing showed 0% idle. These measurements do not establish quiet-machine speed.
The route benchmark measures a discount handler directly. Its rules constrain the price range but would also accept a function that always returned zero. See the separate HTTP and boundary measurements above.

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


### Final retiming

Repeated five-run medians on the paired executables from the Phase 2 build, after all test queues finished. The 12 pairs of old benchmark binaries still compare byte for byte equal. CPU idle samples immediately before and after were 59.17% and 52.44%. This was a shared Mac. A continuously quiet machine could not be guaranteed. The measured 5% target was missed on fib_c (+5.81%), fib_cs (+10.57%) and sieve_c (+17.37%). The wide movement in both directions on identical executables makes it impossible to attribute these timings to generated code.


```text
program	python_ms	ulf_ms	mode	proof
classes	67.004	5.825	native	open
dictionaries	34.008	6.915	native	open
formatting	40.219	10.573	native	open
json_read	55.774	6.096	native	open
lambda_map	46.893	6.278	native	open
loops	143.378	9.455	native	open
route	29.16	5.535	native	open
sets	29.575	5.412	native	proved
sort	32.642	10.594	native	proved
text	44.591	11.224	native	open
tuples	34.14	8.576	native	proved
untyped	45.926	8.332	native	proved
program	base_ms	phase2_ms	change_percent
fib_c	302.869	320.466	5.81
fib_cs	320.33	354.195	10.57
fib_js	542.603	540.343	-0.42
fib_py	417.525	374.16	-10.39
mandel_c	116.048	114.793	-1.08
mandel_cs	114.653	109.737	-4.29
mandel_js	106.472	107.562	1.02
mandel_py	133.768	131.194	-1.92
sieve_c	323.333	379.499	17.37
sieve_cs	477.811	364.766	-23.66
sieve_js	265.982	255.907	-3.79
sieve_py	251.842	241.937	-3.93
```

## Changed files

`git diff --stat 7c62293`

```text
CONTRIBUTING.md               |  13 +-
 README.md                     |  17 +-
 REPORT.md                     | 763 ++++++++++++++++++++++++++++++++++++++++++
 bench/base.tsv                | 101 ++++++
 bench/boundary.py             | 111 ++++++
 bench/boundary.tsv            |   4 +
 bench/coverage_cases.py       | 115 +++++++
 bench/final_times.tsv         |  26 ++
 bench/measure_coverage.py     |  31 ++
 bench/phase1.tsv              | 101 ++++++
 bench/phase2.tsv              | 101 ++++++
 bench/phase2_times.tsv        |  26 ++
 bench/phase3.tsv              | 101 ++++++
 bench/phase4.tsv              | 101 ++++++
 bench/python/classes.py       |  17 +
 bench/python/dictionaries.py  |   8 +
 bench/python/formatting.py    |   7 +
 bench/python/json_read.py     |  14 +
 bench/python/lambda_map.py    |   8 +
 bench/python/loops.py         |   8 +
 bench/python/route.py         |  12 +
 bench/python/sets.py          |   7 +
 bench/python/sort.py          |   6 +
 bench/python/text.py          |   7 +
 bench/python/tuples.py        |   7 +
 bench/python/untyped.py       |   4 +
 bench/time_python.py          |  64 ++++
 docs/guide.md                 |  88 ++++-
 examples/api.ulf              |  25 ++
 examples/full_python.ulf      |  15 +
 examples/native_python.ulf    |  12 +
 notes/roadmap.md              |   8 +-
 skills/ulf/SKILL.md           |  20 +-
 tests/args_tests.py           |   7 +-
 tests/data_tests.py           |  12 +-
 tests/error_tests.py          |   6 +-
 tests/fallback_cases.py       |  54 +++
 tests/full_tests.py           | 270 +++++++++++++++
 tests/fuzz_data.py            |  15 +-
 tests/fuzz_full.py            |  50 +++
 tests/io_tests.py             |   6 +-
 tests/names_tests.py          |   6 +-
 tests/net_tests.py            |   3 +-
 tests/parallel_tests.py       |   3 +-
 tests/pkg_tests.py            |  12 +-
 tests/py_classes_tests.py     | 175 ++++++++++
 tests/py_collections_tests.py | 107 ++++++
 tests/py_functions_tests.py   | 212 ++++++++++++
 tests/pynative_tests.py       |  97 ++++++
 tests/run_tests.py            |  26 +-
 tests/server_tests.py         | 434 ++++++++++++++++++++++++
 tests/testing_tests.py        |   6 +-
 tests/touch_tests.py          |  16 +-
 tests/type_rule_tests.py      |   3 +-
 tests/ui_tests.py             |   3 +-
 ulf/cli.py                    | 113 ++++++-
 ulf/emit.py                   |  23 ++
 ulf/full_bridge.py            | 377 +++++++++++++++++++++
 ulf/hybrid.py                 | 356 ++++++++++++++++++++
 ulf/hybrid_check.py           | 114 +++++++
 ulf/hybrid_host.py            | 138 ++++++++
 ulf/lower.py                  |  33 +-
 ulf/py_classes.py             | 356 ++++++++++++++++++++
 ulf/py_collections.py         | 484 +++++++++++++++++++++++++++
 ulf/py_front.py               |  32 +-
 ulf/py_functions.py           | 423 +++++++++++++++++++++++
 ulf/py_infer.py               | 289 ++++++++++++++++
 ulf/py_native.py              |  69 ++++
 ulf/receipt.py                |  21 +-
 ulf/server.c                  | 218 ++++++++++++
 ulf/server.py                 | 359 ++++++++++++++++++++
 ulf/server_inputs.py          | 348 +++++++++++++++++++
 ulf/server_transport.py       | 105 ++++++
 ulf/touch.py                  |   2 +-
 ulf/verify.py                 |  29 ++
 75 files changed, 7312 insertions(+), 48 deletions(-)
```
