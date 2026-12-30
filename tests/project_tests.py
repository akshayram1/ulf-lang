"""Projects with several files: what they print, where mistakes are shown, and that proofs, receipts and libraries see every file."""
import glob, json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "../bin/ulf")
FINE = "use python\n\ndef f(x: int) -> int:\n    return x // 2\nK = 3\n"
HALF = "use python\n\n# requires: x >= 0\n# ensures: result * 2 == x or result * 2 + 1 == x\ndef half(x: int) -> int:\n    return x // 2\n"


def ulf(d, *args):
    r = subprocess.run([sys.executable, ULF, *args], cwd=d, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def write(d, files):
    for name, text in files.items():
        p = os.path.join(d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)


def py(*lines):
    return "use python\n" + "\n".join(lines) + "\n"


# name, files (main.ulf is run), exit code, expected text in stdout or stderr
CASES = [
    ("missing file", {"main.ulf": py("from nothing import a", "print(a())")}, 1, "main.ulf:2: error: there is no file nothing.ulf"),
    ("outside package", {"main.ulf": py("import no_such_package as np", "print(1)")}, 1, "to get it: ulf add no_such_package"),
    ("main used back", {"main.ulf": py("from o import f", "print(f())"), "o.ulf": py("from main import g")}, 1, "o.ulf:2: error: main.ulf is the main file"),
    ("no such name", {"main.ulf": py("from fine import nope"), "fine.ulf": FINE}, 1, "main.ulf:2: error: fine.ulf has no function, type or constant 'nope'"),
    ("same name twice", {"main.ulf": py("from fine import f", "def f(x: int) -> int:", "    return x", "print(f(1))"), "fine.ulf": FINE}, 1, "two functions are called 'f'"),
    ("main code in a used file", {"main.ulf": py("from n import f"), "n.ulf": FINE + 'print("hello")\n'}, 1, "n.ulf:6: error: a file that other files use"),
    ("outside the folder", {"a/main.ulf": 'use js\nimport { f } from "../b.ulf";\n', "b.ulf": "use js\nfunction f(): int { return 1; }\n"}, 1, "outside the folder"),
    ("absolute path", {"main.ulf": 'use "/etc/x"\nuse c\nint main(void) { return 0; }\n'}, 1, "main.ulf:1: error"),
    ("stop in a used file", {"main.ulf": py("from s import cut", "print(cut(0))"), "s.ulf": py("", "def cut(x: int) -> int:", "    return 10 // x")}, 101, "s.ulf:4: stopped: division by zero"),
    ("wrong type in a used file", {"main.ulf": py("from t import f"), "t.ulf": py("def f(x: int) -> int:", '    return "a"')}, 1, "t.ulf:3: error"),
    ("syntax in a used file", {"main.ulf": py("from t import f"), "t.ulf": py("def f(x: int) -> int:", "    return x +* 1")}, 1, "t.ulf:3: error: Python syntax"),
    ("folder in a message", {"main.ulf": py("from a.t import f"), "a/t.ulf": py("def f(x: int) -> int:", '    return "a"')}, 1, "a/t.ulf:3: error"),
    ("broken rule in a used file", {"main.ulf": py("from h import half", "print(half(3))"), "h.ulf": HALF.replace(" or result * 2 + 1 == x", "")}, 1, "h.ulf:4: error: this 'ensures'"),
    ("broken call names the other file", {"main.ulf": py("from h import half", "print(half(-3))"), "h.ulf": HALF}, 1, "main.ulf:3: error"),
    ("own variable with the name of a constant", {"main.ulf": py("from fine import f, K", "def g(x: int) -> int:", "    K = x", "    return K + f(4)", "print(g(1), K)"), "fine.ulf": FINE}, 0, "3 3\n"),
    ("import in a comment", {"main.ulf": py('"""', "from the shop import stuff", '"""', "from fine import K as three", "import fine as ff", "print(three, ff.K, ff.f(9))"), "fine.ulf": FINE}, 0, "3 3 4\n"),
    ("files that use each other", {"main.ulf": py("from b import b", "print(b(3))"), "a.ulf": py("from b import b", "def a(n: int) -> int:", "    return 1 if n <= 0 else b(n - 1)"),
                                   "b.ulf": py("from a import a", "def b(n: int) -> int:", "    return 0 if n <= 0 else a(n - 1)")}, 0, "1\n"),
    ("same private name in two files", {"main.ulf": py("from a import one", "from b import two", "print(one(), two())"), "a.ulf": py("def h() -> int:", "    return 1", "def one() -> int:", "    return h()"),
                                        "b.ulf": py("def h() -> int:", "    return 2", "def two() -> int:", "    return h()")}, 0, "1 2\n"),
    ("private name is not visible", {"main.ulf": py("from a import one", "print(h())"), "a.ulf": py("def h() -> int:", "    return 1", "def one() -> int:", "    return h()")}, 1, "main.ulf:3: error"),
    ("js: long import, comment", {"main.ulf": 'use js\n/*\nimport { x } from "./no";\n*/\nimport {\n  twice as t,\n  FEE\n} from "./c";\nconsole.log(t(FEE));\n',
                                  "c.ulf": "use js\nexport const FEE = 5;\nexport function twice(x: int): int { return x * 2; }\n"}, 0, "10\n"),
    ("js: default import", {"main.ulf": 'use js\nimport c from "./c";\n', "c.ulf": "use js\nexport const FEE = 5;\n"}, 1, "main.ulf:2: error"),
    ("type of another language", {"main.ulf": 'use "p.ulf"\nuse python\ndef f(p: P) -> int:\n    return 1\n', "p.ulf": "use c\ntypedef struct { int x; } P;\n"}, 1, "main.ulf:3: error: Python feature not supported yet: using the c type 'P'"),
    ("two types with one name", {"main.ulf": 'use "p.ulf"\nuse c\ntypedef struct { int y; } P;\nint main(void) { return 0; }\n', "p.ulf": "use c\ntypedef struct { int x; } P;\n"}, 1, "two types are called 'P'"),
    ("private type", {"main.ulf": py("from p import f", "x: P = f()"), "p.ulf": py("from dataclasses import dataclass", "@dataclass", "class P:", "    x: int", "def f() -> P:", "    return P(1)")}, 1, "main.ulf:3: error"),
    ("wrong field in a used file", {"main.ulf": py("from p import f", "print(f())"), "p.ulf": py("from dataclasses import dataclass", "@dataclass", "class P:", "    x: int", "def f() -> int:", "    return P(1).z")}, 1, "p.ulf:7: error: P has no field 'z'"),
    ("a changing variable is not a constant", {"main.ulf": py("from v import n", "print(n)"), "v.ulf": py("n = 1", "n = 2")}, 1, "error"),
]


def case(c):
    name, files, code, want = c
    with tempfile.TemporaryDirectory() as d:
        write(d, files)
        got = ulf(d, "run", next(f for f in files if f.endswith("main.ulf")))
        ok = got[0] == code and (got[1] == want if code == 0 else want in got[2]) and "Traceback" not in got[2]
        return ok, name, got


def t_real_languages(d):
    for p in sorted(glob.glob(os.path.join(HERE, "project/main_*.ulf")) + glob.glob(os.path.join(HERE, "project/types_*.ulf"))):
        r = ulf(d, "compare", p)
        assert r[0] == 0, r


def t_mixed(d):
    r = ulf(d, "run", os.path.join(HERE, "project/mixed.ulf"))
    assert r[:2] == (0, "205 200 5 shop! 12\n42\n"), r


SHOP = {"main.ulf": py("from h import half", "# requires: x >= 0 and x < 1000", "# ensures: result >= x", "def up(x: int) -> int:", "    return half(x) + x", "print(up(9))"), "h.ulf": HALF}


def t_receipt(d):
    write(d, SHOP)
    r = ulf(d, "build", "main.ulf", "-o", "app")
    assert r[0] == 0, r
    r = ulf(d, "receipt", "app", "main.ulf")
    assert r[0] == 0 and "h.ulf: half" in r[1], r
    write(d, {"h.ulf": HALF.replace("x // 2", "x // 2 + 0")})
    r = ulf(d, "receipt", "app", "main.ulf")
    assert r[0] == 1 and "source is not the one" in r[1], r


def t_run_again(d):
    """A change in a used file must never run the old program."""
    write(d, SHOP)
    assert ulf(d, "run", "main.ulf")[1] == "13\n"
    write(d, {"h.ulf": HALF.replace("x // 2", "(x + 1) // 2").replace("result * 2 + 1 == x", "result * 2 == x + 1")})
    r = ulf(d, "run", "main.ulf")
    assert r[1] == "14\n", r


def t_since(d):
    write(d, {**{"old/" + k: v for k, v in SHOP.items()}, **SHOP})
    assert ulf(d, "check", "main.ulf", "--since", "old/main.ulf")[0] == 0
    write(d, {"h.ulf": HALF.replace("# ensures: result * 2 == x or result * 2 + 1 == x\n", "# ensures: result >= 0\n")})
    r = ulf(d, "check", "main.ulf", "--since", "old/main.ulf")
    assert r[0] == 1 and "h.ulf:5: error: 'h.ulf: half' lost a rule" in r[2], r


def t_json(d):
    write(d, {"main.ulf": py("from h import half", "def g(x: int) -> int:", "    return half(x)"), "h.ulf": HALF})
    r = ulf(d, "check", "--json", "main.ulf")
    got = json.loads(r[1])
    p = got["problems"][0]
    assert not got["ok"] and p["line"] == 4 and "line 3 of h.ulf" in p["message"] and "__" not in r[1], r
    assert {(f.get("file"), f["name"], f["line"]) for f in got["functions"]} == {(None, "g", 3), ("h.ulf", "half", 5)}, r


def t_library(d):
    write(d, SHOP)
    write(d, {"main.ulf": SHOP["main.ulf"].replace("print(up(9))\n", "")})
    r = ulf(d, "build", "--lib", "main.ulf", "-o", "shop_lib")
    assert r[0] == 0 and "functions: up\n" in r[1], r
    r = subprocess.run([sys.executable, "-c", "import shop; print(shop.up(9))"], cwd=os.path.join(d, "shop_lib"), capture_output=True, text=True)
    assert r.stdout == "13\n", r


def t_same(d):
    write(d, {"main.ulf": py("from h import half", "# requires: x >= 0", "def other(x: int) -> int:", "    return (x - x % 2) // 2"), "h.ulf": HALF})
    r = ulf(d, "same", "main.ulf", "half", "other")
    assert r[0] == 0 and "__" not in r[1], r


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(d)
            return True, t.__name__[2:], None
        except AssertionError as e:
            return False, t.__name__[2:], e


if __name__ == "__main__":
    tests = [t for n, t in sorted(globals().items()) if n.startswith("t_")]
    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(case, CASES)) + list(ex.map(one, tests))
    for ok, name, got in results:
        print(("ok    " if ok else "FAIL  ") + "project: " + name + ("" if ok else f"\n      {got}"))
    good = sum(ok for ok, *_ in results)
    print(f"{good} of {len(results)} project checks passed")
    sys.exit(good != len(results))
