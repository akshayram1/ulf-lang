#!/usr/bin/env python3
"""Random code with dictionaries, structs and nested lists, run by ulf and by the real language:  tests/fuzz_data.py [seed] [programs]

Every program has 8 functions f0(a) ... f7(a), each called with a few numbers. For every call:
  same      both print the same
  stopped   ulf stopped the program. Allowed, but what it printed before must be right.
  WRONG     ulf printed something that the real language does not print
Functions that ulf refuses (like two names for one object) are left out and counted.

The verifier is tested too. It must never prove
  that nothing can stop a function that did stop,
  or a rule that is false for a result that was really seen.
"""
import collections
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "../bin/ulf")
INPUTS = [0, 1, 2, 5]
START = {
    "python": """import sys
from dataclasses import dataclass, field, replace

@dataclass
class In:
    u: int
    v: int = 4

@dataclass
class P:
    x: int
    y: int
    n: In
    xs: list[int] = field(default_factory=list)

    def go(self, k: int) -> int:
        self.x += k
        self.xs.append(k)
        return self.y

    def sum(self) -> int:
        return self.x + 2 * self.y + 3 * self.n.u + 5 * self.n.v + 7 * len(self.xs)

def mk(a: int, b: int) -> P:
    return P(a, b, In(a + b), [a, b])

def bump(p: P, k: int) -> None:
    p.y += k
    p.n.v = k

def fill(d: dict[int, int], k: int) -> int:
    d[k] = d.get(k, 0) + 1
    return len(d)
""",
    "js": """interface In { u: int; v: int }
interface P { x: int; y: int; n: In; xs: int[] }
function go(p: P, k: int): int { p.x += k; p.xs.push(k); return p.y }
function sum(p: P): int { return p.x + 2 * p.y + 3 * p.n.u + 5 * p.n.v + 7 * p.xs.length }
function mk(a: int, b: int): P { return { x: a, y: b, n: { u: a + b, v: 4 }, xs: [a, b] } }
function bump(p: P, k: int): void { p.y += k; p.n.v = k }
function fill(d: Map<int, int>, k: int): int { d.set(k, (d.get(k) ?? 0) + 1); return d.size }
""",
    "c": """#include <stdio.h>
#include <stdlib.h>
typedef struct { int u, v; } In;
typedef struct { int x; int y; In n; } P;
int go(P *p, int k) { p->x += k; return p->y; }
int sum(P p) { p.x += 2 * p.y; return p.x + 3 * p.n.u + 5 * p.n.v; }
P mk(int a, int b) { P p = {a, b, {a + b, 4}}; return p; }
void bump(P *p, int k) { p->y += k; p->n.v = k; }
""",
    "csharp": """using System;
using System.Collections.Generic;
""",
}
CS_END = """
P mk(int a, int b) { return new P { x = a, y = b, n = new In { u = a + b }, xs = new List<int> { a, b } }; }
void bump(P p, int k) { p.y += k; p.n.v = k; }
int fill(Dictionary<int, int> d, int k) { d[k] = d.GetValueOrDefault(k) + 1; return d.Count; }

KIND In { public int u; public int v { get; set; } INIT }
class P {
  public int x; public int y; public In n = new In(); public List<int> xs = new();
  public int go(int k) { x += k; this.xs.Add(k); return y; }
  public int sum() { return x + 2 * y + 3 * n.u + 5 * n.v + 7 * xs.Count; }
}
"""


