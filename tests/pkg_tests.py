"""Packages from pip and npm: programs that must do the same as real Python and Node, what must be refused, what must stop, crashes, memory, and
attempts to fool the prover. Uses the two awkward packages in tests/pkgs, and numpy if this computer has it. python3 tests/pkg_tests.py [part of a name]"""
import os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF, PKGS = os.path.join(HERE, "..", "bin", "ulf"), os.path.join(HERE, "pkgs")
PYTHON, NODE = os.environ.get("ULF_PYTHON") or "python3", os.environ.get("ULF_NODE") or "node"
NUMPY = subprocess.run([PYTHON, "-c", "import numpy"], capture_output=True).returncode == 0
P = "use python\nimport oddpy\nfrom oddpy import Box\n"
J = "use js\nimport add, * as t from \"tiny\"\n"
NP = "use python\nimport numpy as np\n"

# Whole programs, compared with the real language.
SAME = [
    ("py: objects, errors, text, order", P + '''from oddpy import bad
def bump(b: Box, n: int) -> Box:
    for i in range(n):
        b = b.more(1)
    return b
def look(b: Box) -> str:
    tmp = b.more(100)
    if tmp.v > 150:
        return "big " + str(tmp.show())
    return "small"
def back(b: Box) -> Box:
    return b
b = Box(1)
c = back(b)
b = bump(b, 50)
print(b.show(), c.show(), look(b), look(c), Box.alive)
for i in range(300):
    b = bump(b.more(), 3)
    b = back(b)
    look(bump(b, 2))
print(b.v, Box.alive)
c = b
b = b.more(times=2, by=5)
print(c.v, b.v, Box.alive)
b.v += 5
b.v = b.v * 2
print(b.v)
xs = [[1.5, float("nan")], [2.0]]
print(oddpy.same(xs), oddpy.same("é😀\\n\\"$x\\\\"), oddpy.same(None), oddpy.same(True), oddpy.same(-7), oddpy.same(1e300))
oddpy.say("one")
print("two")
oddpy.say("three")
d: dict[str, list[int]] = oddpy.same({"a": [1], "b": []})
print(d["a"][0], len(d), oddpy.same({"k": 1, 2: None}), oddpy.zero() == "a\\0b")
for kind in ["odd", "type", "os"]:
    try:
        bad(kind)
    except FileNotFoundError as e:
        print("file", e)
    except ValueError as e:
        print("value", e)
    except Exception as e:
        print(type(e).__name__, e)
print(oddpy.read() == "", oddpy.order(), oddpy.order())
o: int | None = oddpy.same(None)
print(o is None, oddpy.same(None) is None, oddpy.same(3) is not None)
a, k = oddpy.same([1, "z"])
print(a, k)
'''),
    ("py: in-place work and names", P + '''xs = oddpy.same([1, 2, 3])
ys = xs
ys += [4]
print(xs, ys, len(xs), 4 in xs, xs[1:], xs[::2], xs[-1])
xs.append(5)
xs[0] = 9
xs[1] += 10
del xs[2]
print(ys, sum(xs), max(xs), sorted(xs), list(xs), xs == ys, not xs)
def swap(a: Box, b: Box) -> int:
    a = b
    a.v = 40
    return a.v
p = Box(1)
q = Box(2)
print(swap(p, q), p.v, q.v, oddpy.same(p) is None)
for n, x in enumerate(xs):
    if n == 1:
        continue
    print(n, x)
t = [p, q]
print(len(t), t[1].v, f"{q.v:>5}|{q.v / 3:.2f}")
v = p.v + 1 if q.v > 3 else q.v
print(v, -p.v, abs(-p.v), 2 ** p.v, bool(p.v < q.v) and bool(q.v < 100))
'''),
    ("py: the standard library", '''use python
import random
import statistics
from collections import Counter, deque
xs = [3, 1, 2]
c = Counter(["a", "b", "a"])
n: int = c["a"]
print(c.most_common(1), n + 1, statistics.mean([1, 2, 3.5]))
q = deque(xs, maxlen=2)
q.append(9)
print(q, 9 in q)
random.seed(4)
print(random.randint(1, 100), random.choice(xs))
random.shuffle(list(xs))
name: str = ", ".join(sorted(c))
print(name)
'''),
    ("js: everything", '''use js
import add, { chunk, same, opts, say, later, fails, Box, map, adder, nothing, none, bad, last } from "tiny"
const parts: number[][] = chunk([1, 2.5, 3], 2)
console.log(parts.length, parts[0][1], add(1), add("x", "y"), adder(1)(2))
console.log(opts({ a: 5, b: [1, 2], c: null, d: "q" }), same({ x: 1 }), same([1, "a"]), same(-0.0), same("s"))
say("hi")
const n: int = await later(7)
console.log(n, await later("z"), nothing(), none())
try { await fails("too far") } catch (e) { console.log((e as Error).name, (e as Error).message) }
try { bad("null") } catch (e) { console.log((e as Error).message) }
try { bad("odd") } catch (e) { console.log(e instanceof TypeError, (e as Error).message) }
let b = new Box(3)
b = b.more(4)
b.v += 1
b.v++
console.log(b.double, b, String(b), `${b}`, b.v > 5, b.v === 9)
const m: Map<string, int> = map()
console.log(m.get("b") ?? 0, map().size)
const g: number | null = none()
const u: number | undefined = nothing()
console.log(g === null, u === undefined)
const z: number = same(0)
let sum = 0
for (const x of same([1, 2, 3])) { sum += x }
console.log(sum, same(z / z), same([1 / z, z / z, -1 / z]))
const words = ["b", "a"]
const more: int = same([...words]).push("c")
console.log(more, words.length)
interface Point { x: number; name: string }
const pt: Point = { x: 1.5, name: "p" }
console.log(same(pt), same([pt]))
last()
'''),
    ("js: node's own modules", '''use js
import * as path from "node:path"
import { createHash } from "node:crypto"
import os from "node:os"
console.log(path.join("a", "..", "b"), createHash("sha256").update("ulf").digest("hex"), os.EOL.length)
'''),
]
if NUMPY:
    SAME += [("numpy: arrays", NP + '''def mean(xs: list[float]) -> float:
    a = np.array(xs)
    m: float = np.mean(a)
    return m
def center(a: np.ndarray) -> np.ndarray:
    return a - a.mean(axis=0)
print(mean([1.0, 2.5, 4.0]))
a = np.arange(6).reshape((2, 3))
print(a, a.shape, a[0, 1:], a[:, ::-1], a[..., 0], a[a > 2], a[:, None].shape)
b = center(a * 1.5)
print(f"{b.sum():.3f} {b[0]}")
rows, cols = a.shape
print(rows * cols)
a[0] = 7
a[1, 1:] += 10
view = a[1]
view += 1
a += 1
print(a.tolist(), float(a.max()) + 0.5, int(a.min()))
total = 0
for row in a:
    total += np.sum(row)
print(total)
try:
    print(np.ones(3) @ np.ones(4))
except ValueError as e:
    print("caught", e)
try:
    np.linalg.inv(np.zeros((2, 2)))
except ValueError as e:
    print("caught", e)
if (a > 3).any() and not np.isnan(b).all():
    print("yes", 7 in a, np.linalg.norm([3.0, 4.0]))
print(np.linalg.solve([[2.0, 1.0], [1.0, 3.0]], [3.0, 5.0]), np.float32(0.1), f"{np.float32(0.1)}", np.pi)
print(np.array([1, 2]).dtype == np.int64, -np.array([1, 2]), 2 ** np.array([1, 2]), np.vstack([a, a]).shape, np.zeros(2, dtype=int))
'''),
             ("numpy: long loop", NP + '''a = np.zeros(1000000)
b = a
for i in range(2000):
    a = a + 1
    b = a * 2
print(b[5])
''')]

