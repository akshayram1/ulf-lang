"""Native Python, delegation to CPython, and claims that must never be proved.
python3 tests/full_tests.py
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ULF = str(Path(__file__).resolve().parents[1] / "bin" / "ulf")
REAL = "real Python, not proved"
NATIVE = "native, proved"
OPEN = "native, not proved"

MIXED = """# ensures: result == (n > 0)
def positive(n: int) -> bool:
    return n > 0

def inc(n: int) -> int:
    return n + 1

def values(*xs):
    for x in xs:
        if positive(x):
            yield inc(x)

print(tuple(values(-1, 2, 4)))
"""

SAME = {
    "mixed": MIXED,
    "state and identity": """from dataclasses import dataclass
@dataclass
class Box:
    items: list[int]
def count(xs: list[int]) -> int:
    return len(xs)
def remember(box):
    seen.append(box)
    box.items.append(count(box.items))
    return box.items
seen = []
obj = Box([5])
alias = obj.items
print(remember(obj) is alias)
print(remember(obj), seen[0] is seen[-1] is obj, alias)
""",
    "source order and decorators": """def tagged(f):
    print("created", len(history))
    def wrap(*a, **kw):
        history.append(a)
        return f(*a, **kw)
    return wrap
history = []
print("before")
@tagged
def label(x, *, tag="item"):
    return tag, x
print(label(4), history)
print(label(6, tag="other"), history)
""",
    "classes and context managers": """class Base:
    @property
    def label(self):
        return type(self).__name__
class Resource(Base):
    def __enter__(self):
        return self
    def __exit__(self, *args):
        print("closed")
with Resource() as r:
    print(r.label)
""",
    "async and dynamic values": """import asyncio
async def make(**kw):
    return {k: (v, v ** 100) for k, v in kw.items()}
print(asyncio.run(make(x=11)))
print(eval("2 ** 100"), sorted({2, 1, 2}))
""",
    "different runtime types": """def change(n: int):
    x = n
    x = str(x)
    return x
print(type(change(7)).__name__)
""",
    "nested recursive calls": """def done(n: int) -> bool:
    return n == 0
def step(*args) -> int:
    n, = args
    print("step", n)
    if done(n):
        return 0
    return visit(n - 1)
def visit(n: int) -> int:
    print("visit", n)
    return step(n) + 1
print(visit(5))
""",
    "native error caught in Python": """def divide(x: int) -> int:
    return 9 // x
try:
    print(divide(0))
except ZeroDivisionError as err:
    print(type(err).__name__, str(err))
""",
    "shared dataclass and handles": """from dataclasses import dataclass
@dataclass
class Box:
    value: int
def grab(box: Box) -> int:
    return box.value
def passthrough(data: object) -> object:
    return data
class User:
    pass
u = User()
print(grab(Box(11)), passthrough(u) is u)
""",
    "replaced function": """def show(n: int) -> str:
    return str(n)
first = show
def show(n: int) -> str:
    return str(n+1)
print(first(4), show(4))
""",
    "caught error": """class Limit(Exception):
    pass
def fail(*args) -> int:
    raise Limit("limit reached")
def call(x: int) -> int:
    return fail(x)
try:
    print(call(3))
except Limit as e:
    print(type(e).__name__, str(e))
""",
}

if sys.version_info >= (3, 10):
    SAME["match"] = """def tag(item):
    match item:
        case {"key": name}:
            return name
        case _:
            return "other"
