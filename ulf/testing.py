"""ulf test: runs the test functions of a file, also with random inputs.

One program holds every test. It reads which test to run, with which inputs, and says so before each one. So hundreds of inputs need one process,
and when a failure stops the process, ulf knows which input did it. Every rule is checked while a test runs, as in 'ulf debug'.
A test with parameters gets inputs that its 'requires' allows: the edges of what is allowed, numbers near those in the code, and random ones.
When one fails, simpler inputs are tried for as long as they fail in the same way.
"""
import contextlib
import io
import itertools
import json
import math
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time

from .fits import about
from .lower import X, expressions, walk
from .same import KNOWN, Runner, Stop
from .tree import BITS, FLOATS, RANGE, UlfError, composite, is_fit, plain, shown, tname

SAY = "ulf-test: "
SMALL = tuple(t for t, b in BITS.items() if b < 64)
MANY = 50_000_000  # bytes a test may print
STARTS = 400  # how often the program may be started to find a simpler input
LETTERS = "abcdefghijklmnopqrstuvwxyzABCXYZ0123456789     .,-_/\"'\n\t\u00e9\u00df\u4e2d\U0001f600"


def is_test(f):
    if shown(f.name) != f.name:  # it belongs to a type, or to a file that this one uses
        return False
    return f.name.startswith("test_") or f.lang in ("js", "csharp", "java") and bool(re.match(r"[Tt]est[A-Z0-9]", f.name))


def can_make(ty): return ty in RANGE or ty in FLOATS or ty in ("bool", "str") or ty.startswith("list[") and can_make(ty[5:-1])
def label(p): return re.sub(r"__u\d+$", "", p)


# ---- the program

BLOOD = r'''
fn ulf_tk(s: str, mut at: u64) -> str {
    let from: u64 = at
    while at < s.len() && s.byte(at) > 32u8 { at = at + 1u64 }
    let out: str = s[from..at].clone()
    at = at + 1u64
    out
}
fn ulf_tk_int(s: str, mut at: u64) -> i64 { std.text.parse_i64(ulf_tk(s, mut at)) ?? 0i64 }
/// x, then two letters from a to p for every byte
fn ulf_tk_str(s: str, mut at: u64) -> str {
    let word: str = ulf_tk(s, mut at)
    let v: Vec<u8> = []
    let i: u64 = 1u64
    while i + 1u64 < word.len() {
        v.push((word.byte(i) - 97u8) * 16u8 + (word.byte(i + 1u64) - 97u8))
        i = i + 2u64
    }
    ulf_utf8(move v)
}
'''


def wide(x):
    """A rule for checking at run time. Numbers in rules have no size limit, so they get 64 bits, and stop instead of wrapping around."""
    if x.op == "cmp" and x.a[0].ty in SMALL and x.a[1].ty in SMALL:
        a = [big(i) for i in x.a]
    else:
        a = [big(i) if x.op == "conv" and i.ty in SMALL else wide(i) for i in x.a]
    y = X(x.op, x.ty, *a)
    y.__dict__.update({k: v for k, v in x.__dict__.items() if k not in ("a", "ty", "op")})
    if y.op == "arith":
        y.mode = "trap"
    if y.op == "conv" and x.ty in RANGE and x.a[0].ty in RANGE:
        y.how = "fit"
    return y


def big(x):
    if x.ty not in SMALL:
        return wide(x)
    if x.op == "arith" or x.op in ("abs", "minmax"):
        y = X(x.op, "i64", *[big(i) for i in x.a])
        y.__dict__.update({k: v for k, v in x.__dict__.items() if k not in ("a", "ty", "op")})
        y.mode = "trap"
        return y
    if x.op == "conv" and x.a[0].ty in RANGE and x.a[0].ty != "u64":
        return big(x.a[0])
    return X("conv", "i64", wide(x), how="wrap", line=x.line)


