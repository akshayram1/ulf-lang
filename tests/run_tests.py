"""Runs every check at the same time. Usage: python3 tests/run_tests.py"""
import glob, json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
# (name, program, text that must appear in the error)
BAD = [
    ("py bad type change", "use python\nx = 1\nx = 2.5\n", ":3: error: 'x' is int"),
    ("py int into float", "use python\nx: float = 3\n", ":2: error: 'x' is float"),
    ("py missing param type", "use python\ndef f(a):\n    return a\n", ":2: error: parameter 'a' needs a type"),
    ("py list alias", "use python\na = [1]\nb = a\nb.append(2)\nprint(a[0])\n", ":5: error: 'a' was stored in 'b' on line 3"),
    ("py maybe unset", "use python\nfor i in range(3):\n    x = i\nprint(x)\n", ":4: error: 'x' might not have a value"),
    ("py class", "use python\nclass A:\n    pass\n", ":2: error: Python feature not supported"),
    ("py no return", "use python\ndef f(a: int) -> int:\n    if a > 1:\n        return 1\n", "without returning"),
    ("py syntax", "use python\ndef f(:\n", ":2: error: Python syntax"),
    ("py div by zero", "use python\nx = 0\nprint(1 / x)\n", "division by zero"),
    ("py mod by zero", "use python\nx = 0\nprint(1 % x)\n", "division by zero"),
    ("py index", "use python\nxs = [1]\ni = 4\nprint(xs[i])\n", ":4"),
    ("py neg index", "use python\nxs = [1]\ni = -2\nprint(xs[i])\n", "outside the list"),
    ("py overflow", "use python\nx = 9223372036854775807\nx += 1\nprint(x)\n", ":3"),
    ("js const", "use js\nconst a = 1\na = 2\n", ":3: error: 'a' is const"),
    ("js var", "use js\nvar a = 1\n", ":2: error: not supported yet"),
    ("js outer variable", "use js\nlet a = 1\nfunction f(): int { return a }\n", ":3: error: 'a' is not defined"),
    ("js scope", "use js\n{ let a = 1 }\nconsole.log(a)\n", ":3: error: 'a' is not defined"),
    ("js wrong arg", "use js\nfunction f(a: int) {}\nf(\"x\")\n", ":3: error: 'a' is int"),
    ("js missing brace", "use js\nif (true) {\n", "missing '}'"),
    ("js truthy", "use js\nlet a = 1\nif (a) { a = 2 }\n", ":3: error: a condition must be"),
    ("js minus zero int", "use js\nlet a = 5\nlet z = 0\nconsole.log(a % z)\n", ":4: stopped: division by zero"),
    ("c overflow", "use c\n#include <stdio.h>\nint main(void) {\n int a = 2147483647;\n a = a + 1;\n printf(\"%d\", a);\n}\n", ":5: stopped: a whole number"),
    ("c bad cast", "use c\nint main(void) {\n double d = 1e20;\n int a = (int)d;\n return a;\n}\n", "does not fit"),
    ("c shift", "use c\nint main(void) {\n int n = 40;\n return 1 << n;\n}\n", "shift amount"),
    ("c pointer", "use c\nint main(void) {\n int **p;\n}\n", ":3: error: not supported yet"),
    ("c uninitialised", "use c\nint main(void) {\n int a;\n return a;\n}\n", ":4: error: 'a' might not have a value"),
    ("c use after free", "use c\n#include <stdlib.h>\nint main(void) {\n int *a = calloc(3, sizeof(int));\n free(a);\n return a[0];\n}\n", ":6: error: 'a' might not"),
    ("c wrong format", "use c\n#include <stdio.h>\nint main(void) {\n long a = 1;\n printf(\"%d\", a);\n}\n", ":5: error: %d does not fit"),
    ("cs narrowing", "use csharp\nint a = 5;\nbyte b = a;\n", ":3: error: 'b' is byte"),
    ("cs constant", "use csharp\nbyte b = 256;\n", ":2: error: 'b' is byte"),
    ("cs class", "use csharp\nclass A {}\n", ":2: error: a type needs at least one field"),
    ("cs truthy", "use csharp\nint a = 1;\nif (a) a = 2;\n", ":3: error: a condition must be"),
    ("cs index", "use csharp\nint[] a = {1};\nint i = -1;\na[i] = 2;\n", ":4: stopped: a list position"),
    ("cross-language fit", "use c\nint half(int a) { return a / 2; }\nuse python\nprint(half(5000000000))\n", "does not fit"),
    ("broken rule stops the build", "use python\n# ensures: result > a\ndef f(a: int) -> int:\n    return a\nprint(f(1))\n", ":2: error: this 'ensures'"),
    ("loose rule", "use python\nx = 1\n# ensures: x > 0\n", ":3: error: this 'ensures' must sit"),
    ("unknown language", "use cobol\n", ":1: error: language 'cobol'"),
    ("no language", "print(1)\n", ":1: error: a .ulf file starts with"),
]


