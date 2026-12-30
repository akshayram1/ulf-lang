"""Features that meet: rules on types, tests, assert, arguments, early exit, and several requests at the same time."""
import http.server, os, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor

ULF = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "ulf")
MONTH = "use python\nimport sys\n# always: value >= 1 and value <= 12\nMonth = int\n"
LOAD = ("use js\nimport assert from 'node:assert'\n// always: value >= 1 && value <= 12\ntype Month = int\n"
        "async function load(n: Month): Promise<Month> {\n  assert(n !== 7, 'not seven')\n  const r = await fetch(`URL/${n}`)\n  return (await r.text()).length\n}\n")

LOCK = "use python\nfrom dataclasses import dataclass\n# always: a < 3\n@dataclass\nclass S:\n    a: int\ndef start() -> S:\n    return S(0)\n%sdef step(a: S) -> S:\n    return S(%s)\n"
NAMED = MONTH + "import json\nfrom typing import TypedDict\nU = TypedDict('U', {'a-b': Month})\n"
WINDOW = "use python\nfrom dataclasses import dataclass\nimport ulf_ui as ui\n@dataclass\nclass S:\n    n: int = 0\n%sdef draw(s: S, v: ui.View) -> None:\n    v.label('hi')\nui.run('T', 200, 100, S(), draw)\n"

# (name, source, command, exit code, texts that must be in what it prints, texts that must not)
CASES = [
    ("test follows the rule of a type", MONTH + "def test_a(m: Month):\n    assert m > 0 and m < 13\n", ["test"], 0, ["ok       test_a", "12 inputs"], []),
    ("test finds a result that breaks it", MONTH + "def up(m: Month) -> Month:\n    return m + 1\ndef test_b(m: Month):\n    assert up(m) > 1\n", ["test"], 1, ["FAIL     test_b  m = 12", "'always' rule"], []),
    ("test with text of a ruled type", "use python\n# always: len(value) > 0\nName = str\ndef test_n(n: Name):\n    assert n != ''\n", ["test"], 0, ["ok       test_n"], []),
    ("test and requires together", MONTH + "# requires: m > 5\ndef test_c(m: Month):\n    assert m > 5 and m < 13\n", ["test"], 0, ["7 inputs"], []),
    ("no inputs for lists of a ruled type", MONTH + "def test_d(ms: list[Month]):\n    assert len(ms) >= 0\n", ["test"], 1, ["not run  test_d"], []),
    ("a test that ends the program", MONTH + "def test_e():\n    sys.exit(0)\n", ["test"], 1, ["FAIL     test_e", "ended inside this test"], []),
    ("test does not take arguments", MONTH + "def test_f():\n    assert True\n", ["test", "FILE", "x"], 2, ["unrecognized arguments: x"], ["behind --"]),
    ("an argument that fits", MONTH + "m: Month = int(sys.argv[1])\nprint(m)", ["run", "FILE", "12"], 0, ["12"], []),
    ("an argument that does not fit", MONTH + "m: Month = int(sys.argv[1])\nprint('BAD', m)", ["run", "FILE", "13"], 101, ["'always' rule"], ["BAD"]),
    ("together, all fit", LOAD + "const xs: Month[] = await Promise.all([load(1), load(12)])\nfor (const x of xs) console.log(x)", ["run"], 0, ["2\n3"], []),
    ("together, one does not fit", LOAD + "const ns: int[] = [3, 13]\nconst xs = await Promise.all(ns.map(load))\nconsole.log('BAD', xs.length)", ["run"], 101, ["'always' rule"], ["BAD"]),
    ("together, an answer does not fit", LOAD + "// always: value === 1\ntype One = int\nconst xs: One[] = await Promise.all([load(1), load(2)])\nconsole.log('BAD', xs.length)", ["run"], 101, ["'always' rule"], ["BAD"]),
    ("together, an assert fails", LOAD + "const xs = await Promise.all([load(1), load(7)])\nconsole.log('BAD', xs.length)", ["run"], 101, ["not seven"], ["BAD"]),
    ("an assert proves nothing false behind an exit", MONTH + "# ensures: result == 5\ndef f(m: Month) -> int:\n    assert m != 3\n    if m > 11:\n        sys.exit(0)\n    return m\n", ["check"], 1, ["does not always hold", "this assert can fail"], ["proved: f:"]),
    ("a rule of a type proves an assert", MONTH + "def f(m: Month) -> int:\n    assert m < 13\n    return m\n", ["check"], 0, ["proved: f"], ["can fail"]),
    ("test and touches together", "use python\n# touches: nothing\ndef f(x: int) -> int:\n    print(x)\n    return x\ndef test_f():\n    assert f(1) == 1\n", ["test"], 1, ["'f' prints, but its rule on line 2 allows: nothing"], ["ok       test_f"]),
    ("model and touches together", LOCK % ("# touches: nothing\n", "a.a + 1"), ["model"], 1, ["breaks the 'always' rule of S (line 3), after 3 steps"], []),
    ("model does not run a step that prints", LOCK % ("", "a.a + show(a.a)") + "def show(x: int) -> int:\n    print('BAD')\n    return 1\n", ["model"], 3, ["NOT FINISHED"], ["every reachable state"]),
    ("names in JSON and the rule of a type", NAMED + "u: U = json.loads('{\"a-b\": 13}')\nprint('BAD', u['a-b'])\n", ["run"], 101, ["'always' rule"], ["BAD"]),
    ("names in JSON in a test", NAMED + "def test_u(m: Month):\n    u: U = {'a-b': m}\n    assert json.dumps(u) != '{\"a-b\": 12}'\n", ["test"], 1, ["FAIL     test_u  m = 12"], []),
    ("a window is something a function touches", WINDOW % "# touches: nothing\n", ["check"], 1, ["uses the window, but its rule"], []),
    ("a window with the right rule", WINDOW % "# touches: window, parameters\n", ["check"], 0, ["touches: draw: window"], []),
    ("model does not run a window", WINDOW % "", ["model"], 1, ["no state machine"], []),
    ("model finds the bug behind a rule of a type", MONTH + "from dataclasses import dataclass\n@dataclass\nclass S:\n    m: Month\ndef start() -> S:\n    return S(10)\ndef step(s: S) -> S:\n    return S(s.m + 1)\n", ["model"], 1, ["after 3 steps"], ["every reachable state"]),
    ("compare takes arguments", "use python\nimport sys\nprint(sys.argv[1:][0])", ["compare", "FILE", "x"], 0, ["same output"], []),
]


class Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = ("x" + self.path[1:]).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def one(c):
    name, src, cmd, code, there, gone = c
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        with open(p, "w") as f:
            f.write(src.replace("URL", URL) + "\n")
        r = subprocess.run([sys.executable, ULF] + ([p if x == "FILE" else x for x in cmd] if "FILE" in cmd else cmd + [p]), capture_output=True, text=True, timeout=100)
    said = r.stdout + r.stderr
    ok = r.returncode == code and all(t in said for t in there) and not any(t in r.stdout or t in r.stderr.split("blood trap")[0] and t != "BAD" for t in gone)
    return name, ok, f"exit {r.returncode}, expected {code}\n{said}"


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    URL = f"http://127.0.0.1:{server.server_port}"
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(one, CASES))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("" if ok else "\n" + text))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} mixed checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
