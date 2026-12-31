"""python3 tests/py_stdlib_tests.py: math, time, hashlib, functools.reduce and asyncio in native Python."""
import json
from pathlib import Path
import subprocess
import tempfile

ULF = Path(__file__).resolve().parents[1] / "bin/ulf"
SAME = [  # compiled and real Python must print the same, bit for bit
    """import math
def show(x: float):
    print(math.sin(x), math.cos(x), math.tan(x), math.atan(x), math.exp(x / 100), math.fabs(x))
for i in range(400):
    show(i * 0.7919 - 150.0)""",
    """import math
def show(x: float):
    print(math.log(x), math.log2(x), math.log10(x), math.log(x, 3), math.pow(x, 1.7), math.pow(x, -2), math.sqrt(x))
for i in range(1, 400):
    show(i * 1.37)""",
    """import math
print(math.log(1), math.exp(0), math.pow(2, 10), math.pow(-8, 3), math.pow(0, 0), math.fabs(-7), math.e, math.tau, math.pi)""",
    """import math
def show(a: int, b: int) -> None:
    print(math.gcd(a, b), math.isqrt(abs(a)), math.isqrt(abs(a * b)))
for a in [-100, -7, 0, 1, 48, 1000003, 3037000499]:
    for b in [-18, 0, 5, 1024]:
        show(a, b)
print([math.factorial(n) for n in range(21)])
print(math.isqrt(9223372036854775807), math.isqrt(9223372030926249001), math.isqrt(9223372030926249000))""",
    """from math import sin, sqrt, floor, gcd, pi
print(sin(pi / 6), sqrt(2), floor(2.5), gcd(12, 18))""",
    """import math
def safe(x: float) -> str:
    try:
        return str(math.log(x))
    except ValueError as e:
        return "bad: " + str(e)
for x in [1.0, 0.0, -2.0]:
    print(safe(x))""",
    """import time
a = time.time()
b = time.perf_counter()
time.sleep(0.05)
print(a > 1700000000.0, time.time() - a >= 0.04, time.perf_counter() - b >= 0.04, time.monotonic() > 0.0)""",
    """from time import perf_counter, sleep
start = perf_counter()
sleep(0.02)
print(perf_counter() - start > 0.01)""",
    """import hashlib
def show(s: str):
    print(hashlib.sha256(s.encode()).hexdigest())
    print(hashlib.sha1(s.encode("utf-8")).hexdigest(), hashlib.md5(s.encode()).hexdigest())
for s in ["", "abc", "नमस्ते ulf", "x" * 55, "x" * 56, "x" * 64, "long " * 500]:
    show(s)
print(hashlib.sha256(b"hello").hexdigest())""",
    """from hashlib import sha256
print(sha256(b"abc").hexdigest()[:16])""",
    """from functools import reduce
def add(a: int, b: int) -> int:
    return a + b
def run(xs: list[int], k: int) -> int:
    total = reduce(lambda a, b: a + b * k, xs, 0)
    return total
def biggest(xs: list[int]) -> int:
    return reduce(lambda a, b: a if a > b else b, xs)
print(run([1, 2, 3], 10), biggest([3, 9, 2]), biggest([5]))
print(reduce(add, [1, 2, 3, 4]))
words = ["a", "b", "c"]
joined = reduce(lambda acc, w: acc + w, words, "")
print(joined)
print(reduce(add, [], 7))""",
    """import functools
product = functools.reduce(lambda a, b: a * b, range(1, 10), 1)
print(product)""",
    """import asyncio
async def double(x: int) -> int:
    return x * 2
async def main():
    a = await double(4)
    b, c = await asyncio.gather(double(1), double(2))
    many = await asyncio.gather(*[double(i) for i in range(5)])
    pair = await asyncio.gather(double(10), double(11))
    print(a, b, c, many, pair)
    await asyncio.sleep(0.01)
    print("done")
asyncio.run(main())""",
    """from asyncio import run, sleep, gather
async def step(name: str) -> str:
    print("start", name)
    return name.upper()
async def later(n: int) -> int:
    await sleep(0.01)
    return n
async def main() -> None:
    await gather(step("a"), step("b"))
    print(await later(1) + await later(2))
    for name in ["x", "y"]:
        if await step(name) == "X":
            print("first")
run(main())""",
]
PROVE = [  # source, function, proved?
    ("import math\n# requires: x > 0.0\ndef f(x: float) -> float: return math.log(x)", "f", True),
    ("import math\ndef f(x: float) -> float: return math.log(x)", "f", False),
    ("import math\n# requires: 0 <= n <= 20\ndef f(n: int) -> int: return math.factorial(n)", "f", True),
    ("import math\ndef f(n: int) -> int: return math.factorial(n)", "f", False),
    ("import math\n# requires: n >= 0\n# ensures: result >= 0\ndef f(n: int) -> int: return math.isqrt(n)", "f", True),
    ("import math\ndef f(n: int) -> int: return math.isqrt(n)", "f", False),
    ("from functools import reduce\ndef f(xs: list[int]) -> int:\n    n = reduce(lambda a, b: max(a, b), xs, 0)\n    return n", "f", True),
]
STOPS = [  # the compiled program stops, like Python raises
    ("import math\nx = -1.0\nprint(math.log(x))", "needs a number above zero"),
    ("import math\nx = 1000.0\nprint(math.exp(x))", "too big"),
    ("import math\nn = 21\nprint(math.factorial(n))", "0 to 20"),
]
REFUSED = [  # --native says no, and why
    ("import asyncio\nasync def w() -> int:\n    await asyncio.sleep(0.01)\n    return 1\nasync def main():\n    await asyncio.gather(w(), w())\nasyncio.run(main())", "gather of functions that sleep"),
    ("import asyncio\nasync def w() -> int:\n    return 1\nx = w()", "write await"),
    ("import math\ntry:\n    print(math.factorial(3))\nexcept ValueError:\n    pass", "inside try"),
    ("from functools import reduce\nprint(1 + reduce(lambda a, b: a + b, [1, 2]))", "its own line"),
    ("import math\nprint(math.hypot(1.0, 2.0))", "math.hypot"),
    ("import hashlib\nh = hashlib.sha256()\n", "hashlib.sha256"),
]

