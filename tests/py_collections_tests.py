"""python3 tests/py_collections_tests.py — native runs against Python, contracts and refusals."""
import json
import subprocess
import tempfile
from pathlib import Path

ULF = Path(__file__).resolve().parents[1] / "bin" / "ulf"

COMPARE = [
    # Distinct inputs, many tied keys, odd final runs and a non-power-of-two size.
    """xs = [(i * 1031) % 32749 - 16000 for i in range(16387)]
ys = sorted(xs, key=lambda x: x % 17, reverse=True)
xs.sort()
for i in range(len(xs)):
    print(xs[i], ys[i])""",
    """xs = [5, -4, -2, 4, 2, 3, -2]
print(sorted(xs), xs, sorted(xs, key=lambda x: x % 3))
xs.sort(key=abs, reverse=True)
print(xs)
xs.sort(reverse=False)
print(xs)""",
    """xs = ["Hi", "a", "BB", "c", "dd", "E", "\\\\", "'", "\\n"]
print(sorted(xs, key=len), sorted(xs, key=str.lower, reverse=True))
xs.sort(key=lambda x: len(x), reverse=True)
print(xs)""",
    """def order(xs: list[float], reverse: bool) -> list[float]:
    return sorted(xs, reverse=reverse)
print(order([], True), order([2.5, -0.0, 0.0, -1.5], False))""",
    """def pair(x: int) -> tuple[int,str,bool]:
    print(x)
    return x+1, "value", x>0
a,b,c = pair(4)
print(a,b,c)
a,d = a*2,a
a,d = d,a
print(a,d,pair(1)[-1],pair(0))""",
    """s = {1,2,1}
s.add(3)
s.discard(9)
s.remove(1)
t: set[int] = set()
t.add(3)
print(1 in s, 3 not in t, len(s), sorted(s), sorted(s|t), sorted(s&t), sorted(t-s), sorted(s^t))
print(t < s, t.issubset(s), t == s, s != t, s.issuperset(t), t.isdisjoint(s))
t.clear()
print(sorted(t))""",
    """def unique(xs: list[int]) -> list[int]:
    return sorted(set(xs))
print(unique([2,2,1,1,3]), unique([]))
s = {"zz", "a", "x"}
t = {"a", "bb"}
print(sorted(s.union(t)), sorted(s.intersection(t)), sorted(s.difference(t)), sorted(s.symmetric_difference(t)))
for k in sorted(t):
    print(k)""",
]

# Each wrong rule must fail, even if the verifier cannot find a concrete counterexample.
PROOFS = [
    ("def f(xs: list[int]) -> int:\n    xs.sort()\n    return len(xs)", "result == len(xs)", "result < 0"),
    ("def f(xs: list[int]) -> int: return len(sorted(xs))", "result >= 0", "result == -1"),
    ("def f(a: int, b: int) -> tuple[int,int]: return a,b", "result[0] == a and result[1] == b", "result[1] == a"),
    ("def f(s: set[int], n: int) -> None: s.add(n)", "n in s", "n not in s"),
]

REFUSE = [
    ("s = {1,2}\nprint(s)", "sorted"),
    ("s = {1,2}\nfor v in s: print(v)", "sorted"),
    ("s = {1,2}\nprint(sorted(s,key=abs))", "ties"),
    ("def p() -> tuple[int,int]: return 1,2\na,b,c = p()", "unpacking"),
    ("def p() -> tuple[int,int]: return 1,2\nprint(p()[3])", "index"),
    ("n = 3\nprint(sorted([1,2],key=lambda x: x%n))", "captures"),
]


def main():
    count = 0
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "test.ulf"

        def check(source):
            file.write_text("use python\n" + source + "\n")
            run = subprocess.run([ULF, "check", "--native", "--json", file], capture_output=True, text=True)
            assert run.stdout, run.stderr
            return json.loads(run.stdout)

        for source in COMPARE:
            file.write_text("use python\n" + source + "\n")
            run = subprocess.run([ULF, "compare", file], capture_output=True, text=True)
            assert run.returncode == 0, (source, run.stdout, run.stderr)
            count += 1
        for source, good, bad in PROOFS:
            for rule in (good, bad):
                report = check("# ensures: " + rule + "\n" + source)
                status = next(f["status"] for f in report["functions"] if f["name"] == "f")
                assert (status == "proved") == (rule == good) == report["ok"], report
                count += 1
        for source, expected in REFUSE:
            report = check(source)
            compared = subprocess.run([ULF, "compare", file], capture_output=True, timeout=40)
            assert compared.returncode == 0, (source, compared.stdout, compared.stderr)
            assert not report["ok"] and any(expected in p["message"] and p["line"] > 1 for p in report["problems"]), report
            count += 1
    print(f"{count}/{len(COMPARE) + 2*len(PROOFS) + len(REFUSE)} Python collection checks passed")


if __name__ == "__main__":
    main()
