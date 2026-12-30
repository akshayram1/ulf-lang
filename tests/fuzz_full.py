"""Mixed native/CPython differential tests. python3 tests/fuzz_full.py [seed] [programs]"""
from pathlib import Path
import random
import sys
import tempfile

from full_tests import REAL, put, report, same


def program(r):
    expr = "n"
    for _ in range(r.randint(1, 5)):
        op = r.choice(["+", "-", "*", "//", "%"])
        expr = f"({expr} {op} {r.choice([-9, -3, -1, 2, 4, 7])})"
    args = [r.randint(-1000, 1000) for _ in range(10)]
    mixed = r.choice(["hook(n) + calc(n)", "hook(calc(n))", "hook(n) - hook(-n)", "calc(hook(n))"])
    return f"""def calc(n: int) -> int:
    return {expr}

history = []

def hook(*args) -> int:
    value, = args
    history.append(value)
    return calc(value) + len(history)

def outer(n: int) -> int:
    return {mixed}

for x in {args}:
    print(outer(x), history)
"""


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory() as d:
        for i in range(count):
            src = program(rng)
            try:
                checked = report(put(Path(d), src))
                labels = {f["name"]: f["classification"] for f in checked["functions"]}
                assert labels["calc"].startswith("native,") and labels["hook"] == REAL, labels
                same(Path(d), src)
            except Exception:
                print(f"seed {seed}, program {i + 1}\nuse python\n{src}", flush=True)
                raise
    print(f"{count} of {count} mixed Python programs matched CPython, seed {seed}")