# (name, program, exit code, text that must be there)
CASES = [
    ("py: crash", P + "print(1)\noddpy.crash()\nprint(2)\n", 101, "main.ulf:5: stopped: the package crashed: Python was ended by signal"),
    ("py: crash is not caught", P + "try:\n    oddpy.crash()\nexcept Exception:\n    print('no')\n", 101, "crashed"),
    ("py: sys.exit", P + "oddpy.leave()\n", 101, "SystemExit: 3"),
    ("py: os._exit", P + "oddpy.die()\n", 101, "the package ended Python (exit code 7)"),
    ("js: process.exit", J + "t.die()\n", 101, "the package ended Node (exit code 7)"),
    ("py: not caught", P + "oddpy.bad('odd')\n", 101, "main.ulf:4: stopped: the package raised Odd: it broke"),
    ("js: not caught", J + "t.bad('odd')\n", 101, "main.ulf:3: stopped: the package threw OddError: odd one"),
    ("js: throws text", J + "try { t.bad('text') } catch (e) { console.log(1) }\n", 101, "not an Error"),
    ("py: KeyError is not caught", P + "try:\n    oddpy.bad('key')\nexcept Exception:\n    print('no')\n", 101, "KeyError"),
    ("py: wrong type", P + "n: int = oddpy.same(1.5)\n", 101, "gave float here, not int (write int(...) around it)"),
    ("py: bool is no int", P + "n: int = oddpy.same(True)\n", 101, "gave bool here, not int"),
    ("py: int is no float", P + "x: float = oddpy.same(3)\n", 101, "gave int here, not float (write float(...) around it)"),
    ("py: None is no text", P + "s: str = oddpy.same(None)\n", 101, "gave NoneType here, not str"),
    ("py: deep type", P + "xs: list[list[int]] = oddpy.same([[1], [2, None]])\n", 101, "gave NoneType here, not int in list[int] in list[list[int]]"),
    ("py: too big", P + "n: int = oddpy.same(2) ** 80\n", 101, "too big"),
    ("py: half a character", P + "s: str = oddpy.half()\n", 101, "half a character"),
    ("py: parameter is checked", P + "def f(n: int) -> int:\n    return n\nprint(f(oddpy.same('x')))\n", 101, "gave str here, not int"),
    ("py: changed list", P + "xs = [1]\nprint(oddpy.grow(xs))\n", 101, "changed a list or dictionary"),
    ("py: copied list", P + "xs = [1]\nprint(oddpy.grow(list(xs)), len(xs), oddpy.grow([1, 2]))\n", 0, "2 1 3\n"),
    ("js: changed list", J + "const xs = [1]\nconsole.log(t.grow(xs))\n", 101, "changed a list or object"),
    ("js: wrong type", J + "const n: int = t.same(1.5)\n", 101, "gave a number here, not int: it is 1.5"),
    ("js: too big", J + "const n: int = t.big()\n", 101, "not int"),
    ("js: forgotten await", J + "const n: int = t.later(1)\n", 101, "gave a Promise here, not int (write 'await' before it)"),
    ("js: undefined is no text", J + "const s: string = t.nothing()\n", 101, "gave undefined here, not string"),
    ("js: half a character", J + "const s: string = t.half()\n", 101, "half a character"),
    ("js: no such function", J + "t.nope()\n", 101, ".nope is not a function"),
    ("js: no such export", 'use js\nimport { nope } from "tiny"\nconsole.log(1)\n', 101, "has no export named 'nope'"),
    ("py: no such name", "use python\nfrom oddpy import nope\nprint(1)\n", 101, "cannot import name 'nope'"),
    ("py: no such package", "use python\nimport nothing_like_this\n", 1, "main.ulf:2: error: there is no file nothing_like_this.ulf"),
    ("js: no such package", 'use js\nimport x from "nothing-like-this"\n', 1, "main.ulf:2: error: there is no package 'nothing-like-this'"),
    ("real sockets", "use python\nimport socket\na, b = socket.socketpair()\nf = a.makefile('w', encoding='utf-8')\nf.write('hi')\nf.close()\na.close()\ng = b.makefile('r', encoding='utf-8')\nprint(g.read())\ntry:\n    socket.create_connection(('127.0.0.1', 1), timeout=1)\nexcept OSError:\n    print('no')\n", 0, "hi\nno\n"),
    ("two languages", "use python\nimport oddpy\ndef f(n: int) -> int:\n    r: int = oddpy.same(n) + 1\n    return r\nuse js\nimport add from \"tiny\"\nconst n: int = add(f(1), 5)\nconsole.log(n)\n", 0, "\n7\n"),
    ("C calls Python", "use python\nimport oddpy\ndef f(n: int) -> int:\n    r: int = oddpy.same(n) * 2\n    return r\nuse c\n#include <stdio.h>\nint main(void) { printf(\"%ld\\n\", f(21)); return 0; }\n", 0, "\n42\n"),
    ("mixed packages", "use python\nimport oddpy\ndef f(b: oddpy.Box) -> int:\n    return 1\nuse js\nimport { Box } from \"tiny\"\nconsole.log(f(new Box(1)))\n", 1, "belongs to a package of Python"),
    ("order of effects", P + "def f() -> int:\n    print('f')\n    return 1\nprint(oddpy.same(1) + f())\n", 1, "put its result in a variable first"),
    ("loop over itself", P + "xs = [oddpy.same(i) for i in range(3)]\n", 1, "values of a package inside"),
    ("struct field", "use python\nfrom dataclasses import dataclass\nimport oddpy\n@dataclass\nclass A:\n    b: oddpy.Box\n", 1, "main.ulf:5: error: a value of a package inside"),
    ("list type", P + "def f(xs: list[Box]) -> int:\n    return 1\n", 1, "together with a type of a package"),
    ("math needs a type", "use python\nimport math\nimport oddpy\nprint(math.sqrt(oddpy.same(4.0)))\n", 1, "give it a plain type first"),
    ("function as a value", P + "def f(x: int) -> int:\n    return x\noddpy.same(f)\n", 1, "giving a function of the program to a package"),
    ("and as a value", P + "x = oddpy.same(0) or 5\n", 1, "with a package value as a value"),
    ("rule about a package", P + "# ensures: oddpy.same(result) == 1\ndef f() -> int:\n    return 1\n", 1, "cannot"),
    ("tuple outside", "use python\nx = (1, 2)\n", 1, "a tuple here"),
    ("star import", "use python\nfrom oddpy import *\n", 1, "import * from a package"),
    ("keywords outside", "use python\ndef f(a: int) -> int:\n    return a\nprint(f(a=1))\n", 1, "error"),
    ("format outside", "use python\nx = 1.5\nprint(f\"{x:.2f}\")\n", 1, "format options"),
    ("step outside", "use python\nxs = [1, 2, 3]\nprint(len(xs[::2]))\n", 1, "a slice with a step"),
    ("matmul outside", "use python\nprint(1 @ 2)\n", 1, "this operator"),
]

