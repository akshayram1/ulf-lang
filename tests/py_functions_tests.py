"""Static Python callables and generator loops. Run python3 tests/py_functions_tests.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ULF = str(Path(__file__).resolve().parents[1] / "bin" / "ulf")
SAME = {
    "lambda": """def result(x: int) -> int:
    twice = lambda y: y * 2
    return (lambda n: n + 1)(x) + twice(x)
print(result(-7))
""",
    "callback specializations": """from typing import Callable
def apply(fn: Callable[[int], int], v: int) -> int:
    return fn(fn(v))
def square(n: int) -> int:
    return n * n
print(apply(square, 3), apply(lambda x: x - 1, 10))
""",
    "outer variable": """def scale(x: int, k: int) -> int:
    def mul(n: int) -> int:
        return n * k
    k += 1
    return mul(x)
print(scale(7, 5), scale(3, 1))
""",
    "callback with captured variable": """from typing import Callable
def apply(f: Callable[[int], int], x: int) -> int:
    return f(x)
def add(a: int, b: int) -> int:
    return apply(lambda n: n + b, a)
print(add(5, 6))
""",
    "lazy generator": """from typing import Iterator
def squares(n: int) -> Iterator[int]:
    for i in range(n):
        if i % 2 == 0:
            yield i * i
i = 11
for x in squares(10000000000):
    if x == 4:
        continue
    print(i, x)
    if x > 30:
        break
for y in squares(3):
    print(y)
""",
    "factory": """def make(k: int):
    def add(x: int) -> int:
        return x + k
    return add
def value(k: int) -> int:
    fn = make(k)
    k += 1
    return fn(4) + fn(2)
print(value(10))
""",
    "generator expression": """i = 42
for y in (i * i for i in range(7) if i % 2 == 1):
    print(i, y)
""",
    "map": """def double(xs: list[int]) -> list[int]:
    return list(map(lambda n: n * 2, xs))
for v in double([2, 3]):\n    print(v)
""",
    "decorator": """def twice(fn):
    def wrap(x):
        return fn(x) + fn(x)
    return wrap
@twice
def inc(x: int) -> int:
    print(x)
    return x + 1
print(inc(7))
""",
}

WRAP = """def positive(f):
    def wrapper(x) -> bool:
        return f(x) > 0
    return wrapper
# ensures: result == result
@positive
def choose(x: int) -> int:
    return x
"""
PROOFS = {
    "lambda": ("pos", "proved", """# ensures: result == (x > 0)
def pos(x: int) -> bool:
    yes = lambda v: v > 0
    return yes(x)
"""),
    "bad lambda": ("pos", "broken", """# ensures: result
def pos(x: int) -> bool:
    return (lambda v: v > 0)(x)
"""),
    "generator": ("go", "proved", """def nums(n: int):
    for i in range(n):
        yield i
# ensures: result
def go() -> bool:
    for k in nums(4):
        assert k >= 0
    return True
"""),
    "closure": ("go", "proved", """# ensures: result
def go(x: int) -> bool:
    # ensures: result == (y == x)
    def test(y: int) -> bool:
        return y == x
    return test(x)
"""),
    "callback": ("positive", "proved", """from typing import Callable
# ensures: result == (x > 0)
def positive(x: int) -> bool:
    return x > 0
# ensures: result == (v > 0)
def apply(fn: Callable[[int], bool], v: int) -> bool:
    return fn(v)
print(apply(positive, 1))
"""),
    "wrapper": ("choose", "proved", WRAP),
    "bad wrapper": ("choose", "broken", WRAP.replace("result == result", "result and not result")),
}
REFUSE = {
    "dynamic callback": """def apply(fn, x: int) -> int:
    return fn(x)
def choose(x: int) -> int:
    return apply((lambda y: y) if x > 0 else (lambda y: -y), x)
""",
    "effect while decorating": """def log(f):
    print(42)
    def wrapper(x):
        return f(x)
    return wrapper
@log
def tick(n: int) -> int:
    return n
""",
    "generator object": """def nums(n: int):
    for i in range(n):
        yield i
xs = nums(4)
for n in xs:
    print(n)
""",
    "multiple yields": """def nums(n: int):
    for i in range(n):
        yield i
        yield i
for n in nums(3):
    print(n)
""",
    "invalid callback type": """from typing import Callable
def apply(f: Callable[[int], int], x: int) -> int:
    return f(x)
def gt(n: int) -> bool:
    return n > 0
print(apply(gt, 1))
""",
    "shadowed callback": """def apply(f, x: int) -> int:
    return f(x)
def plus(n: int) -> int:
    return n + 1
def call(plus: int) -> int:
    return apply(plus, 3)
""",
    "rebind": """def test(x: int) -> int:
    f = lambda n: n
    f = lambda n: n + 1
    return f(x)
""",
}


def check(path, group, case):
    src = case[2] if group is PROOFS else case
    path.write_text("use python\n" + src)
    if group is SAME:
        expect = subprocess.run([sys.executable, "-c", src], capture_output=True, timeout=8, check=True)
        got = subprocess.run([ULF, "run", "--native", str(path)], capture_output=True, timeout=30)
        assert not got.returncode and got.stdout == expect.stdout, (expect.stdout, got.stdout, got.stderr)
        return
    got = subprocess.run([ULF, "check", "--native", "--json", str(path)], capture_output=True, text=True, timeout=30)
    data = json.loads(got.stdout)
    if group is PROOFS:
        states = {f["name"]: f["status"] for f in data["functions"]}
        assert states.get(case[0]) == case[1], data
        if case[1] == "proved":
            assert got.returncode == 0 and all(status == "proved" for status in states.values()), data
    else:
        compared = subprocess.run([ULF, "compare", str(path)], capture_output=True, timeout=40)
        assert compared.returncode == 0, (compared.stdout, compared.stderr)
        assert got.returncode and any(p["line"] and p["severity"] == "error" for p in data["problems"]), data


if __name__ == "__main__":
    total = bad = 0
    with tempfile.TemporaryDirectory() as directory:
        for group in (SAME, PROOFS, REFUSE):
            for label, case in group.items():
                total += 1
                try:
                    check(Path(directory) / "test.ulf", group, case)
                except Exception as e:
                    print(label, e)
                    bad += 1
    print(f"{total - bad} of {total} Python function tests passed")
    sys.exit(int(bool(bad)))