class Gen:
    """Writes one function. Everything is made of the same few variables, so that names meet each other often."""
    def __init__(self, r, lang):
        self.r, self.lang, self.n = r, lang, 0
        self.c, self.py = lang == "c", lang == "python"

    def new(self):
        self.n += 1
        return f"z{self.n}"

    def pick(self, *a): return self.r.choice(a)

    def obj(self):
        """A place that holds a P."""
        i = self.near(2, 3)
        got = ["p", "p", "q", f"ps[{i}]"]
        if not self.c:
            got.append(self.at("dp", self.near(1, 3)))
        return self.r.choice(got)

    def at(self, d, k): return f"{d}.get({k})!" if self.lang == "js" else f"{d}[{k}]"

    def near(self, usual, most): return self.r.randint(0, most) if self.r.random() < 0.08 else self.r.randint(min(usual, 1), usual)
    def key(self):
        if self.r.random() < 0.7:
            return self.pick("7", "1", "2")
        return self.pick("0", "1", "2", "3", "a", "v % 3" if self.py else "(v % 2)", str(self.r.randint(4, 40)))
    def text(self): return self.pick('"a"', '"a"', '"a"', '"é"', '"é"', '"b"', {"python": "str(v)", "js": "`${v}`", "csharp": '$"{v}"'}[self.lang])

    def size(self, x): return {"python": f"len({x})", "js": f"{x}.{'size' if x[0] == 'd' and '.' not in x and '[' not in x else 'length'}", "csharp": f"{x}.Count"}[self.lang]

    def e(self, d=2):
        r, o = self.r, self.obj()
        if d <= 0 or r.random() < 0.25:
            return self.pick("a", "v", "w", str(r.randint(0, 6)))
        if r.random() < 0.3:
            return f"({self.e(d - 1)} {self.pick('+', '-', '+')} {self.e(d - 1)})"
        call = lambda f, *a: f"{o}.{f}({', '.join(a)})" if self.lang in ("python", "csharp") else f"{f}({', '.join([('&' if self.c and f != 'sum' else '') + o, *a])})"
        got = [f"{o}.x", f"{o}.y", f"{o}.n.u", f"{o}.n.v", call("sum"), call("go", str(r.randint(0, 3)))]
        if not self.c:
            k, t = self.key(), self.text()
            got += [self.at("d", k), self.at("ds", t), self.size("d"), self.size("ds"), self.size("ps"), self.size("dl"), self.size(f"{o}.xs"), f"{o}.xs[{self.near(1, 2)}]", f"g[{r.randint(0, 2)}][{r.randint(0, 2)}]",
                    f"fill(d, {k})", self.size(self.at("dl", k))]
            got += {"python": [f"d.get({k}, {self.e(0)})", f"({self.e(0)} if {k} in d else 9)", f"ps[-{r.randint(1, 3)}].x"], "js": [f"(d.get({k}) ?? {self.e(0)})", f"(d.has({k}) ? 1 : 2)"],
                    "csharp": [f"d.GetValueOrDefault({k})", f"(d.ContainsKey({k}) ? 1 : 2)", f"d.GetValueOrDefault({k}, {self.e(0)})"]}[self.lang]
        return r.choice(got)

    def cond(self):
        if self.c or self.r.random() < 0.6:
            return f"{self.e(1)} {self.pick('<', '>', '==' if self.lang != 'js' else '===')} {self.e(1)}"
        k, t = self.key(), self.text()
        return {"python": self.pick(f"{k} in d", f"{t} not in ds", f"{k} in dl"), "js": self.pick(f"d.has({k})", f"!ds.has({t})"), "csharp": self.pick(f"d.ContainsKey({k})", f"!ds.ContainsKey({t})")}[self.lang]

    def show(self, *xs):
        if self.py:
            return [f"print({', '.join(xs)})"]
        if self.lang == "js":
            return [f"console.log({', '.join(xs)})"]
        if self.c:
            return [f'printf("{" ".join(["%d"] * len(xs))}\\n", {", ".join(xs)});']
        return [f'Console.WriteLine($"{" ".join("{" + x + "}" for x in xs)}");']

    def block(self, head, body, tail=""):
        return [head + (":" if self.py else " {")] + ["    " + b for b in body] + ([] if self.py else ["}" + tail])

    def body(self, d, n=3): return [x for _ in range(self.r.randint(1, n)) for x in self.s(d)]

    def loop(self, d):
        r, i, k = self.r, self.new(), self.new()
        inside = self.body(d - 1, 2) if r.random() < 0.5 else []
        if self.c or r.random() < 0.2:
            n = r.randint(1, 3)
            use = [f"v += ps[{i}].y{'' if self.py else ';'}"] if r.random() < 0.5 else [f"ps[{i}].x += 2{'' if self.py else ';'}"]
            return self.block({"python": f"for {i} in range({n})", "js": f"for (let {i} = 0; {i} < {n}; {i}++)"}.get(self.lang, f"for (int {i} = 0; {i} < {n}; {i}++)"), use + inside)
        kind = r.choice(["ps", "ps", "d", "d", "ds", "xs", "g", "dp", "dl", "set"])
        o = self.obj()
        end = "" if self.py else ";"
        if kind == "ps":
            head = {"python": f"for {i} in ps", "js": f"for (const {i} of ps)", "csharp": f"foreach (var {i} in ps)"}
            use = [self.pick(f"v += {i}.x{end}", f"{i}.x += 1{end}", f"v += {i}.n.v{end}")]
        elif kind == "xs":
            head = {"python": f"for {i} in {o}.xs", "js": f"for (const {i} of {o}.xs)", "csharp": f"foreach (var {i} in {o}.xs)"}
            use = [f"v += {i}{end}"]
        elif kind == "g":
            head = {"python": f"for {i} in g", "js": f"for (const {i} of g)", "csharp": f"foreach (var {i} in g)"}
            use = [f"v += {i}[0]{end}"]
        elif kind == "set":
            head = {"python": f"for {i} in d", "js": f"for (const {i} of d.keys())", "csharp": f"foreach (var {i} in d.Keys)"}
            key = i if self.lang == "js" else self.pick(i, i, f"{i} + 1")  # a JavaScript Map would go on forever over its own new keys
            use = [{"python": f"d[{key}] = v", "js": f"d.set({key}, v)", "csharp": f"d[{key}] = v;"}[self.lang]] + self.show(i)
        else:
            head = {"python": f"for {i}, {k} in {kind}.items()", "js": f"for (const [{i}, {k}] of {kind})", "csharp": f"foreach (var ({i}, {k}) in {kind})"}
            use = self.show(i, {"d": k, "ds": k, "dp": f"{k}.x", "dl": self.size(k)}[kind])
            if kind != "d" and self.lang == "csharp":
                use = self.show(i, {"ds": k, "dp": f"{k}.x", "dl": self.size(k)}[kind])
        return self.block(head[self.lang], use + inside)

    def s(self, d=2):
        r, o, end = self.r, self.obj(), "" if self.py else ";"
        x = r.random()
        if d > 0 and x < 0.14:
            c, t = self.cond(), self.body(d - 1)
            head = f"if {c}" if self.py else f"if ({c})"
            return self.block(head, t) + (self.block("else", self.body(d - 1)) if r.random() < 0.4 else [])
        if d > 0 and x < 0.36:
            return self.loop(d)
        call = lambda f, *a: f"{o}.{f}({', '.join(a)}){end}" if self.lang in ("python", "csharp") and f != "bump" else f"{f}({', '.join([('&' if self.c else '') + o, *a])}){end}"
        i, k, e = self.near(2, 3), self.key(), self.e()
        got = [[f"v = {e}{end}"], [f"v += {e}{end}"], [f"w = {e}{end}"], [f"{o}.x = {e}{end}"], [f"{o}.y += {e}{end}"], [f"{o}.n.u = {e}{end}"], [f"{o}.n.v += {e}{end}"], [call("bump", e)],
               self.show("v", self.e(1)), self.show(self.e(1)), [f"ps[{i}] = mk({e}, {self.e(0)}){end}"], [f"{self.pick('p', 'q')} = mk({self.e(0)}, {e}){end}"], [f"{o}.n = {self.obj()}.n{end}"],
               [f"{self.pick('p', 'q')} = {o}{end}"], [f"ps[{i}] = {o}{end}"]]
        if not self.c:
            t, push = self.text(), {"python": "append", "js": "push", "csharp": "Add"}[self.lang]
            put = lambda m, key, val: f"{m}.set({key}, {val})" if self.lang == "js" else f"{m}[{key}] = {val}{end}"
            new = lambda *v: {"python": f"[{', '.join(v)}]", "js": f"[{', '.join(v)}]", "csharp": f"new List<int> {{ {', '.join(v)} }}"}[self.lang]
            drop = {"python": self.pick(f"del d[{k}]", f"d.pop({k}, 0)", f"v = d.pop({k})", f"v = d.pop({k}, 3)"), "js": f"d.delete({k})", "csharp": f"d.Remove({k});"}[self.lang]
            got += [[call("go", e)], [f"{o}.xs.{push}({e}){end}"], [f"{o}.xs[{self.near(1, 2)}] = {e}{end}"], [f"ps.{push}({self.pick(o, f'mk({e}, 1)')}){end}"], [put("d", k, e)], [put("d", k, e)], [put("ds", t, e)],
                    [put("dp", k, self.pick(f"mk({e}, 2)", o))], [put("dl", k, new(e, "v"))], [f"{self.at('dl', k)}.{push}({e}){end}"], [f"{self.at('dp', k)}.x += {self.e(0)}{end}"], [f"g[{r.randint(0, 2)}][{r.randint(0, 2)}] = {e}{end}"],
                    [f"g.{push}({new(e, 'v')}){end}"], [drop], [drop], [drop], [f"{o}.xs = {self.pick(new(e), o + '.xs')}{end}"], [f"fill(d, {k}){end}"], [f"g[{r.randint(0, 2)}] = {new(e, '1', '2')}{end}"]]
            m, cut = self.pick("d", "d", "d", "ds"), {"python": "del {}[{}]", "js": "{}.delete({})", "csharp": "{}.Remove({});"}[self.lang]
            ks = ["1", "2", "7", "30", "31"] if m == "d" else ['"a"', '"é"', '"n"', '"o"', '"q"']  # take keys out, put new ones in: where do they go?
            got += [[cut.format(m, x) for x in r.sample(ks[:2], r.randint(1, 2))] + [put(m, x, "v") for x in r.sample(ks, r.randint(1, 4))]] * 3
            if self.lang != "js":
                got += [[f"d[{k}] += {e}{end}"], [f"ds[{t}] += {e}{end}"]]
            got += {"python": [["d.clear()"], [f"q = replace(p, x={e})"], [f"ps = [mk({self.new()}x, 1) for {'z' + str(self.n)}x in range(4)]"], [f"for k in list(d):", f"    d.pop(k)"], [f"v = sum_all(ps, {e})"]],
                    "js": [["d.clear()"], [f"q = {{ ...p, y: {e} }}"]],
                    "csharp": [["d.Clear();"], [f"d.Add({k}, {e});"], [f"if (d.TryGetValue({k}, out var {self.new()})) v += z{self.n};"]]}[self.lang]
        return r.choice(got)

    def function(self, i):
        r, n = self.r, [str(self.r.randint(0, 5)) for _ in range(9)]
        body = [x for _ in range(r.randint(2, 7)) for x in self.s()]
        tail = self.show("v", "w") + ([] if self.c else self.loop_all())
        ret = self.e(1)
        if self.py:
            start = ["v = 1", "w = 2", f"p = mk({n[0]}, {n[1]})", f"q = mk({n[2]}, a)", f"ps = [mk({n[3]}, 0), mk(1, {n[4]}), mk(2, 2)]", f"d = {{{n[5]}: 1, 7: {n[6]}, 1: 3, 2: 9}}", 'ds = {"a": 1, "é": 5}',
                     f"dp = {{1: mk(1, 1), {n[8]}: mk(8, 8)}}", "dl = {1: [1], 2: [2, 3]}", "g = [[0] * 3 for _ in range(3)]"]
            return "\n".join([f"def f{i}(a: int) -> int:"] + ["    " + x for x in start + body + tail + [f"return {ret}"]])
        if self.lang == "js":
            start = ["let v = 1", "let w = 2", f"let p = mk({n[0]}, {n[1]})", f"let q = mk({n[2]}, a)", f"const ps = [mk({n[3]}, 0), mk(1, {n[4]}), mk(2, 2)]", f"const d = new Map<int, int>([[{n[5]}, 1], [7, {n[6]}], [1, 3], [2, 9]])",
                     'const ds = new Map<string, int>([["a", 1], ["é", 5]])', f"const dp = new Map<int, P>([[1, mk(1, 1)], [{n[8]}, mk(8, 8)]])", "const dl = new Map<int, int[]>([[1, [1]], [2, [2, 3]]])", "const g: int[][] = [[0, 0, 0], [0, 0, 0], [0, 0, 0]]"]
            return "\n".join([f"function f{i}(a: int): int {{"] + ["    " + x for x in start + body + tail + [f"return {ret}"]] + ["}"])
        if self.c:
            start = ["int v = 1;", "int w = 2;", f"P p = mk({n[0]}, {n[1]});", f"P q = mk({n[2]}, a);", f"P ps[4] = {{mk({n[3]}, 0), {{.y = {n[4]}, .n = {{1, 2}}}}, mk(2, 2)}};"]
            tail = self.show("v", "w") + self.show("sum(p)", "sum(q)", "sum(ps[0])", "sum(ps[1])", "ps[3].y")
        else:
            start = ["var v = 1;", "var w = 2;", f"var p = mk({n[0]}, {n[1]});", f"var q = mk({n[2]}, a);", f"var ps = new List<P> {{ mk({n[3]}, 0), mk(1, {n[4]}), mk(2, 2) }};",
                     f"var d = new Dictionary<int, int> {{ [{n[5]}] = 1, [7] = {n[6]}, [1] = 3, [2] = 9 }};", 'var ds = new Dictionary<string, int> { { "a", 1 }, { "é", 5 } };',
                     f"var dp = new Dictionary<int, P> {{ [1] = mk(1, 1), [{n[8]}] = mk(8, 8) }};", "Dictionary<int, List<int>> dl = new() { [1] = new List<int> { 1 }, [2] = new List<int> { 2, 3 } };",
                     "var g = new List<List<int>> { new List<int> { 0, 0, 0 }, new List<int> { 0, 0, 0 }, new List<int> { 0, 0, 0 } };"]
        return "\n".join([f"int f{i}(int a) {{"] + ["    " + x for x in start + body + tail + [f"return {ret};"]] + ["}"])

    def loop_all(self):
        """Print everything at the end, so that no hidden difference stays hidden."""
        n = self.n
        if self.py:
            return ["for ka, va in d.items():", "    print(ka, va)", "for kb, vb in ds.items():", "    print(kb, vb)", "for kc, vc in dp.items():", "    print(kc, vc.sum())", "for kd, vd in dl.items():", "    print(kd, len(vd), vd[0])",
                    "for ve in ps:", "    print(ve.sum(), ve.x)", "for vf in g:", "    print(vf[0], vf[1], vf[2])", "print(p.sum(), q.sum())"]
        if self.lang == "js":
            return ["for (const [k, x] of d) console.log(k, x)", "for (const [k, x] of ds) console.log(k, x)", "for (const [k, x] of dp) console.log(k, sum(x))", "for (const [k, x] of dl) console.log(k, x.length, x[0])",
                    "for (const x of ps) console.log(sum(x), x.x)", "for (const x of g) console.log(x[0], x[1], x[2])", "console.log(sum(p), sum(q))"]
        return ['foreach (var kv in d) Console.WriteLine($"{kv.Key} {kv.Value}");', 'foreach (var (k, x) in ds) Console.WriteLine($"{k} {x}");', 'foreach (var (k, x) in dp) Console.WriteLine($"{k} {x.sum()}");',
                'foreach (var (k, x) in dl) Console.WriteLine($"{k} {x.Count} {x[0]}");', 'foreach (var x in ps) Console.WriteLine($"{x.sum()} {x.x}");', 'foreach (var x in g) Console.WriteLine($"{x[0]} {x[1]} {x[2]}");',
                'Console.WriteLine($"{p.sum()} {q.sum()}");']


