"""python3 tests/pynative_tests.py. See also py_{classes,collections,functions}_tests.py."""
import json
from pathlib import Path
import subprocess
import tempfile

ULF = Path(__file__).resolve().parents[1] / "bin/ulf"
SAME = [
    """def bump(xs: list[int]) -> int:
    xs.append(10)
    return len(xs)
print(bump([0]),bump([]))""",
    """def update(d: dict[str, int]) -> int:
    d['key'] = 42
    return d['key']
print(update({}))""",
    """def unique(xs):
    return sorted(set(xs))
print(unique([4,2,4]))""",
    """def price(n: int, tax: int = 5, fee: int = 0) -> int:
    return n + tax + fee
print(price(2), price(fee=6,n=3), price(5,fee=2,tax=3))""",
    """def show(x: float, n: int) -> str:
    return f'{x:.2f}|{n:>5}|{n:,}'
for x in [2.675, -0.0, 1.125, 0.375, 1.0e25]:
    for n in [-9223372036854775807, -123, -1000, 0, 1234567]:
        print(show(x,n))""",
    """def double(x):
    return x+x
def wrap(y):
    return double(y)
print(wrap(6), wrap(1.25), wrap("ull"))""",
    """def size(xs):
    ys = xs
    ys.append(4)
    return len(xs)
a = [2]
print(size(a),a[1])""",
    """d = {"n":1}
b = d
b["n"] += 4
print(d["n"])""",
    """from dataclasses import dataclass
@dataclass
class Pos:
    x: int
p = Pos(1)
q = p
q.x += 1
print(p.x)""",
    """def identity(x):
    return x
print(identity(1), identity(2.0), identity("x"), identity(False))""",
    """def f(a, b=3):
    return a+b
print(f(2),f(b=0.5,a=1.5))""",
]
PROVE = [
    ("# ensures: result == a\ndef pick(a: int,b: int=5) -> int: return a\nprint(pick(a=1))","pick","proved"),
    ("# ensures: result == a\ndef pick(a): return a\nprint(pick(1))","pick","proved"),
    ("# ensures: len(result) >= 5\ndef pad(a: int) -> str: return f'{a:>5}'","pad","proved"),
    ("# ensures: len(result) > 5\ndef pad(a: int) -> str: return f'{a:>5}'","pad","not proved"),
    ("# ensures: result == 2\ndef size() -> int:\n    a=[1]\n    b=a\n    b.append(3)\n    return len(a)","size","proved"),
    ("# ensures: result == 1\ndef size() -> int:\n    a=[1]\n    b=a\n    b.append(3)\n    return len(a)","size","not proved"),
    ("# requires: 0<=n<=1000\n# ensures: result <= 4*n\ndef total(n: int) -> int:\n    s=0\n    for i in range(n): s+=4\n    return s","total","proved"),
    ("# requires: 0<=n<=1000\n# ensures: result <= 4*n\ndef total(n: int) -> int:\n    s=0\n    for i in range(n):\n        s+=4\n        s+=1\n    return s","total","not proved"),
    ("def count(n):\n    t=0\n    for i in range(n): t+=1\n    return t","count","proved"),
    ("def inc(x): return x+1\nprint(inc(1))","inc","not proved"),
]
BAD = [
    ("def f(a): return a", "needs a type"),
    ("def f(a: int=1) -> int: return a\nprint(f(2,a=3))", "repeated"),
    ("def f(a: list[int]=[]) -> int: return len(a)", "mutable"),
    ("def f(a: int,b: int) -> int: return a\nprint(f(b=int('1'),a=int('2')))", "order"),
    ("def f(a): return 1\n" + "\n".join(f"print(f({v}))" for v in ["1","1.0","'x'","True","[1]","[1.0]","['x']","[True]","{1:2}"]), "8 native"),
]

with tempfile.TemporaryDirectory() as d:
    p = Path(d)/"p.ulf"
    def cmd(src, *args):
        p.write_text("use python\n"+src+"\n")
        r = subprocess.run([ULF,*args,p], capture_output=True, text=True, timeout=60)
        assert "Traceback" not in r.stderr, (src,r.stderr)
        return r
    for src in SAME:
        r = cmd(src, "compare")
        assert not r.returncode, (src,r.stdout,r.stderr)
    for src,name,status in PROVE:
        r = cmd(src, "check", "--json", "--native")
        data = json.loads(r.stdout)
        f = next((f for f in data["functions"] if f["name"]==name), None)
        assert f and (f["status"]=="proved")== (status=="proved"), (src,r.stdout)
    for src,want in BAD:
        r = cmd(src,"check","--native")
        assert r.returncode and want in r.stderr, (src,r.stdout,r.stderr)
    n = len(SAME)+len(PROVE)+len(BAD)
    print(f"{n} of {n} native Python checks passed")
