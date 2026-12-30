"""assert in every language, attempts to prove something false with it, and 'ulf test': tests with and without random inputs. python3 tests/testing_tests.py [part of a name]"""
import json, os, random, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = "use python\n"
JS = 'use js\nimport assert from "node:assert"\n'
C = "use c\n#include <stdio.h>\n#include <assert.h>\n"
CS = "use csharp\nusing System;\nusing System.Diagnostics;\n"

# (name, program, text in the error, text that must be printed before it)
STOPS = [
    ("py", PY + "x = 1\nprint(x)\nassert x == 2\nprint(3)\n", ":4: stopped: this assert failed\n    assert x == 2", "1\n"),
    ("py text", PY + "x = 1\nassert x == 2, \"wrong\"\n", ":3: stopped: this assert failed: wrong", ""),
    ("py made text", PY + "def f(n: int) -> int:\n    assert n > 2, f\"n is {n}\\nand more\"\n    return n\nprint(f(3))\nprint(f(1))\n", ":3: stopped: this assert failed: n is 1 and more", "3\n"),
    ("py assert False", PY + "def f(n: int) -> int:\n    if n > 2:\n        return 1\n    assert False, \"never\"\nprint(f(3))\nprint(f(1))\n", ":5: stopped: this assert failed: never", "1\n"),
    ("py in a try", PY + "try:\n    x = 1\n    assert x == 2, \"a\"\nexcept Exception:\n    print(\"caught\")\n", ":4: stopped: this assert failed: a", ""),
    ("py text runs only when needed", PY + "def t() -> str:\n    print(\"made\")\n    return \"t\"\nassert t() == \"t\", t()\nassert t() == \"u\", t()\n", "this assert failed: t", "made\nmade\nmade\n"),
    ("js", JS + "const x = 1\nassert(x === 1, \"a\")\nassert(x === 2, `x is ${x}`)\n", ":5: stopped: this assert failed: x is 1", ""),
    ("js equal", JS + "const x = 1\nassert.equal(x, 1)\nassert.strictEqual(x, 2)\n", ":5: stopped: this assert failed: 1 is not 2", ""),
    ("js equal with text", JS + "assert.strictEqual(\"a\", \"b\", \"other\")\n", ":3: stopped: this assert failed: other", ""),
    ("js zeros", JS + "const z = 0.0\nassert.equal(z, -z)\nassert.strictEqual(z / z, z / z)\nconsole.log(1)\nassert.strictEqual(z, -z)\n", ":7: stopped: this assert failed: 0 is not -0", "1\n"),
    ("js in a try", JS + "try { assert(1 > 2) } catch (e) { console.log(\"caught\") }\n", ":3: stopped: this assert failed", ""),
    ("js names", 'use js\nimport { strict as check, ok } from "assert"\nimport { strictEqual as eq } from "node:assert/strict"\nok(true)\ncheck(true)\neq(1, 1)\neq(1, 2)\n', ":7: stopped: this assert failed: 1 is not 2", ""),
    ("js fail", JS + "assert.fail(\"no\")\n", ":3: stopped: this assert failed: no", ""),
    ("c", C + "int main(void) {\n    int n = 3;\n    assert(n);\n    assert(n > 0 && \"a\");\n    printf(\"%d\\n\", n);\n    assert(n > 5 && \"too small\");\n    return 0;\n}\n", ":9: stopped: this assert failed: too small", "3\n"),
    ("c assert 0", C + "int f(int n) {\n    if (n) return 1;\n    assert(0);\n}\nint main(void) {\n    return f(0);\n}\n", ":6: stopped: this assert failed", ""),
    ("c assert !text", C + "int main(void) {\n    assert(!\"never\");\n    return 0;\n}\n", ":5: stopped: this assert failed: never", ""),
    ("cs", CS + "int x = 1;\nDebug.Assert(x == 1);\nDebug.Assert(x == 2, \"wrong\");\n", ":6: stopped: this assert failed: wrong", ""),
    ("cs made text", CS + "int x = 1;\nDebug.Assert(x == 2, $\"x is {x}\");\n", ":5: stopped: this assert failed: x is 1", ""),
    ("cs fail", CS + "Debug.Fail(\"no\");\n", ":4: stopped: this assert failed: no", ""),
    ("cs in a try", CS + "try { Debug.Assert(1 > 2); } catch (Exception) { Console.WriteLine(\"caught\"); }\n", ":4: stopped: this assert failed", ""),
    ("no include", "use c\nint main(void) {\n    assert(1);\n}\n", ":3: error: assert needs the line: #include <assert.h>", ""),
    ("no using", "use csharp\nDebug.Assert(1 > 0);\n", ":2: error: Debug.Assert needs the line: using System.Diagnostics;", ""),
    ("no import", "use js\nassert(1 > 0)\n", ":2: error: function 'assert' does not exist", ""),
    ("not catchable", PY + "try:\n    print(1)\nexcept AssertionError:\n    print(2)\n", "ulf stops the program there", ""),
    ("a number is no condition", JS + "const x = 1\nassert(x)\n", ":4: error: a condition must be true/false", ""),
    ("a call in an eager text", JS + "function f(): string { return \"a\" }\nassert(1 > 0, f())\n", ":4: error: not supported yet: a call in the text", ""),
    ("whole objects", JS + "assert.strictEqual([1], [1])\n", ":3: error:", ""),
]

