"""Dictionaries, structs and nested lists: what must be refused, how a program stops, and attempts to fool the prover."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = 'use python\nfrom dataclasses import dataclass, field\n@dataclass\nclass P:\n    x: int\n    xs: list[int] = field(default_factory=list)\n    def go(self) -> int:\n        self.x += 1\n        return self.x\ndef ch(p: P) -> int:\n    p.x += 1\n    return p.x\n'
JS = 'use js\ninterface P { x: int; xs: int[] }\n'
CS = 'use csharp\nusing System;\nusing System.Collections.Generic;\n'
CS_END = '\nclass P { public int X; }\nstruct S { public int X; public void Go() { X++; } }\nstruct L { public int X; public List<int> A; }\n'
# (name, program, text in the error). In the real language each of these would do something that ulf's copies cannot do.
REFUSED = [
    ('alias', PY + "p = P(1)\nq = p\nq.x = 2\nprint(p.x)\n", "'p' was stored in 'q'"),
    ('alias2', PY + "p = P(1)\nps = [p]\nps[0].x = 3\nprint(p.x)\n", "'p' was stored in a list item"),
    ('alias3', PY + "ps = [P(1), P(2)]\nq = ps[0]\nps[0].x = 3\nprint(q.x)\n", "two names for one object ('ps')"),
    ('loopalias', PY + "ps = [P(1), P(2)]\nfor p in ps:\n    p.x = 4\nprint(ps[0].x)\n", "changing 'p' while 'p' is a second name for part of 'ps'"),
    ('loopmove', PY + "p = P(1)\nps: list[P] = []\nfor i in range(2):\n    ps.append(p)\nprint(len(ps))\n", "two names for one object ('p')"),
    ('retfield', PY + "def f(p: P) -> list[int]:\n    return p.xs\np = P(1)\nq = f(p)\nq.append(1)\nprint(len(p.xs))\n", "two names for one list ('p')"),
    ('retparam', PY + "def f(p: P) -> P:\n    return p\nprint(f(P(1)).x)\n", 'returning an object parameter'),
    ('twice', PY + "def f(a: P, b: P) -> None:\n    a.x = b.x + 1\np = P(1)\nf(p, p)\n", "passing 'p' twice"),
    ('grid', PY + "g = [[0] * 2] * 3\ng[0][0] = 1\nprint(g[1][0])\n", 'a list with the same object in every place'),
    ('rm', "use python\nd = {1: 2}\nfor k in d:\n    del d[k]\n", "removing keys of 'd' while looping"),
    ('listgrow', PY + "p = P(1, [1, 2])\nfor v in p.xs:\n    p.xs.append(v)\n", 'changing a list while looping over it'),
    ('itemafter', PY + "ps = [P(1)]\nfor p in ps:\n    print(p.x)\np.x = 4\nprint(ps[0].x)\n", "'p' might not have a value"),
    ('nested', PY + "def f(a: list[int], n: int) -> int:\n    return a[0] + n\ndef g(p: P) -> int:\n    p.xs = [9]\n    return 1\np = P(1, [1])\nprint(f(p.xs, g(p)))\n", "using 'p' next to a call that changes it"),
    ('selfref', "use python\nfrom dataclasses import dataclass\n@dataclass\nclass N:\n    next: list['N']\n", 'this type'),
    ('selfref2', "use js\ninterface N { kids: N[] }\n", 'contains itself'),
    ('js alias', JS + "const p: P = { x: 1, xs: [] }\nconst q = p\nq.x = 2\nconsole.log(p.x)\n", "'p' was stored in 'q'"),
    ('js spread', JS + "const p: P = { x: 1, xs: [] }\nconst q: P = { ...p, x: 2 }\nq.xs.push(1)\nconsole.log(p.xs.length)\n", "a copy that shares the list 'xs'"),
    ('js share', JS + "const a: int[] = [1]\nconst p: P = { x: 1, xs: a }\na.push(2)\nconsole.log(p.xs.length)\n", "'a' was stored in 'xs'"),
    ('js record', "use js\nconst d: Record<string, int> = {}\n", 'Record (use Map'),
    ('js idx', "use js\nconst d = new Map<string, int>()\nconsole.log(d['a'])\n", 'a Map has no [ ]'),
    ('cs list go', CS + "var ss = new List<S> { new S { X = 1 } };\nss[0].Go();\nConsole.WriteLine(ss[0].X);" + CS_END, 'changes a struct inside something else'),
    ('cs each go', CS + "var ss = new List<S> { new S { X = 1 } };\nforeach (var s in ss) s.Go();" + CS_END, 'changes a struct inside something else'),
    ('cs L', CS + "var a = new L { X = 1, A = new List<int>() };\nCh(a);\nvoid Ch(L q) { q.X = 2; }" + CS_END, "changing the struct parameter 'q'"),
    ('cs alias', CS + "var a = new P { X = 1 };\nvar b = a;\nb.X = 2;\nConsole.WriteLine(a.X);" + CS_END, "'a' was stored in 'b'"),
    ('cs grow', CS + "var a = new List<int> { 1 };\nforeach (var x in a) a.Add(x);\n", "changing 'a' while looping"),
    ('cs null', CS + "var d = new Dictionary<string, P>();\nvar x = d.GetValueOrDefault(\"a\");" + CS_END, 'would be null'),
    ('dkey', "use python\nd = {1.5: 2}\n", 'keys of type float'),
    ('replaced', "use python\nd = {1: 2}\nfor k in d:\n    d = {3: 4}\n", "giving 'd' a new value"),
    ('replaced2', "use python\nds = [{1: 2}, {3: 4}]\ni = 0\nfor k in ds[i]:\n    i = 1\n    print(k)\n", "giving 'i' a new value"),
    ('list copy', PY + "ps = [P(1)]\nqs = list(ps)\nqs[0].x = 3\nprint(ps[0].x)\n", 'copying a list of things that change'),
    ('values', PY + "d = {1: P(1)}\nvs = d.values()\nfor v in vs:\n    v.x = 3\nprint(d[1].x)\n", 'two names for one list'),
    ('getdefault', PY + "z = P(0)\nd = {1: P(1)}\nq = d.get(2, z)\nq.x = 5\nprint(z.x)\n", 'two names for one object'),
    ('get alias', PY + "d = {1: P(1)}\nq = d.get(1, P(0))\nq.x = 5\nprint(d[1].x)\n", 'two names for one object'),
    ('compr alias', PY + "ps = [P(1)]\nqs = [p for p in ps]\nqs[0].x = 5\nprint(ps[0].x)\n", "two names for one object ('p')"),
    ('cond move', PY + "p = P(1)\nps: list[P] = []\nif len(ps) == 0:\n    ps.append(p)\nprint(p.x)\n", "'p' was stored in an item"),
    ('c uninit', "use c\n#include <stdio.h>\ntypedef struct { int x; int y; } P;\nint main(void) { P p; p.x = 1; printf(\"%d\\n\", p.x); return 0; }\n", 'start it with zeros'),
    ('c ptr', "use c\n#include <stdio.h>\ntypedef struct { int x; int y; } P;\nint main(void) { P p = {1, 2}; P *q = &p; q->x = 3; printf(\"%d\\n\", p.x); return 0; }\n", '& here'),
    ('replaced3', PY + "@dataclass\nclass H:\n    d: dict[int, int]\nh = H({1: 2, 3: 4})\nfor k in h.d:\n    h.d = {5: 6, 7: 8}\n    print(h.d[k])\n", 'replacing a dictionary while looping'),
]

STOPS = [
    ("py missing key", 'use python\nd = {"a": 1}\nprint(d["b"])\n', ":3: stopped: this key is not in the dictionary"),
    ("py del missing", "use python\nd = {1: 1}\ndel d[2]\n", ":3: stopped: this key is not in the dictionary"),
    ("py pop missing", "use python\nd = {1: 1}\nx = d.pop(2)\n", ":3: stopped: this key is not in the dictionary"),
    ("py update missing", "use python\nd = {1: 1}\nd[4] += 1\n", ":3: stopped: this key is not in the dictionary"),
    ("py missing key inside", 'use python\nd = {1: {2: 3}}\nd[1][5] = 4\nd[7][5] = 4\n', ":4: stopped: this key is not in the dictionary"),
    ("py new key in loop", "use python\nd = {1: 1}\nfor k in d:\n    d[k + 1] = 1\n", ":3: stopped: a key was added to the dictionary while looping over it"),
    ("js missing key", "use js\nconst d = new Map<int, int>()\nconsole.log(d.get(1))\n", ":3: stopped: this key is not in the dictionary"),
    ("cs add twice", CS + "var d = new Dictionary<int, int>();\nd.Add(1, 1);\nd.Add(1, 2);\n", ":6: stopped: this key is already in the dictionary"),
    ("position -1 is not a key", "use csharp\nint i = -1;\nvar a = new int[2];\na[i] = 2;\n", ":4: stopped: a list position is outside the list"),
    ("nested position", "use python\ng = [[1], [2]]\nprint(g[1][1])\n", ":3: stopped: a list position is outside the list"),
]
A = """use python
from dataclasses import dataclass, field

