"""Errors and empty values: programs that must do the same as the real language, what must be refused, what must still stop,
and attempts to fool the prover. python3 tests/error_tests.py [part of a name]"""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = """use python
import json
from dataclasses import dataclass
from typing import Optional
class Bad(Exception):
    pass
class Worse(Bad):
    pass
@dataclass
class P:
    x: int
    s: str | None = None
@dataclass
class Q:
    p: P | None
    xs: list[int]
def low(n: int) -> int:
    if n < 0:
        raise Worse(f"low {n}")
    return n
"""
JS = """use js
import { readFileSync, writeFileSync, unlinkSync } from "node:fs"
class Bad extends Error { constructor(m: string) { super(m); this.name = "Bad" } }
interface P { x: int; s: string | null; t?: int }
function low(n: int): int { if (n < 0) { throw new Bad(`low ${n}`) } return n }
"""
CS = """use csharp
using System;
using System.IO;
using System.Collections.Generic;
using System.Text.Json;
using System.Globalization;
"""
CS_END = """
static int Low(int n) { if (n < 0) { throw new Bad($"low {n}"); } return n; }
class Bad : Exception { public Bad(string m) : base(m) { } }
class P { public int X { get; set; } public string? S { get; set; } public int? N { get; set; } }
"""
# These print the same as the real language.
SAME = [
    ("py code that never runs", PY + "def f(n: int) -> int:\n    try:\n        return n + 1\n    except Bad:\n        print('b')\n    a = low(n)\n    if a < low(4) or n > 2:\n        a = low(5)\n    return a\ndef g(n: int) -> int:\n    try:\n        return n\n    except Bad:\n        print('b')\n    return low(n)\nprint(f(1), g(-1))\n"),
    ("py return before finally", PY + "def f(x: int) -> int:\n    try:\n        return x\n    finally:\n        x = 5\n        print('fin', x)\nprint(f(1))\n"),
    ("py error in else", PY + "def f() -> None:\n    try:\n        print('a')\n    except Bad:\n        print('no')\n    else:\n        low(-1)\n    finally:\n        print('f')\ntry:\n    f()\nexcept Bad as e:\n    print(e)\n"),
    ("py else after a body that can fail", PY + "for n in [1, -1]:\n    try:\n        low(n)\n    except Bad:\n        print('bad')\n    else:\n        print('else')\n"),
    ("py changed list before the error", PY + "def f(xs: list[int], n: int) -> None:\n    xs.append(n)\n    low(-n)\n    xs.append(n)\nys = [0]\ntry:\n    f(ys, 3)\nexcept Bad:\n    print(ys[1], len(ys))\nprint(len(ys))\n"),
    ("py error in the middle of a sum", PY + "def say(n: int) -> int:\n    print('say', n)\n    return n\ntry:\n    print(say(1) + low(-2) + say(3))\nexcept Bad as e:\n    print(e)\n"),
    ("py error behind and", PY + "for n in [1, -1]:\n    try:\n        print(n > 0 and low(-n) > 0)\n    except Bad as e:\n        print(e)\n"),
    ("py error in a while test", PY + "k = 3\ntry:\n    while low(k) >= 0:\n        k -= 1\nexcept Bad as e:\n    print(k, e)\n"),
    ("py error in an item", PY + "try:\n    xs = [low(1), low(-1)]\n    print(len(xs))\nexcept Bad:\n    print('x')\n"),
    ("py error in a finally loop", PY + "for i in range(4):\n    try:\n        try:\n            low(1 - i)\n            print('fine', i)\n        finally:\n            print('fin', i)\n    except Worse:\n        print('worse', i)\n        break\nprint('end')\n"),
    ("py raise in a handler", PY + "try:\n    try:\n        low(-1)\n    except Worse:\n        raise ValueError('new')\n    finally:\n        print('f')\nexcept Bad:\n    print('wrong')\nexcept ValueError as e:\n    print('right', e)\n"),
    ("py raise again", PY + "def f() -> int:\n    try:\n        return low(-7)\n    except Bad:\n        print('seen')\n        raise\ntry:\n    print(f())\nexcept Exception as e:\n    print(type(e).__name__, e)\n"),
    ("py deep", PY + "def f(n: int) -> int:\n    if n == 0:\n        return low(-9)\n    return f(n - 1) + 1\ntry:\n    print(f(50))\nexcept Bad as e:\n    print(e)\n"),
    ("py file with bad text", PY + "import os\nf = open('b.txt', 'w')\nf.write('x')\nf.close()\ntry:\n    with open('b.txt') as g:\n        for line in g:\n            print(line, int(line))\nexcept ValueError as e:\n    print(e)\nos.remove('b.txt')\ntry:\n    os.remove('b.txt')\nexcept OSError as e:\n    print(e)\n"),
    ("py written before the error", PY + "import os\ntry:\n    with open('c.txt', 'w') as f:\n        f.write('one')\n        low(-1)\n        f.write('two')\nexcept Bad:\n    print(open('c.txt').read())\nos.remove('c.txt')\n"),
    ("py uncaught", PY + "print('before')\nlow(-1)\nprint('after')\n"),
    ("py names of a caught error", PY + "e = 5\ndef f() -> None:\n    try:\n        low(-1)\n    except Bad as err:\n        print(err)\n    try:\n        low(-2)\n    except Bad as err:\n        print(err)\nf()\nprint(e)\n"),
    ("py empty values in a list", PY + "xs: list[int | None] = [1, None, 3]\nxs.append(None)\nt = 0\nfor x in xs:\n    if x is None:\n        print('gap')\n        continue\n    t += x\nprint(t, len(xs))\n"),
    ("py empty fields", PY + "q = Q(None, [1])\nprint(q.p is None)\nq.p = P(4, 'hi')\nif q.p is not None:\n    print(q.p.x, q.p.s)\n    q.p.x += 1\n    q.p.s = None\n    print(q.p.x, q.p.s)\nr = Q(P(7), [1])\nr.p = None\nprint(q.p is None, r.p is None)\n"),
    ("py zero is not empty", PY + "def f(n: Optional[int]) -> str:\n    if n:\n        return 'yes'\n    if n is None:\n        return 'none'\n    return 'zero'\nprint(f(1), f(0), f(None))\ndef g(s: Optional[str]) -> int:\n    return len(s) if s else -1\nprint(g('ab'), g(''), g(None))\n"),
    ("py a part gets a name of its own", PY + "def f(q: Q) -> int:\n    if q.p is not None:\n        r = q.p\n        q.p = None\n        return r.x\n    return 0\nq = Q(P(4), [1])\nprint(f(q), q.p is None, f(q))\n"),
    ("py choices", PY + "def f(n: int) -> int | None:\n    return n if n > 2 else None\na = f(3)\nb = f(1)\nprint(a, b, a == 3, b == 3, a != b, b is None or b > 1, a is not None and a > 1)\n"),
    ("py empty in JSON", PY + "print(json.dumps({'a': None, 'b': [None, 1]}))\nxs: list[int | None] = json.loads('[1, null]')\nprint(json.dumps(xs))\nfor x in xs:\n    print(x)\n"),
    ("py an empty argument gets a value", PY + "def f(a: int, b: int | None) -> int:\n    if b is None:\n        b = a\n    return a + b\nprint(f(1, None), f(1, 5))\n"),
    ("js error in finally order", JS + "function f(n: int): int {\n  try { return low(n) } catch { return 100 } finally { console.log('fin') }\n}\nconsole.log(f(1), f(-1))\n"),
    ("js throw again", JS + "try {\n  try { low(-1) } catch (e) { if (e instanceof RangeError) { console.log('no') } else { throw e } }\n} catch (e) { console.log(String(e)) }\n"),
    ("js continue in try", JS + "for (let i = 0; i < 4; i++) {\n  try { if (i === 1) continue; if (i === 3) break; low(i - 2); console.log('ok', i) } catch { console.log('c', i) } finally { console.log('f', i) }\n}\n"),
    ("js files", JS + "writeFileSync('d.txt', 'x')\nunlinkSync('d.txt')\ntry { unlinkSync('d.txt') } catch (e) { console.log((e as Error).message) }\ntry { writeFileSync('no/x', 'x') } catch (e) { console.log((e as Error).message) }\n"),
    ("js empty values", JS + "const ps: P[] = [{ x: 1, s: null }, { x: 2, s: 'b', t: 0 }]\nfor (const p of ps) { console.log(p.s ?? '-', p.t ?? -1, p.t === undefined, p.s === null, JSON.stringify(p)) }\nlet a: (int | null)[] = [1, null]\nfor (const v of a) { console.log(v, v === null ? 0 : v + 1) }\n"),
    ("js uncaught", JS + "console.log('a')\nlow(-1)\nconsole.log('b')\n"),
    ("cs order of handlers", CS + "foreach (var n in new int[] { -1, 0, 1 }) {\n  try { Low(n); if (n == 0) throw new IOException(\"io\"); Console.WriteLine(\"fine\"); }\n  catch (IOException e) { Console.WriteLine(\"io \" + e.Message); }\n  catch (Exception e) { Console.WriteLine(e.GetType().Name + \" \" + (e is Bad)); }\n  finally { Console.WriteLine(\"f\"); }\n}\n" + CS_END),
    ("cs throw again", CS + "try { F(); } catch (Bad e) { Console.WriteLine(e.Message); }\nstatic void F() { try { Low(-3); } catch (Exception) { Console.WriteLine(\"seen\"); throw; } }\n" + CS_END),
    ("cs throw again in a loop", CS + "try { try { Low(-3); } catch (Exception) { for (int i = 0; i < 3; i++) { Console.WriteLine(i); if (i == 1) throw; } } } catch (Bad e) { Console.WriteLine(e.Message); }\n" + CS_END),
    ("cs numbers", CS + "foreach (var t in new string[] { \"255\", \"256\", \"-1\", \"q\" }) {\n  try { Console.WriteLine(byte.Parse(t)); } catch (Exception e) { Console.WriteLine(e.Message); }\n  try { Console.WriteLine(long.Parse(t)); } catch (Exception e) { Console.WriteLine(e.Message); }\n  try { Console.WriteLine(double.Parse(t, CultureInfo.InvariantCulture)); } catch (Exception e) { Console.WriteLine(e.Message); }\n}\n" + CS_END),
    ("cs empty values", CS + "P p = new P { X = 1 };\nConsole.WriteLine($\"{p.S}|{p.N}|{p.N ?? 7}\");\np.N = 3; p.S = \"s\";\nif (p.N != null) { int k = p.N.Value + 1; Console.WriteLine(k); }\nConsole.WriteLine(JsonSerializer.Serialize(p));\nint?[] a = { 1, null };\nforeach (var v in a) { Console.WriteLine(v == null ? \"gap\" : \"v\" + v); }\n" + CS_END),
]
# (name, program, text in the message, text that must be printed before it). None of these may finish.
CASES = [
    ("not checked", PY + "def f(p: P) -> int:\n    return len(p.s)\n", "this value can be empty"),
    ("checked, then changed", PY + "def f(s: str | None, t: str | None) -> int:\n    if s is not None:\n        s = t\n        return len(s)\n    return 0\n", "this value can be empty"),
    ("checked before a loop that changes it", PY + "def f(s: str | None) -> int:\n    n = 0\n    if s is not None:\n        for i in range(3):\n            n += len(s)\n            s = None\n    return n\n", "this value can be empty"),
    ("changed by a call", PY + "def g(p: P) -> None:\n    p.s = None\ndef f(p: P) -> int:\n    if p.s is not None:\n        g(p)\n        return len(p.s)\n    return 0\n", "this value can be empty"),
    ("changed through another name", PY + "def f(q: Q) -> int:\n    if q.p is not None:\n        q.p = None\n        return q.p.x\n    return 0\n", "this value can be empty"),
    ("checked with or", PY + "def f(s: str | None, n: int) -> int:\n    if s is not None or n > 0:\n        return len(s)\n    return 0\n", "this value can be empty"),
    ("checked in the body of a try", PY + "def f(s: str | None, n: int) -> int:\n    s = 'a'\n    try:\n        s = None\n        low(n)\n        s = 'b'\n    except Bad:\n        return len(s)\n    return 0\n", "this value can be empty"),
    ("return forgets the empty one", PY + "def f(s: str | None) -> str:\n    return s\n", "this value can be empty"),
    ("None for a number", PY + "def f() -> int:\n    return None\n", "None does not fit here"),
    ("None in an argument", PY + "print(low(None))\n", "None does not fit here"),
    ("only set in the try", PY + "try:\n    x = low(3)\nexcept Bad:\n    print('b')\nprint(x)\n", "x"),
    ("only set in the try, read in the handler", PY + "def f(n: int) -> int:\n    try:\n        x = low(n)\n        low(-x)\n    except Bad:\n        return x\n    return 0\n", "x"),
    ("KeyError", PY + "d = {'a': 1}\ntry:\n    print(d['b'])\nexcept KeyError:\n    print('no')\n", "KeyError: ulf stops the program there"),
    ("return in finally", PY + "def f() -> int:\n    try:\n        return 1\n    finally:\n        return 2\n", "inside 'finally'"),
    ("an error as a value", PY + "def f(e: Bad) -> None:\n    pass\n", "an error as a value"),
    ("an error in a variable", PY + "try:\n    low(-1)\nexcept Bad as e:\n    x = e\n", "error"),
    ("an error after its handler", PY + "try:\n    low(-1)\nexcept Bad as e:\n    print(e)\nprint(e)\n", "e"),
    ("raise a text", PY + "raise 'x'\n", ""),
    ("fields in an error", PY.replace("class Bad(Exception):\n    pass", "class Bad(Exception):\n    code: int = 1") + "low(1)\n", "in an error class"),
    ("js null for undefined", JS + "const p: P = { x: 1, s: null }\nif (p.s === undefined) { console.log('x') }\n", "compare it with null"),
    ("js not checked", JS + "function f(p: P): int { return p.t + 1 }\n", "this value can be empty"),
    ("js falsy", JS + "const p: P = { x: 1, s: null }\nconsole.log(p.s || 'x')\n", "use ??"),
    ("js throw a text", JS + "throw 'x'\n", "throwing something that is not an error"),
    ("cs not checked", CS + "int? n = null;\nint k = n + 1;\n" + CS_END, "this value can be empty"),
    ("cs null text", CS + "string s = null;\nConsole.WriteLine(s);\n" + CS_END, "null does not fit here"),
    ("cs when", CS + "try { Low(1); } catch (Bad e) when (e.Message == \"x\") { }\n" + CS_END, "catch ... when"),
    ("stop: list position", PY + "xs = [1]\ntry:\n    print('a')\n    print(xs[4])\nexcept Exception:\n    print('caught')\n", "stopped", "a\n"),
    ("stop: overflow", PY + "n = 9223372036854775807\ntry:\n    low(1)\n    n += 1\nexcept Exception:\n    print('caught')\n", "stopped", ""),
    ("stop: JSON of another shape", PY + "try:\n    x: int = json.loads('\"a\"')\n    print(x)\nexcept Exception:\n    print('caught')\n", "this JSON does not fit", ""),
    ("changed behind and", PY + "def g(p: P) -> bool:\n    p.s = None\n    return True\ndef f(p: P) -> int:\n    if p.s is not None and g(p):\n        return len(p.s)\n    return 0\n", "this value can be empty"),
    ("changed between two checks", PY + "def g(p: P) -> bool:\n    p.s = None\n    return True\ndef f(p: P) -> bool:\n    return p.s is not None and g(p) and len(p.s) > 1\n", "this value can be empty"),
    ("changed by the new value", PY + "def g(q: Q) -> int:\n    q.p = None\n    return 1\ndef f(q: Q) -> None:\n    if q.p is not None:\n        q.p.x = g(q)\n", "this value can be empty"),
    ("changed through a second name", PY + "def f(q: Q) -> int:\n    if q.p is not None:\n        r = q\n        r.p = None\n        return q.p.x\n    return 0\n", ""),
    ("the list behind a loop variable", PY + "def f(ps: list[P]) -> int:\n    for p in ps:\n        if p.s is not None:\n            ps[0].s = None\n            return len(p.s)\n    return 0\n", ""),
    ("checked in one item, used in another", PY + "def f(ps: list[P], i: int) -> int:\n    if ps[i].s is not None:\n        return len(ps[i + 1].s)\n    return 0\n", "this value can be empty"),
    ("checked in the wrong branch", PY + "def f(s: str | None) -> int:\n    if s is None:\n        return len(s)\n    return 0\n", "this value can be empty"),
    ("not checked after a loop with break", PY + "def f(s: str | None) -> int:\n    while s is None:\n        break\n    return len(s)\n", "this value can be empty"),
    ("changed at the end of a round", PY + "def f(s: str | None) -> int:\n    n = 0\n    while s is not None and n < 5:\n        n += len(s)\n        s = None\n        n += len(s)\n    return n\n", "this value can be empty"),
    ("stop: uncaught says what", PY + "print('a')\nlow(-1)\n", ":19: stopped: Worse: low -1", "a\n"),
    ("stop: wrong handler", PY + "try:\n    low(-1)\nexcept ValueError:\n    print('caught')\n", "stopped: Worse: low -1", ""),
    ("stop: js empty", JS + "function f(p: P): int { return p.t! + 1 }\nconsole.log(f({ x: 1, s: null }))\n", "stopped: this value is empty", ""),
    ("stop: cs empty", CS + "int? n = null;\ntry { Console.WriteLine(n.Value); } catch (Exception) { Console.WriteLine(\"caught\"); }\n" + CS_END, "stopped", ""),
    ("stop: js file that is not text", JS + "try { console.log(readFileSync('/bin/ls', 'utf8').length) } catch { console.log('caught') }\n", "not UTF-8", ""),
]
# (name, code, is it true?). True ones must be proved, false ones must never be.
CLAIMS = [
    ("what the body learned", "def f(n: int, y: int) -> int:\n    try:\n        low(n)\n        return 10 // y\n    except Bad:\n        return 10 // y\n", 2),
    ("checked only in the body", "def f(n: int, y: int) -> int:\n    try:\n        low(n)\n        if y == 0:\n            return 0\n        return 10 // y\n    except Bad:\n        return 10 // y\n", 1),
    ("checked before the try", "def f(n: int, y: int) -> int:\n    if y == 0:\n        return 0\n    try:\n        low(n)\n        return 7 % y\n    except Bad:\n        return 9 % y\n", True),
    ("the value before the try", "# ensures: result == 0\ndef f(n: int) -> int:\n    k = 0\n    try:\n        k = 1\n        low(n)\n    except Bad:\n        return k\n    return 0\n", False),
    ("a list changed by the call that failed", "def g(xs: list[int], n: int) -> None:\n    xs.append(n)\n    low(n)\n# ensures: result == 0\ndef f(n: int) -> int:\n    xs: list[int] = []\n    try:\n        g(xs, n)\n    except Bad:\n        return len(xs)\n    return 0\n", False),
    ("a result only without an error", "# ensures: result > 0\ndef f(n: int) -> int:\n    if n <= 0:\n        raise ValueError('n')\n    return n\n", True),
    ("the handler never runs", "# ensures: result == 1\ndef f(n: int) -> int:\n    try:\n        return 1\n    except ValueError:\n        return 2\n", True),
    ("the handler can run", "# ensures: result == 1\ndef f(n: int) -> int:\n    try:\n        low(n)\n        return 1\n    except Bad:\n        return 2\n", False),
    ("another kind", "# ensures: result == 1\ndef f(n: int) -> int:\n    try:\n        if n > 5:\n            raise ValueError('v')\n        return 1\n    except Bad:\n        return 2\n", True),
    ("after try and else", "# ensures: result == 3\ndef f(n: int) -> int:\n    r = 0\n    try:\n        low(n)\n    except Bad:\n        r = 3\n    else:\n        r = 3\n    return r\n", True),
    ("else and handler mixed up", "# ensures: result == 3\ndef f(n: int) -> int:\n    r = 0\n    try:\n        low(n)\n    except Bad:\n        r = 3\n    else:\n        r = 4\n    return r\n", False),
    ("a loop left by an error", "# ensures: result == n\ndef f(n: int) -> int:\n    k = 0\n    try:\n        while k < n:\n            low(5 - k)\n            k += 1\n    except Bad:\n        return k\n    return n\n", False),
    ("a loop inside a try", "# requires: n >= 0\n# ensures: result == n\ndef f(n: int) -> int:\n    k = 0\n    try:\n        while k < n:\n            k += 1\n        low(k)\n    except Bad:\n        return n\n    return k\n", True),
    ("a try inside a loop", "# requires: n >= 0 and n < 1000\n# ensures: result == n\ndef f(n: int) -> int:\n    k = 0\n    for i in range(n):\n        try:\n            low(i - 5)\n            k += 1\n        except Bad:\n            print('x')\n    return k\n", False),
    ("finally runs", "# ensures: result == 9\ndef f(n: int) -> int:\n    r = 0\n    try:\n        low(n)\n    except Bad:\n        r = 1\n    finally:\n        r = 9\n    return r\n", True),
    ("the finally of a return", "# ensures: result == 9\ndef f(n: int) -> int:\n    r = 1\n    try:\n        return r\n    finally:\n        r = 9\n", False),
    ("an empty value", "# ensures: result > 0\ndef f(n: int | None) -> int:\n    if n is None:\n        return 1\n    return n\n", False),
    ("a checked empty value", "# ensures: result >= 0\ndef f(n: int | None) -> int:\n    if n is None or n < 0:\n        return 0\n    return n\n", True),
    ("the result can be empty", "def g(n: int) -> int | None:\n    return n if n > 2 else None\n# ensures: result == 1\ndef f(n: int) -> int:\n    if g(n) is None:\n        return 0\n    return 1\n", None),
    ("an empty field", "# ensures: result == 5\ndef f(p: P | None) -> int:\n    if p is None:\n        return 5\n    return p.x\n", False),
    ("a field set to a value", "# ensures: result == 5\ndef f(q: Q) -> int:\n    q.p = P(5)\n    return q.p.x\n", True),
    ("a field of a field", "# ensures: result == 5\ndef f(q: Q) -> int:\n    q.p = P(5)\n    q.p.x = 6\n    return q.p.x\n", False),
    ("int() can still stop", "def f(s: str) -> int:\n    try:\n        return int(s)\n    except ValueError:\n        return 0\n", False),
]

