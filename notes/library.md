# ulf functions in normal apps

`ulf build app.ulf --lib` makes a folder `app_lib`. The app around it keeps its own pip, npm or NuGet packages.

| File | For |
|---|---|
| `app.py` | Python: `import app` |
| `app.node`, `app.d.ts` | Node: `require("./app.node")` |
| `AppLib.cs` | C#: `AppLib.total(10)` |
| `app.h` | C and C++ |
| `libapp.dylib` or `libapp.so` | the code itself; keep it next to the file above |
| `libapp.dylib.proof.json` | the proof receipt |

`-o folder/name_lib` picks another name, and `--functions a,b` picks functions. Main code outside functions is not part of a library.
Whoever uses the library needs no ulf, but the files only work on the system they were built for.

## What can cross over

Whole numbers, decimals and true/false. In Python, Node and web pages also text, lists, values that can be missing, and types with such fields. In C and C# not yet:
the build names the functions that are left out there. Nowhere yet: dictionaries, and functions that print.
In Node, 64-bit whole numbers come back as `bigint`, because `number` cannot hold them all.

## What protects the app

- **Rules are checked on every call.** Callers can pass anything, so `requires` is checked inside the library itself. Sums inside a rule stop instead of
  wrapping around. So a rule like `a - 1 < 10` on an unsigned number refuses `a = 0`: too careful, but never too loose.
- **Types and sizes are checked** by the Python and Node files. `300` for a `signed char` is an error, not `44`.
- **A failure cannot look like an answer.** Blood returns 0 when code stops. So ulf returns 1 only when it worked, and hands over the answer separately.
- **The app keeps running** after overflow, a bad list position, division by zero or too little memory. It gets an exception: `Refused` for a broken `requires`,
  `Stopped` for the rest, with the `.ulf` line. In C, the function returns `false`.
- **Files from different builds** do not load together.

## What can still hurt the app

Measured with Blood 0.0.21 on a Mac:

- **Very deep recursion crashes the whole app.** So functions that call themselves are refused, unless you add `--allow-recursion`.
- **An endless loop hangs the calling thread.** `ulf build --lib` names each function that is not proved to end.
- **A stopped call does not give back its lists.** 20,000 stopped calls, each with room for 100,000 numbers, cost about 720 MB. Calls that work, and stopped calls
  without lists, lost nothing we could measure. Check inputs first if failures are common.
- A bug in ulf, Blood or Clang could still damage the app's memory. For untrusted input, run it in a separate process.

## Tested

From Python 3.9, Node 26, .NET 11, C and C++ on Apple Silicon (`tests/lib_tests.py`), also from many threads. Linux is written but not tested.
For web pages: `--target browser` (`tests/browser_tests.py`).

## Speed

Counting the primes up to 3,000,000, called from Python: 6.5 ms with the library, 271 ms in Python 3.14, 404 ms in Python 3.9 (best of 5, same Mac,
29 December 2026). A call itself costs about 0.5 microseconds from Python and 0.03 from Node, so hand over whole jobs, not single additions.