@dataclass
class A:
    n: int
    m: int
    xs: list[int] = field(default_factory=list)

    # ensures: self.n == 1
    def one(self) -> None:
        self.n = 1

# requires: a.n < 1000 and a.n > -1000
def bump(a: A) -> None:
    a.n += 1

"""
# (name, code with one rule or one risk, is it true?). True ones must be proved, false ones must never be.
CLAIMS = [
    ("set and read", "# ensures: result == 5\ndef f(d: dict[int, int]) -> int:\n    d[1] = 5\n    return d[1]\n", True),
    ("another key may be the same", "# ensures: result == 5\ndef f(d: dict[int, int], k: int) -> int:\n    d[1] = 5\n    d[k] = 6\n    return d[1]\n", False),
    ("another key is different", "# requires: k != 1\n# ensures: result == 5\ndef f(d: dict[int, int], k: int) -> int:\n    d[1] = 5\n    d[k] = 6\n    return d[1]\n", True),
    ("missing key", "def f(d: dict[int, int]) -> int:\n    return d[1]\n", False),
    ("checked key", "def f(d: dict[int, int]) -> int:\n    if 1 in d:\n        return d[1]\n    return 0\n", True),
    ("removed key", "def f(d: dict[int, int]) -> int:\n    d[1] = 2\n    d.pop(1, 0)\n    return d[1]\n", False),
    ("cleared", "def f(d: dict[int, int]) -> int:\n    d[1] = 2\n    d.clear()\n    return d[1]\n", False),
    ("size after a new key", "# ensures: len(d) == old(len(d)) + 1\ndef f(d: dict[int, int], k: int) -> None:\n    d[k] = 1\n", False),
    ("size after a surely new key", "# requires: k not in d\n# ensures: len(d) == old(len(d)) + 1\ndef f(d: dict[int, int], k: int) -> None:\n    d[k] = 1\n", True),
    ("removed by a call", "def g(d: dict[int, int]) -> None:\n    d.clear()\n\ndef f(d: dict[int, int]) -> int:\n    d[1] = 2\n    g(d)\n    return d[1]\n", False),
    ("text keys", 'def f(d: dict[str, int]) -> int:\n    d["a"] = 2\n    return d["a"]\n', True),
    ("other text key", 'def f(d: dict[str, int]) -> int:\n    d["a"] = 2\n    return d["b"]\n', False),
    ("made text key", '# ensures: result == 2\ndef f(d: dict[str, int], s: str) -> int:\n    d["ab"] = 2\n    d["a" + s] = 3\n    return d["ab"]\n', False),
    ("keys in a loop", "def f(d: dict[int, int]) -> int:\n    t = 0\n    for k in d:\n        if d[k] == 4:\n            t = 1\n    return t\n", True),
    ("new key in a loop", "def f(d: dict[int, int]) -> None:\n    for k in d:\n        d[0] = 4\n", False),
    ("values in a loop", "# ensures: result == 0\ndef f(d: dict[int, int]) -> int:\n    t = 0\n    for k, v in d.items():\n        t = v\n    return t\n", False),
    ("field changed by a call", "# requires: a.n == 5\n# ensures: result == 5\ndef f(a: A) -> int:\n    bump(a)\n    return a.n\n", False),
    ("rule of a method", "# ensures: result == 1\ndef f(a: A) -> int:\n    a.one()\n    return a.n\n", True),
    ("other field after a call", "# requires: a.m == 5\n# ensures: result == 5\ndef f(a: A) -> int:\n    a.one()\n    return a.m\n", False),
    ("field in a loop", "# ensures: a.n == old(a.n)\ndef f(a: A) -> None:\n    for i in range(3):\n        a.n = i\n", False),
    ("untouched field in a loop", "# ensures: a.m == old(a.m)\ndef f(a: A) -> None:\n    for i in range(3):\n        a.n = i\n", True),
    ("item changed by a call", "# requires: len(ps) == 2 and ps[0].n == 5 and ps[1].n == 5\n# ensures: ps[0].n == 5\ndef f(ps: list[A], i: int) -> None:\n    if i >= 0 and i < 2:\n        bump(ps[i])\n", False),
    ("other item", "# requires: len(ps) == 2 and ps[0].n == 5 and ps[1].n == 5\n# ensures: ps[0].n == 5\ndef f(ps: list[A]) -> None:\n    bump(ps[1])\n", True),
    ("negative position", "# requires: len(ps) == 2 and ps[0].n == 5\n# ensures: ps[0].n == 5\ndef f(ps: list[A]) -> None:\n    ps[-2].n = 6\n", False),
    ("item in a loop", "# requires: len(ps) == 2 and ps[0].n == 5\n# ensures: ps[0].n == 5\ndef f(ps: list[A]) -> None:\n    for i in range(2):\n        ps[i].n = 6\n", False),
    ("old value of an item", "# requires: len(ps) > 0\n# ensures: ps[0].n == old(ps[0].n) + 1\ndef f(ps: list[A]) -> None:\n    ps[0].n = 1\n", False),
    ("inner list", "# requires: len(g) == 2 and len(g[0]) == 1 and len(g[1]) == 1\n# ensures: result == 3\ndef f(g: list[list[int]]) -> int:\n    g[0][0] = 3\n    g[1].append(4)\n    return g[0][0]\n", True),
    ("inner list replaced", "# requires: len(g) == 2 and len(g[0]) == 1\n# ensures: result == 3\ndef f(g: list[list[int]], i: int) -> int:\n    g[0][0] = 3\n    if i == 0 or i == 1:\n        g[i] = [4]\n    return g[0][0]\n", False),
    ("inner size", "# requires: len(g) == 1\ndef f(g: list[list[int]]) -> int:\n    return g[0][0]\n", False),
    ("field overflow", "def f(a: A) -> None:\n    a.n += 1\n", False),
    ("list in a field", "# ensures: result == 9\ndef f(a: A) -> int:\n    a.xs.append(9)\n    return a.xs[-1]\n", True),
    ("pop gives the value", "# ensures: result == 4 and 1 not in d\ndef f(d: dict[int, int]) -> int:\n    d[1] = 4\n    x = d.pop(1)\n    return x\n", True),
    ("get with a default", "# ensures: result >= 0\ndef f(d: dict[int, int], k: int) -> int:\n    return d.get(k, 0)\n", False),
]
OTHER = [
    ("c copy", "use c\ntypedef struct { int x, y; } P;\nvoid set(P p) { p.x = 9; }\n// ensures: result == 1\nint f(void) { P p = {1, 2}; set(p); return p.x; }\n", True),
    ("c pointer", "use c\ntypedef struct { int x, y; } P;\nvoid set(P *p) { p->x = 9; }\n// ensures: result == 1\nint f(void) { P p = {1, 2}; set(&p); return p.x; }\n", False),
    ("c copied parameter", "use c\ntypedef struct { int x, y; } P;\n// ensures: result == p.x\nint f(P p) { p.x = 9; return p.x; }\n", False),
    ("cs struct method", CS + "struct S { public int X; public void Go() { X = 3; } }\n// ensures: result == 1\nint f() { var s = new S { X = 1 }; s.Go(); return s.X; }\n", False),
    ("cs value copy", CS + "struct S { public int X; }\n// ensures: result == 1\nint f() { var s = new S { X = 1 }; var t = s; t.X = 2; return s.X; }\n", True),
    ("js spread", JS + "interface Q { x: int; y: int }\n// ensures: result === 3\nfunction f(q: Q): int { const r: Q = { ...q, x: 1 }; return r.x + 2 }\n", True),
    ("js default", JS + "// ensures: result === 3\nfunction f(m: Map<int, int>): int { return m.get(1) ?? 3 }\n", False),
]


def run(d, *args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, cwd=d)
    return r.returncode, r.stdout + r.stderr


def fails(c):
    name, src, want = c
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(src)
        flags = ["--native", "--legacy-python"] if name == "alias" else []
        if flags:
            code, out = run(d, "compare", "a.ulf")
            if code:
                return name, False, out
        problem = fallback_cases.compare("data", name, src, d)
        if problem:
            return name, False, problem
        flags = flags or fallback_cases.native(src, c in REFUSED)
        code, out = run(d, "run", *flags, "a.ulf")
        return name, code != 0 and want in out, out


def claim(c):
    name, src, true = c
    src = src if src.startswith("use ") else A + src
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(src)
        code, out = run(d, "check", "--json", "--no-cache", "a.ulf")
        try:
            info = json.loads(out)
            mine = [p for p in info["problems"] if p["function"] == "f"]
            return ("true: " if true else "false: ") + name, info["proofs_ran"] and any(f["name"] == "f" for f in info["functions"]) and (not mine) == true, out
        except (ValueError, KeyError):
            return name, False, out


if __name__ == "__main__":
    with ThreadPoolExecutor(6) as ex:
        a, b = ex.map(fails, REFUSED + STOPS), ex.map(claim, CLAIMS + OTHER)
        res = list(a) + list(b)
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} data checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