MIXED = """use js
class Oops extends Error {}
function half(n: int): int {
  if (n % 2 !== 0) throw new Oops("odd")
  return Math.floor(n / 2)
}
function find(n: int): int | null { return n > 2 ? n : null }

use c
int twice(int n) { return n * 2; }

use python
def f(n: int) -> int:
    try:
        return half(n) + twice(n)
    except Exception as e:
        print("caught", e)
        return -1
print(f(4), f(3))
x = find(5)
print(x is None)
"""
ERRS = """use python
import json
from dataclasses import dataclass
class ConfigError(Exception):
    pass
@dataclass
class Config:
    host: str
    port: int
    note: str | None = None
def load(path: str) -> Config:
    try:
        with open(path) as f:
            return Config(**json.loads(f.read()))
    except FileNotFoundError:
        raise ConfigError(f"no file {path}")
    except json.JSONDecodeError:
        raise ConfigError("broken")
"""
MAIN = """use python
from errs import load, ConfigError
for p in ["good.json", "bad.json", "none.json"]:
    try:
        c = load(p)
        print(c.host, c.port, c.note)
    except ConfigError as e:
        print("config:", e)
"""
LIB = """use python
def safe(n: int) -> int:
    try:
        if n < 0:
            raise ValueError("neg")
        return n
    except ValueError:
        return 0
def bad(n: int) -> int:
    if n < 0:
        raise ValueError("neg")
    return n
"""