print(tag({"key": "ok"}))
"""

REAL_CODE = "def dynamic(*xs):\n    return tuple(xs)\n"
REFUSE = {
    "syntax": REAL_CODE + "print(1 + )\n",
    "missing name": REAL_CODE + "print(no_such_name(4))\n",
    "broken rule": REAL_CODE + "# ensures: result > n\ndef bad(n: int) -> int:\n    return n\n",
    "real precondition": "# requires: True\n" + REAL_CODE,
    "real postcondition": "# ensures: False\n" + REAL_CODE,
    "real invariant": "def dynamic(*xs):\n    # invariant: False\n    for x in xs:\n        yield x\n",
    "real effects": "# touches: nothing\n" + REAL_CODE,
    "native effects": REAL_CODE + "# touches: nothing\ndef log(n: int) -> None:\n    print(n)\n",
    "secret detector": REAL_CODE + "print('sk-" + "a1" * 12 + "')\n",
    "mixed sections": REAL_CODE + "use js\nconsole.log(1)\n",
    "mixed Java section": REAL_CODE + "use java\npublic class Main {}\n",
}


def ulf(*args, stdin=""):
    return subprocess.run([sys.executable, ULF, *args], input=stdin, capture_output=True, text=True, timeout=40)


def put(folder, src):
    path = folder / "main.ulf"
    path.write_text("use python\n" + src)
    return path


def report(path):
    r = ulf("check", "--json", path)
    assert not r.returncode, (r.stderr, r.stdout)
    return json.loads(r.stdout)


def same(folder, src, args=(), stdin=""):
    path = put(folder, src)
    expected = subprocess.run([sys.executable, "-c", src, *args], input=stdin, capture_output=True, text=True, timeout=8)
    got = ulf("run", path, "--", *args, stdin=stdin)
    assert not expected.stderr and (expected.returncode, expected.stdout) == (got.returncode, got.stdout), (expected, got)
    return got


def classifications(data):
    fs = {f["name"]: f for f in data["functions"]}
    for key, label in (("positive", NATIVE), ("inc", OPEN), ("values", REAL)):
        assert fs[key]["classification"] == label and fs[key]["line"] > 0, fs[key]
    assert fs["values"]["status"] == "open" and fs["values"]["reason"], fs["values"]
    effects = {t["name"]: set(t["touches"]) for t in data["touches"]}
    assert {"read files", "write files", "network", "environment", "packages", "input", "arguments",
            "clock", "print", "window", "exit", "parameters"} <= effects["values"], effects


def receipt(folder):
    src, app = put(folder, MIXED), folder / "app"
    checked = report(src)
    assert not checked["all_proved"]
    classifications(checked)
    r = ulf("build", src, "-o", app)
    assert not r.returncode, (r.stdout, r.stderr)
    proof = folder / "app.proof.json"
    data = json.loads(proof.read_text())
    classifications(data)
    assert not ulf("receipt", app, src).returncode
    entry = next(f for f in data["functions"] if f["name"] == "values")
    entry.update(status="proved", classification=NATIVE, reason="")
    proof.write_text(json.dumps(data))
    assert ulf("receipt", app, src).returncode == 1


def native_only(folder):
    src = put(folder, "def positive(n: int) -> bool:\n    return n > 0\nprint(positive(3))\n")
    r = ulf("check", "--native", "--json", src)
    assert not r.returncode and json.loads(r.stdout)["all_proved"], (r.stdout, r.stderr)
    src = put(folder, MIXED)
    for cmd in ("check", "run", "build"):
        r = ulf(cmd, "--native", src)
        assert r.returncode == 1 and "values" in r.stderr + r.stdout, r


def refuse(folder, src):
    path = put(folder, src)
    r = ulf("check", "--json", path)
    assert r.returncode == 1 and "Traceback" not in r.stderr, r
    data = json.loads(r.stdout)
    assert not data["ok"] and not data["all_proved"] and any(
        p["severity"] == "error" and p["line"] for p in data["problems"]), data


def compare(folder):
    r = ulf("compare", put(folder, MIXED))
    assert not r.returncode and "same output" in r.stdout, r


def console(folder):
    r = same(folder, 'import sys\nprint(tuple(sys.argv[1:]), input())\nsys.exit(7)\n',
             ("--flag", "a b", "é"), "one line\n")
    assert "python" in r.stderr.lower(), r


def errors(folder):
    path = put(folder, 'def fail(*xs):\n    raise ValueError("bad value")\nfail(1)\n')
    r = ulf("run", path)
    assert r.returncode and "ValueError" in r.stderr and "bad value" in r.stderr, r
    assert re.search(r"main\.ulf(?:[\"'], line |:)3\b", r.stderr), r
    path = put(folder, "def sign(n: int) -> bool:\n    return n > 0\n" + REAL_CODE +
               "print(sign(dynamic(2**80)[0]))\n")
    r = ulf("run", path)
    assert r.returncode and "64" in r.stderr and not r.stdout, r


if __name__ == "__main__":
    failed = total = 0
    jobs = [(k, same, (v,)) for k, v in SAME.items()] + [(k, refuse, (v,)) for k, v in REFUSE.items()]
    jobs += [(fn.__name__, fn, ()) for fn in (receipt, native_only, compare, console, errors)]
    for name, fn, args in jobs:
        total += 1
        try:
            with tempfile.TemporaryDirectory() as d:
                fn(Path(d), *args)
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {type(e).__name__} {e}", flush=True)
    print(f"{total - failed} of {total} full Python tests passed")
    sys.exit(int(bool(failed)))