class Tests:
    """Writes the main part of the test program."""
    def __init__(self, funcs, tops):
        self.tops, self.funcs = [], [f for f in funcs.values() if is_test(f)]
        for f in funcs.values():
            loops = [s for s in walk(f.body) if s.k == "while"]
            for holder, names in [(f, ("requires", "ensures"))] + [(s, ("rules",)) for s in loops]:
                for n in names:
                    new = [wide(r) for r in getattr(holder, n)]
                    for r, old in zip(new, getattr(holder, n)):
                        r.src_line = old.src_line
                    setattr(holder, n, new)
        for f in self.funcs:
            f.requires = []  # ulf has checked the inputs already, with numbers of any size

    def take(self, ty, name):
        """Blood lines that read one value."""
        from .emit import blood_type
        t, word = blood_type(ty), "ulf_tk_int(ulf_todo, mut ulf_at)"
        if ty.startswith("list["):
            inner = "\n".join("    " + x for x in self.take(ty[5:-1], name + "_x").split("\n"))
            return (f"let {name}: {t} = Vec.new<{blood_type(ty[5:-1])}>()\nlet {name}_n: i64 = {word}\nwhile {name}_n > 0i64 {{\n{inner}\n"
                    f"    {name}.push({name}_x)\n    {name}_n = {name}_n - 1i64\n}}")
        value = {"str": "ulf_tk_str(ulf_todo, mut ulf_at)", "bool": f"{word} == 1i64", "f64": f"std.f64.from_bits({word}.to_u64())",
                 "f32": f"std.f64.from_bits({word}.to_u64()).to_f32()"}.get(ty) or (word if t == "i64" else f"({word}).to_{t}()")
        return f"let {name}: {t} = {value}"

    def wrap(self, emit):
        emit.w(BLOOD, -1)
        outer = ["UlfNet"] * emit.net + ["UlfSys"] * emit.sys + ["UlfPkg"] * emit.pkg + ["UlfUi"] * emit.ui
        needs = emit.needs.replace(", UlfNet", "").replace(", UlfSys", "").replace(", UlfPkg", "").replace(", UlfUi", "")
        emit.w(f"pub fn main() -> u8{needs} {{" + "".join(f" provide {{ {n} }} {{" for n in outer))
        emit.w("let ulf_first: UlfIn = ulf_in_new()\nlet ulf_todo: str = ulf_in_all(mut ulf_first)\nlet ulf_at: u64 = 0u64\nwhile ulf_at < ulf_todo.len() {")
        emit.w("let ulf_case: i64 = ulf_tk_int(ulf_todo, mut ulf_at)\nlet ulf_test: i64 = ulf_tk_int(ulf_todo, mut ulf_at)")
        emit.w(f'std.sys.Stdio.eprintln("{SAY}$ulf_case")')
        for n, f in enumerate(self.funcs):
            if f.ret != "void" or not all(can_make(t) for _, t in f.params):
                continue
            emit.w(f"if ulf_test == {n}i64 {{")
            args = []
            for i, (_, t) in enumerate(f.params):
                emit.w(self.take(t, f"a{i}"))
                args.append(("mut " if composite(t) and i in f.changes else "") + f"a{i}")
            if f.reads:
                emit.w("let ulf_in: UlfIn = ulf_in_new()")
                args.append("mut ulf_in")
            end = "ulf_f_end(mut ulf_in)" if emit.files and f.reads else ""
            call = f"f_{f.name}({', '.join(args)})"
            emit.w(f"try {{ {call}? }} catch {{ ulf_e => {{\n{end}\nulf_uncaught(ulf_e)\n}} }}" if f.throws else call)
            emit.w(end + "\n}")
        emit.w("}\n" + ("UlfPkg.end()\n" if emit.pkg else "") + f'std.sys.Stdio.eprintln("{SAY}done")\n0u8\n}}' + " }" * len(outer))


def words(ty, v):
    """A value as the program reads it."""
    if ty.startswith("list["):
        return " ".join([str(len(v))] + [words(ty[5:-1], i) for i in v])
    if ty == "str":
        return "x" + "".join(chr(97 + (b >> 4)) + chr(97 + (b & 15)) for b in v.encode())
    if ty in FLOATS:
        return str(struct.unpack(">q", struct.pack(">d", v))[0])
    return str(int(v) if int(v) < 1 << 63 else int(v) - (1 << 64))


# ---- which inputs are allowed

class Unsure(Exception):
    """This rule cannot be worked out here."""


def single(v):
    try:
        return struct.unpack(">f", struct.pack(">f", v))[0]
    except OverflowError:
        return math.copysign(math.inf, v)


def units(s, lang): return len(s) if lang == 0 else len(s.encode()) if lang == 2 else len(s.encode("utf-16-le")) // 2