# (name, function): what a prover that trusts packages would get wrong.
CLAIMS = [
    ("answer is unknown", "# ensures: result == 1\ndef f() -> int:\n    r: int = oddpy.same(1)\n    return r\n", False),
    ("answer can be negative", "# ensures: result >= 0\ndef f(n: int) -> int:\n    r: int = oddpy.same(n * n)\n    return r\n", False),
    ("checked answer", "# ensures: result >= 0 and result <= 10\ndef f(n: int) -> int:\n    r: int = oddpy.same(n)\n    if r < 0 or r > 10:\n        return 0\n    return r\n", True),
    ("asked twice", "# ensures: result == 0\ndef f(n: int) -> int:\n    a: int = oddpy.order()\n    b: int = oddpy.order()\n    return a - b\n", False),
    ("list keeps its length", "# ensures: result == 3\ndef f() -> int:\n    xs = [1, 2, 3]\n    oddpy.same(xs)\n    return len(xs)\n", True),
    ("truth is unknown", "# ensures: result == 1\ndef f(b: Box) -> int:\n    if b.v > 3:\n        return 1\n    return 2\n", False),
]


def run(d, *args, env=None):
    r = subprocess.run([sys.executable, ULF, *args], cwd=d, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout, r.stderr


def put(d, text):
    shutil.copytree(PKGS, d, dirs_exist_ok=True)
    with open(os.path.join(d, "main.ulf"), "w") as f:
        f.write(text)


def same(c):
    with tempfile.TemporaryDirectory() as d:
        put(d, c[1])
        r = run(d, "compare", "main.ulf")
        return c[0], r[1] == "same output: main.ulf\n", f"{r[1]}{r[2]}" + ("" if r[1].startswith("same") else "\n".join(run(d, "run", "main.ulf")[1:]))


def case(c):
    with tempfile.TemporaryDirectory() as d:
        put(d, c[1])
        flags = ["--native", "--legacy-python"] if c[0] in ("format outside", "keywords outside") else []
        if flags:
            same = run(d, "compare", "main.ulf")
            if same[0]:
                return c[0], False, str(same)
        problem = fallback_cases.compare("pkg", c[0], c[1], d)
        if problem:
            return c[0], False, problem
        flags = flags or fallback_cases.native(c[1], c[2] == 1)
        r = run(d, "run", *flags, "main.ulf")
        return c[0], r[0] == c[2] and c[3] in r[1] + r[2] and "bug in ulf" not in r[2], str(r)


def claim(c):
    with tempfile.TemporaryDirectory() as d:
        put(d, P + c[1])
        r = run(d, "check", "main.ulf")
        return "claim: " + c[0], ("'ensures'" not in r[2]) == c[2] and "trusted, not proved" in r[2], str(r)


def built(_):
    """A built program finds packages next to itself, says what is missing, and a debug run does the same as a normal one."""
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
        put(d, P + "b = Box(2)\nprint(b.more().v)\n")
        a = run(d, "build", "main.ulf", "-o", "app")
        go = lambda **env: subprocess.run([os.path.join(d, "app")], cwd=other, capture_output=True, text=True, env=dict(os.environ, **env))
        one, two = go(), go(ULF_PYTHON="/nothing/python9")
        shutil.move(os.path.join(d, "oddpy.py"), os.path.join(other, "gone.py"))
        three, debug = go(), None
        put(d, P + "b = Box(2)\nb = b.more()\nprint(b.v)\n")
        debug = run(d, "debug", "main.ulf")
        put(d, J + "console.log(t.here().length > 0)\nconsole.log(add(1))\n")
        run(d, "build", "main.ulf", "-o", "app2")
        four = subprocess.run([os.path.join(d, "app2")], cwd=other, capture_output=True, text=True)
    ok = one.stdout == "oddpy is loaded\n3\noddpy says goodbye\n" and "'/nothing/python9' was not found" in two.stderr and "No module named 'oddpy'" in three.stderr
    return "built programs", ok and "\n3\n" in debug[1] and four.stdout == "tiny is loaded\ntrue\n2\n", f"{a}\n{one}\n{two}\n{three}\n{debug}\n{four}"


def others(_):
    """Libraries leave out functions that use packages; same and receipts still work."""
    with tempfile.TemporaryDirectory() as d:
        put(d, P + "def far(u: int) -> int:\n    r: int = oddpy.same(u)\n    return r\ndef twice(n: int) -> int:\n    return n * 2\ndef double(n: int) -> int:\n    return n + n\n")
        a = run(d, "build", "--lib", "main.ulf", "-o", "x_lib")
        c = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'x_lib'); import x as m; print(m.twice(4), hasattr(m, 'far'))"], capture_output=True, text=True, cwd=d)
        b, e = run(d, "same", "main.ulf", "twice", "double"), run(d, "same", "main.ulf", "far", "twice")
    return "libraries and same", c.stdout == "8 False\n" and b[0] == 0 and e[0] != 0 and "Traceback" not in e[2], f"{a}\n{c}\n{b}\n{e}"


