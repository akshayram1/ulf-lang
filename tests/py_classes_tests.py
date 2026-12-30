"""python3 tests/py_classes_tests.py. Exercise the same transformations in the prover and native code."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ULF = Path(__file__).resolve().parents[1] / "bin" / "ulf"
BASE = """
class Base:
    def __init__(self, value: int):
        self._value = value
    # ensures: result == self._value
    @property
    def value(self) -> int:
        return self._value
    def describe(self) -> int:
        return self.value
class Child(Base):
    def __init__(self, value: int, rate: int):
        super().__init__(value)
        self.rate = rate
    def total(self) -> int:
        return self.describe() * self.rate
class Tiny(Base):
    pass
x = Child(value=8, rate=9)
print(x.value, x.total(), Tiny(3).describe())

# ensures: result == n
def construct(n: int) -> int:
    x = Tiny(n)
    return x._value
print(construct(8))
"""
WITH = """
class Scope:
    def __init__(self, value: int):
        self.value = value
    def __enter__(self):
        print("enter")
        return self
    def __exit__(self, kind, error, trace):
        print("exit", self.value)
        return False
# ensures: result == n
def test(n: int) -> int:
    with Scope(n) as obj:
        if n == 0:
            raise ValueError("oops")
        return obj.value
print(test(9))
try:
    test(0)
except ValueError:
    print("caught")
"""
VALUE = """
class Scope:
    def __enter__(self) -> int:
        return 7
    def __exit__(self, t, e, tb):
        print("exit")
with Scope() as n:
    print(n)
"""
MATCH = """
# ensures: result >= 0 and result <= 3
def score(x: int) -> int:
    match x:
        case 0:
            return 0
        case 1 | 2 if x == 1:
            return 1
        case -3:
            return 2
        case _:
            return 3
for i in range(-4, 4):
    print(score(i))

def choose(n: int) -> int:
    print("once")
    return n
match choose(1):
    case 0: print(0)
    case 1: print(1)
    case _: print(2)
"""
DATA = """
from dataclasses import dataclass
@dataclass
class Base:
    x: int
    def get(self) -> int:
        return self.x
@dataclass
class Child(Base):
    y: int
    def get(self) -> int:
        return self.x + self.y
print(Child(2, 5).get())
"""


def main():
    passed = 0
    failed = []
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "test.ulf"

        def check(label, code, want=None, refusal=False, python=sys.executable):
            nonlocal passed
            path.write_text("use python" + code, encoding="utf-8")
            args = ["check", "--native", "--json"] if want or refusal else ["compare"]
            r = subprocess.run([python, str(ULF), *args, str(path)], capture_output=True, text=True, timeout=40)
            ok = r.returncode == 0
            if want or refusal:
                result = json.loads(r.stdout)
                if refusal:
                    if label == "inherited default":
                        # CPython raises at class creation when a required field follows a default.
                        subprocess.run([python, str(ULF), "compare", str(path)], check=True, capture_output=True)
                    ok = r.returncode == 1 and any(p["line"] > 1 for p in result["problems"])
                else:
                    name, status = want
                    ok = r.returncode == int(status != "proved") and any(
                        f["name"] == name and f["status"] == status for f in result["functions"])
            if ok:
                passed += 1
            else:
                failed.append(label)
                print("FAIL", label, r.stdout, r.stderr)

        check("initializer, inheritance, getter", BASE)
        check("dataclass subclass override", DATA)
        check("manager on return and exception", WITH)
        check("manager returns a value", VALUE)
        for title, code, function, rule in [
            ("getter", BASE, "Base.ulf_get_value", "self._value"),
            ("inheritance", BASE, "construct", "n"),
            ("with", WITH, "test", "n"),
        ]:
            check(title + " proved", code, (function, "proved"))
            check(title + " broken", code.replace("result == " + rule, "result != " + rule),
                  (function, "open" if title == "with" else "broken"))
        check("identity comparison", BASE + "y = Child(8, 9)\nprint(x == y)\n", refusal=True)
        check("different field keyword", BASE + "print(Tiny(_value=2).value)\n", refusal=True)
        check("mutating property", BASE + "x.value = 4\n", refusal=True)
        check("shadowed property", "\ndef property(f):\n    return f\n" + BASE, refusal=True)
        check("non-trivial init", BASE.replace("self._value = value", "self._value = value + 1"), refusal=True)
        check("inherited default", DATA.replace("x: int", "x: int = 0"), refusal=True)
        check("suppressing context", WITH.replace("return False", "return True"), refusal=True)
        check("inspecting an exception", WITH.replace("return False", "print(error)"), refusal=True)
        check("rebinding the manager", WITH.replace("if n == 0:", "obj = Scope(7)\n        if n == 0:"), refusal=True)

        check("match proved by current Python", MATCH, ("score", "proved"))
        check("match broken on current Python", MATCH.replace("<= 3", "< 3"), ("score", "broken"))
        # 3.9 has no match syntax. An existing ulf-managed Python can still exercise it.
        newer = Path.home() / ".ulf/tools/python/bin/python3"
        python = sys.executable if sys.version_info >= (3, 10) else str(newer) if newer.exists() else None
        if python:
            check("match", MATCH)
            check("match on modern Python", MATCH, python=python)
            check("match proved", MATCH, ("score", "proved"), python=python)
            check("match broken", MATCH.replace("<= 3", "< 3"), ("score", "broken"), python=python)
            check("capture", MATCH.replace("case 0:", "case [a, b]:"), refusal=True, python=python)
        else:
            print("Skipped match tests (requires a Python 3.10+ parser)")
    print(f"{passed} of {passed + len(failed)} class and pattern checks passed")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