# (name, program, what `ulf check` must say about each function)
PROOFS = [
    ("bounded contribution", """use python
# requires: 0 <= n <= 100000
# ensures: result <= 7*n
def sum_sevens(n: int) -> int:
    total = 0
    for i in range(n):
        total += 7
    return total
""", {"sum_sevens": "proved"}),
    ("format width", """use python
# ensures: len(result) >= 5
def pad(n: int) -> str:
    return f"{n:>5}"
""", {"pad": "proved"}),
    ("compound loop condition", """use python
def steps(x: float) -> int:
    n = 0
    while n < 96 and x * x <= 4.0:
        x = x * x
        n += 1
    return n
""", {"steps": "proved"}),
    ("sum of 1..n", """use python
# requires: n >= 0 and n <= 1000000
# ensures: result == n * (n + 1) // 2
def total(n: int) -> int:
    t = 0
    # invariant: t == (i - 1) * i // 2 and i >= 1 and i <= n + 1
    for i in range(1, n + 1):
        t += i
    return t
""", {"total": "proved"}),
    ("wrong sum", """use python
# requires: n >= 0 and n <= 1000000
# ensures: result == n * n
def total(n: int) -> int:
    t = 0
    for i in range(1, n + 1):
        t += i
    return t
""", {"total": "broken"}),
    ("counting needs no help", """use python
def evens(xs: list[int]) -> int:
    c = 0
    for x in xs:
        if x % 2 == 0:
            c += 1
    return c
""", {"evens": "proved"}),
    ("max in js", """use js
// ensures: result >= a && result >= b && (result === a || result === b)
function max(a: int, b: int): int { return a > b ? a : b }
""", {"max": "proved"}),
    ("buggy max gives an example", """use js
// ensures: result >= a && result >= b
function max(a: int, b: int): int { return a < b ? a : b }
""", {"max": "broken"}),
    ("c# wraps, so this rule is false", """use csharp
// requires: a > 0 && b > 0
// ensures: result > a
static int Add(int a, int b) { return a + b; }
""", {"Add": "broken"}),
    ("c overflow found", "use c\nint twice(int a) { return a * 2; }\n", {"twice": "broken"}),
    ("c overflow ruled out", "use c\n// requires: a > -1000 && a < 1000\n// ensures: result == a + a\nint twice(int a) { return a * 2; }\n", {"twice": "proved"}),
    ("c unsigned wraps safely", "use c\nunsigned add(unsigned a, unsigned b) { return a + b; }\n", {"add": "proved"}),
    ("binary search", """use c
// requires: n >= 0
// requires: n <= 1000000
int find(const int xs[], int n, int want) {
    int lo = 0, hi = n - 1;
    while (lo <= hi) {
        int mid = lo + (hi - lo) / 2;
        if (mid == want) return mid;
        if (mid < want) lo = mid + 1; else hi = mid - 1;
    }
    return -1;
}
""", {"find": "proved"}),
    ("list walk in c#", "use csharp\nstatic long Sum(int[] xs) {\n long t = 0;\n for (int i = 0; i < xs.Length; i++) t += 1;\n return t;\n}\n", {"Sum": "proved"}),
    ("off by one", "use csharp\nstatic int Last(int[] xs) { return xs[xs.Length]; }\n", {"Last": "broken"}),
    ("rule on a call", """use python
# requires: b != 0
def div(a: int, b: int) -> int:
    return a % b
def bad(x: int) -> int:
    return div(5, x)
""", {"div": "broken", "bad": "broken"}),
    ("a proof cannot rest on a broken rule", """use python
# ensures: result > 0
def liar(a: int) -> int:
    return a
# ensures: result > 0
def user(a: int) -> int:
    return liar(a)
""", {"liar": "broken", "user": "depends"}),
    ("huge numbers in a rule with |", "use python\n# ensures: (a * a * a | 1) < 0 or a < 3000000\ndef f(a: int) -> int:\n    return 1\n", {"f": "broken"}),
    ("huge numbers in requires with |", "use python\n# requires: a > 3000000 and (a * a * a | 1) > 0\n# ensures: result == 5\ndef f(a: int) -> int:\n    return 1\n", {"f": "broken"}),
    ("impossible requires is refused", "use python\n# requires: a > 1 and a < 1\n# ensures: result == 5\ndef f(a: int) -> int:\n    return 1\n", {"f": "broken"}),
    ("changing a list", """use python
# requires: len(xs) > 0
# ensures: xs[0] == v
def put(xs: list[int], v: int):
    xs[0] = v
""", {"put": "proved"}),
    ("a called function may change the list", """use python
def wipe(xs: list[int]):
    xs[0] = 0
# requires: len(xs) > 0
# ensures: result == 7
def f(xs: list[int]) -> int:
    xs[0] = 7
    wipe(xs)
    return xs[0]
""", {"f": "broken"}),
    ("float division by a length", """use python
# requires: len(xs) > 0
def mean(xs: list[float]) -> float:
    t = 0.0
    for x in xs:
        t += x
    return t / len(xs)
""", {"mean": "proved"}),
    ("reading in a binary search", """use js
// requires: n >= 0 && n <= xs.length && n <= 1000000
// ensures: result === -1 || (result >= 0 && result < n && xs[result] === want)
function find(xs: int[], n: int, want: int): int {
  let lo = 0, hi = n - 1
  while (lo <= hi) {
    const mid = lo + Math.floor((hi - lo) / 2)
    if (xs[mid] === want) return mid
    if (xs[mid] < want) lo = mid + 1
    else hi = mid - 1
  }
  return -1
}
""", {"find": "proved"}),
    ("nested loops", """use js
function grid(n: int): int {
  let c = 0
  for (let i = 0; i < 100; i++) { for (let j = 0; j < 50; j++) { if (i > j) c = i } }
  return c
}
""", {"grid": "proved"}),
]