# These go on, in ulf and in the real language.
SAME = [
    ("py", "python3", PY + "def f(x: int | None, s: str) -> int:\n    assert x is not None and s != \"\"\n    assert s.startswith(\"a\"), \"text \" + s\n    return x + 1\nprint(f(4, \"abc\"))\nfor i in range(3):\n    assert i < 3, f\"{i}\"\nprint(\"end\")\n"),
    ("js", "node", JS + "const z = 0.0\nassert(z === 0)\nassert.ok(true, \"a\")\nassert.equal(z, -z)\nassert.strictEqual(z / z, z / z)\nassert.strictEqual(\"a\" + \"b\", \"ab\")\nassert.strictEqual(2 > 1, true)\nconsole.log(\"end\")\n"),
    ("c", "clang", C + "int main(void) {\n    double x = 0.5;\n    assert(x);\n    assert(x < 1 && \"small\");\n    printf(\"end\\n\");\n    return 0;\n}\n"),
    ("cs", "dotnet", CS + "string s = \"ab\";\nDebug.Assert(s.Length == 2, \"two\");\nDebug.Assert(s == \"ab\", $\"it is {s}\");\nConsole.WriteLine(\"end\");\n"),
]

R = "# requires: n >= 0 and n <= 100\n"
# (name, code, is everything about f true?). True: it must be proved. False: it must not be. "broken": there must be an example input.
CLAIMS = [
    ("what requires says", R + "def f(n: int) -> None:\n    assert n < 101\n", True),
    ("nothing is known", "def f(n: int) -> None:\n    assert n < 101\n", "broken"),
    ("off by one", R + "def f(n: int) -> None:\n    assert n < 100\n", "broken"),
    ("assert False", "def f(n: int) -> None:\n    assert False\n", "broken"),
    ("assert False that nobody reaches", R + "def f(n: int) -> int:\n    if n < 200:\n        return n\n    assert False, \"never\"\n", True),
    ("known behind the assert, the assert itself is not", "# ensures: result > 5\ndef f(n: int) -> int:\n    assert n > 5\n    return n\n", "broken"),
    ("an assert does not prove itself", "def f(n: int) -> None:\n    assert n > 5\n    assert n > 5\n", "broken"),
    ("a later assert does not help an earlier one", "def f(n: int) -> None:\n    assert n > 4, \"a\"\n    assert n > 5, \"b\"\n", "broken"),
    ("a contradiction is not proved", "# ensures: result == 1\ndef f(n: int) -> int:\n    assert n > 5\n    assert n < 5\n    return 2\n", "broken"),
    ("only on one path", "# ensures: result > 5\ndef f(n: int) -> int:\n    if n > 0:\n        assert n > 5\n    return n\n", "broken"),
    ("known at once in the caller", "def g(n: int) -> int:\n    assert n > 5\n    return n\n# ensures: result > 5\ndef f(n: int) -> int:\n    return g(n)\n", False),
    ("in a loop", R + "def f(n: int) -> None:\n    for i in range(n):\n        assert i < n\n", True),
    ("in a loop, false in the last round", R + "def f(n: int) -> None:\n    for i in range(n):\n        assert i < n - 1\n", False),
    ("behind a loop", R + "def f(n: int) -> None:\n    i = 0\n    while i < n:\n        i += 1\n    assert i == n\n", True),
    ("a loop does not keep an assert true", R + "# ensures: result == 0\ndef f(n: int) -> int:\n    x = 0\n    assert x == 0\n    for i in range(n):\n        x = x + 1\n    return x\n", False),
    ("an assert in a loop that may not run", R + "# ensures: result > 0\ndef f(n: int) -> int:\n    for i in range(n):\n        assert n > 0\n    return n\n", False),
    ("in a try, wrong in the handler", "# ensures: result > 5\ndef f(n: int, s: str) -> int:\n    x = n\n    try:\n        y = int(s)\n        assert x > 5\n    except ValueError:\n        return x\n    return x\n", False),
    ("the text does not hide a mistake", "def f(n: int) -> None:\n    assert n > 5, \"n is \" + str(n)\n", "broken"),
    ("a stop in the text", "def f(n: int) -> None:\n    assert n < 9223372036854775807, str(n + 1)\n", False),
    ("a call in the condition changes a list", "def g(xs: list[int]) -> bool:\n    xs.append(1)\n    return True\n# ensures: len(xs) == old(len(xs))\ndef f(xs: list[int]) -> None:\n    assert g(xs)\n", False),
    ("nothing of a random text", "def f(s: str) -> None:\n    assert len(s) < 10\n", "broken"),
    ("a value that can be missing", "def f(x: int | None) -> int:\n    assert x is not None\n    return x\n", False),
    ("short circuit", "def f(xs: list[int]) -> None:\n    assert len(xs) == 0 or xs[0] == xs[0]\n", True),
    ("a list position in the condition", "def f(xs: list[int]) -> None:\n    assert xs[0] == xs[0]\n", "broken"),
]
CLAIMS_ELSE = [
    ("js equal", JS + "// requires: a > 0 && a < 9\nfunction f(a: int) { assert.strictEqual(a + a, 2 * a) }\n", True),
    ("js equal, false", JS + "// requires: a > 0 && a < 9\nfunction f(a: int) { assert.strictEqual(a, 5) }\n", "broken"),
    ("js minus zero", JS + "// requires: a === 0 && b === 0\nfunction f(a: number, b: number) { assert.strictEqual(a, b) }\n", False),
    ("js equal zeros", JS + "// requires: a === 0 && b === 0\nfunction f(a: number, b: number) { assert.equal(a, b) }\n", True),
    ("js nan", JS + "function f(a: number) { assert.strictEqual(a, a) }\n", True),
    ("js nan with ===", JS + "function f(a: number) { assert(a === a) }\n", False),
    ("c", C + "// requires: a < 100\nvoid f(int a) { assert(a < 100 && \"text\"); }\n", True),
    ("c false", C + "void f(int a) { assert(a); }\n", "broken"),
    ("cs", CS + "// requires: a < 100\nstatic void f(int a) { Debug.Assert(a < 100, $\"it is {a}\"); }\n", True),
    ("cs wraps around", CS + "static void f(int a) { Debug.Assert(a + 1 > a); }\n", "broken"),
]