class Rules(Runner):
    """Works out 'requires' rules exactly. What it does not know for sure, it says."""
    def x(self, x):
        op, ty = x.op, x.ty
        if op == "text":
            v = [self.x(i) for i in x.a]
            return self.words(x, *v)
        if op == "size":
            return len(self.x(x.a[0]))
        if op in ("farith", "fneg", "nonzero", "math", "pyfmod") or op in ("conv", "minmax") and (ty in FLOATS or x.a[0].ty in FLOATS):
            try:
                v = self.decimals(x, *[self.x(i) for i in x.a])
            except (ValueError, OverflowError, ZeroDivisionError):
                raise Unsure
            return single(v) if ty == "f32" else v
        if op not in KNOWN and op not in ("idx", "len", "listref"):
            raise Unsure
        return Runner.x(self, x)

    def decimals(self, x, a, b=None):
        if x.op == "farith":
            if x.sym == "/" and b == 0:
                return math.nan if a == 0 or a != a else math.copysign(math.inf, a) * math.copysign(1, b)
            return a + b if x.sym == "+" else a - b if x.sym == "-" else a * b if x.sym == "*" else a / b if x.sym == "/" else math.fmod(a, b)
        if x.op == "conv":
            return float(a) if x.ty in FLOATS else int(a)
        if x.op == "minmax":
            if a != a or b != b or a == b == 0:
                raise Unsure
            return min(a, b) if x.fn == "min" else max(a, b)
        if x.op == "math":
            return math.sqrt(a) if x.fn == "sqrt" else a if math.isinf(a) or a != a else math.copysign(float(getattr(math, x.fn)(a)), a)
        if x.op == "nonzero":
            return a if a != 0 else 1 / 0
        return -a if x.op == "fneg" else a % b

    def words(self, x, s, *more):
        if x.fn == "len":
            return units(s, x.lang)
        if x.fn in ("has", "starts", "ends"):
            p = more[0]
            return p in s if x.fn == "has" else s.startswith(p) if x.fn == "starts" else s.endswith(p)
        if x.fn == "find":
            at = s.find(more[0])
            return at if at < 0 else units(s[:at], x.lang)
        if x.fn in ("strip", "upper", "lower") and not more and s.isascii():
            return s.strip(" \t\n\r\v\f") if x.fn == "strip" else getattr(s, x.fn)()
        raise Unsure


def linear(x):
    """{variable or ("size", variable): how many times, "": plain number} for sums like 2 * a - b + 5, else None."""
    if x.op == "const" and x.ty not in ("bool", "str"):
        return {"": x.v} if x.v == x.v and abs(x.v) != math.inf else None
    if x.op in ("var", "entry") and (x.ty in RANGE or x.ty in FLOATS):
        return {x.a_name: 1, "": 0}
    if x.op == "len" or (x.op == "size" or x.op == "text" and x.fn == "len") and x.a[0].op in ("var", "entry", "listref"):
        return {("size", x.a_name if x.op == "len" else x.a[0].a_name): 1, "": 0}
    if x.op == "conv" and x.a[0].ty != "bool":
        return linear(x.a[0])
    if x.op == "fneg":
        a = linear(x.a[0])
        return a and {k: -v for k, v in a.items()}
    if x.op in ("arith", "farith") and x.sym in "+-*":
        a, b = linear(x.a[0]), linear(x.a[1])
        if a and b and x.sym == "*":
            a, b = (a, b) if len(b) == 1 else (b, a)
            return {k: v * b[""] for k, v in a.items()} if len(b) == 1 and b[""] else None
        if a and b:
            return {k: a.get(k, 0) + (1 if x.sym == "+" else -1) * b.get(k, 0) for k in {**a, **b}}
    return None