with tempfile.TemporaryDirectory() as d:
    p = Path(d) / "p.ulf"

    def cmd(src, *args):
        p.write_text("use python\n" + src + "\n")
        r = subprocess.run([ULF, *args, p], capture_output=True, text=True, timeout=300)
        assert "Traceback (most recent call last)" not in r.stderr, (src, r.stderr)
        return r

    failed = []
    for src in SAME:
        r = cmd(src, "compare")
        if r.returncode:
            failed.append(("same", src, r.stdout[-1500:], r.stderr[-1500:]))
    for src, name, want in PROVE:
        r = cmd(src, "check", "--json", "--native")
        try:
            f = next(f for f in json.loads(r.stdout)["functions"] if f["name"] == name)
            assert (f["status"] == "proved") == want
        except Exception:
            failed.append(("prove", src, r.stdout[-1500:], r.stderr[-1500:]))
    for src, want in STOPS:
        r = cmd(src, "run", "--native")
        if not r.returncode or want not in r.stderr:
            failed.append(("stops", src, r.stdout, r.stderr))
    for src, want in REFUSED:
        r = cmd(src, "check", "--native")
        if not r.returncode or want not in r.stderr:
            failed.append(("refused", src, r.stdout[-600:], r.stderr[-600:]))
    for f in failed:
        print("FAILED", *f, sep="\n")
    n = len(SAME) + len(PROVE) + len(STOPS) + len(REFUSED)
    print(f"{n - len(failed)} of {n} standard library checks passed")
    raise SystemExit(bool(failed))