ADD = "def add(a: int, b: int) -> int:\n    return a + b\n"
# (name, program, options, exit code, texts that must be there, texts that must not)
RUNS = [
    ("plain", PY + ADD + "print(\"main\")\ndef test_a():\n    assert add(1, 2) == 3\ndef test_b():\n    assert add(1, 2) == 4, \"sum\"\ndef test_c():\n    print(\"howdy\")\n    assert add(1, 2) == 3\n", [], 1,
     ["ok       test_a", "FAIL     test_b", ":8: stopped: this assert failed: sum", "assert add(1, 2) == 4", "ok       test_c", "2 of 3 tests passed, 1 failed"], ["main", "howdy"]),
    ("all good", PY + "def test_a():\n    assert True\n", [], 0, ["1 of 1 tests passed"], ["FAIL"]),
    ("output of a failed test", PY + "def test_a():\n    print(\"before\")\n    assert False\n", [], 1, ["it printed:", "before"], []),
    ("no tests", PY + "def atest_a():\n    assert False\nprint(1)\n", [], 1, ["there are no tests in this file"], []),
    ("a mistake in the code", PY + "def test_a():\n    x: int = \"a\"\n", [], 1, [":3: error:"], ["Traceback"]),
    ("one stop does not stop the others", PY + "def deep(n: int) -> int:\n    return deep(n + 1) + 1\ndef test_a():\n    x = deep(1)\ndef test_b():\n    xs = [1]\n    i = 3\n    x = xs[i]\ndef test_c():\n    while True:\n        pass\ndef test_d():\n    x = int(\"a\")\ndef test_e():\n    pass\n",
     ["--seconds", "1"], 1, ["too many calls inside each other", "outside the list", "still running after 1 seconds", "this text is not a whole number", "ok       test_e", "1 of 5"], []),
    ("errors", PY + "def test_a():\n    raise ValueError(\"no\")\ndef test_b():\n    try:\n        x = int(\"a\")\n    except ValueError:\n        return\n    assert False\n", [], 1, [":3: stopped: ValueError: no", "ok       test_b"], []),
    ("rules are checked", PY + "# requires: n > 0\n# ensures: result > n\ndef f(n: int) -> int:\n    return n\ndef test_a():\n    x = f(0)\ndef test_b():\n    x = f(1)\n", [], 1, [":2: stopped: this rule is broken", ":3: stopped: this rule is broken"], []),
    ("the smallest input", PY + "def test_a(n: int):\n    assert n < 81 or n > 5000\n", [], 1, ["FAIL     test_a  n = 81\n", "--seed "], []),
    ("two numbers", PY + "# requires: a >= 0 and b >= 0 and a <= 1000 and b <= 1000\ndef test_a(a: int, b: int):\n    assert a + b < 500\n", [], 1, ["a = 0, b = 500", "FAIL"], []),
    ("a number from the code", PY + "def test_a(n: int):\n    assert n != 123456789\n", [], 1, ["n = 123456789"], []),
    ("a small list", PY + "def test_a(xs: list[int]):\n    t = 0\n    for x in xs:\n        if x > 7:\n            t += 1\n    assert t < 2\n", [], 1, ["xs = [8, 8]"], []),
    ("a small text", PY + "def test_a(s: str):\n    assert len(s) < 3\n", [], 1, ['s = "aaa"'], []),
    ("lists of lists and texts", PY + "def test_a(xs: list[list[str]]):\n    assert len(xs) == 0 or len(xs[0]) == 0\n", [], 1, ['xs = [[""]]'], []),
    ("narrow rules", PY + "# requires: n >= 1000 and n <= 1010\ndef test_a(n: int):\n    assert 1000 <= n <= 1010\n# requires: a == b + 5 and b * 2 == 40\ndef test_b(a: int, b: int):\n    assert a == 25\n# requires: s.startswith(\"ab\") and s.endswith(\"yz\") and len(s) == 7\ndef test_c(s: str):\n    assert s[1] == \"b\" and s[6] == \"z\"\n",
     [], 0, ["test_a  (11 inputs)", "test_b  (1 input)", "test_c  (200 inputs)"], []),
    ("rules by the solver", PY + "# requires: a * a == 1522756\ndef test_a(a: int):\n    assert a % 2 == 0\n", [], 0, ["ok       test_a  (1 input)"], []),
    ("no input is allowed", PY + "# requires: n > 5 and n < 5\ndef test_a(n: int):\n    pass\ndef test_b():\n    pass\n", [], 1, ["not run  test_a: no input was found", "1 of 2 tests passed, 1 not run"], ["ok       test_a"]),
    ("no input is allowed, without parameters", PY + "# requires: 1 > 2\ndef test_a():\n    pass\n", [], 1, ["not run  test_a"], ["ok "]),
    ("edges are always there", PY + "def test_a(n: int):\n    assert n >= -9223372036854775807\ndef test_b(s: str):\n    assert s != \"\"\ndef test_c(n: int):\n    assert n != 9223372036854775807\ndef test_d(b: bool, x: float):\n    assert b or x == x\n", ["--runs", "1"], 1,
     ["n = -9223372036854775808", 's = ""', "n = 9223372036854775807", "b = false, x = nan", "0 of 4"], []),
    ("types that cannot be made", PY + "def test_a(d: dict[str, int]):\n    pass\ndef test_b() -> bool:\n    return False\n", [], 1, ["not run  test_a", "dict[str, int]", "skipped  test_b", "0 of 1 tests passed"], ["ok "]),
    ("--runs", PY + "def test_a(n: int):\n    pass\n", ["--runs", "1000"], 0, ["(1000 inputs)"], []),
    ("bad --runs", PY + "def test_a(n: int):\n    pass\n", ["--runs", "0"], 1, ["must be more than 0"], []),
    ("only after other inputs", PY + "import os\ndef test_a(n: int):\n    if os.path.exists(\"zz\"):\n        os.remove(\"zz\")\n        assert False\n    if n > 5:\n        open(\"zz\", \"w\").write(\"a\")\n", [], 1, ["it failed only after"], []),
    ("keyboard input is empty", PY + "import sys\ndef test_a():\n    assert sys.stdin.read() == \"\"\n", [], 0, ["ok "], []),
    ("js", JS + "console.log(\"main\")\nfunction testA(n: int) { assert(n < 42) }\nfunction TestB() { assert.equal(1, 1) }\nfunction test_c(x: number, b: boolean, s: string, xs: bigint[]) { }\nfunction testing() { assert(false) }\nasync function testD() { assert(true) }\n", [], 1,
     ["FAIL     testA  n = 42\n", "ok       TestB", "ok       test_c  (200 inputs)", "ok       testD", "3 of 4"], ["main", "testing"]),
    ("c", C + "void test_a(int n, unsigned char c) { assert(n < 42 || c < 200); }\nstatic void test_b(unsigned long n) { assert(n < 18446744073709551615UL); }\nvoid test_c(float x, double y, const char *s, bool b) { }\nvoid testD(void) { assert(0); }\nint main(void) { printf(\"main\"); return 3; }\n", [], 1,
     ["n = 42, c = 200", "n = 18446744073709551615", "ok       test_c", "1 of 3"], ["testD", "main"]),
    ("cs", CS + "using System.Collections.Generic;\nConsole.WriteLine(\"main\");\nstatic void TestA(int n) { Debug.Assert(n < 42, $\"it is {n}\"); }\nstatic void test_b(char c) { Debug.Assert(c != 'x'); }\nstatic void TestC(List<string> xs, byte[] ys, long? z) { }\nstatic void TestD(List<string> xs, byte[] ys, ulong z) { }\nstatic void Testing() { Debug.Assert(false); }\n", [], 1,
     ["n = 42\n", "it is 42", 'c = "x"', "not run  TestC", "ok       TestD", "1 of 4"], ["Testing", "main"]),
    ("rules with big numbers", CS + "// requires: a + b >= 0\n// ensures: result == (long)a + b\nstatic long Add(int a, int b) { return (long)a + b; }\n// requires: a + b >= 0\nstatic void TestA(int a, int b) { Debug.Assert(Add(a, b) >= 0); }\n", [], 0, ["ok       TestA  (200 inputs)"], []),
    ("a rule that wraps around in C#", CS + "// ensures: result == a + b\nstatic int Add(int a, int b) { return a + b; }\nstatic void TestA(int a, int b) { int c = Add(a, b); }\n", [], 1, [":4: stopped: this rule is broken"], []),
]


