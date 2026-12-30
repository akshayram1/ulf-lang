"""After a change, only the proofs that the change can touch are done again, and never one too few. Usage: rebuild_tests.py [seed]
Every case has a program and one change. It names the functions that must be proved again. The rest must come from the cache, and the
answer must be the same as without any cache."""
import json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True

# Runs in a process of its own, because ulf keeps the types of one program at a time. Says which functions went to the solver, and all results.
WORK = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
from ulf import cli, same, verify as V
from ulf.cache import Cache
home, file, ms = sys.argv[2], sys.argv[3], int(sys.argv[4])
asked, tried = [], []
solve, real = V.Verifier.solve, same.really_breaks
def logged(self, f):
    asked.append(f.name)
    if "types" in sys.argv[5:] and self.types: self.types.clear()  # as if the name of the proof had forgotten the types
    r = solve(self, f)
    if "slow" in sys.argv[5:]: self.timed = True  # as if a time limit had cut a question short
    return r
def runs(f, *a):
    tried.append(f.name)
    return real(f, *a)
V.Verifier.solve, same.really_breaks = logged, runs
funcs, tops, _ = cli.typed(cli.load(file))
v = V.Verifier(funcs, tops, cli.z3_path(), ms, 60)
r = v.run(Cache(home) if home else None)
print(json.dumps([sorted(asked), sorted(tried), r]))
"""


def prove(home, file, ms=3000, root=ROOT, *more):
    env = {k: v for k, v in os.environ.items() if k != "ULF_HOME"}
    if home and os.path.exists(os.path.join(home, "tools")):
        env["ULF_HOME"] = home
    r = subprocess.run([sys.executable, "-c", WORK, root, home, file, str(ms), *more], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def put(d, src, name="a.ulf"):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(src)
    return p


BASE = """use python
from dataclasses import dataclass

# always: value >= 1 and value <= 12
Month = int

@dataclass
class Inner:
    n: int

@dataclass
class Box:
    inner: Inner
    size: int

@dataclass
class Other:
    x: int

LIMIT = 50

# requires: x >= 0 and x <= 100
# ensures: result >= x and result <= x + 10
def step(x: int) -> int:
    return x + 1

# requires: a >= 0 and a <= 80
# ensures: result <= 100
def caller(a: int) -> int:
    return step(a) + 5

# ensures: result >= 0
def top(a: int) -> int:
    if a < 0 or a > 80:
        return 0
    return max(caller(a), 0)

def fill(xs: list[int]) -> None:
    if len(xs) > 0:
        xs[0] = 1

# requires: len(xs) == 3
# ensures: result == 3
def filled(xs: list[int]) -> int:
    fill(xs)
    return len(xs)

# ensures: result >= 1
def month(m: Month) -> int:
    return m

# requires: b.size >= 0 and b.size < 1000
# ensures: result > b.size
def boxed(b: Box) -> int:
    b.inner.n = 3
    return b.size + 1

# ensures: result <= 50
def limited(a: int) -> int:
    return a if a < LIMIT else LIMIT

# requires: n >= 0 and n <= 1000
# ensures: result >= 0
def loop(n: int) -> int:
    t = 0
    # invariant: t >= 0 and t <= i * 1000 and i >= 0 and i <= n
    for i in range(n):
        t += i
    return t

def odd(a: int) -> int:
    return a * a % 7

# ensures: result != 3
def opened(a: int) -> int:
    if a < 0 or a > 1000:
        return 0
    return odd(a)

def other(o: Other, s: str) -> int:
    return o.x if len(s) > 2 else 1

