# Speed

Whole program, best of 9 runs (Python: best of 2), in milliseconds. Apple Silicon Mac, 29 December 2026, Blood 0.0.21.
Repeat it with `python3 bench/bench.py` (it now does 7 runs, and 1 for Python, to finish in about a minute).

| | Recursion | Prime sieve | Mandelbrot |
|---|---|---|---|
| **.ulf (Python or JS code)** | 214-215 | 117-118 | 80 |
| **.ulf (C code)** | 215 | 117 | 80 |
| **.ulf (C# code)** | 162 | 118 | 80 |
| Blood by hand | 212 | 117 | 80 |
| Rust 1.99, normal release | 171 | 109 | 80 |
| Rust 1.99, stops on overflow | 213 | 111 | 79 |
| C, clang -O3 | 161 | 110 | 69 |
| Go 1.26 | 186 | 115 | 81 |
| C#, .NET 11 | 251 | 135 | 119 |
| Node 26 | 446 | 380 | 141 |
| Python 3.14 | 6579 | 3241 | 3286 |

- ulf matches Blood written by hand, because it adds nothing at run time.
- Compared with Rust under the same rule (stop on overflow), ulf is level on recursion and Mandelbrot, and about 5% slower on the sieve.
- A normal Rust release build does not check overflow, and is about 20% faster on recursion. C# code in ulf wraps too, and is about 5% faster than Rust there.
- C is the fastest overall: up to about 25% less time than ulf code that checks for overflow.
- .NET, Node and Python times include their start-up, which matters in programs this short.
- These are three small calculation programs. Big programs may behave differently. Java was not measured.

## With --trust-proofs

`--trust-proofs` removes each overflow check that was proved unnecessary. Best of 7 runs, in milliseconds, same Mac and day.

| Program | Normal | Trusted |
|---|---|---|
| Count matches in a list | 139 | 30 |
| Add small numbers, with rules | 230 | 143 |
| Add up a list of any numbers | 112 | 110 |
| Recursion | 215 | 213 |
| Prime sieve | 129 | 145 |
| Mandelbrot | 79 | 80 |

It helps when the check was what stopped Clang from doing several items at once. It does nothing when the sum cannot be proved to fit,
as with a list of any numbers. The sieve did not get faster (we did not find out whether 16 ms slower is chance). Measure your own program.