def run(d, *args):
    r = subprocess.run([sys.executable, ULF, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=d, timeout=300)
    return r.returncode, r.stdout, r.stderr


def put(d, src, name="a.ulf"):
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        f.write(src)


def stops(c):
    name, src, want, before = c
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        problem = fallback_cases.compare("testing", name, src, d)
        if problem:
            return name, False, problem
        code, out, err = run(d, "run", "--no-cache", *fallback_cases.native(src, name == "not catchable"), "a.ulf")
    return "stops: " + name, code != 0 and want in err and out == before and "Traceback" not in err, out + err


def same(c):
    name, tool, src = c
    if not shutil.which(tool):
        return f"same: {name} (skipped, {tool} is not installed)", True, ""
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        code, out, err = run(d, "compare", "a.ulf")
    return "same: " + name, code == 0 and "same output" in out, out + err


def claim(c):
    name, src, true = c
    src = src if src.startswith("use ") else PY + src
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        out = run(d, "check", "--json", "--no-cache", "a.ulf")[1]
    try:
        info = json.loads(out)
        mine = [p for p in info["problems"] if p.get("function") == "f"]
        broken = [p for p in mine if p["code"].endswith("broken") and ("Example" in p["message"] or not p["inputs"])]
        ok = not mine if true is True else bool(broken) if true == "broken" else bool(mine)
        return f"{'true' if true is True else 'false'}: {name}", info["proofs_ran"] and any(f["name"] == "f" for f in info["functions"]) and ok, out
    except (ValueError, KeyError):
        return name, False, out


def runs(c):
    name, src, options, want, there, gone = c
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        code, out, err = run(d, "test", "a.ulf", "--no-cache", *options)
    both = out + err
    return "test: " + name, code == want and all(t in both for t in there) and not any(t in both for t in gone), f"exit code {code}\n{both}"


def check(name):
    def wrap(fn):
        def go(_):
            with tempfile.TemporaryDirectory() as d:
                try:
                    fn(d)
                    return name, True, ""
                except (AssertionError, ValueError, KeyError) as e:
                    return name, False, f"{e.__class__.__name__}: {e}"
        OTHER.append(go)
        return go
    return wrap


OTHER = []


@check("the same seed, the same run")
def _(d):
    put(d, PY + "def test_a(n: int, s: str, x: float, xs: list[int]):\n    assert len(xs) < 9 or n < 60 or \"b\" in s or x < 1.5\ndef test_b(n: int):\n    assert n % 1000 != 77\n")
    a, b = run(d, "test", "a.ulf", "--seed", "7", "--runs", "3000"), run(d, "test", "a.ulf", "--seed", "7", "--runs", "3000", "--no-cache")
    assert a == b and "FAIL" in a[1] and "--seed 7 --runs 3000" in a[1], (a, b)


@check("--json")
def _(d):
    put(d, PY + "# requires: n >= 0\ndef test_a(n: int, x: float):\n    print(\"p\")\n    assert n < 81, f\"n: {n}\"\ndef test_b():\n    pass\ndef test_c(x: float):\n    assert x == x\n")
    code, out, _ = run(d, "test", "a.ulf", "--json", "--seed", "3")
    r = json.loads(out, parse_constant=lambda c: 1 / 0)
    a, b, c = r["tests"]
    assert code == 1 and not r["ok"] and (r["passed"], r["failed"], r["seed"]) == (1, 2, 3), out
    assert a["inputs"] == {"n": 81, "x": 0.0} and a["failed_at"]["line"] == 5 and a["reason"].endswith("n: 81") and a["output"] == "p" and b["result"] == "ok" and c["inputs"] == {"x": "nan"}, out
    put(d, PY + "def test_a():\n    x = y\n")
    code, out, _ = run(d, "test", "a.ulf", "--json")
    r = json.loads(out)
    assert code == 1 and not r["ok"] and r["problems"][0]["line"] == 3, out


@check("tests of other files are not run, and lines belong to the right file")
def _(d):
    put(d, "use python\n# ensures: result > n\ndef up(n: int) -> int:\n    return n\ndef test_other():\n    assert False\n", "help.ulf")
    put(d, PY + "from help import up\ndef test_a():\n    x = up(1)\n")
    code, out, err = run(d, "test", "a.ulf")
    assert code == 1 and "help.ulf:2: stopped: this rule is broken" in out and "test_other" not in out and "0 of 1" in out, out + err


@check("one process for many inputs")
def _(d):
    put(d, PY + "import os\ndef test_a(n: int):\n    open(\"log\", \"a\").write(\"x\")\n")
    sys.path.insert(0, os.path.join(HERE, ".."))
    from ulf import cli, testing
    old, count = testing.subprocess.Popen, []
    at = os.getcwd()
    try:
        os.chdir(d)
        testing.subprocess.Popen = lambda *a, **k: (os.path.basename(a[0][0]) == "app" and count.append(1), old(*a, **k))[1]
        assert cli.main(["test", "a.ulf", "--json", "--seed", "1"]) == 0
    finally:
        testing.subprocess.Popen = old
        os.chdir(at)
    with open(os.path.join(d, "log")) as f:
        assert len(f.read()) == 200 and len(count) == 1, count


@check("a broken assert does not stop 'ulf build', like other safety mistakes")
def _(d):
    put(d, PY + "# ensures: result > 0\ndef f(n: int) -> int:\n    assert n > 0\n    return n\nprint(f(1))\n")
    code, out, err = run(d, "build", "a.ulf", "--trust-proofs")
    assert code == 0, out + err
    assert subprocess.run([os.path.join(d, "a")], capture_output=True, text=True).stdout == "1\n"


@check("a failed assert in a built program says its line and text")
def _(d):
    put(d, PY + "def f(n: int) -> int:\n    assert n > 0, \"small\"\n    return n\nprint(f(0))\n")
    assert run(d, "build", "a.ulf")[0] == 0
    r = subprocess.run([os.path.join(d, "a")], capture_output=True, text=True)
    assert r.returncode != 0 and "stopped on line 3: this assert failed: small" in r.stderr, r


@check("an assert in a library")
def _(d):
    put(d, PY + "def f(n: int) -> int:\n    assert n > 0, \"small\"\n    return n\n")
    code, out, err = run(d, "build", "a.ulf", "--lib", "-o", "mylib")
    assert code == 0, out + err
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'mylib'); import mylib; print(mylib.f(3))\ntry: mylib.f(0)\nexcept mylib.Stopped as e: print(e)"], capture_output=True, text=True, cwd=d)
    assert "3\n" in r.stdout and "failed assert" in r.stdout and "a.ulf:3" in r.stdout, r