def together(_):
    """An error that goes from JavaScript to Python, one from another file, and a library function that keeps its errors inside."""
    with tempfile.TemporaryDirectory() as d:
        for name, text in (("mix.ulf", MIXED), ("errs.ulf", ERRS), ("main.ulf", MAIN), ("lib.ulf", LIB), ("good.json", '{"host": "h", "port": 80}'), ("bad.json", '{"host": ')):
            with open(os.path.join(d, name), "w") as f:
                f.write(text)
        a, b = run(d, "run", "mix.ulf"), run(d, "run", "main.ulf")
        run(d, "build", "--lib", "lib.ulf", "-o", "mylib")
        c = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'mylib'); import mylib; print(mylib.safe(-4), mylib.safe(5), hasattr(mylib, 'bad'))"], capture_output=True, text=True, cwd=d)
    ok = a[:2] == (0, "caught odd\n10 -1\nFalse\n") and b[:2] == (0, "h 80 None\nconfig: broken\nconfig: no file none.json\n") and c.stdout == "0 5 False\n"
    return "languages, files and libraries together", ok, f"{a}\n{b}\n{c}"


def run(d, *args):
    r = subprocess.run([sys.executable, ULF, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, cwd=d)
    return r.returncode, r.stdout, r.stderr


def with_file(src, *args):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(src)
        return run(d, *args, "a.ulf")


def same(c):
    """Uncaught errors end with another number than in the real language, so there only the output is compared."""
    code, out, err = with_file(c[1], "compare")
    ok = code == 0 or "uncaught" in c[0] and "DIFFERENT" in out and "output line" not in out and "ulf 0)" not in out
    return "same: " + c[0], ok, out + err


def case(c):
    name, src, want, before = (*c, "")[:4]
    problem = fallback_cases.compare("error", name, src)
    if problem:
        return name, False, problem
    code, out, err = with_file(src, "run", *fallback_cases.native(src, not name.startswith("stop")))
    return name, code != 0 and want in out + err and "internal" not in err and "Traceback" not in err and (not name.startswith("stop") or out == before), out + err


def claim(c):
    """True: everything is proved. False: not everything. None: only the 'ensures' counts, and it is false. A number: so many places must be doubted."""
    name, src, true = c
    out = with_file(PY + src, "check", "--json", "--no-cache")[1]
    try:
        info = json.loads(out)
        mine = [p for p in info["problems"] if p["function"] == "f"]
        ok = not mine if true is True else bool(mine) if not true else len({p["line"] for p in mine}) == true
        return f"{true}: {name}", info["proofs_ran"] and any(f["name"] == "f" for f in info["functions"]) and ok, out
    except (ValueError, KeyError):
        return name, False, out


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    jobs = [(fn, c) for fn, cs in ((same, SAME), (case, CASES), (claim, CLAIMS)) for c in cs if part in c[0]] + ([(together, None)] if not part else [])
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda j: j[0](j[1]), jobs))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} error checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
