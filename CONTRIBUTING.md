# Working on ulf

```sh
python3 tests/pynative_tests.py       # calls, inference, formats, aliases, invariants
python3 tests/py_collections_tests.py  # sorting, tuples and sets
python3 tests/py_functions_tests.py    # callbacks, decorators, closures and generators
python3 tests/py_classes_tests.py      # classes, match and context managers
python3 tests/py_stdlib_tests.py       # math, time, hashlib, reduce and asyncio
python3 tests/full_tests.py            # Python fallback, effects and receipt tampering
python3 tests/fuzz_full.py 1 8          # compare mixed programs with Python
python3 tests/server_tests.py --requests 20  # local HTTP smoke test
python3 tests/server_tests.py --crash-worker # recovery and 10,000 requests
python3 bench/measure_coverage.py       # frozen sample of 100 functions
python3 tests/run_tests.py      # all fixed tests, a few seconds
python3 tests/cache_tests.py    # the build cache and its safety
python3 tests/proof_tests.py    # receipts, rule changes, same, trusted proofs, and attempts to fool them
python3 tests/project_tests.py  # programs with several files
python3 tests/data_tests.py     # dictionaries and structs: what is refused, how programs stop, attempts to fool the prover
python3 tests/io_tests.py       # files and JSON: what is refused, how programs stop, attempts to fool the prover
python3 tests/error_tests.py    # errors and empty values: the same as the real language, what is refused, attempts to fool the prover
python3 tests/net_tests.py      # requests against a server in the test itself: the same as the real language, attacks, the C part
python3 tests/fuzz_net.py 30    # random requests, against Python, Node and .NET
python3 tests/fuzz_errors.py 1 12 # random functions with try, throw, finally and empty values, against Python, Node and .NET
python3 tests/fuzz_error_proofs.py 1 60 # random rules about such functions: a proved one must never be seen broken
python3 tests/fuzz_json.py 1 12 # random types and random JSON, correct and broken, against Python, Node and .NET
python3 tests/fuzz_data.py 1 16 # random programs with dictionaries and structs, against the real languages
python3 tests/fuzz_text.py 1 12 # random text and input programs, against the real languages
python3 tests/lib_tests.py 1    # libraries, called from Python, Node, C#, C and C++
python3 tests/fuzz_proofs.py 1 12   # random attacks on "same" and --trust-proofs; use a new first number each time
python3 tests/fuzz.py 1 12      # random programs; change 1 for different ones
python3 bench/bench.py          # speed, about a minute
```

Language comparisons use the corresponding runtimes, including Node, Clang, .NET, Go and Rust. Proof tests and native server builds need Z3. Run server tests with `FASTAPI_PYTHON` set to an existing interpreter that has FastAPI, Uvicorn and TestClient support. Blood’s `http` package must already be available offline.

When changing Python lowering, compare both output and exit status with CPython. Add a proof and a counterexample or refusal for each new form. Check `--native` so fallback cannot hide a regression. For mixed programs verify classification, effects and receipt validation. For routes include invalid input and a handler the prover must reject.

How the code fits together: [notes/design.md](notes/design.md). What is next: [notes/roadmap.md](notes/roadmap.md).

Two rules:

1. ulf prints what the real language prints, or refuses the code with a clear message. It never quietly does something else.
   New differences must be listed in the README.
2. The verifier may say "not proved" too often. It must never say "proved" when that is wrong. Add a test to `PROOFS` for every change to `verify.py`.