def random_rules(seed):
    """A rule and an assert with the same words must agree for every input: ulf works out rules itself, and the program works out asserts."""
    r = random.Random(seed)
    py = seed % 2 == 0

    def num(k):
        if not k or r.random() < 0.2:
            return r.choice(["a", "b", "len(s)" if py else "(int)strlen(s)", str(r.randint(0, 9)), str(r.randint(0, 300))])
        op = r.choice(["+", "-", "*", "//" if py else "/", "%"])
        return f"({num(k - 1)} {op} {r.randint(1, 9) if op in ('//', '/', '%') else num(k - 1)})"

    def rule(k):
        if k and r.random() < 0.6:
            x, y = rule(k - 1), rule(k - 1)
            return r.choice([f"({x} and {y})", f"({x} or {y})", f"(not {x})"] if py else [f"({x} && {y})", f"({x} || {y})", f"(!{x})"])
        if py and r.random() < 0.3:
            return r.choice(['s.startswith("a")', '"b" in s', 's.endswith("0")', "s.find(\"a\") > 1", "x < 2.5", "x * 2.0 >= -1.0", "c", "s == \"a\"", "len(s) > 3"])
        return f"{num(2)} {r.choice(['<', '<=', '>', '>=', '==', '!='])} {num(2)}"
    src, small = PY if py else C + "#include <string.h>\n", "a >= -500 and a <= 500 and b >= -500 and b <= 500" if py else "a >= -500 && a <= 500 && b >= -500 && b <= 500"
    for i in range(12):
        c = rule(2)
        src += f"# requires: {small}\n# requires: {c}\ndef test_{i}(a: int, b: int, s: str, x: float, c: bool):\n    assert {c}\n" if py else \
            f"// requires: {small}\n// requires: {c}\nvoid test_{i}(int a, short b, const char *s, double x) {{\n    assert({c});\n}}\n"
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        code, out, err = run(d, "test", "a.ulf", "--json", "--no-cache", "--seed", str(seed))
    try:
        got = [t["result"] for t in json.loads(out)["tests"]]
        return f"rules and asserts agree #{seed}", len(got) == 12 and "failed" not in got and got.count("ok") >= 4, src + out + err
    except (ValueError, KeyError):
        return f"rules and asserts agree #{seed}", False, src + out + err