def program(lang, funcs, inner, main=True):
    """The whole file. It reads which function to run, and with what, unless main is False."""
    pick = {i: f"f{i}(a)" for i in funcs}
    text = START[lang] + "\n"
    if lang == "python":
        text += "def sum_all(ps: list[P], k: int) -> int:\n    return sum_two(ps[0], ps[1]) + k\n\ndef sum_two(p: P, q: P) -> int:\n    return p.x + q.y\n\n"
    text += "\n\n".join(funcs.values()) + "\n\n"
    if lang == "python":
        text += "" if not main else "def main() -> None:\n    n = int(input())\n    a = int(input())\n" + "".join(f"    if n == {i}:\n        print({c})\n" for i, c in pick.items()) + "main()\n"
    elif lang == "js":
        text = ("import * as fs from 'fs'\n" if main else "") + text
        text += "" if not main else "const ls = fs.readFileSync(0, 'utf8').split('\\n')\nconst n = parseInt(ls[0])\nconst a = parseInt(ls[1])\n" + "".join(f"if (n === {i}) console.log({c})\n" for i, c in pick.items())
    elif lang == "c":
        text += "int main(void) {\n    int n = getchar() - 48;\n    int gap = getchar();\n    int a = getchar() - 48;\n" + "".join(f'    if (n == {i}) printf("%d\\n", {c});\n' for i, c in pick.items()) + "    return 0;\n}\n"
    else:
        first = "var n = int.Parse(Console.ReadLine());\nvar a = int.Parse(Console.ReadLine());\n" + "".join(f"if (n == {i}) Console.WriteLine({c});\n" for i, c in pick.items())
        head, rest = START[lang], text[len(START[lang]):]
        text = head + (first if main else "") + rest + CS_END.replace("KIND", inner).replace("INIT", "")
        text = text.replace("new In { u = a + b }", "new In { u = a + b, v = 4 }")
    return text