def proof(case):
    name, src, want = case
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "proof.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([ULF, "check", "--json", p], capture_output=True, text=True)
    try:
        info = json.loads(r.stdout)
    except ValueError:
        return "proof: " + name, False, r.stdout + r.stderr
    lines = src.split("\n")
    got = {f["name"]: f["status"] for f in info["functions"]}
    starts = sorted((f["line"], f["name"]) for f in info["functions"])
    for p in info["problems"]:
        if p["code"].endswith("broken"):  # give the problem to the function it belongs to
            owner = next((n for ln, n in starts if ln >= p["line"]), None) if lines[p["line"] - 1].lstrip()[:1] in "#/" else \
                [n for ln, n in starts if ln <= p["line"]][-1]
            got[owner] = "broken"
    return "proof: " + name, all(got.get(k) == v for k, v in want.items()), f"wanted {want}, got {got}\n{r.stdout}"


def doc(item):
    """Every ulf example in the docs must be proved, or at least accepted if it has loose main code."""
    name, src = item
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "doc.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([ULF, "check", "--json", p], capture_output=True, text=True)
    info = json.loads(r.stdout or "{}")
    errors = [p for p in info.get("problems", []) if p["severity"] == "error"]
    proved = "proofs.md" not in name or all(f["status"] == "proved" for f in info["functions"])
    return "doc: " + name, bool(info) and not errors and proved, src + r.stdout + r.stderr


def doc_examples():
    root = os.path.join(HERE, "..")
    for path in glob.glob(root + "/*.md") + glob.glob(root + "/notes/*.md") + glob.glob(root + "/skills/**/*.md", recursive=True):
        with open(path, encoding="utf-8") as f:
            for i, m in enumerate(re.finditer(r"(<!-- broken on purpose -->\n\n)?```\w*\n(use .*?)```", f.read(), re.S), 1):
                if m.group(1):
                    continue
                yield f"{os.path.basename(path)} #{i}", m.group(2)


def same(path):
    given = path[:-4] + ".txt"
    r = subprocess.run([ULF, "compare", path] + (["--input", given] if os.path.exists(given) else []), stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return os.path.basename(path), r.returncode == 0, r.stdout + r.stderr


def bad(case):
    name, src, want = case
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "bad.ulf")
        with open(p, "w") as f:
            f.write(src)
        flags = ["--native", "--legacy-python"] if name == "py list alias" else []
        if flags:
            same_code = subprocess.run([ULF, "compare", p], capture_output=True, text=True)
            if same_code.returncode:
                return name, False, same_code.stdout + same_code.stderr
        problem = fallback_cases.compare("run", name, src, d)
        if problem:
            return name, False, problem
        flags = flags or fallback_cases.native(src, name in fallback_cases.SAFE["run"] or name == "py syntax")
        r = subprocess.run([ULF, "run", *flags, p], capture_output=True, text=True)
    return name, r.returncode != 0 and want in r.stderr and "Traceback" not in r.stderr, r.stdout + r.stderr


def mixed(_):
    r = subprocess.run([ULF, "run", os.path.join(HERE, "../examples/mixed.ulf")], capture_output=True, text=True)
    return "mixed.ulf", r.stdout == "average mark: 77.5\n", r.stdout + r.stderr


NEEDS = {"_js": "node", "_c": "clang", "_cs": "dotnet"}
good = sorted(glob.glob(os.path.join(HERE, "*.ulf")) + glob.glob(os.path.join(HERE, "../examples/primes_*.ulf")))
skip = [g for g in good for end, tool in NEEDS.items() if g.endswith(end + ".ulf") and not shutil.which(tool)]
with ThreadPoolExecutor(6) as ex:
    parts = [ex.map(same, [g for g in good if g not in skip]), ex.map(bad, BAD), ex.map(proof, PROOFS), ex.map(doc, doc_examples()), ex.map(mixed, [0])]
    res = [r for p in parts for r in p]
for g in skip:
    print(f"skipped {os.path.basename(g)}: its real language is not installed")
for name, ok, text in res:
    if not ok:
        print(f"FAIL {name}\n{text[:3000]}")
print(f"{sum(ok for _, ok, _ in res)} of {len(res)} checks passed")
sys.exit(not all(ok for _, ok, _ in res))
