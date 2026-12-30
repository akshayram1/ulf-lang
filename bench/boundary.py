"""python3 bench/boundary.py [calls per round]

Build once, verify which backend each function used, warm each route, then
time five pairs of loops inside the built program. Both loops increment the
same integer. Subtracting the inline loop gives the extra time per call,
including argument binding, type checks and the return path. In the nested
case the outer native loop enters the C bridge only once per round.
"""
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROGRAM = """use python
import time

def increment(value: int) -> int:
    return value + 1

def real_increment(*args):
    return args[0] + 1

def nested(*args):
    return increment(args[0])

def native_loop(count: int, callback: object) -> int:
    value = 0
    while value < count:
        if callback is None:
            value = value + 1
        else:
            value = callback(value)
    return value

def python_loop(*args):
    count, callback = args
    value = 0
    while value < count:
        if callback is None:
            value = value + 1
        else:
            value = callback(value)
    return value

def timed(*args):
    loop, count, callback = args
    start = time.perf_counter_ns()
    result = loop(count, callback)
    elapsed = time.perf_counter_ns() - start
    if result != count:
        raise ValueError("incorrect benchmark result")
    return elapsed

count = @COUNT@
for name, loop, callback in [
    ("real->native", python_loop, increment),
    ("native->real", native_loop, real_increment),
    ("native->real->native", native_loop, nested),
]:
    timed(loop, 500, None)
    timed(loop, 500, callback)
    for round_no in range(5):
        if round_no % 2:
            work = timed(loop, count, callback)
            base = timed(loop, count, None)
        else:
            base = timed(loop, count, None)
            work = timed(loop, count, callback)
        print(name, work, base)
"""

BACKENDS = dict(increment="blood", native_loop="bridge", python_loop="real",
                real_increment="real", nested="real", timed="real")


def measure(count):
    with tempfile.TemporaryDirectory(prefix="ulf-boundary-") as folder:
        app = Path(folder) / "boundary"
        src = app.with_suffix(".ulf")
        src.write_text(PROGRAM.replace("@COUNT@", str(count)))
        built = subprocess.run([sys.executable, ROOT / "bin/ulf", "build", src, "-o", app],
                               capture_output=True, text=True, timeout=90)
        if built.returncode:
            raise RuntimeError(built.stdout + built.stderr)
        proof = json.loads(app.with_suffix(".proof.json").read_text())
        actual = {f["name"]: f["backend"] for f in proof["functions"]}
        if any(actual.get(fn) != backend for fn, backend in BACKENDS.items()):
            raise RuntimeError(f"unexpected benchmark backends: {actual}")
        output = subprocess.check_output([app], text=True, timeout=120)

    samples = {}
    for row in output.splitlines():
        name, work, base = row.split()
        samples.setdefault(name, []).append((int(work), int(base)))
    if len(samples) != 3 or any(len(data) != 5 for data in samples.values()):
        raise RuntimeError("incomplete benchmark")
    print("path\tcalls_per_round\trounds\tmedian_ns_per_iteration\tmedian_extra_ns_per_call")
    for name, pairs in samples.items():
        total = median(work for work, base in pairs) / count
        extra = median(work - base for work, base in pairs) / count
        print(name, count, len(pairs), round(total, 1), round(extra, 1), sep="\t")


if __name__ == "__main__":
    calls = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
    if calls < 1:
        raise SystemExit("calls per round must be positive")
    measure(calls)