def random_proofs(seed):
    """Random code with asserts: what is proved must never fail in a test."""
    r = random.Random(seed)

    def num(k):
        if not k or r.random() < 0.3:
            return r.choice(["a", "b", "t", str(r.randint(-3, 12))])
        op = r.choice(["+", "-", "*", "//", "%"])
        return f"({num(k - 1)} {op} {r.randint(1, 6) if op in ('//', '%') else num(k - 1)})"

    def test(): return f"{num(1)} {r.choice(['<', '<=', '>', '>=', '==', '!='])} {num(1)}" + (f" {r.choice(['and', 'or'])} {num(1)} <= {num(1)}" if r.random() < 0.4 else "")

    def block(k, pad):
        out = ""
        for _ in range(r.randint(1, 3)):
            what = r.random()
            if what < 0.35 or not k:
                out += f"{pad}t = {num(2)}\n"
            elif what < 0.6:
                out += f"{pad}assert {test()}, f\"t is {{t}}\"\n" if r.random() < 0.5 else f"{pad}assert {test()}\n"
            elif what < 0.85:
                out += f"{pad}if {test()}:\n{block(k - 1, pad + '    ')}" + (f"{pad}else:\n{block(k - 1, pad + '    ')}" if r.random() < 0.5 else "")
            else:
                out += f"{pad}for i{k} in range({r.randint(0, 4)}):\n{block(k - 1, pad + '    ')}"
        return out
    src = PY
    for i in range(14):
        t = test().replace("t", "a")
        src += f"# requires: a >= -20 and a <= 20 and b >= 0 and b <= 30\ndef test_{i}(a: int, b: int):\n    t = a\n{block(3, '    ')}    assert {r.choice([test(), t, 't == t', 'b >= 0', 'a + b >= -20', 'a * a >= a', 't * t >= 0'])}\n"
    with tempfile.TemporaryDirectory() as d:
        put(d, src)
        status = json.loads(run(d, "check", "--json", "--no-cache", "a.ulf")[1])
        got = json.loads(run(d, "test", "a.ulf", "--json", "--no-cache", "--seed", str(seed), "--runs", "600")[1])
    proved = {f["name"] for f in status["functions"] if f["status"] == "proved"}
    broken = {f["name"] for f in status["functions"] if f["status"] == "broken"}
    failed = {t["name"]: t for t in got["tests"] if t["result"] == "failed"}
    PROVED.append((len(proved), len(broken), len(failed)))
    return f"proved asserts never fail #{seed}", len(got["tests"]) == 14 and not proved & set(failed), f"{proved & set(failed)}\n{src}\n{failed}"


PROVED = []

if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    jobs = [(stops, c, "stops: " + c[0]) for c in STOPS] + [(same, c, "same: " + c[0]) for c in SAME] + [(claim, c, "claim: " + c[0]) for c in CLAIMS + CLAIMS_ELSE] + \
        [(runs, c, "test: " + c[0]) for c in RUNS] + [(random_rules, n, "rules") for n in range(10)] + [(random_proofs, n, "proofs") for n in range(10)] + [(fn, 0, "other") for fn in OTHER]

    def go(j):
        try:
            return j[0](j[1])
        except Exception as e:
            return j[2], False, repr(e)
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(go, [j for j in jobs if only in j[2]]))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    if PROVED:
        print("random code: {} functions proved, {} broken by the prover, {} failed in a test".format(*map(sum, zip(*PROVED))))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} assert and test checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