def one(job):
    seed, lang = job
    r = random.Random(seed)
    g, inner = Gen(r, lang), r.choice(["class", "struct"])
    funcs = {i: g.function(i) for i in range(8)}
    count, wrong, seen, stops = collections.Counter(), [], {}, {}
    use = {"python": "use python\n", "js": "use js\n", "c": "use c\n", "csharp": "use csharp\n"}[lang]
    with tempfile.TemporaryDirectory(prefix="ulf-data-") as d:
        path, exe = os.path.join(d, "a.ulf"), os.path.join(d, "a")
        while True:
            text = program(lang, funcs, inner)
            with open(path, "w", encoding="utf-8") as f:
                f.write(use + text)
            b = subprocess.run([sys.executable, ULF, "build", "--native", path, "-o", exe], capture_output=True, text=True)
            if b.returncode == 0:
                break
            for why in re.findall(r"error: (.*)", b.stdout + b.stderr):
                count["  refused: " + re.sub(r"'[^']*'|\d+", "_", why)[:90]] += 1
            # Leave out every function with an error, and try again.
            lines = [int(n) for n in re.findall(r"a\.ulf:(\d+): error", b.stdout + b.stderr)]
            starts = [(i, (use + text)[:(use + text).index(s)].count("\n") + 1, s.count("\n") + 1) for i, s in funcs.items()]
            bad = {i for n in lines for i, at, size in starts if at <= n < at + size}
            if not bad:
                return count, [f"seed {seed} {lang}: ulf cannot build it\n{b.stdout[:600]}{b.stderr[:900]}"]
            # The safety experiment only applies to the native subset. Check a
            # refused function with the original whole module before removing it.
            if lang == "python":
                inputs = os.path.join(d, "inputs")
                for i in sorted(bad):
                    with open(inputs, "w") as inp:
                        inp.write(f"{i}\n{INPUTS[0]}\n")
                    run = subprocess.run([sys.executable, ULF, "compare", path, "--input", inputs],
                                         capture_output=True, text=True, timeout=60)
                    if run.returncode:
                        wrong.append(f"seed {seed} python f{i} fallback: {run.stdout} {run.stderr}")
            for i in bad:
                count["functions refused"] += 1
                del funcs[i]
            if not funcs:
                return count, wrong
        real = {"python": "a.py", "js": "a.ts", "c": "a.c", "csharp": "a.cs"}[lang]
        real = os.path.join(d, real)
        with open(real, "w", encoding="utf-8") as f:
            f.write(re.sub(r"\bint\b", "number", text) if lang == "js" else text)
        env = dict(os.environ, DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1", PYTHONUTF8="1", NODE_NO_WARNINGS="1")
        if lang == "c":
            q = subprocess.run(["cc", "-w", "-o", real[:-2], real], capture_output=True, text=True)
            cmd = [real[:-2]]
        elif lang == "csharp":
            q = subprocess.run(["dotnet", "build", real, "-o", os.path.join(d, "out")], capture_output=True, text=True, env=env)
            cmd = ["dotnet", os.path.join(d, "out", "a.dll")]
        else:
            q, cmd = None, [sys.executable, "-I", real] if lang == "python" else ["node", "--experimental-strip-types", real]
        if q and q.returncode:
            return count, [f"seed {seed} {lang}: the real compiler refuses what ulf accepts\n" + "\n".join(sorted(set(re.findall(r".*error.*", q.stdout + q.stderr)))[:4])]
        for i in funcs:
            for a in INPUTS:
                given = f"{i}\n{a}\n".encode()
                try:
                    p, w = subprocess.run([exe], input=given, capture_output=True, timeout=10), subprocess.run(cmd, input=given, capture_output=True, env=env, timeout=10)
                except subprocess.TimeoutExpired:
                    wrong.append(f"seed {seed} {lang} f{i}({a}) did not end\n{funcs[i]}")
                    continue
                got, want = p.stdout.decode(), w.stdout.decode()
                if lang == "js":
                    got, want = got.replace("-0", "0"), want.replace("-0", "0")
                if p.returncode:
                    stops[i] = a, p.stderr.decode().split("\n")[0]
                    count["both stopped" if w.returncode else "only ulf stopped"] += 1
                    ok = lang == "c" or want.startswith(got)
                else:
                    ok = got == want and w.returncode == 0
                    count["same"] += ok
                    seen.setdefault(i, (a, got.split("\n")[-2]))
                if not ok:
                    count["WRONG"] += 1
                    wrong.append(f"seed {seed} {lang} f{i}({a}), exit {p.returncode} and {w.returncode}\n{funcs[i]}\n   real: {want[-300:]!r} {w.stderr.decode()[-300:]}\n   ulf:  {got[-300:]!r} {p.stderr.decode()[:200]}")
        mark = "#" if lang == "python" else "//"
        rules = {i: (f"{mark} ensures: a != {seen[i][0]} or result != {seen[i][1]}\n" if lang == "python" else f"{mark} ensures: a != {seen[i][0]} || result != {seen[i][1]}\n") if i in seen else "" for i in funcs}
        with open(path, "w", encoding="utf-8") as f:
            f.write(use + program(lang, {i: rules[i] + s for i, s in funcs.items()}, inner))
        p = subprocess.run([sys.executable, ULF, "check", "--native", "--json", "--no-cache", path], capture_output=True, text=True)
        try:
            info = json.loads(p.stdout)
            assert info["proofs_ran"]
        except (ValueError, KeyError, AssertionError):
            return count, wrong + [f"seed {seed} {lang}: check failed\n{p.stdout[-900:]}{p.stderr[-900:]}"]
        for i in funcs:
            mine = [x for x in info["problems"] if x["function"] == f"f{i}"]
            count["functions checked"] += 1
            if not any(x["code"].startswith("may_stop") for x in mine):
                count["functions said to be safe"] += 1
                if i in stops:
                    wrong.append(f"seed {seed} {lang}: UNSOUND, it can stop: {stops[i]}\n{funcs[i]}")
            if i in seen and not any(x["code"].startswith("rule") for x in mine):
                wrong.append(f"seed {seed} {lang}: UNSOUND, a false rule was proved\n{rules[i]}{funcs[i]}")
            elif i in seen:
                count["false rules not proved"] += 1
                count["false rules shown to be broken"] += any(x["code"] == "rule_broken" for x in mine)
    return count, wrong


if __name__ == "__main__":
    seed, n = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    langs = [x for x, tool in (("python", None), ("js", "node"), ("c", "cc"), ("csharp", "dotnet")) if not tool or shutil.which(tool)]
    total, wrong = collections.Counter(), []
    with ThreadPoolExecutor(6) as ex:
        for c, w in ex.map(one, [(seed + i, langs[i % len(langs)]) for i in range(n)]):
            total += c
            wrong += w
    for w in wrong[:8]:
        print(w)
    print(f"{len(wrong)} problem(s)")
    for k, v in sorted(total.items(), key=lambda x: -x[1]):
        print(f"{v:6} {k}")
    sys.exit(bool(wrong))
