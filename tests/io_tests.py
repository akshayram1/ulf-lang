"""Files and JSON: what must be refused, how a program stops, and attempts to fool the prover."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = """use python
import json, os
from dataclasses import dataclass, asdict
from typing import TypedDict
class U(TypedDict):
    a: int
    b: float
class L(TypedDict):
    xs: list[int]
    d: dict[str, int]
@dataclass
class P:
    x: int
    s: str = "d"
@dataclass
class Q:
    p: P
"""
JS = 'use js\nimport { readFileSync, writeFileSync } from "fs"\ninterface U { a: int; b: float }\n'
CS = "use csharp\nusing System;\nusing System.IO;\nusing System.Text.Json;\nusing System.Collections.Generic;\n"
C = "use c\n#include <stdio.h>\nint main(void) {\n"
# (name, program, text in the error, text that must be printed before it)
CASES = [
    ("py no type", PY + 'x = json.loads("5")\n', "ulf must know the type of this JSON"),
    ("py dataclass from loads", PY + "p: P = json.loads('{\"x\": 4}')\n", "json.loads gives dictionaries, not P objects"),
    ("py nested dataclass", PY + "q = Q(**json.loads('{\"p\": {\"x\": 1}}'))\n", "json.loads gives dictionaries, not P objects"),
    ("py dumps dataclass", PY + "print(json.dumps(P(1)))\n", "json.dumps(asdict(x))"),
    ("py dumps list of dataclass", PY + "print(json.dumps([[P(1)]]))\n", "json.dumps(asdict(x))"),
    ("py field order", PY + 'u: U = {"b": 1.0, "a": 2}\nprint(json.dumps(u))\n', "write the fields in the order of U (a, b)"),
    ("py field order in make", PY + "u = U(b=1.0, a=2)\nprint(json.dumps(u))\n", "write the fields in the order of U (a, b)"),
    ("py int keys", PY + "d: dict[int, int] = json.loads('{\"1\": 1}')\n", "JSON keys are always text"),
    ("py parse_int", PY + "u: U = json.loads('{}', parse_int=float)\n", "cannot have int in it"),
    ("py option", PY + "print(json.dumps([1], sort_keys=True))\n", "the option sort_keys= here"),
    ("py attribute of TypedDict", PY + 'u: U = {"a": 1, "b": 1.0}\nprint(u.a)\n', 'write ["a"], not .a'),
    ("py missing field", PY + 'u: U = {"a": 1}\n', "U needs a value for 'b'"),
    ("py unknown field", PY + 'u: U = {"a": 1, "b": 1.0}\nprint(u["c"])\n', "U has no field 'c'"),
    ("py compare TypedDict", PY + 'u: U = {"a": 1, "b": 1.0}\nprint(u == u)\n', "comparing whole objects"),
    ("py None", PY + "x = None\n", "ulf must know what this can be later"),
    ("py empties first", PY + 'open("x", "w").write(open("x").read())\n', "Python empties the file first"),
    ("py mode", PY + 'f = open("x", "rb")\n', "this file mode"),
    ("py encoding", PY + 'f = open("x", encoding="latin-1")\n', "files are UTF-8 text"),
    ("py with", PY + "with P(1) as f:\n    pass\n", "it works for files"),
    ("js no type", JS + 'const x = JSON.parse("5")\n', "ulf must know the type of this JSON"),
    ("js map", JS + 'const m = new Map<string, int>([["a", 1]])\nconsole.log(JSON.stringify(m))\n', "JavaScript gives {} for a Map"),
    ("js map read", JS + 'const m: Map<string, int> = JSON.parse("{}")\n', "new Map(Object.entries(JSON.parse(text)))"),
    ("js nested map", JS + 'interface M { m: Map<string, int> }\nconst m: M = JSON.parse("{}")\n', "reading a Map as JSON like this"),
    ("js order", JS + "const u: U = { b: 1.0, a: 2 }\nconsole.log(JSON.stringify(u))\n", "write the fields in the order of U"),
    ("js bigint", JS + "console.log(JSON.stringify(5n))\n", "writing bigint as JSON"),
    ("js fs", 'use js\nimport { readdirSync } from "fs"\n', "readdirSync from fs"),
    ("cs field", CS + 'var p = JsonSerializer.Deserialize<P>("{}")!;\nclass P { public int X; }\n', "JSON leaves out 'X' of P"),
    ("cs private", CS + "Console.WriteLine(JsonSerializer.Serialize(new P()));\nclass P { int X { get; set; } }\n", "JSON leaves out 'X' of P"),
    ("cs no set", CS + 'var p = JsonSerializer.Deserialize<P>("{}")!;\nclass P { public int X { get; private set; } }\n', "JSON cannot fill 'X' of P"),
    ("cs options", CS + "Console.WriteLine(JsonSerializer.Serialize(1, new JsonSerializerOptions { PropertyNameCaseInsensitive = true }));\n", "these JSON options"),
    ("c mode", C + '    FILE *f = fopen("x", "r+");\n    return 0;\n}\n', "this file mode"),
    ("rule with a file", 'use python\nimport os\n# ensures: os.path.exists("x")\ndef f() -> None:\n    pass\n', "cannot use this"),

    ("stop: extra fields written", PY + "u: U = json.loads('{\"a\": 1, \"b\": 5.0, \"c\": 0}')\nprint(u[\"a\"])\nprint(json.dumps(u))\n", ":20: stopped: this U came from JSON with extra fields", "1\n"),
    ("stop: other order written", PY + "u: U = json.loads('{\"b\": 5.0, \"a\": 1}')\nprint(u[\"a\"])\nprint(json.dumps([u]))\n", ":20: stopped: this U came from JSON with extra fields", "1\n"),
    ("stop: extra fields in a copy", JS + "const u: U = JSON.parse('{\"a\": 1, \"b\": 5, \"c\": 0}')\nconst v: U = { ...u, a: 2 }\nconsole.log(v.a)\nconsole.log(JSON.stringify(v))\n", ":7: stopped: this U came from JSON with extra fields", "2\n"),
    ("stop: extra fields inside a list", JS + "const u: U[] = JSON.parse('[{\"a\": 1, \"b\": 5}, {\"a\": 1, \"b\": 5, \"c\": 0}]')\nconsole.log(JSON.stringify(u[0]))\nconsole.log(JSON.stringify(u))\n", ":6: stopped: this U came", '{"a":1,"b":5}\n'),
    ("stop: int for float", PY + "u: U = json.loads('{\"a\": 1, \"b\": 5}')\n", "U.b is written without a decimal point"),
    ("stop: null", PY + "u: U = json.loads('{\"a\": null, \"b\": 5.0}')\n", "U.a is null, so its type must be written"),
    ("stop: missing", PY + "u: U = json.loads('{\"a\": 1}')\n", "U needs a value for 'b'"),
    ("stop: unknown field of a dataclass", PY + "p = P(**json.loads('{\"x\": 4}'))\nprint(p.s)\np = P(**json.loads('{\"x\": 4, \"z\": 1}'))\n", ":20: stopped: this JSON does not fit: P has no field 'z'", "d\n"),
    ("stop: half", PY + "u: U = json.loads('{\"a\": 1')\n", "it ends too early"),
    ("stop: broken inside a skipped value", JS + "const u: U = JSON.parse('{\"a\": 1, \"b\": 2, \"c\": [01]}')\n", "this is not correct JSON"),
    ("stop: too big", PY + 'n: int = json.loads("9223372036854775808")\n', "is too big"),
    ("stop: js too big", JS + 'const n: int = JSON.parse("9007199254740993")\n', "too big for JavaScript to hold exactly"),
    ("stop: js minus zero", JS + 'const n: int = JSON.parse("-0")\n', "is minus zero"),
    ("stop: js minus zero as a decimal", JS + 'const n: int = JSON.parse("-0.0")\n', "is minus zero"),
    ("stop: cs minus zero", CS + 'var n = JsonSerializer.Deserialize<byte>("-0");\n', "must be between 0 and 255"),
    ("stop: cs minus zero, 64 bits", CS + 'var n = JsonSerializer.Deserialize<ulong>("-0");\n', "must be a whole number from 0 to"),
    ("stop: byte", CS + 'var n = JsonSerializer.Deserialize<byte>("256");\n', "must be between 0 and 255"),
    ("stop: cs null text", CS + 'var p = JsonSerializer.Deserialize<P>("{}")!;\nclass P { public string X { get; set; } }\n', "P needs a value for 'X'"),
    ("stop: cs required", CS + 'var p = JsonSerializer.Deserialize<P>("{}")!;\nclass P { public required int X { get; set; } }\n', "P needs a value for 'X'"),
    ("stop: cs infinity", CS + "double z = 0;\nConsole.WriteLine(JsonSerializer.Serialize(1 / z));\n", "JSON has no way to write this number"),
    ("stop: no file", PY + 'print(open("nothing.txt").read())\n', ":18: stopped: cannot read 'nothing.txt': there is no such file"),
    ("stop: folder", PY + 'f = open(".")\n', "cannot read '.': it is a folder"),
    ("stop: no folder", PY + 'f = open("no/x.txt", "w")\n', "cannot write 'no/x.txt'"),
    ("stop: closed", PY + 'f = open("t", "w")\nf.close()\nf.write("x")\n', "this file is already closed"),
    ("stop: closed by with", PY + 'with open("t", "w") as f:\n    f.write("x")\nf.write("y")\n', "this file is already closed"),
    ("stop: still open", PY + 'f = open("t", "w")\nf.write("a")\nprint(open("t").read())\n', "'t' is still open in this program"),
    ("stop: still open under another name", PY + 'f = open("t", "w")\nf.write("a")\nprint(open("./t").read())\n', "is still open in this program"),
    ("stop: writing over an open file", PY + 'open("t", "w").write("a")\nf = open("t")\ng = open("t", "a")\n', "'t' is still open in this program"),
    ("stop: read from a written file", PY + 'f = open("t", "w")\nprint(f.read())\n', "open for writing, not for reading"),
    ("stop: remove", PY + 'os.remove("nothing")\n', "cannot remove 'nothing'"),
    ("stop: remove a folder", PY + 'os.remove(".")\n', "cannot remove '.': it is a folder"),
    ("stop: not text", C + '    FILE *f = fopen("t", "w");\n    fputc(255, f);\n    fclose(f);\n    return 0;\n}\nuse python\nprint(open("t").read())\n', "this file is not UTF-8 text"),
    ("stop: NULL file", C + '    FILE *f = fopen("nothing", "r");\n    return fgetc(f);\n}\n', ":5: stopped: this file could not be opened (fopen gave NULL)"),
]
HEAD = PY + "from typing import TextIO\n"
# (name, code, is it true?). True ones must be proved, false ones must never be.
CLAIMS = [
    ("a value from JSON", "# ensures: result >= 0\ndef f(s: str) -> int:\n    n: int = json.loads(s)\n    return n\n", False),
    ("a checked value from JSON", "# ensures: result >= 0\ndef f(s: str) -> int:\n    n: int = json.loads(s)\n    if n < 0:\n        return 0\n    return n\n", None),
    ("reading twice", "# ensures: result\ndef f(p: str) -> bool:\n    return open(p).read() == open(p).read()\n", False),
    ("reading JSON cannot stop", "def f(s: str) -> None:\n    n: int = json.loads(s)\n", False),
    ("opening cannot stop", "def f(p: str) -> None:\n    if os.path.exists(p):\n        g = open(p)\n", False),
    ("writing cannot stop", "def f(g: TextIO) -> None:\n    g.write(\"x\")\n", False),
    ("a position in a list from JSON", "def f(s: str) -> int:\n    u: L = json.loads(s)\n    return u[\"xs\"][0]\n", False),
    ("a key from JSON", "def f(s: str) -> int:\n    u: L = json.loads(s)\n    return u[\"d\"][\"a\"]\n", False),
    ("a sum from JSON", "def f(s: str) -> int:\n    u: U = json.loads(s)\n    return u[\"a\"] + 1\n", False),
    ("still the same after writing", "# ensures: result == 5\ndef f(p: str) -> int:\n    n = 5\n    open(p, \"w\").write(\"6\")\n    return n\n", None),
    ("the file did not change", "# ensures: result\ndef f(p: str) -> bool:\n    a = os.path.exists(p)\n    return a == os.path.exists(p)\n", False),
    ("a line is not empty", "# ensures: result > 0\ndef f(g: TextIO) -> int:\n    return len(g.readline())\n", False),
    ("a field of a TypedDict", "# ensures: result == 4\ndef f(u: U) -> int:\n    u[\"a\"] = 4\n    return u[\"a\"]\n", True),
    ("the other field", "# requires: u[\"a\"] == 1\n# ensures: result == 1\ndef f(u: U) -> int:\n    u[\"b\"] = 4.0\n    return u[\"a\"]\n", True),
    ("a changed field", "# requires: u[\"a\"] == 1\n# ensures: result == 1\ndef f(u: U) -> int:\n    u[\"a\"] = 4\n    return u[\"a\"]\n", False),
    ("a field changed in a loop", "# ensures: u[\"a\"] == old(u[\"a\"])\ndef f(u: U) -> None:\n    for i in range(3):\n        u[\"a\"] = i\n", False),
]


def run(d, *args):
    r = subprocess.run([sys.executable, ULF, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=d)
    return r.returncode, r.stdout, r.stderr


def case(c):
    name, src, want, before = (*c, "")[:4]
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(src)
        problem = fallback_cases.compare("io", name, src, d)
        if problem:
            return name, False, problem
        code, out, err = run(d, "run", *fallback_cases.native(src, not name.startswith("stop")), "a.ulf")
        return name, code != 0 and want in out + err and (not name.startswith("stop") or out == before), out + err


def claim(c):
    """True: everything is proved. None: the rule is proved, but the function can stop, and ulf must say so. False: not proved."""
    name, src, true = c
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(HEAD + src)
        out = run(d, "check", "--json", "--no-cache", "a.ulf")[1]
        try:
            info = json.loads(out)
            mine = [p["message"] for p in info["problems"] if p["function"] == "f"]
            outside = [m for m in mine if "a file can be missing" in m or "JSON may not fit" in m]
            ok = not mine if true else bool(mine) if true is False else len(mine) == len(outside) > 0
            return ("true: " if true else "may stop: " if true is None else "false: ") + name, info["proofs_ran"] and any(f["name"] == "f" for f in info["functions"]) and ok, out
        except (ValueError, KeyError):
            return name, False, out


if __name__ == "__main__":
    with ThreadPoolExecutor(6) as ex:
        a, b = ex.map(case, CASES), ex.map(claim, CLAIMS)
        res = list(a) + list(b)
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} file and JSON checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