def c_part(_):
    """The C part has no warnings and no memory mistakes."""
    sys.path.insert(0, os.path.join(HERE, ".."))
    from ulf.pkglib import pkg_c
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(PKGS, d, dirs_exist_ok=True)
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(pkg_c() + r'''
static int64_t ask(const char *spec, int64_t keep) { ulf_pkg_part(0, (const uint8_t *)spec, strlen(spec)); return ulf_pkg_go(keep); }
int main(void) {
    int64_t v = 0;
    double xs[] = {1.5, 2.5};
    for (int i = 0; i < 500; i++) {
        int64_t m = ulf_pkg_mark();
        ulf_pkg_begin(0); ulf_pkg_flts(xs, 0); out.n = 0;
        if (ask("[[\"keep\"],[\"list\",[[\"c\",1],[\"c\",2]]],[]]", 1)) return 1;
        int64_t t = ulf_pkg_new(), u = ulf_pkg_dup(t);
        t = ulf_pkg_sweep(m, t);
        (void)u;
        v = ulf_pkg_put(v, t);
        if (ulf_pkg_mark() != 1) return 2;
    }
    ulf_pkg_begin(0);
    const char *spec = "[[\"len\"],0,[]]";
    ulf_pkg_part(0, (const uint8_t *)spec, strlen(spec)); ulf_pkg_ref(v);
    if (ulf_pkg_go(0) || ulf_pkg_int() != 2) return 3;
    ulf_pkg_begin(0);
    if (ask("[[\"void\"],[\"nothing\"],[]]", 0)) return 4;
    ulf_pkg_begin(0);
    if (ask("[[\"int\"],[\"c\",\"x\"],[]]", 0) != 1) return 5;
    char kind[40] = {0};
    ulf_pkg_copy(1, (uint8_t *)kind, sizeof kind - 1);
    if (strcmp(kind, "ValueError") || ulf_pkg_size(1) != 10) return 6;
    ulf_pkg_end();
    if (ulf_pkg_go(0) != 3 || !ulf_pkg_size(3)) return 7;
    puts("fine");
    return 0;
}
''')
        c = subprocess.run(["clang", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-overlength-strings", "-g", "-fsanitize=address,undefined", "t.c", "-o", "t"], cwd=d, capture_output=True, text=True)
        r = subprocess.run([os.path.join(d, "t")], cwd=d, capture_output=True, text=True) if not c.returncode else c
    return "the C part", r.stdout == "fine\n" and not r.stderr, f"{c.stderr[:3000]}\n{r}"


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    jobs = [(fn, None) for fn in (built, others, c_part)] if not part else []
    jobs += [(fn, c) for fn, cs in ((same, SAME), (case, CASES), (claim, CLAIMS)) for c in cs if part in c[0]]
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda j: j[0](j[1]), jobs))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} package checks passed" + ("" if NUMPY else " (without numpy: this computer does not have it)"))
    sys.exit(not all(ok for _, ok, _ in res))
