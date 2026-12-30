"""Rules on a type ('always'): what works in each language, and many attempts to get a value past the rule."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = "use python\n# always: value >= 1 and value <= 12\nMonth = int\n"
JS = "use js\n// always: value >= 1 && value <= 12\ntype Month = int\n"
C = "use c\n#include <stdio.h>\n// always: value >= 1 && value <= 12\ntypedef int Month;\ntypedef struct { Month m; int d; } Day;\n"
CS = "use csharp\nusing System.Text.Json;\n// always: value >= 1 && value <= 12\nusing Month = int;\n"
PAIR = "use python\nimport json\nfrom dataclasses import dataclass, replace\nfrom typing import TypedDict\n# always: low <= high\n@dataclass\nclass R:\n    low: int\n    high: int\n    note: str = ''\n"
BREAKS = "breaks the 'always' rule"

# (name, source, exit code of 'ulf run', texts that must be in what it prints)
RUN = [
    # ---- it works
    ("python", PY + "# ensures: result >= 1\ndef low(m: Month) -> int:\n    return m\ndef nxt(m: Month) -> Month:\n    if m == 12:\n        return 1\n    return m + 1\nk: Month = 11\nk += 1\nprint(nxt(k), low(3), Month(4))", 0, ["1 3 4"]),
    ("javascript", JS + "function nxt(m: Month): Month { if (m === 12) return 1; return m + 1 }\nconst xs: Month[] = [1, 12]\nfor (const x of xs) console.log(nxt(x))", 0, ["2\n1"]),
    ("c", C + "Month nxt(Month m) { return m == 12 ? 1 : m + 1; }\nint main(void) { Day d = {12, 1}; d.m = nxt(d.m); printf(\"%d\\n\", d.m); return 0; }", 0, ["1"]),
    ("csharp", CS + "Month Nxt(Month m) { return m == 12 ? 1 : m + 1; }\nMonth m = 12;\nConsole.WriteLine(Nxt(m));", 0, ["1"]),
    ("other python forms", "use python\nfrom typing import NewType, TypeAlias\nA: TypeAlias = int\ntype B = list[A]\nD = NewType('D', int)\nxs: B = [1, 2]\nd: D = D(4)\nprint(xs[1] + d)", 0, ["6"]),
    ("plain names", "use c\n#include <stdio.h>\ntypedef unsigned char Byte;\ntypedef const char *Text;\nint main(void) { Byte b = 255; b++; Text t = \"hi\"; printf(\"%d %s\\n\", b, t); return 0; }", 0, ["0 hi"]),
    ("text", "use python\n# always: len(value) > 0 and len(value) <= 5\nName = str\n# ensures: result >= 1\ndef size(n: Name) -> int:\n    return len(n)\nn: Name = 'bob'\nprint(size(n), n + '!', n[0])", 0, ["3 bob! b"]),
    ("fields", PAIR + "# ensures: result >= 0 or r.high > 100 or r.low < -100\ndef width(r: R) -> int:\n    return r.high - r.low\nr = R(1, 4)\nr.note = 'x'\nprint(width(r), r.note)", 0, ["3 x"]),
    ("read a list as plain numbers", PY + "def total(xs: list[int]) -> int:\n    t = 0\n    for x in xs:\n        t += x\n    return t\nms: list[Month] = [1, 5]\nprint(total(ms))", 0, ["6"]),
    # ---- known values: an error with the line
    ("constant", PY + "m: Month = 13", 1, ["a.ulf:4: error", "13 breaks its rule on line 2"]),
    ("constant in c", C + "const Month TOP = 13;\nint main(void) { return 0; }", 1, ["a.ulf:6: error", "13 breaks"]),
    ("constant argument", PY + "def f(m: Month) -> int:\n    return m\nprint(f(0))", 1, ["a.ulf:6: error", "0 breaks"]),
    ("constant return", CS + "Month F() { return 40; }\nConsole.WriteLine(F());", 1, ["a.ulf:5: error"]),
    ("constant text", "use python\n# always: len(value) > 0\nName = str\nn: Name = ''", 1, ['"" breaks its rule']),
    ("constant fields", PAIR + "r = R(3, 2)", 1, ["break its rule on line 5"]),
    ("default field", "use python\nfrom dataclasses import dataclass\n" + PY[11:] + "@dataclass\nclass D:\n    x: int\n    m: Month = 40\nprint(D(1).m)", 1, ["40 breaks"]),
    ("array rest is zero", C + "int main(void) { Month d[3] = {1}; printf(\"%d\\n\", d[1]); return 0; }", 1, ["starts as zero"]),
    ("struct of zeros", C + "int main(void) { Day d = {0}; printf(\"%d\\n\", d.m); return 0; }", 1, ["0 breaks"]),
    ("new array", CS + "var xs = new Month[3];\nConsole.WriteLine(xs[0]);", 1, ["starts as zero"]),
    ("new object", CS + "var d = new Day();\nConsole.WriteLine(d.M);\nclass Day { public Month M; }", 1, ["starts as zero"]),
    # ---- smuggling: the program must stop, or be refused
    ("smuggle by return", PY + "def f(x: int) -> Month:\n    return x\nprint(f(12))\nprint(f(13))", 101, ["12\n", "a.ulf:5: stopped", BREAKS]),
    ("smuggle by argument", PY + "def f(m: Month) -> int:\n    return m\ndef g(x: int) -> int:\n    return f(x + 1)\nprint(g(12))", 101, ["a.ulf:7: stopped", BREAKS]),
    ("smuggle by +=", PY + "m: Month = 12\nm += 1\nprint('bad')", 101, ["a.ulf:5: stopped"]),
    ("smuggle by ++", C + "int main(void) { Day d = {12, 1}; d.m++; printf(\"bad\\n\"); return 0; }", 101, [BREAKS]),
    ("smuggle by a loop", C + "int main(void) { for (Month m = 11; m < 50; m++) printf(\"%d\\n\", m); return 0; }", 101, ["11\n12\n", BREAKS]),
    ("smuggle by a loop variable", PY + "m: Month = 1\nfor m in range(0, 20):\n    pass\nprint(m)", 1, ["cannot become"]),
    ("smuggle by list item", JS + "const xs: Month[] = [1, 2]\nxs[0] = xs[1] * 7\nconsole.log('bad')", 101, ["a.ulf:5: stopped"]),
    ("smuggle by append", PY + "def f(n: int) -> list[Month]:\n    out: list[Month] = []\n    for i in range(n):\n        out.append(i + 1)\n    return out\nprint(len(f(12)))\nprint(len(f(13)))", 101, ["12\n", "a.ulf:7: stopped"]),
    ("smuggle by a second list name", PY + "ms: list[Month] = [1]\nxs: list[int] = ms\nxs.append(99)\nprint(ms[1])", 1, ["cannot have two names"]),
    ("smuggle by a plain list", PY + "xs: list[int] = [99]\nms: list[Month] = xs\nprint(ms[0])", 1, ["list[Month]"]),
    ("smuggle by a function that writes", PY + "def put(xs: list[int]) -> None:\n    xs.append(99)\nms: list[Month] = [1]\nput(ms)\nprint(ms[1])", 1, ["must be list[int]"]),
    ("smuggle by a pointer", C + "void put(int *p, int n) { for (int i = 0; i < n; i++) p[i] = 99; }\nint main(void) { Month d[2] = {1, 2}; put(d, 2); return d[0]; }", 1, ["must be int[]"]),
    ("smuggle by ->", C + "void set(Day *d, int x) { d->m = x; }\nint main(void) { Day d = {3}; set(&d, 40); printf(\"bad\\n\"); return 0; }", 101, [BREAKS]),
    ("smuggle by a cast", C + "int main(void) { int x = 13; Day d = {1, 1}; d.m = (Month)x; printf(\"bad\\n\"); return 0; }", 101, [BREAKS]),
    ("smuggle by dictionary", PY + "d: dict[str, Month] = {'a': 3}\nd['a'] += 10\nprint('bad')", 101, ["a.ulf:5: stopped"]),
    ("smuggle by dictionary keys", PY + "d: dict[Month, int] = {99: 3}", 1, ["keys of a type with 'always' rules"]),
    ("smuggle by an optional value", PY.replace("\n", "\nfrom typing import Optional\n", 1) + "def f(x: int) -> Optional[Month]:\n    if x == 0:\n        return None\n    return x\nr = f(0)\nr = f(40)\nprint('bad')", 101, ["a.ulf:8: stopped"]),
    ("smuggle by JSON", JS + "interface D { m: Month; more: Month[] }\nconst a: D = JSON.parse('{\"m\": 1, \"more\": [2]}')\nconsole.log(a.more[0])\nconst b: D = JSON.parse('{\"m\": 1, \"more\": [2, 13]}')\nconsole.log('bad')", 101, ["2\n", "a.ulf:7: stopped", BREAKS]),
    ("smuggle by missing JSON", CS + "var d = JsonSerializer.Deserialize<Day>(\"{}\");\nConsole.WriteLine(\"bad\");\nclass Day { public Month M { get; set; } }", 101, [BREAKS]),
    ("smuggle by caught JSON", PY.replace("\n", "\nimport json\n", 1) + "try:\n    ms: list[Month] = json.loads('[1, 44]')\n    print('bad')\nexcept ValueError:\n    print('bad')", 101, ["a.ulf:6: stopped"]),
    ("smuggle by a package", PY.replace("\n", "\nimport statistics\n", 1) + "ms: list[Month] = statistics.multimode([1, 1, 44, 44])\nprint('bad')", 101, [BREAKS]),
    ("smuggle by another language", PY + "def f(m: Month) -> int:\n    return m\nuse c\nint g(int x) { return f(x); }\nuse js\nconsole.log(g(3))\nconsole.log(g(13))", 101, ["3\n", "a.ulf:7: stopped"]),
    ("smuggle by nan", "use python\n# always: value >= 0.0\nPos = float\ndef f(x: float) -> Pos:\n    return x\ni = 1e308 * 10.0\nprint(f(i))\nprint(f(i - i))", 101, ["inf\n", BREAKS]),
    ("smuggle by overflow in the rule", "use python\n# always: value * 4611686018427387904 >= 0\nOdd = int\ndef f(x: int) -> Odd:\n    return x\nprint(f(0))\nprint(f(2))", 101, ["0\n", "a.ulf:2: stopped"]),
    ("smuggle by a second type", "use python\n# always: value >= 0\nNat = int\n# always: value <= 12\nMonth = Nat\ndef f(x: int) -> Month:\n    return x\nprint(f(3))\nprint(f(-1))", 101, ["3\n", BREAKS]),
    ("smuggle by one field", PAIR + "    def grow(self) -> None:\n        self.low += 5\nr = R(1, 2)\nr.grow()", 1, ["cannot change on its own"]),
    ("smuggle by ->field", "use c\n// always: a < b\ntypedef struct { int a; int b; } R;\nvoid f(R *r) { r->a = 100; }\nint main(void) { R r = {1, 2}; f(&r); return r.a; }", 1, ["cannot change on its own"]),
    ("smuggle by replace", PAIR + "def f(x: int) -> R:\n    r = R(1, 2)\n    return replace(r, low=x)\nprint(f(2).low)\nprint(f(3).low)", 101, ["2\n", "a.ulf:13: stopped"]),
    ("smuggle by with", "use csharp\nvar r = new R(5, 7);\nvar e = r with { B = r.A - 1 };\nConsole.WriteLine(\"bad\");\n// always: A < B\nrecord R(int A, int B);", 101, [BREAKS]),
    ("smuggle by spread", "use js\n// always: a < b\ninterface R { a: int; b: int }\nconst r: R = { a: 1, b: 2 }\nconst s: R = { ...r, a: r.b }\nconsole.log('bad')", 101, [BREAKS]),
    ("smuggle by JSON fields", PAIR.replace("@dataclass\nclass R:", "class R(TypedDict):").replace("    note: str = ''\n", "") + "ps: list[R] = json.loads('[{\"low\": 1, \"high\": 2}, {\"low\": 3, \"high\": 2}]')\nprint('bad')", 101, [BREAKS]),
    # ---- refused, or an error in the rule
    ("above a list", "use python\n# always: len(value) > 0\nXs = list[int]", 1, ["'always' above a list"]),
    ("rule about a list field", "use python\nfrom dataclasses import dataclass\n# always: len(xs) > 0\n@dataclass\nclass D:\n    xs: list[int]", 1, ["always"]),
    ("above a function", "use python\n# always: x > 0\ndef f(x: int) -> int:\n    return x", 1, ["must sit directly above a type"]),
    ("spelling", "use python\n# alwys: value >= 1\nMonth = int", 1, ["looks like a rule"]),
    ("without colon", "use js\n// always value >= 1\ntype Month = int", 1, ["looks like a rule"]),
    ("only a comment", "use python\n# always remember the milk\n# Always: the first one wins\nx = 1\nprint(x)", 0, ["1"]),
    ("rule that calls", "use python\ndef ok(x: int) -> bool:\n    return x > 0\n# always: ok(value)\nMonth = int\nm: Month = 1", 1, ["a.ulf:4"]),
    ("defined by itself", "use js\ntype A = B\ntype B = A", 1, ["defined by itself"]),
    ("no value fits", "use python\n# always: value > 5 and value < 3\nNever = int\n# ensures: result == 7\ndef f(x: Never) -> int:\n    return 8\nprint(1)", 1, ["no value can ever follow"]),
]

# (name, source, lines 'ulf check' must say, texts it must not say)
CHECK = [
    ("known inside", PY + "# ensures: result >= 2\ndef f(m: Month) -> int:\n    return m + 1", ["proved: f"], []),
    ("known from calls", PY + "def g(x: int) -> Month:\n    return x\n# ensures: result >= 1\ndef f(x: int) -> int:\n    return g(x)", ["proved: f", "a.ulf:5: warning"], []),
    ("known in lists", PY + "# requires: i >= 0 and i < len(xs)\n# ensures: result <= 12\ndef f(xs: list[Month], i: int) -> int:\n    return xs[i]", ["proved: f"], []),
    ("known in fields", C + "// ensures: result >= 1\nint f(Day *d) { return d->m; }\nint main(void) { Day d = {1, 2}; return f(&d) - 1; }", ["proved: f"], []),
    ("known about fields", PAIR + "# ensures: result\ndef f(r: R) -> bool:\n    return r.low <= r.high", ["proved: f"], []),
    ("missing key is not known", PY + "# ensures: result >= 1\ndef f(d: dict[str, Month]) -> int:\n    return d.get('x', 0)", ["a.ulf:4: error"], ["proved: f:"]),
    ("place outside the list is not known", PY + "# ensures: xs[99] >= 1\ndef f(xs: list[Month]) -> int:\n    return 1", ["a.ulf:4: error"], ["proved: f:"]),
    ("another plain number is not known", PY + "# ensures: result >= 1\ndef f(m: Month, x: int) -> int:\n    y = x\n    return y", ["a.ulf:4: error"], ["proved: f:"]),
    ("plain copy that changes", PY + "# ensures: result <= 12\ndef f(m: Month) -> int:\n    x = m + 0\n    x += 5\n    return x", ["a.ulf:4: error"], ["proved: f:"]),
    ("other field is not known", PAIR + "# ensures: result <= 5\ndef f(r: R) -> int:\n    return r.low", ["a.ulf:11: error"], ["proved: f:"]),
]


def ulf(*args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def put(d, src, name="a.ulf"):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(src + "\n")
    return p


def has(got, code, *texts):
    assert got[0] == code and all(t in got[1] for t in texts), got


def run(case):
    name, src, code, texts = case
    with tempfile.TemporaryDirectory() as d:
        got = ulf("run", *fallback_cases.native(src, code == 1), put(d, src))
        ok = got[0] == code and all(t in got[1] for t in texts) and (code == 1 or "bad\n" not in got[1])
        return name, ok, "" if ok else str(got)


def check(case):
    name, src, texts, never = case
    with tempfile.TemporaryDirectory() as d:
        got = ulf("check", put(d, src))
        ok = all(t in got[1] for t in texts) and not any(t in got[1] for t in never)
        return "check: " + name, ok, "" if ok else str(got)


LIB = PY + "def nxt(m: Month) -> Month:\n    if m == 12:\n        return 1\n    return m + 1\ndef same(x: int) -> Month:\n    return x"


def t_trust_keeps_checks(d):
    p = put(d, LIB + "\ndef twice(m: Month) -> int:\n    return m * 2\nprint(twice(nxt(3)))\nprint(same(13))")
    has(ulf("build", p, "-o", os.path.join(d, "app"), "--trust-proofs"), 0, "built")
    r = subprocess.run([os.path.join(d, "app")], capture_output=True, text=True)
    assert r.returncode and r.stdout == "8\n", r


def t_library(d):
    has(ulf("build", put(d, LIB), "--lib", "-o", os.path.join(d, "months")), 0, "built")
    code = "import months\nprint(months.nxt(12))\nfor f in (months.nxt, months.same):\n    try:\n        print('bad', f(13))\n    except (months.Refused, months.Stopped) as e:\n        print(type(e).__name__, e)"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=os.path.join(d, "months"))
    assert r.returncode == 0 and r.stdout.startswith("1\nRefused nxt: always: value >= 1 and value <= 12\nStopped same: ") and "bad" not in r.stdout, r


def t_receipt(d):
    p, app = put(d, LIB + "\nprint(nxt(1))"), os.path.join(d, "app")
    has(ulf("build", p, "-o", app), 0, "built")
    with open(app + ".proof.json") as f:
        r = json.load(f)
    fs = {f["name"]: f for f in r["functions"]}
    assert "always: value >= 1 and value <= 12" in fs["nxt"]["rules"] and fs["nxt"]["status"] == "proved" and fs["same"]["status"] == "broken", r
    has(ulf("receipt", app, p), 0, "matches")


def t_since(d):
    old = put(d, LIB, "old.ulf")
    has(ulf("check", put(d, LIB), "--since", old), 0)
    has(ulf("check", put(d, LIB.replace("<= 12\n", "<= 99\n", 1)), "--since", old), 1, "'Month' lost a rule", "'Month' accepts less")
    has(ulf("check", put(d, LIB.replace("# always: value >= 1 and value <= 12\n", "")), "--since", old), 1, "'Month' lost a rule")
    has(ulf("check", put(d, LIB.replace("Month = int", "Month = float").replace("return 1\n", "return 1.0\n")), "--since", old), 1, "was made of int")
    has(ulf("check", put(d, LIB.replace("m: Month", "m: int")), "--since", old), 1)


def t_since_fields(d):
    old = put(d, PAIR, "old.ulf")
    has(ulf("check", put(d, PAIR.replace("low <= high", "low < high")), "--since", old), 1, "'R' lost a rule")


def t_same(d):
    p = put(d, LIB + "\ndef short(m: Month) -> int:\n    return m % 12 + 1\ndef wrong(m: Month) -> Month:\n    return m + 1")
    has(ulf("same", p, "nxt", "short"), 0, "same")
    has(ulf("same", p, "nxt", "wrong"), 1, "DIFFERENT")


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(d)
            return t.__name__[2:], True, ""
        except Exception:
            import traceback
            return t.__name__[2:], False, traceback.format_exc()


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as ex:
        a, b = ex.map(run, RUN), ex.map(check, CHECK)
        c = ex.map(one, [t for n, t in sorted(globals().items()) if n.startswith("t_")])
        res = list(a) + list(b) + list(c)
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} type rule checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