print(top(3))
"""
MAIN = "top0"
# 'month' uses a rule above it: when the lines between them change, it is proved again. That is more than needed, but never too little.
# name, [(old, new)], what goes to the solver again, {function: its new status}
CASES = [
    ("nothing", [], [], {}),
    ("lines move", [("use python\n", "use python\n\n# a comment\n\n")], [], {}),
    ("the code of a function", [("return x + 1\n", "return x + 2\n")], ["step"], {"step": "proved", "caller": "proved"}),
    ("the code becomes wrong", [("return x + 1\n", "return x + 11\n")], ["step"], {"step": "broken", "caller": "depends"}),
    ("its requires", [("a >= 0 and a <= 80\n", "a >= 0 and a <= 90\n")], ["caller", "top"], {"caller": "open"}),
    ("its ensures", [("# ensures: result <= 100\n", "# ensures: result <= 90\n")], ["caller", "top"], {"caller": "open"}),
    ("the requires of a called function", [("x >= 0 and x <= 100", "x >= 0 and x <= 70")], ["caller", "step"], {"caller": "broken"}),
    ("the ensures of a called function", [("result >= x and result <= x + 10", "result >= x and result <= x + 20")], ["caller", "step"], {"caller": "open"}),
    ("a called function loses its rules", [("# ensures: result >= x and result <= x + 10\n", "#\n")], ["caller", "step"], {"caller": "open"}),
    ("a called function changes its list no more", [("xs[0] = 1", "print(1)")], ["fill", "filled"], {"filled": "proved"}),
    ("a called function makes its list longer", [("        xs[0] = 1", "        xs.append(1)")], ["fill", "filled"], {"filled": "broken"}),
    ("the rule of a type", [("value >= 1 and value <= 12", "value >= 0 and value <= 12")], ["month"], {"month": "broken"}),
    ("the rule of a type goes away", [("# always: value >= 1 and value <= 12\n", "")], ["month"], {"month": "broken"}),
    ("a field of a type", [("size: int", "size: int\n    more: int")], ["boxed", "month"], {"boxed": "proved"}),
    ("a field of a type inside a type", [("    n: int", "    n: int\n    more: int")], ["boxed", "month"], {"boxed": "proved"}),
    ("a type that one function uses", [("class Other:\n    x: int", "class Other:\n    x: int\n    y: str")], ["month", "other"], {}),
    ("a new type that nobody uses", [("LIMIT = 50", "@dataclass\nclass New:\n    a: str\n\nLIMIT = 50")], ["month"], {}),
    ("a new function", [("LIMIT = 50", "def new(s: str) -> str:\n    return s + s\n\nLIMIT = 50")], ["month", "new"], {}),
    ("a constant", [("LIMIT = 50", "LIMIT = 51")], ["limited", MAIN], {"limited": "broken"}),
    ("an invariant", [("t <= i * 1000 and", "t <= i * 2000 and")], ["loop"], {"loop": "proved"}),
    ("a wrong invariant", [("t <= i * 1000 and", "t <= i and")], ["loop"], {"loop": "broken"}),
    ("the type of an input", [("def loop(n: int)", "def loop(n: Month)")], ["loop"], {"loop": "proved"}),
    ("the name of a function", [("odd(a)", "even(a)"), ("odd(a: int)", "even(a: int)")], ["even", "opened"], {}),
    ("a type of number in the main code", [("print(top(3))", "print(top(4))")], [MAIN], {}),
]


def status(r):
    from ulf.receipt import status as s
    return s(r)


def change(name, edits, again, want):
    def t(d):
        home = os.path.join(d, "home")
        os.makedirs(home)
        src = BASE
        first = prove(home, put(d, src))
        assert len(first[0]) == 13 and "month" in first[0], first[0]
        for old, new in edits:
            assert old in src, old
            src = src.replace(old, new)
        p = put(d, src)
        asked, _, got = prove(home, p)
        assert asked == sorted(again), (asked, sorted(again))
        assert got == prove("", p)[2], "the cache gives another answer than a fresh run"
        now = {r["name"]: status(r) for r in got}
        assert all(now[n] == s for n, s in want.items()), now
        assert prove(home, p)[:2] == [[], []]
    t.__name__ = name
    return t


def t_throws(d):
    """An error that a called function can raise. The program raises both kinds from the start, so only the function that is called changes."""
    src = ("use python\ndef a(x: int) -> int:\n    if x == 7:\n        print(x)\n    return x\ndef other(x: int) -> int:\n    if x == 7:\n        raise ValueError('no')\n    return x\n"
           "try:\n    print(other(2))\nexcept ValueError:\n    print(0)\ndef alone(x: int) -> int:\n    return x\nprint(a(1))\n")
    os.makedirs(d + "/home")
    first = prove(d + "/home", put(d, src))
    assert not first[2][-1]["items"], first[2][-1]
    p = put(d, src.replace("print(x)", 'raise ValueError("no")'))
    asked, _, got = prove(d + "/home", p)
    assert "a" in asked and MAIN in asked and "alone" not in asked and got == prove("", p)[2] and got[-1]["items"], (asked, got)


def t_changes_own_list(d):
    """A called function starts to change a list, or to make it longer. The list belongs to the caller, so nothing else in the caller tells."""
    src = ("use python\ndef fill(xs: list[int]) -> None:\n    print(len(xs))\n# ensures: result == 5\ndef first() -> int:\n    xs = [5]\n    fill(xs)\n    return xs[0]\n"
           "# ensures: result == 1\ndef many() -> int:\n    xs = [5]\n    fill(xs)\n    return len(xs)\nprint(first(), many())\n")
    for k, (code, lost) in enumerate((("xs[0] = 1", {"first"}), ("xs.append(1)", {"first", "many"}))):
        home = f"{d}/home{k}"
        os.makedirs(home)
        first = prove(home, put(d, src))[2]
        assert {status(r) for r in first} == {"proved"}, first
        p = put(d, src.replace("print(len(xs))", code))
        asked, _, got = prove(home, p)
        assert {"fill", "first", "many"} <= set(asked) and got == prove("", p)[2], (code, asked)
        assert {r["name"] for r in got if r["name"] in ("first", "many") and status(r) != "proved"} == lost, got
    # from changing the list to making it longer: here the code of the caller looks exactly the same
    asked, _, got = prove(d + "/home0", p)
    assert {"fill", "first", "many"} <= set(asked) and got == prove("", p)[2] and {status(r) for r in got if r["name"] == "many"} != {"proved"}, (asked, got)


def t_rule_of_items(d):
    """The rule of a type that is only inside a list."""
    src = ("use python\n# always: value >= 1\nCount = int\n# requires: len(xs) > 0\n# ensures: result >= 1\ndef first(xs: list[Count]) -> int:\n    return xs[0]\nprint(first([1]))\n")
    os.makedirs(d + "/home")
    assert {status(r) for r in prove(d + "/home", put(d, src))[2]} == {"proved"}
    p = put(d, src.replace("value >= 1", "value >= 0"))
    asked, _, got = prove(d + "/home", p)
    assert "first" in asked and got == prove("", p)[2] and status(got[0]) != "proved", (asked, got)


def t_open_runs_called_code(d):
    """What the solver leaves open is tried out, and that runs the called code. So then a change in that code counts too."""
    os.makedirs(d + "/home")
    first = prove(d + "/home", put(d, BASE))
    assert "opened" in first[1]
    p = put(d, BASE.replace("a * a % 7", "a * a % 7 * 0 + 3"))
    asked, tried, got = prove(d + "/home", p)
    now = {r["name"]: r for r in got}
    assert asked == ["odd"] and "opened" in tried and status(now["opened"]) == "broken" and got == prove("", p)[2], (asked, tried, now["opened"])


def t_time_limit(d):
    """An answer that a time limit could have changed is not used for another time limit; every other answer is."""
    q = put(d, BASE, "b.ulf")
    os.makedirs(d + "/home")
    prove(d + "/home", q, 1)  # some or all questions are cut short
    assert prove(d + "/home", q, 3000)[2] == prove("", q, 3000)[2]
    os.makedirs(d + "/slow")
    every = prove(d + "/slow", q, 2000, ROOT, "slow")[0]
    assert len(every) == 13 and prove(d + "/slow", q, 2000)[0] == [] and prove(d + "/slow", q, 3000)[0] == every


def t_tools(d):
    """Another Z3, or another ulf: every proof again."""
    import shutil
    home, root = d + "/home", d + "/src"
    from ulf.cli import z3_path
    os.makedirs(home + "/tools/z3/bin")
    z3 = home + "/tools/z3/bin/z3"
    with open(z3, "w") as f:
        f.write(f'#!/bin/sh\nexec "{z3_path()}" "$@"\n')
    os.chmod(z3, 0o755)
    shutil.copytree(os.path.join(ROOT, "ulf"), root + "/ulf")
    p = put(d, BASE)
    every = prove(home, p, root=root)[0]
    assert len(every) == 13 and prove(home, p, root=root)[0] == []
    with open(z3, "a") as f:
        f.write("# new\n")
    assert prove(home, p, root=root)[0] == every and prove(home, p, root=root)[0] == []
    with open(root + "/ulf/verify.py", "a") as f:
        f.write("# new\n")
    assert prove(home, p, root=root)[0] == every


def t_used_file(d):
    """A rule in another file."""
    os.makedirs(d + "/home")
    lib = "use python\n# requires: x >= 0 and x < 100\n# ensures: result > x\ndef up(x: int) -> int:\n    return x + 1\n"
    p = put(d, "use python\nfrom lib import up\n# ensures: result > 5\ndef six() -> int:\n    return up(5)\ndef alone() -> int:\n    return 1\nprint(six())\n")
    put(d, lib, "lib.ulf")
    prove(d + "/home", p)
    put(d, lib.replace("result > x", "result >= x").replace("x + 1", "x"), "lib.ulf")
    asked, _, got = prove(d + "/home", p)
    assert len(asked) == 2 and "six" in asked and "alone" not in asked and got == prove("", p)[2], asked
    assert {status(r) for r in got if r["name"] == "six"} == {"broken"}, got


def t_forgotten_type(d):
    """If a proof ever uses a type that is missing from its name, it is done with everything in sight, and not stored."""
    os.makedirs(d + "/home")
    p = put(d, BASE)
    want = prove("", p)[2]
    for _ in range(2):
        asked, _, got = prove(d + "/home", p, 3000, ROOT, "types")
        assert got == want and asked.count("boxed") == 2 and asked.count("step") <= 1, asked


def t_check_and_run_share(d):
    """'ulf run' after 'ulf check' does not prove anything again."""
    os.makedirs(d + "/home")
    p = put(d, BASE)
    assert len(prove(d + "/home", p, 3000)[0]) == 13 and prove(d + "/home", p, 2000)[0] == []


def t_shape(d):
    """Things that look alike in the name of a proof must not be the same."""
    from ulf.lower import X
    from ulf.verify import digest, shape
    one, two = X("const", "i64", v=1), X("const", "i64", v=1)
    pairs = [(1, True), (1, "1"), (1.0, "1.0"), (0.0, -0.0), ([], ()), (None, "None"), ({"a"}, ["a"]), ([one, one], [one, two]), ("a", ["a"]), (1, 1.0)]
    same = [(a, b) for a, b in pairs if digest(shape(a, 0)) == digest(shape(b, 0))]
    assert same == [([], ())], same  # a list and a tuple with the same parts mean the same everywhere


def t_random(d, seed=1):
    """Many changes one after another, with one cache: always the same answers as without it."""
    rnd, home, src = random.Random(seed), d + "/home", BASE
    os.makedirs(home)
    edits = [e for _, es, _, _ in CASES for e in es if len(es) == 1]
    for k in range(14):
        old, new = rnd.choice(edits)
        if new and new in src:
            src = src.replace(new, old, 1)
        elif old in src:
            src = src.replace(old, new, 1)
        p = put(d, src, f"r{k}.ulf")
        try:
            fresh = prove("", p)
        except AssertionError as e:
            if "UlfError" not in str(e) and "ManyErrors" not in str(e):
                raise
            continue
        got = prove(home, p)
        assert got[2] == fresh[2], (seed, k, src)


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(d)
            return "rebuild: " + t.__name__.replace("t_", "", 1), True, ""
        except Exception:
            import traceback
            return "rebuild: " + t.__name__, False, traceback.format_exc()


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1

    def t_random_changes(d):
        t_random(d, seed)
    tests = [change(*c) for c in CASES] + [t for n, t in sorted(globals().items()) if n.startswith("t_") and t is not t_random]
    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(one, tests))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if text else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} rebuild checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