class Inputs:
    """Makes inputs for one test."""
    def __init__(self, f, funcs, seed):
        self.f, self.rnd, self.rules = f, random.Random(f"{seed} {f.name}"), Rules(f)
        self.unsure, self.near = False, {"n": [], "s": []}
        seen, todo = {f.name}, [f]
        while todo:
            g = todo.pop()
            for x in list(expressions(g.body)) + list(expressions([[r] for r in f.requires])):
                if x.op == "call" and x.fn not in seen:
                    seen.add(x.fn)
                    todo.append(funcs[x.fn])
                if x.op == "const" and x.ty != "bool" and x.v == x.v:
                    to = self.near["s" if x.ty == "str" else "n"]
                    if x.v not in to and len(to) < 60:
                        to.append(x.v)
        self.near["n"].sort()
        self.near["s"].sort()

    def allowed(self, args):
        try:
            return self.rules.allowed([list(v) if isinstance(v, list) else v for v in args])
        except Unsure:
            self.unsure = True
            return False

    # What the rules say about each variable: [lowest, highest]. This only helps to find inputs. allowed() has the last word.

    def demands(self, x, yes, sums, texts):
        """Facts that must hold for x to be true (or false). Where one of several is enough, one is chosen."""
        if x.op == "not":
            return self.demands(x.a[0], not yes, sums, texts)
        if x.op in ("and", "or"):
            if (x.op == "and") == yes:
                for i in x.a:
                    self.demands(i, yes, sums, texts)
            else:
                self.demands(self.rnd.choice(x.a), yes, sums, texts)
        elif x.op in ("var", "entry") and x.ty == "bool":
            sums.append(({x.a_name: 1, "": -int(yes)}, True))
        elif x.op == "text" and yes and x.fn in ("has", "starts", "ends") and x.a[0].op in ("var", "entry") and x.a[1].op == "const":
            texts.setdefault(x.a[0].a_name, {})[x.fn] = x.a[1].v
        elif x.op == "cmp" and x.a[0].ty == "str":
            a, b = x.a if x.a[1].op == "const" else x.a[::-1]
            if (x.rel == "==") == yes and a.op in ("var", "entry") and b.op == "const":
                texts.setdefault(a.a_name, {})["is"] = b.v
        elif x.op == "cmp":
            rel = x.rel if yes else {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}[x.rel]
            a, b = linear(x.a[0]), linear(x.a[1])
            if a and b and rel != "!=":
                a, b = (b, a) if rel[0] == ">" else (a, b)
                d = {k: a.get(k, 0) - b.get(k, 0) for k in {**a, **b}}
                if rel in "<>" and x.a[0].ty in RANGE:
                    d[""] += 1
                sums.append(({k: v for k, v in d.items() if v or k == ""}, rel == "=="))

    def narrow(self, box, sums):
        """Makes the ranges smaller, until nothing changes. False: there is no such input."""
        for _ in range(12):
            before = {k: list(v) for k, v in box.items()}
            for d, equal in sums:
                for sign in (1, -1) if equal else (1,):
                    low = {k: min(sign * c * e for e in box[k]) for k, c in d.items() if k != ""}
                    for k in low:
                        c, rest = sign * d[k], sign * d[""] + sum(v for j, v in low.items() if j != k)
                        if rest != rest or abs(rest) == math.inf:
                            continue
                        whole = not isinstance(rest, float) and not isinstance(c, float) and not isinstance(box[k][0], float)
                        if c > 0:
                            box[k][1] = min(box[k][1], -rest // c if whole else -rest / c)
                        else:
                            box[k][0] = max(box[k][0], -(-rest // -c) if whole else rest / -c)
            if any(lo > hi for lo, hi in box.values()):
                return False
            if box == before:
                return True
        return True

    def start(self):
        """(ranges, sums, what texts must hold), for one way to follow the rules."""
        sums, texts, box = [], {}, {}
        for r in self.f.requires:
            self.demands(r, True, sums, texts)
        for p, t in self.f.params:
            if t in RANGE:
                box[p] = list(RANGE[t])
            elif t in FLOATS or t == "bool":
                box[p] = [0, 1] if t == "bool" else [-math.inf, math.inf]
            else:
                box["size", p] = [0, 1 << 62]
        return box, sums, texts

    def make(self, forced=()):
        """One try. forced: (which parameter, its value)."""
        box, sums, texts = self.start()
        out, order = {}, list(self.f.params)
        self.rnd.shuffle(order)
        if forced:
            order.sort(key=lambda p: p[0] != forced[0])
        for p, t in order:
            if not self.narrow(box, sums):
                return None
            size = box.get(("size", p))
            v = forced[1] if forced and p == forced[0] else self.sized(t, size, texts.get(p, {})) if size else self.plain(t, *box[p])
            if v is None:
                return None
            out[p] = v
            if size:
                n = units(v, {"python": 0, "c": 2}.get(self.f.lang, 1)) if t == "str" else len(v)
                box["size", p] = [n, n]
            elif v == v:
                box[p] = [int(v)] * 2 if t == "bool" else [v, v]
        args = tuple(out[p] for p, _ in self.f.params)
        return args if self.allowed(args) else None

    def plain(self, t, lo, hi):
        r = self.rnd
        if t == "bool":
            return r.random() < 0.5 if lo < hi else bool(lo)
        if t in FLOATS:
            some = [float(r.randint(-10, 10)), round(r.uniform(-100, 100), 2), r.uniform(-1, 1), r.choice([1, -1]) * 10 ** r.uniform(-12, 12)]
            some += [float(r.choice(self.near["n"]))] if self.near["n"] else []
            if hi - lo < math.inf:
                some += [r.uniform(lo, hi), round(r.uniform(lo, hi), 2), lo, hi]
            elif abs(lo) + abs(hi) < math.inf or lo > -math.inf or hi < math.inf:
                some += [lo + abs(some[3]), lo + abs(some[0])] if lo > -math.inf else [hi - abs(some[3]), hi - abs(some[0])]
            some = [v for v in some if lo <= v <= hi]
            v = r.choice(some) if some else lo
            return single(v) if t == "f32" else v
        far = 1 << r.randint(1, 64)
        some = [r.randint(-10, 10), r.randint(-100, 100), r.randint(-far, far)]
        near = [v for v in self.near["n"] if v == v and abs(v) < 1 << 64]
        some += [int(r.choice(near)) + r.randint(-1, 1)] if near else []
        some = [v for v in some if lo <= v <= hi]
        if not some or r.random() < 0.3:
            some = [r.randint(lo, hi), min(hi, lo + r.randint(0, 100)), max(lo, hi - r.randint(0, 100))]
        v = r.choice(some)
        return 97 if t == "char" and 55296 <= v < 57344 else v

    def sized(self, t, size, must):
        r, (lo, hi) = self.rnd, size
        if lo > 20000:
            return None
        n = r.randint(lo, min(hi, lo + r.choice([1, 5, 12, 40])))
        if t.startswith("list["):
            el = t[5:-1]
            return [self.item(el) for _ in range(n)]
        if "is" in must:
            return must["is"]
        if self.near["s"] and not must and r.random() < 0.25:
            return r.choice(self.near["s"]) + ("" if r.random() < 0.7 else r.choice(LETTERS))
        a, b, c = (must.get(k, "") for k in ("starts", "has", "ends"))
        left, letters = max(0, n - len(a + b + c)), LETTERS if r.random() < 0.3 else LETTERS[:26]
        fill = "".join(r.choice(letters) for _ in range(left))
        cut = r.randint(0, left)
        return a + fill[:cut] + b + fill[cut:] + c

    def item(self, t):
        if not (t in RANGE or t in FLOATS or t == "bool"):
            return self.sized(t, [0, 6], {})
        lo, hi = RANGE.get(t, (0, 1) if t == "bool" else (-math.inf, math.inf))
        return self.rnd.choice(self.edges(t, lo, hi)) if self.rnd.random() < 0.05 else self.plain(t, lo, hi)

    def edges(self, t, lo=None, hi=None):
        """Values that often go wrong."""
        if t == "bool":
            return [v for v in (False, True) if lo <= v <= hi]
        if t in FLOATS:
            top = struct.unpack(">f", b"\x7f\x7f\xff\xff")[0] if t == "f32" else sys.float_info.max
            free = [math.nan] if lo == -math.inf and hi == math.inf else []
            return [v for v in dict.fromkeys([0.0, 1.0, -1.0, lo, hi, 0.5, top, -top, 1.401298464324817e-45 if t == "f32" else 5e-324]) if lo <= v <= hi] + ([-0.0] if lo <= 0 <= hi else []) + free
        if t in RANGE:
            return [v for v in dict.fromkeys([0, 1, -1, lo, hi, lo + 1, hi - 1]) if lo <= v <= hi]
        if t == "str":
            return ["", " ", "a", "0", "\u00e9", "\U0001f600"]
        el = t[5:-1]
        inner = self.edges(el, *(RANGE.get(el) or ((0, 1) if el == "bool" else (-math.inf, math.inf))))
        return [[]] + [[v] for v in inner] + [inner[:2] * 2, inner]

    def cases(self, runs):
        out, seen = [], set()

        def add(args):
            key = args and tuple(words(t, v) for v, (_, t) in zip(args, self.f.params))
            if args and key not in seen:
                seen.add(key)
                out.append(args)
            return args
        done, edges = set(), {p: [] for p, _ in self.f.params}
        for _ in range(8 if self.f.requires else 1):  # the rules can allow several ranges
            box, sums, _ = self.start()
            if not self.narrow(box, sums):
                continue
            for p, t in self.f.params:
                for v in self.edges(t, *box.get(p, ())):
                    key = p, words(t, v)
                    if key not in done:
                        done.add(key)
                        edges[p].append(v)
                        any(add(self.make((p, v))) for _ in range(12))
        if len(edges) > 1:  # edges of several parameters together
            every = math.prod(map(len, edges.values())) <= 64
            for args in itertools.product(*edges.values()) if every else [[self.rnd.choice(e) for e in edges.values()] for _ in range(64) if all(edges.values())]:
                if self.allowed(args):
                    add(tuple(args))
        tries = 0
        while len(out) < runs and tries < runs * 20 + 500:
            tries += 1
            add(self.make())
        return out

    def solve(self, z3):
        """Rules like a * a == 144 leave too few inputs to find one by chance. Then the solver may know one."""
        from .verify import Z3, Verifier
        if not z3 or not all(t in RANGE or t == "bool" for _, t in self.f.params):
            return []
        v = Verifier({}, [], z3)
        v.z, v.f, v.n, v.math, v.quiet, v.loops = Z3(z3), self.f, 0, False, 0, []
        try:
            v.declare_types(self.f)
            v.start(self.f)
            r, vals = v.z.check([], [t for _, t in v.shown], 2000)
            got = v.inputs(vals) if r == "sat" else {}
        except UlfError:
            return []
        finally:
            v.z.close()
        args = tuple(got.get(label(p), False if t == "bool" else 0) for p, t in self.f.params)
        return [args] if r == "sat" and self.allowed(args) else []

    # ---- a simpler input that fails too

    def simpler(self, args):
        """Allowed inputs that are simpler than this one in one place, the simplest first."""
        seen = set()
        for i, (p, t) in enumerate(self.f.params):
            for v in less(t, args[i]):
                new = args[:i] + (v,) + args[i + 1:]
                key = i, words(t, v)
                if key not in seen and weight(t, v) < weight(t, args[i]) and self.allowed(new):
                    seen.add(key)
                    yield new
        ints = [i for i, (_, t) in enumerate(self.f.params) if t in RANGE]
        for i in ints:  # two numbers that must stay close to each other
            for j in ints:
                for v in less(self.f.params[i][1], args[i]) if i != j else ():
                    w, new = args[j] + v - args[i], list(args)
                    new[i], new[j] = v, w
                    (lo, hi), key = RANGE[self.f.params[j][1]], (i, j, v)
                    if lo <= w <= hi and key not in seen and abs(v) + abs(w) < abs(args[i]) + abs(args[j]) and self.allowed(new):
                        seen.add(key)
                        yield tuple(new)


def weight(t, v):
    if t.startswith("list["):
        return len(v), [weight(t[5:-1], i) for i in v]
    if t == "str":
        return len(v), [(LETTERS.find(c) if c in LETTERS else 99, c) for c in v]
    if t in FLOATS:
        return v != v, abs(v) == math.inf, v == v and abs(v) != math.inf and v != int(v), len(repr(v)) if v == v and abs(v) != math.inf and v != int(v) else 0, abs(v) if v == v else 0, math.copysign(1, v) < 0
    return abs(v), v < 0


def less(t, v):
    if t == "bool":
        return [False]
    if t in RANGE:
        steps = [abs(v) - abs(v) // (1 << k) for k in range(64) if abs(v) >> k]
        sign = -1 if v < 0 else 1
        lo, hi = RANGE[t]
        return [n for n in [0, 1, -1] + [sign * s for s in steps] + [-v] if lo <= n <= hi and not (t == "char" and 55296 <= n < 57344)]
    if t in FLOATS:
        if v != v or abs(v) == math.inf:
            return [0.0, 1.0, -1.0, sys.float_info.max if t == "f64" else 3.4028234663852886e38]
        whole = [float(n) for n in less("big", int(v))] if abs(v) < 1 << 62 else [0.0, 1.0, -1.0] + [v / (1 << k) for k in (60, 30, 10, 3, 1)]
        out = whole + [float(int(v))] + [round(v, n) for n in (1, 2, 4, 8)] + [-v]
        return [single(x) for x in out] if t == "f32" else out
    n, out = len(v), [v[:0]]
    k = n // 2
    while k:  # leave out a part
        out += [v[:i] + v[i + k:] for i in range(0, n, k)]
        k //= 2
    if t == "str":
        return out + [v[:i] + c + v[i + 1:] for i in range(min(n, 60)) for c in "ab0" if c != v[i]]
    return out + [v[:i] + [w] + v[i + 1:] for i in range(min(n, 60)) for w in less(t[5:-1], v[i])]


# ---- running

class Program:
    def __init__(self, exe, lines, src, path, seconds):
        self.exe, self.lines, self.src, self.path, self.seconds, self.starts = exe, lines, src, path, seconds, 0

    def run(self, n, types, cases):
        """Runs test n with these inputs, one after another, until one fails. Returns None, or what failed."""
        self.starts += 1
        given = "".join(" ".join([str(i), str(n)] + [words(t, v) for t, v in zip(types, args)]) + "\n" for i, args in enumerate(cases)).encode()
        env = dict(os.environ, ULF_PACKAGES=os.environ.get("ULF_PACKAGES") or os.path.dirname(os.path.abspath(self.path)))
        p = subprocess.Popen([self.exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        out, err, why, last = [], [], [], [time.monotonic()]

        def read(pipe, box):
            size = 0
            while True:
                part = os.read(pipe.fileno(), 65536)
                if not part:
                    return
                if SAY.encode() in part and box is err:
                    last[0] = time.monotonic()
                size += len(part)
                if size > MANY:
                    why.append("stopped: this test prints too much")
                    p.kill()
                    return
                box.append(part)

        def write():
            try:
                p.stdin.write(given)
                p.stdin.close()
            except OSError:
                pass  # it stopped before it read everything
        jobs = [threading.Thread(target=read, args=a, daemon=True) for a in ((p.stdout, out), (p.stderr, err))] + [threading.Thread(target=write, daemon=True)]
        for j in jobs:
            j.start()
        try:
            while p.poll() is None:
                if time.monotonic() - last[0] > self.seconds:
                    why.append(f"stopped: still running after {self.seconds:g} seconds")
                    p.kill()
                    break
                try:
                    p.wait(0.2)
                except subprocess.TimeoutExpired:
                    pass
            p.wait()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        for j in jobs:
            j.join(5)
        text = [x.decode("utf-8", "replace") for x in (b"".join(out), b"".join(err))]
        for f in (p.stdout, p.stderr):
            f.close()
        said = re.findall(rf"^{SAY}(\w+)$", text[1], re.M)
        if not p.returncode and said and said[-1] == "done":
            return None
        at = int(said[-1]) if said and said[-1] != "done" else 0
        return self.failure(at, p.returncode, *text, why)

    def failure(self, at, code, out, err, why):
        from .cli import stopped
        got = []
        kept, crash = [], False
        for x in err.split("\n"):
            crash |= x.startswith("blood crash:")
            if not x.startswith((SAY, "blood crash:", "  [... ")):
                kept.append(x)
        rest = io.StringIO()
        with contextlib.redirect_stderr(rest):
            stopped("\n".join(kept), self.lines, self.src, self.path, lambda path, src, line, text: got.append((line, text)))
        line, text = got[-1] if got else (0, "")
        if why:
            line, text = 0, why[0]
        elif not got:
            text = "stopped: too many calls inside each other (does a function call itself without end?)" if crash or code == -signal.SIGSEGV else \
                f"the program ended inside this test, with code {code}"
        return dict(at=at, line=line, text=text, output=(out + rest.getvalue()).strip("\n"), late=bool(why))


def kind(fail): return fail["line"], re.sub(r"\d+", "", fail["text"].split(" (")[0])[:30]


def one(prog, n, f, funcs, runs, seed, z3):
    """Runs one test. Returns what the report says about it."""
    types = [t for _, t in f.params]
    if f.ret != "void":
        return dict(result="skipped", reason=f"it returns {tname(f.ret, f.lang)}, and a test returns nothing (use assert), so it was not counted as a test")
    bad = next((p for p in f.given_types if not can_make(plain(p[1]) if is_fit(p[1]) else p[1])), None)
    if bad:
        return dict(result="not run", reason=f"ulf cannot make random values for '{label(bad[0])}: {tname(bad[1], f.lang)}' (only numbers, true/false, text, and lists of these)")
    prog.starts, made = 0, None
    cases = [()]
    if f.params:
        made = Inputs(f, funcs, seed)
        cases = made.cases(runs) or made.solve(z3)
    elif f.requires and not Rules(f).allowed(()):
        cases = []
    if not cases:
        return dict(result="not run", reason="its 'requires' uses something that cannot be worked out here" if made and made.unsure else "no input was found that its 'requires' allows")
    fail = prog.run(n, types, cases)
    if not fail:
        return dict(result="ok", runs=len(cases))
    tried, args, first = fail["at"] + 1, cases[fail["at"]], cases[:fail["at"]]
    alone = prog.run(n, types, [args])
    if alone and kind(alone) == kind(fail):
        fail, again = alone, bool(f.params) and not fail["late"]
        while again and prog.starts < STARTS:
            again, todo = False, list(made.simpler(args))
            while todo and prog.starts < STARTS:
                got = prog.run(n, types, todo)
                if not got:
                    break
                new, todo = todo[got["at"]], todo[got["at"] + 1:]
                if kind(got) == kind(fail):
                    args, again = new, True
                    break
        fail = prog.run(n, types, [args]) or fail
        first = []
    r = dict(result="failed", runs=tried, reason=fail["text"], at=fail["line"] or f.line, output=fail["output"], inputs={label(p): letters(t, v) for (p, t), v in zip(f.params, args)})
    if first:
        r["note"] = f"it failed only after {len(first)} other input(s) in the same process, so it depends on something outside the test, like a file"
    return r


def letters(t, v): return chr(v) if t == "char" else [letters(t[5:-1], i) for i in v] if t.startswith("list[") else v


def written(v):
    if isinstance(v, list):
        return "[" + ", ".join(map(written, v)) + "]"
    return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v).lower()


def cut(s, n=300): return s if len(s) <= n else s[:n] + f"... ({len(s)} characters)"


def for_json(v):
    """JSON has no way to write nan and infinity."""
    if isinstance(v, (list, dict)):
        return [for_json(i) for i in v] if isinstance(v, list) else {k: for_json(i) for k, i in v.items()}
    return str(v) if isinstance(v, float) and (v != v or abs(v) == math.inf) else v


def build(a, src, d):
    """(program, line map), from the cache when nothing changed."""
    from . import cli
    from .cache import build_key

    def make(exe):
        removed, rules, lines, empty = cli.compile_blood(src, exe, True, tests=Tests)
        return rules, lines, removed, empty
    cache = cli.open_cache(a)
    if cache:
        try:
            got = cache.app(build_key(src, cli.blood_bin(), shutil.which("clang"), True, False, lib=["tests"]), make)
            return got[0], got[1]["lines"]
        except OSError as e:
            print(f"ulf: note: building without the cache ({e.strerror or e})", file=sys.stderr)
    exe = os.path.join(d, "app")
    return exe, make(exe)[1]


def run(a):
    from . import cli
    from .front import where
    if a.runs < 1 or not a.seconds > 0:
        raise UlfError("--runs and --seconds must be more than 0", 0, "setup")
    seed = a.seed if a.seed is not None else random.SystemRandom().randrange(1, 1_000_000)
    src, res = "", []
    try:
        src = cli.load(a.file)
        funcs = cli.typed(src)[0]
        tests = [f for f in funcs.values() if is_test(f)]
        for f in tests:  # nobody checks these inputs on their way in, so they must follow the 'always' rules too
            rules = {n: r for n, _, r in f.ruled}
            f.requires = f.requires + [about(r, p) for p, t in f.given_types if is_fit(t) for r in rules[t[4:]]]
        if not tests:
            raise UlfError("there are no tests in this file. A test is a function whose name starts with test_ (in JavaScript and C# also testName or TestName)", 0, "test")
        with tempfile.TemporaryDirectory(prefix="ulf-") as d:
            exe, lines = build(a, src, d)
            prog = Program(exe, lines, src, a.file, a.seconds)
            for n, f in enumerate(tests):
                r = dict(name=f.name, line=f.line, **one(prog, n, f, funcs, a.runs, seed, cli.z3_path()))
                res.append(r)
                if not a.json:
                    report(a, src, r, bool(f.params), seed)
    except UlfError as e:
        if not a.json:
            raise
        problems = [dict(line=x.line, code=x.code, message=x.msg) for x in getattr(e, "errors", [e])]
        print(json.dumps(dict(file=a.file, ok=False, problems=problems, tests=[]), indent=2, ensure_ascii=False))
        return 1
    count = {k: sum(r["result"] == k for r in res) for k in ("ok", "failed", "not run", "skipped")}
    ok = count["ok"] > 0 and not count["failed"] and not count["not run"]
    if a.json:
        code = src.split("\n")
        for r in res:
            at = r.pop("at", 0)
            if at:
                file, near = where(src, at)
                r["failed_at"] = dict(file=file or os.path.basename(a.file), line=near, code_line=code[at - 1].strip())
        print(json.dumps(for_json(dict(file=a.file, ok=ok, seed=seed, passed=count["ok"], failed=count["failed"], not_run=count["not run"], skipped=count["skipped"], tests=res)),
                         indent=2, ensure_ascii=False))
        return int(not ok)
    print(f"{count['ok']} of {len(res) - count['skipped']} tests passed" + "".join(f", {count[k]} {k}" for k in ("failed", "not run", "skipped") if count[k]))
    return int(not ok)


def report(a, src, r, random_, seed):
    from .front import local, where
    name, result = r["name"], r["result"]
    if result == "ok":
        return print(f"ok       {name}" + (f"  ({r['runs']} input{'s' * (r['runs'] > 1)})" if random_ else ""), flush=True)
    if result != "failed":
        return print(f"{result:8} {name}: {r['reason']}", flush=True)
    print(f"FAIL     {name}" + (f"  {cut(', '.join(f'{k} = {written(v)}' for k, v in r['inputs'].items()))}" if random_ else ""))
    file, near = where(src, r["at"])
    path = os.path.join(os.path.dirname(a.file), *file.split("/")) if file else a.file
    print(f"    {path}{f':{near}' if r['at'] else ''}: {local(src, shown(r['reason']))}")
    if r["at"]:
        print(f"        {src.split(chr(10))[r['at'] - 1].strip()}")
    if r.get("note"):
        print(f"    note: {r['note']}")
    if r["output"]:
        print("    it printed:\n" + "\n".join("        " + x for x in cut(r["output"], 2000).split("\n")))
    if random_:
        print(f"    again: ulf test {a.file} --seed {seed}" + (f" --runs {a.runs}" if a.runs != 200 else ""))
    sys.stdout.flush()
