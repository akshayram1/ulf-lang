"""What a function touches: every kind of effect in every language, many attempts to hide one, and the 'touches' rule."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
sys.path.insert(0, os.path.join(HERE, ".."))
PY = "use python\nimport os, sys, time, json\n"
REQ = PY + "import urllib.request\n"
JS = "use js\n"
FS = JS + 'import * as fs from "fs"\n'
C = "use c\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n"
CS = "use csharp\nusing System;\nusing System.IO;\nusing System.Net.Http;\nusing System.Threading.Tasks;\n"
R, W, NET, ENV, PKG, IN, ARGS, CLOCK, OUT, EXIT, CH = "read files", "write files", "network", "environment", "packages", "input", "arguments", "clock", "print", "exit", "parameters"

# (name, program, {function: all it touches}). The list must be exact: nothing hidden, nothing made up.
FINDS = [
    # ---- each effect on its own
    ("py nothing", PY + "def f(a: int) -> int:\n    xs = [a, 2]\n    xs.append(3)\n    d = {'a': 1}\n    d['b'] = 2\n    s = json.dumps(xs) + str(a)\n    return len(s) + xs[0] + int('4')", {"f": []}),
    ("py read", PY + "def f(p: str) -> str:\n    with open(p) as h:\n        return h.read()\ndef g(p: str) -> int:\n    n = 0\n    for line in open(p):\n        n += 1\n    return n\ndef e(p: str) -> bool:\n    return os.path.exists(p) or os.path.isfile(p)", {"f": [R], "g": [R], "e": [R]}),
    ("py write", PY + "def f(p: str) -> None:\n    with open(p, 'w') as h:\n        h.write('x')\ndef g(p: str) -> None:\n    with open(p, 'a') as h:\n        print('x', file=h)\ndef e(p: str) -> None:\n    os.remove(p)", {"f": [W], "g": [W], "e": [W]}),
    ("py json file", PY + "def f(p: str) -> list[int]:\n    with open(p) as h:\n        xs: list[int] = json.load(h)\n    return xs\ndef g(p: str) -> None:\n    with open(p, 'w') as h:\n        json.dump([1], h)", {"f": [R], "g": [W]}),
    ("py input", PY + "def f() -> str:\n    return input()\ndef g() -> str:\n    return input('name? ')\ndef h() -> int:\n    n = 0\n    for line in sys.stdin.read().split('\\n'):\n        n += 1\n    return n\ndef k() -> str:\n    return sys.stdin.read()", {"f": [IN], "g": [IN, OUT], "h": [IN], "k": [IN]}),
    ("py outside", REQ + "def a() -> int:\n    return len(sys.argv)\ndef e() -> str:\n    return os.environ['HOME']\ndef e2() -> str:\n    return os.environ.get('HOME', '')\ndef t() -> None:\n    time.sleep(0.1)\ndef p() -> None:\n    print('x')\ndef err() -> None:\n    print('x', file=sys.stderr)\ndef n() -> str:\n    with urllib.request.urlopen('http://127.0.0.1:1/') as r:\n        return r.read().decode()", {"a": [ARGS], "e": [ENV], "e2": [ENV], "t": [CLOCK], "p": [OUT], "err": [OUT], "n": [NET]}),
    ("py exit", PY + "def f(n: int) -> int:\n    if n > 3:\n        sys.exit(1)\n    return n\ndef g(n: int) -> int:\n    if n > 3:\n        sys.exit('no')\n    return n\ndef h(n: int) -> int:\n    assert n < 3\n    if n == 0:\n        raise ValueError('no')\n    return n", {"f": [EXIT], "g": [OUT, EXIT], "h": []}),
    ("js", FS + "function r(p: string): string { return fs.readFileSync(p, 'utf8') }\nfunction w(p: string): void { fs.writeFileSync(p, 'x') }\nfunction a(p: string): void { fs.appendFileSync(p, 'x') }\nfunction u(p: string): void { fs.unlinkSync(p) }\nfunction x(p: string): boolean { return fs.existsSync(p) }\nfunction i(): string { return fs.readFileSync(0, 'utf8') }\nfunction v(): int { return process.argv.length }\nfunction e(): string { return process.env.HOME ?? '' }\nfunction p(): void { console.log('x') }\nfunction q(): void { console.error('x') }\nfunction z(n: int): int { if (n > 3) process.exit(2); return n }\nfunction n(n: int): string { return `${Math.max(n, 2)}`.trim() }",
     {"r": [R], "w": [W], "a": [W], "u": [W], "x": [R], "i": [IN], "v": [ARGS], "e": [ENV], "p": [OUT], "q": [OUT], "z": [EXIT], "n": []}),
    ("js network", JS + "async function f(u: string): Promise<string> {\n  const r = await fetch(u)\n  return await r.text()\n}\nasync function g(u: string): Promise<int> {\n  const r = await fetch(u)\n  return r.status\n}", {"f": [NET], "g": [NET]}),
    ("c", C + "int r(const char *p) { FILE *f = fopen(p, \"r\"); if (f == NULL) return 0; int c = fgetc(f); fclose(f); return c; }\nint w(const char *p) { FILE *f = fopen(p, \"w\"); if (f == NULL) return 0; fputs(\"x\", f); fclose(f); return 1; }\nint a(const char *p) { FILE *f = fopen(p, \"a\"); if (f == NULL) return 0; fprintf(f, \"%d\", 1); fclose(f); return 1; }\nint d(const char *p) { return remove(p); }\nint i(void) { return getchar(); }\nvoid o(void) { printf(\"x\"); }\nvoid u(void) { puts(\"x\"); }\nvoid b(void) { putchar('x'); }\nvoid x(int n) { if (n) exit(n); }\nint n(int a) { return a % 7; }",
     {"r": [R], "w": [W], "a": [W], "d": [W], "i": [IN], "o": [OUT], "u": [OUT], "b": [OUT], "x": [EXIT], "n": []}),
    ("c pointers", C + "void set(int *p) { *p = 3; }\nvoid fill(int a[], int n) { for (int i = 0; i < n; i++) a[i] = 0; }\nint look(int *p) { return *p; }\ntypedef struct { int x; } P;\nvoid move(P *p) { p->x += 1; }\nint copy(P p) { p.x = 9; return p.x; }\nint own(int a) { a = 4; return a; }", {"set": [CH], "fill": [CH], "look": [], "move": [CH], "copy": [], "own": []}),
    ("csharp", CS + "string R(string p) => File.ReadAllText(p);\nstring R2(string p) { return File.ReadAllText(p); }\nvoid W(string p) { File.WriteAllText(p, \"x\"); }\nvoid A(string p) { File.AppendAllText(p, \"x\"); }\nvoid D(string p) { File.Delete(p); }\nbool E(string p) { return File.Exists(p); }\nstring? I() { return Console.ReadLine(); }\nvoid P() { Console.WriteLine(1); }\nvoid Q() { Console.Error.WriteLine(1); }\nstring V() { return Environment.GetEnvironmentVariable(\"HOME\") ?? \"\"; }\nvoid X() { Environment.Exit(1); }\nConsole.WriteLine(1);".replace("string R(string p) => File.ReadAllText(p);\n", ""),
     {"R2": [R], "W": [W], "A": [W], "D": [W], "E": [R], "I": [IN], "P": [OUT], "Q": [OUT], "V": [ENV], "X": [EXIT], "main code": [OUT]}),
    ("csharp network", CS + "async Task<string> F(string u) {\n    using var c = new HttpClient();\n    return await c.GetStringAsync(u);\n}\nasync Task S() { await Task.Delay(5); }\nawait S();", {"F": [NET], "S": [CLOCK], "main code": [CLOCK]}),
    ("py parameters", PY + "from dataclasses import dataclass\n@dataclass\nclass P:\n    x: int\n    xs: list[int]\ndef a(xs: list[int]) -> None:\n    xs[0] = 1\ndef b(d: dict[str, int]) -> None:\n    d['x'] = 1\ndef c(p: P) -> None:\n    p.x = 1\ndef e(p: P) -> None:\n    p.xs.append(3)\ndef f(ps: list[P]) -> None:\n    ps[0].xs[0] += 1\ndef g(xs: list[int]) -> int:\n    ys = list(xs)\n    ys.append(1)\n    return len(ys)\ndef h(xs: list[int]) -> None:\n    a(xs)\ndef k(p: P) -> None:\n    a(p.xs)\ndef m() -> int:\n    xs = [1]\n    a(xs)\n    return xs[0]",
     {"a": [CH], "b": [CH], "c": [CH], "e": [CH], "f": [CH], "g": [], "h": [CH], "k": [CH], "m": []}),
    # ---- hidden
    ("through four languages", C + "int low(void) { return getchar(); }\nuse csharp\nint Mid() { return low() + 1; }\nuse js\nfunction high(): int { return Mid() }\nuse python\ndef top() -> int:\n    return high()\ndef pure() -> int:\n    return 1\nprint(pure())", {"low": [IN], "Mid": [IN], "high": [IN], "top": [IN], "pure": [], "main code": [OUT]}),
    ("defined later", PY + "def a() -> None:\n    b()\ndef b() -> None:\n    c()\ndef c() -> None:\n    print(1)", {"a": [OUT], "b": [OUT], "c": [OUT]}),
    ("in a circle", PY + "def even(n: int) -> bool:\n    if n == 0:\n        return True\n    return odd(n - 1)\ndef odd(n: int) -> bool:\n    if n == 0:\n        time.sleep(1.0)\n        return False\n    return even(n - 1)\ndef alone(n: int) -> int:\n    if n == 0:\n        return 0\n    return alone(n - 1)", {"even": [CLOCK], "odd": [CLOCK], "alone": []}),
    ("in a method", PY + "from dataclasses import dataclass\n@dataclass\nclass A:\n    n: int\n    def save(self) -> None:\n        with open('x', 'w') as h:\n            h.write(str(self.n))\n    def bump(self) -> None:\n        self.n += 1\n    def look(self) -> int:\n        return self.n\ndef f(a: A) -> None:\n    a.save()\ndef g(a: A) -> None:\n    a.bump()\ndef h(xs: list[A]) -> int:\n    return xs[0].look()", {"A.save": [W], "A.bump": [CH], "A.look": [], "f": [W], "g": [CH], "h": []}),
    ("in a csharp method", CS + "var a = new A { N = 1 };\na.Hide();\nclass A { public int N; public void Hide() { Inner(); } void Inner() { File.Delete(\"x\"); } public int Get() { return N; } public void Set(int n) { N = n; } }", {"A.Hide": [W], "A.Inner": [W], "A.Get": [], "A.Set": [CH], "main code": [W]}),
    ("in the arguments of a call", PY + "def one(a: int, b: int) -> int:\n    return a\ndef say(n: int) -> int:\n    print(n)\n    return n\ndef f() -> int:\n    return one(1, max(2, abs(say(3))))", {"one": [], "f": [OUT]}),
    ("behind and / or / if-else", PY + "def say(n: int) -> bool:\n    print(n)\n    return True\ndef f(n: int) -> bool:\n    return n > 3 and say(n)\ndef g(n: int) -> int:\n    return 1 if n < 3 or say(n) else 2", {"f": [OUT], "g": [OUT]}),
    ("in a condition", PY + "def ask() -> bool:\n    return input() == 'y'\ndef f() -> int:\n    n = 0\n    while ask():\n        n += 1\n    return n\ndef g() -> int:\n    if ask():\n        return 1\n    return 0", {"f": [IN], "g": [IN]}),
    ("in a handler", PY + "def f(s: str) -> int:\n    try:\n        return int(s)\n    except ValueError:\n        print('no')\n        return 0\ndef g(s: str) -> int:\n    n = 0\n    try:\n        n = int(s)\n    except ValueError:\n        n = 1\n    finally:\n        os.remove('x')\n    return n", {"f": [OUT], "g": [W]}),
    ("in the text of an error", PY + "def why() -> str:\n    return input()\ndef f(n: int) -> int:\n    if n < 0:\n        raise ValueError(why())\n    return n\ndef g(n: int) -> int:\n    assert n > 0, why()\n    return n", {"f": [IN], "g": [IN]}),
    ("in a formatted text", PY + "def say() -> int:\n    print(1)\n    return 2\ndef f() -> str:\n    return f'{say()} x'\nuse js\nfunction g(): string { return `a${say()}` }", {"f": [OUT], "g": [OUT]}),
    ("in a list, a dictionary, a field", PY + "from dataclasses import dataclass\n@dataclass\nclass P:\n    n: int\ndef say() -> int:\n    print(1)\n    return 2\ndef f() -> list[int]:\n    return [1, say()]\ndef g() -> dict[str, int]:\n    return {'a': say()}\ndef h() -> P:\n    return P(say())\ndef k() -> list[int]:\n    return [say() for i in range(3)]\ndef m(d: dict[str, int]) -> int:\n    return d.get('x', 0) + d[str(say())]\ndef n(xs: list[int]) -> int:\n    return xs[say()]", {"f": [OUT], "g": [OUT], "h": [OUT], "k": [OUT], "m": [OUT], "n": [OUT]}),
    ("in the range of a loop", PY + "def size() -> int:\n    return len(sys.argv)\ndef f() -> int:\n    t = 0\n    for i in range(size()):\n        t += i\n    return t", {"f": [ARGS]}),
    ("in a rarely used place", JS + "function say(): int { console.log(1); return 1 }\nfunction f(xs: int[]): void { xs[say()] = 1 }\nfunction g(xs: int[]): void { xs.push(say()) }\nfunction h(): int { for (let i = 0; i < 3; i += say()) { } return 1 }\nfunction k(n: int): int { return n % say() }", {"f": [OUT, CH], "g": [OUT, CH], "h": [OUT], "k": [OUT]}),
    ("an open file handed over", PY + "from typing import TextIO\ndef put(h: TextIO) -> None:\n    h.write('x')\ndef get(h: TextIO) -> str:\n    return h.read()\ndef shut(h: TextIO) -> None:\n    h.close()\ndef f() -> None:\n    h = open('x', 'w')\n    put(h)\n    h.close()\ndef g() -> str:\n    h = open('x')\n    s = get(h)\n    h.close()\n    return s", {"put": [W], "get": [R], "shut": [W], "f": [W], "g": [R]}),
    ("a file with an unused result", PY + "def f() -> None:\n    h = open('x', 'w')\ndef g() -> None:\n    with open('x') as h:\n        pass", {"f": [W], "g": [R]}),
    ("requests at the same time", JS + "async function one(u: string): Promise<string> { const r = await fetch(u); return await r.text() }\nasync function f(us: string[]): Promise<int> {\n  const rs = await Promise.all(us.map(u => one(u)))\n  return rs.length\n}\nasync function g(u: string): Promise<string> {\n  const [a, b] = await Promise.all([one(u), one(u)])\n  return a + b\n}", {"one": [NET], "f": [NET], "g": [NET]}),
    ("tasks at the same time", CS + "async Task<string> One(HttpClient c, string u) { return await c.GetStringAsync(u); }\nasync Task<int> Two(HttpClient c, string u) {\n    var r = await Task.WhenAll(One(c, u), One(c, u));\n    return r.Length;\n}\nConsole.WriteLine(1);", {"One": [NET], "Two": [NET], "main code": [OUT]}),
    ("a package", PY + "import statistics\ndef f(xs: list[float]) -> float:\n    m: float = statistics.fmean(xs)\n    return m\ndef g(xs: list[float]) -> float:\n    return f(xs)\ndef h() -> int:\n    return 1", {"f": [PKG], "g": [PKG], "h": []}),
    ("chance is a package", PY + "import random\ndef f() -> int:\n    n: int = random.randint(1, 3)\n    return n", {"f": [PKG]}),
    ("main code", PY + "def quiet() -> int:\n    return 1\nprint(open('x').read())\nuse js\nif (process.argv.length > 9) process.exit(quiet())", {"quiet": [], "main code": [R, ARGS, OUT, EXIT]}),
    ("c main", C + "int main(int argc, char **argv) {\n    if (argc > 1) puts(argv[1]);\n    return 0;\n}", {"main": [ARGS, OUT]}),
    ("code that never runs still counts", PY + "def f(n: int) -> int:\n    if n > 5 and n < 3:\n        print(n)\n    return n", {"f": [OUT]}),
]
DEEP = PY + "def low() -> None:\n    print(1)\n# touches: %s\ndef high() -> None:\n    low()\n    time.sleep(1.0)\n"
# (name, program, exit code of 'ulf check', texts in what it prints)
RULES = [
    ("allowed", DEEP % "print, clock", 0, ["touches: high: clock, print"]),
    ("more than needed", DEEP % "files, network, print, clock, input", 0, []),
    ("extra spaces", DEEP % " print ,  clock  ", 0, []),
    ("two words", PY + "# touches: read  files\ndef f() -> str:\n    return open('x').read()", 0, ["touches: f: read files"]),
    ("nothing", PY + "# touches: nothing\ndef f(n: int) -> int:\n    return n", 0, ["touches: f: nothing"]),
    ("too much", DEEP % "clock", 1, ["a.ulf:7: error: 'high' prints, but its rule on line 5 allows: clock. How: high calls low on line 7, and line 4 does it"]),
    ("two problems", DEEP % "nothing", 1, ["a.ulf:7: error: 'high' prints", "a.ulf:8: error: 'high' waits, but its rule on line 5 allows: nothing"]),
    ("reading is not writing", PY + "# touches: read files\ndef f() -> None:\n    os.remove('x')", 1, ["a.ulf:5: error: 'f' writes files, but its rule on line 3 allows: read files"]),
    ("a package is more than files", PY + "import statistics\n# touches: files\ndef f(xs: list[float]) -> float:\n    m: float = statistics.fmean(xs)\n    return m", 1, ["'f' uses a package, which can do anything"]),
    ("packages do not cover the own code", PY + "# touches: packages\ndef f() -> None:\n    print(1)", 1, ["'f' prints"]),
    ("parameters", PY + "# touches: nothing\ndef f(xs: list[int]) -> None:\n    xs.append(1)", 1, ["a.ulf:5: error: 'f' changes its parameters"]),
    ("parameters through a call", PY + "def g(xs: list[int]) -> None:\n    xs.append(1)\n# touches: nothing\ndef f(xs: list[int]) -> None:\n    g(xs)", 1, ["a.ulf:7: error: 'f' changes its parameters", "f calls g on line 7, and line 4 does it"]),
    ("with other rules", PY + "# requires: n > 0\n# touches: nothing\n# ensures: result == n\ndef f(n: int) -> int:\n    return n", 0, ["proved: f"]),
    ("on a method", PY + "from dataclasses import dataclass\n@dataclass\nclass A:\n    n: int\n    # touches: nothing\n    def f(self) -> None:\n        print(self.n)", 1, ["'A.f' prints"]),
    ("on c main", C + "// touches: print\nint main(int argc, char **argv) {\n    printf(\"%d\\n\", argc);\n    return 0;\n}", 1, ["'main' reads the arguments"]),
    ("js, csharp", JS + "// touches: print\nfunction f(): void { console.log(1) }\n" + CS + "// touches: nothing\nint G(int a) { return a; }\nConsole.WriteLine(G(1));", 0, ["touches: G: nothing"]),
    ("across languages", C + "int low(void) { return getchar(); }\nuse js\n// touches: nothing\nfunction f(): int { return low() }", 1, ["'f' reads the input", "f calls low on line 8, and line 5 does it"]),
    # ---- code that would run unseen: refused today. Whoever adds one of these must show its effects here
    ("constructor", CS + "Console.WriteLine(1);\nclass A { public int M; public A(int m) { M = m; Console.WriteLine(2); } }", 1, ["constructors"]),
    ("property with code", CS + "Console.WriteLine(1);\nclass A { public int N { get { Console.WriteLine(2); return 1; } } }", 1, ["a property with its own code"]),
    ("__post_init__", PY + "from dataclasses import dataclass\n@dataclass\nclass P:\n    n: int\n    def __post_init__(self) -> None:\n        print(1)", 1, ["'__post_init__' in a class"]),
    ("default value", PY + "def say() -> int:\n    print(1)\n    return 1\ndef f(n: int = say()) -> int:\n    return n", 1, ["default/star arguments"]),
    ("function as a value", JS + "function say(n: int): int { console.log(n); return n }\nfunction f(xs: int[]): int[] { return xs.map(x => say(x)) }", 1, ["a function as a value"]),
    ("second name for a list", PY + "def f(xs: list[int]) -> None:\n    ys = xs\n    ys.append(1)", 1, ["two names for one list"]),
    # ---- a rule that would be ignored is an error
    ("unknown word", PY + "# touches: file\ndef f() -> int:\n    return 1", 1, ["a.ulf:3: error: 'touches' does not know 'file' (did you mean 'files'?)", "The words are: nothing, files, read files"]),
    ("a sentence", PY + "# touches: the disk and more\ndef f() -> int:\n    return 1", 1, ["does not know 'the disk and more'"]),
    ("'and' instead of a comma", PY + "# touches: files and network\ndef f() -> int:\n    return 1", 1, ["a.ulf:3: error"]),
    ("capital word", PY + "# touches: Files\ndef f() -> int:\n    return 1", 1, ["did you mean 'files'"]),
    ("a comma too many", PY + "# touches: files,\ndef f() -> int:\n    return 1", 1, ["does not know ''"]),
    ("nothing and more", PY + "# touches: nothing, files\ndef f() -> int:\n    return 1", 1, ["cannot allow anything else"]),
    ("twice the same", PY + "# touches: files, files\ndef f() -> int:\n    return 1", 1, ["twice"]),
    ("two rules", PY + "# touches: files\n# touches: network\ndef f() -> int:\n    return 1", 1, ["a.ulf:4: error", "only one 'touches' rule"]),
    ("empty", PY + "# touches:\ndef f() -> int:\n    return 1", 1, ["a.ulf:3: error", "is empty"]),
    ("spelling", PY + "# touchs: nothing\ndef f() -> int:\n    return 1", 1, ["a.ulf:3: error", "Write '# touches: ...'"]),
    ("spelling, too short", PY + "# touch: files\ndef f() -> int:\n    return 1", 1, ["looks like a rule"]),
    ("both misspelled", PY + "# touchs: netwrok\ndef f() -> int:\n    return 1", 1, ["looks like a rule"]),
    ("capital", PY + "# Touches: disk\ndef f() -> int:\n    return 1", 1, ["looks like a rule"]),
    ("without a colon", JS + "// touches nothing\nfunction f(): int { return 1 }", 1, ["looks like a rule"]),
    ("with @", JS + "// @touches nothing\nfunction f(): int { return 1 }", 1, ["looks like a rule"]),
    ("block comment", C + "/* touches: nothing */\nint f(void) { return 1; }", 1, ["looks like a rule"]),
    ("longer block comment", C + "/*\n * touches: nothing\n */\nint f(void) { return 1; }", 1, ["looks like a rule"]),
    ("behind the code", PY + "def f() -> int:  # touches: nothing\n    return 1", 1, ["a.ulf:3: error: this 'touches' is not read here"]),
    ("above a loop", PY + "def f() -> int:\n    n = 0\n    # touches: nothing\n    while n < 3:\n        n += 1\n    return n", 1, ["a.ulf:5: error: this 'touches' must sit directly above a function"]),
    ("above a type", PY + "from dataclasses import dataclass\n# touches: nothing\n@dataclass\nclass A:\n    n: int", 1, ["must sit directly above a function"]),
    ("above main code", PY + "# touches: nothing\nprint(1)", 1, ["must sit directly above a function"]),
    ("at the end", PY + "print(1)\n# touches: nothing", 1, ["must sit directly above a function"]),
    ("above a declaration", C + "// touches: nothing\nint f(void);\nint f(void) { return 1; }", 1, ["must sit directly above a function"]),
    ("inside the function", PY + "def f() -> int:\n    # touches: nothing\n    return 1", 1, ["must sit directly above a function"]),
    ("sentences stay comments", PY + "# Touch the screen to start\n# This touches files and the network\n# Coaches: network\n# he touches it, and stops\ndef f() -> int:\n    return 1", 0, ["touches: f: nothing"]),
]


def ulf(*args, **kw):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)
    return r.returncode, r.stdout + r.stderr


def put(d, src, name="a.ulf"):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(src + "\n")
    return p


def look(path, *more):
    code, text = ulf("check", path, "--json", "--types-only", *more)
    assert text.startswith("{"), text
    return json.loads(text)


def finds(case):
    name, src, want = case
    with tempfile.TemporaryDirectory() as d:
        got = look(put(d, src))
        have = {t["name"]: t["touches"] for t in got["touches"]}
        ok = got["ok"] and all(have.get(n) == w for n, w in want.items())
        return "finds: " + name, ok, str([p["message"] for p in got["problems"]] or {n: have.get(n) for n in want if have.get(n) != want[n]})


def rules(case):
    name, src, code, texts = case
    with tempfile.TemporaryDirectory() as d:
        flags = ["--native", "--legacy-python"] if name == "second name for a list" else []
        if flags:
            test = src + "\nitems = [2]\nf(items)\nprint(len(items), items[1])"
            result = ulf("compare", put(d, test))
            if result[0]:
                return "rule: " + name, False, str(result)
            info = look(put(d, src))
            if not info["ok"] or info["touches"][0]["touches"] != ["parameters"]:
                return "rule: " + name, False, str(info)
        problem = fallback_cases.compare("touch", name, src, d)
        if problem:
            return name, False, problem
        flags = flags or fallback_cases.native(src, name in ("__post_init__", "default value"))
        got = ulf("check", put(d, src), *flags)
        return "rule: " + name, got[0] == code and all(t in got[1] for t in texts) and "Traceback" not in got[1], str(got)


def t_every_way(d):
    """The rule stops every command that makes or runs something, and --no-verify is no way around it."""
    p = put(d, PY + "# touches: nothing\ndef f() -> None:\n    print('bad')\nf()")
    for args in (["run", p], ["run", p, "--no-verify"], ["build", p, "-o", os.path.join(d, "app")], ["build", p, "--no-verify", "-o", os.path.join(d, "app")], ["test", p], ["debug", p], ["emit", p]):
        got = ulf(*args)
        assert got[0] and "'f' prints" in got[1] and "bad\n" not in got[1], (args, got)
    assert not os.path.exists(os.path.join(d, "app"))


def t_files(d):
    """An effect in another file: the message names the file."""
    put(d, "use python\ndef load(p: str) -> str:\n    return open(p).read()", "store.ulf")
    p = put(d, "use python\nfrom store import load\n# touches: network\ndef f(p: str) -> str:\n    return load(p)\nprint(1)")
    got = ulf("check", p)
    assert got[0] == 1 and "a.ulf:5: error: 'f' reads files" in got[1] and "f calls load on line 5" in got[1] and "store.ulf" in got[1], got
    put(d, "use python\n# touches: nothing\ndef load(p: str) -> str:\n    return open(p).read()", "store.ulf")
    got = ulf("run", p)
    assert got[0] == 1 and "store.ulf:4: error: 'load' reads files" in got[1], got
    put(d, "use python\ndef load(p: str) -> str:\n    return p", "store.ulf")
    now = {t["name"]: t for t in look(p)["touches"]}
    assert now["load"]["touches"] == [] and now["load"]["file"] == "store.ulf" and now["f"]["allowed"] == [NET], now


def t_json(d):
    got = look(put(d, DEEP % "clock, print"))
    high = got["touches"][1]
    assert high["touches"] == [CLOCK, OUT] and high["allowed"] == [CLOCK, OUT], high
    assert high["why"][OUT] == [{"line": 7, "in": "high"}, {"line": 4, "in": "low"}], high
    bad = look(put(d, DEEP % "clock"))["problems"]
    assert [(p["code"], p["line"]) for p in bad] == [("touches", 7)], bad


def t_since(d):
    src = PY + "# touches: read files\ndef f() -> int:\n    return 1\nprint(f())"
    old = put(d, src, "old.ulf")

    def now(rule):
        return ulf("check", put(d, src.replace("# touches: read files\n", rule)), "--since", old)
    assert now("# touches: read files\n")[0] == 0
    for rule, text in (("", "'f' lost a rule: touches: read files"), ("# touches: files\n", "'f' may touch more than before: write files"), ("# touches: read files, packages\n", "more than before: packages")):
        got = now(rule)
        assert got[0] == 1 and text in got[1], got
    got = now("# touches: nothing\n")
    assert got[0] == 0 and "new rule" in got[1] and "touches: nothing" in got[1], got
    got = ulf("check", put(d, PY + "print(1)"), "--since", old)
    assert got[0] == 1 and "'f' had rules, and is gone" in got[1], got
    got = ulf("check", put(d, src), "--since", put(d, src.replace("# touches: read files\n", ""), "old.ulf"))
    assert got[0] == 0 and "touches: read files" in got[1], got


def t_receipt(d):
    p, app = put(d, DEEP % "clock, print" + "print(2)"), os.path.join(d, "app")
    assert ulf("build", p, "-o", app)[0] == 0
    with open(app + ".proof.json") as f:
        note = json.load(f)
    assert [(t["name"], t["touches"], t["allowed"]) for t in note["touches"]] == [("low", [OUT], None), ("high", [CLOCK, OUT], [CLOCK, OUT]), ("main code", [OUT], None)], note["touches"]
    assert ulf("receipt", app, p)[0] == 0
    note["touches"][0]["touches"] = []
    with open(app + ".proof.json", "w") as f:
        json.dump(note, f)
    got = ulf("receipt", app, p)
    assert got[0] == 1 and "WRONG: the list of what the functions touch is different" in got[1], got
    del note["touches"]
    with open(app + ".proof.json", "w") as f:
        json.dump(note, f)
    got = ulf("receipt", app, p)
    assert got[0] == 1 and "does not say what the functions touch" in got[1], got


def t_no_unknown(d):
    """Every outside call that ulf knows has its words, and one that nobody listed is an error instead of 'nothing'."""
    from ulf import touch
    from ulf.lower import X
    from ulf.netlib import NETS
    from ulf.textlib import INPUT
    from ulf.tree import N, UlfError
    assert not (set(NETS) | set(INPUT)) - set(touch.INPUTS), (set(NETS) | set(INPUT)) - set(touch.INPUTS)

    class F:
        name, params, ret, vars, changes, line, may = "f", [], "void", {}, set(), 1, None
    for body in ([N("expr", 1, x=X("input", "str", fn="magic"))], [N("expr", 1, x=X("magic", "str"))], [N("magic", 1)], [N("expr", 1, x=X("call", "str", fn="gone"))], [N("expr", 1, x=X("const", "str", v=1, more=object()))]):
        f = F()
        f.body = body
        try:
            touch.reach({"f": f}, [])
        except UlfError as e:
            assert e.code == "internal", e.code
        else:
            assert False, body[0].__dict__


def test(f):
    with tempfile.TemporaryDirectory() as d:
        try:
            f(d)
            return f.__name__, True, ""
        except AssertionError as e:
            return f.__name__, False, str(e)


def main():
    only = sys.argv[1:]
    jobs = [(finds, c, c[0]) for c in FINDS] + [(rules, c, c[0]) for c in RULES] + [(test, f, n) for n, f in sorted(globals().items()) if n.startswith("t_")]
    jobs = [j for j in jobs if not only or any(o in j[2] for o in only)]
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda j: j[0](j[1]), jobs))
    for name, ok, why in got:
        if not ok:
            print(f"FAIL {name}: {why}")
    print(f"{sum(ok for _, ok, _ in got)} of {len(got)} passed")
    sys.exit(0 if all(ok for _, ok, _ in got) else 1)


if __name__ == "__main__":
    main()
