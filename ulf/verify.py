"""Automatic verification. Walks the typed core, and asks the Z3 solver about every possible input.

It proves two kinds of things:
  rules   the programmer's 'requires', 'ensures' and 'invariant' comments
  safety  no overflow, division by zero, bad list position or bad conversion can stop the program

What it does not know, it treats as "could be anything", so a "proved" answer never rests on a guess.
Loops need facts that stay true every round. The verifier tries many simple ones by itself and keeps
only those it can prove. Rules use exact whole-number maths, without overflow.
Not covered: endless loops, running out of memory or stack, C# lists longer than .NET allows, and bugs in Blood, Z3 or ulf itself.
"""
import hashlib
import itertools
import json
import os
import re
import struct
import threading
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from .syslib import SYS, WHY as SYS_WHY
from .argslib import lengths
from .errors import RAISES
from .lower import END, PLACES, S, X, expressions, owner, walk
from .netlib import NET_WHY, REPLY
from .pkglib import PKG_WHY
from .fits import exact
from .iolib import FILE_WHY, JSON_WHY, ODD
from .textlib import CODE, INPUT, TEXT
from .tree import BITS, FLOATS, VALUE, N, RANGE, UlfError, composite, is_opt, key_text, parts, shown

SORT = {"bool": "Bool", "str": "Int", "f64": "(_ FloatingPoint 11 53)", "f32": "(_ FloatingPoint 8 24)"}


def sort(ty): return SORT.get(ty, "Int")
def num(v): return str(v) if v >= 0 else f"(- {-v})"


def fp(v, ty):
    if ty == "f64":
        return f"((_ to_fp 11 53) #x{struct.pack('>d', v).hex()})"
    return f"((_ to_fp 8 24) #x{struct.pack('>f', v).hex()})"


# For the solver a text is only a number. What it knows is what x_const, x_join, ask and size say about it. Its length is a fixed number: tlen0 in whole characters (Python),
# tlen1 in UTF-16 units (JavaScript, C#), tlen2 in bytes (C). Every text has one number of its own: equal numbers mean equal texts.
UNIT = {0: "tlen0", 1: "tlen1", 2: "tlen2", 3: "tlen1", 4: "tlen1"}
# Text operations always give the same answer for the same texts, so they are functions here. Those that differ between languages have one for each.
TEXT_START = "".join(f"(declare-fun tlen{i} (Int) Int)\n" for i in range(3)) + "".join(f"(declare-fun t{n} (Int Int) Bool)\n" for n in ("has", "starts", "ends")) + \
    "".join(f"(declare-fun t{n} (Int) Int)\n" for n in ["show", "num"] + [f"{n}{i}" for n in ("strip", "upper", "lower") for i in CODE.values()]) + \
    "".join(f"(declare-fun t{n} (Int Int) Int)\n" for n in ("join", "find0", "find1", "find2"))


def text_sizes(v): return len(v), len(v.encode("utf-16-le", "surrogatepass")) // 2, len(v.encode("utf-8", "surrogatepass"))


def uses_text(f, types):
    """f: a function, or the Facts about one."""
    return any("str" in t for fields in types.values() for _, t in fields) or any("str" in t for t in [t for _, t in f.params] + [f.ret] + list(getattr(f, "vars", {}).values())) or \
        any(x.op in ("text", "input") or x.ty == "str" for x in list(expressions(getattr(f, "body", []))) + list(expressions([f.requires + f.ensures])))


# What can still go wrong when a try around it catches everything the real language raises there.
CAUGHT = {
    PKG_WHY: "a package does a part of the work here: its answer is trusted, not proved. Its errors are caught, but a crash, or another type than the program says, can still stop the program",
    NET_WHY: "a request can still stop the program here: for an address, header or answer that ulf cannot handle as the real language would. No connection and a timeout are caught, and in Python an error status too",
    FILE_WHY: "a file can still stop the program here: when it is closed already, open twice, or refused for an unusual reason (JavaScript, C#: also when it is not text). A missing file is caught",
    JSON_WHY: "JSON that is correct, but has another shape than this type, can still stop the program here. Broken JSON is caught"}


class Changed(set):
    """Names of variables that a loop may change. only: for structs of which just some fields change, {name: fields}."""


def written(v): return json.dumps(v, ensure_ascii=False) if isinstance(v, str) else str(v).lower()
def listed(inputs): return ", ".join(f"{k} = {written(v)}" for k, v in inputs.items()) or "this call"


def stop(p):
    p.kill()
    try:
        p.stdin.close()  # questions that were not sent yet: new versions of Python complain if they are only forgotten
    except OSError:
        pass
    p.stdout.close()
    p.wait()


class Z3:
    def __init__(self, path):
        self.p = subprocess.Popen([path, "-in"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1 << 16)
        self.frames = [[]]
        self.limit = None
        self.asked = 0

    def send(self, s):
        self.frames[-1].append(s)
        self.p.stdin.write(s + "\n")

    def push(self):
        self.p.stdin.write("(push)\n")
        self.frames.append([])

    def pop(self):
        self.p.stdin.write("(pop)\n")
        self.frames.pop()

    def talk(self, s, p=None):
        p = p or self.p
        p.stdin.write(s + '\n(echo "@@")\n')
        p.stdin.flush()
        out = []
        while True:
            line = p.stdout.readline()
            if not line:
                raise UlfError("the Z3 solver stopped unexpectedly", 0, "verifier")
            if line.strip() == "@@":
                break
            out.append(line)
        text = "".join(out).strip()
        if "(error" in text and "model is not available" not in text:
            raise UlfError(f"internal verifier problem: {text[:300]}", 0, "verifier")
        return text

    def check(self, claims, show, ms):
        """Can all claims be true together? Returns (answer, values of `show`)."""
        self.asked += 1
        ask = "".join(f"(assert {c})\n" for c in claims)
        r = self.talk(f"(push)\n(set-option :timeout {ms})\n{ask}(check-sat)")
        vals = self.talk(f"(get-value ({' '.join(show)}))") if r == "sat" and show else ""
        self.p.stdin.write("(pop)\n")
        return r, vals

    def fresh_check(self, claims, show, ms, path):
        """Ask again from scratch: Z3 has stronger methods when it sees the whole question at once."""
        q = subprocess.Popen([path, "-in"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            body = "\n".join(x for f in self.frames for x in f)
            r = self.talk(f"(set-option :timeout {ms})\n{body}\n" + "".join(f"(assert {c})\n" for c in claims) + "(check-sat)", q)
            return r, self.talk(f"(get-value ({' '.join(show)}))", q) if r == "sat" and show else ""
        finally:
            stop(q)

    def close(self):
        stop(self.p)


def checked_sums(f):
    """Every + - * that is checked while running, in a fixed order: [(expression, times it appears)]."""
    seen = {}

    def visit(v):
        if isinstance(v, (list, tuple)):
            for i in v:
                visit(i)
        elif isinstance(v, N):
            for k, i in v.__dict__.items():
                if k not in ("done", "rules"):
                    visit(i)
        elif isinstance(v, X):
            if v.op == "arith" and v.sym in "+-*" and v.mode != "wrap":
                seen.setdefault(id(v), [v, 0])[1] += 1
            visit(v.a)
    visit(f.body)
    return [tuple(v) for v in seen.values()]


def shape(v, base, seen=None):
    """Code as plain data, with lines counted from `base`: the same for the same function, wherever it stands in the file.
    A part that is used in two places is written once, because it is also one part for the verifier."""
    seen = {} if seen is None else seen
    if isinstance(v, (list, tuple)):
        return [shape(i, base, seen) for i in v]
    if isinstance(v, (set, frozenset)):
        return ["set", *sorted(v)]
    if hasattr(v, "__dict__"):
        if id(v) in seen:
            return {"again": seen[id(v)]}
        seen[id(v)] = len(seen)
        return {k: i - base if k in ("line", "src_line") and i else [n - base for n in i] if k == "said" else shape(i, base, seen) for k, i in v.__dict__.items() if k not in ("done", "proved", "types", "reach", "may", "labels")}  # the prover never looks at the last three: what a function touches, and names in JSON
    return v if isinstance(v, (int, str, bool, type(None))) else [type(v).__name__, repr(v)]


def digest(*what): return hashlib.sha256(json.dumps(what).encode()).hexdigest()


class Facts:
    """All that a proof may know about a function it calls. What is not here cannot be used by accident, so it cannot be missing from the name of a stored proof."""
    def __init__(self, g):
        self.name, self.params, self.ret, self.requires, self.ensures = g.name, g.params, g.ret, g.requires, g.ensures
        self.changes, self.grows, self.throws = g.changes, g.grows, g.throws
        self.line = g.line  # only to count the lines of its rules from here

    def shape(self): return shape([self.name, self.params, self.ret, self.requires, self.ensures, self.changes, self.grows, self.throws], self.line)


class Missing(Exception):
    """A proof used a type that is not in the name it would be stored under."""


class Types(dict):
    def __missing__(self, name):
        raise Missing(name)


def moved(r, by):
    """The same result for a function that starts `by` lines lower."""
    if by:
        r["line"] += by
        r["said"], r["loops"] = [n + by for n in r["said"]], [n + by for n in r["loops"]]
        for i in r["items"]:
            i["line"] += by
    return r


class State:
    """One set of paths through the code: when it happens (p) and what each variable holds."""
    def __init__(self, p, env, exact):
        self.p, self.env, self.exact = p, env, exact

    def copy(self): return State(self.p, dict(self.env), self.exact)


class Verifier:
    def __init__(self, funcs, tops, path, ms=2000, budget=40):
        self.funcs, self.tops, self.path, self.ms = funcs, tops, path, ms
        self.deadline = time.time() + budget
        self.results, self.types, self.shapes = [], None, {}
        self.timed = False  # True when another time limit could give another answer
        self.complete = True  # False when a time limit may have changed an answer

    def one(self, f, cache=None):
        """The result for one function, from the cache when nothing that its proof can see has changed."""
        called = {x.fn: Facts(self.funcs[x.fn]) for x in expressions(f.body) if x.op == "call"}
        known = [self.program, shape(f, f.line), [called[n].shape() for n in sorted(called)]]
        types = self.used_types(f.types, json.dumps(known))
        key = digest(known, [[n, shape(fields, 0)] for n, fields in types.items()])
        # The proof sees only `called` and `types`, and all of that is in `key`.
        r = cache and (cache.find_proof(key) or cache.find_proof(digest(key, self.ms)))
        store = bool(cache)
        if not r:
            try:
                v = Verifier(called, [], self.path, self.ms, self.deadline - time.time())
                v.types = types
                r = v.solve(f)
            except Missing:  # prove it with everything in sight, and remember nothing
                v, store = Verifier(self.funcs, [], self.path, self.ms, self.deadline - time.time()), False
                r = v.solve(f)
            if not v.complete:
                self.complete = store = False
            r = moved(json.loads(json.dumps(r)), -f.line)
            if store:  # a result that no time limit touched is good for every time limit
                cache.store_proof(digest(key, self.ms) if v.timed else key, r)
        if any(i["verdict"] == "unproven" for i in r["items"]) or not r["ends"]:
            # What the solver left open is tried out with many inputs. That runs the called code too, so here the code counts as well.
            again = digest(key, r, [self.shape_of(n) for n in self.reach(f)]) if store else None
            got = cache.find_proof(again) if store else None
            if got:
                r = got
            else:
                from .same import really_breaks
                r = moved(r, f.line)
                really_breaks(f, self.funcs, r["items"], r["ends"])
                r["items"].sort(key=lambda i: i["line"])
                r = moved(r, -f.line)
                if store:
                    cache.store_proof(again, r)
        return moved(r, f.line)

    def solve(self, f):
        r = self.function(f)
        r["answer"] = {"kind": "unknown"} if r["top"] or r["never"] else self.answers(f)
        return r

    def shape_of(self, name):
        if name not in self.shapes:
            self.shapes[name] = digest(shape(self.funcs[name], self.funcs[name].line))
        return self.shapes[name]

    def used_types(self, types, text):
        """The types whose names appear in this text, and all types inside them."""
        words, out = set(re.findall(r"\w+", text)), Types()
        todo = [n for n in types if n in words]
        while todo:
            n = todo.pop()
            if n not in out:
                out[n] = types[n]
                todo += [m for _, t in types[n] for m in re.findall(r"\w+", t) if m in types]
        return Types(sorted(out.items()))

    def reach(self, f):
        seen, todo = set(), [f]
        while todo:
            for n in {x.fn for x in expressions(todo.pop().body) if x.op == "call"} - seen:
                seen.add(n)
                todo.append(self.funcs[n])
        return sorted(seen)

    def run(self, cache=None):
        from .cache import identity, own_code
        self.program = [own_code(), identity(self.path)] if cache else []
        threading.stack_size(256 * 1024 * 1024)  # deeply nested code needs as much room here as in the main thread
        every = list(self.funcs.values()) + [t for t in self.tops if t]
        with ThreadPoolExecutor(max(1, min(6, (os.cpu_count() or 2) // 2))) as ex:  # the work happens in Z3, one process each
            self.results = list(ex.map(lambda f: self.one(f, cache), every))
        for r in self.results:  # only now, because the called function may have moved
            for i in r["items"]:
                i["what"] = re.sub(r"\(rule (\w+):(-?\d+)\)", lambda m: f"(line {self.funcs[m.group(1)].line + int(m.group(2))})", i["what"])
        # A proof that uses another function's 'ensures' is only as good as that function's own proof.
        by_name = {r["name"]: r for r in self.results}
        again = True
        while again:
            again = False
            for r in self.results:
                weak = [c for c in r["calls"] if by_name[c]["rests"] and self.funcs[c].ensures]
                if weak and not r["weak"]:
                    r["weak"], again = weak, True
                    r["rests"] = True
        # A function ends if its loops end, and everything it calls ends without coming back to it.
        ends, again = set(), True
        while again:
            again = False
            for r in self.results:
                if r["ends"] and r["name"] not in ends and all(c in ends for c in r["calls"]):
                    ends.add(r["name"])
                    again = True
        for r in self.results:
            r["ends"] = r["name"] in ends
        return self.results

    # ---- built values. A list is (items, length), a dictionary (which keys, values, length), a struct one value per field.
    # Inside a list or a dictionary such a value is packed into one term of its own Z3 type.

    def no_texts(self):
        """Nothing is known about any text yet."""
        self.words, self.says, self.joined, self.known, self.asked, self.told, self.sized = {}, {}, {}, [], [], {}, False

    def declare_types(self, f):
        """Z3 types for everything that can be an item in this function."""
        self.ruled = {name: rules for name, _, rules in f.ruled}
        self.f_plan = dict(f.plan)
        self.with_fields = {name for name, base, _ in f.ruled if base is None}
        self.packs, self.slot_keys, self.terms = {}, {}, {}
        self.no_texts()
        self.types = f.types if self.types is None else self.types
        tys = {t for _, t in f.params} | {f.ret} | set(f.vars.values()) | {x.ty for x in expressions(f.body)} | {x.ty for x in expressions([f.requires + f.ensures])}
        for g in (self.funcs[x.fn] for x in expressions(f.body) if x.op == "call"):
            tys |= {t for _, t in g.params} | {g.ret} | {x.ty for x in expressions([g.requires + g.ensures])}
        for t in sorted(tys):
            if composite(t):
                self.pack_type(t)

    def inside(self, ty):
        """The parts of a built type, as [(type or None, Z3 type)]."""
        if ty.startswith("list"):
            return [(None, f"(Array Int {self.pack_type(ty[5:-1])})"), (None, "Int")]
        if ty.startswith("dict"):
            return [(None, "(Array Int Bool)"), (None, f"(Array Int {self.pack_type(parts(ty)[1])})"), (None, "Int")]
        return [(t, self.pack_type(t)) for _, t in self.types[ty[4:]]]

    def pack_type(self, ty):
        if not composite(ty):
            return sort(ty)
        if ty not in self.packs:
            fields = self.inside(ty)
            k = len(self.packs)
            self.z.send(f"(declare-datatypes ((T{k} 0)) (((mk{k} {' '.join(f'(s{k}_{i} {srt})' for i, (_, srt) in enumerate(fields))}))))")
            self.packs[ty] = k
        return f"T{self.packs[ty]}"

    def pack(self, ty, v):
        if not composite(ty):
            return v
        self.pack_type(ty)
        return f"(mk{self.packs[ty]} {' '.join(self.pack(t, p) if t else p for (t, _), p in zip(self.inside(ty), v))})"

    def unpack(self, ty, t):
        if not composite(ty):
            return t
        self.pack_type(ty)
        return tuple(self.unpack(it, f"(s{self.packs[ty]}_{i} {t})") if it else f"(s{self.packs[ty]}_{i} {t})" for i, (it, _) in enumerate(self.inside(ty)))

    def read(self, st, ty, t):
        """An item taken out of a list or dictionary, with what is true for every value of its type."""
        v = self.new(self.pack_type(ty))
        self.fact(st, f"(= {v} {t})")
        v = self.unpack(ty, v)
        self.typed(st, ty, v)
        return v

    def typed(self, st, ty, v):
        if ty in RANGE:
            self.fact(st, self.in_range(ty, v))
        elif ty[:5] in ("list[", "dict["):
            self.fact(st, f"(<= 0 {v[-1]} 4611686018427387904)")
        elif composite(ty):
            for (_, t), p in zip(self.types[ty[4:]], v):
                self.typed(st, t, p)

    def fresh(self, ty):
        if not composite(ty):
            return self.new(sort(ty))
        return tuple(self.fresh(t) if t else self.new(srt) for t, srt in self.inside(ty))

    def equal(self, a, b):
        return f"(and true {' '.join(self.equal(x, y) for x, y in zip(a, b))})" if isinstance(a, tuple) else f"(= {a} {b})"

    def keep(self, st, ty, v):
        """The same value under new, short names."""
        out = self.fresh(ty)
        self.fact(st, self.equal(out, v))
        return out

    # Places inside a variable, like a.b[i].c. self.terms remembers keys and positions, so that each is worked out once.

    def keys(self, st, x):
        """Work out every key and position in a place, from the variable outwards."""
        chain = []
        while x.op in ("pick", "field", "dget"):
            chain.append(x)
            x = x.a[0]
        if x.op == "idx":
            self.terms[id(x)] = self.x(x.a[0], st)
        for y in reversed(chain):
            if y.op != "field":
                self.terms[id(y)] = self.x(y.a[1], st)

    def visit(self, st, x, last=True):
        """The value at a place, after its keys are known. last=False: a key that is not there yet is fine."""
        if x.op == "idx":
            self.terms[id(x)] = t = self.bounds(st, st.env[x.a_name][1], self.terms[id(x)], x.py, x.a[0], x.line)
            return self.read(st, x.ty, f"(select {st.env[x.a_name][0]} {t})")
        if x.op == "field":
            return self.visit(st, x.a[0])[[f for f, _ in self.types[x.a[0].ty[4:]]].index(x.f)]
        if x.op == "pick":
            arr, n = self.visit(st, x.a[0])
            self.terms[id(x)] = t = self.bounds(st, n, self.terms[id(x)], x.py, x.a[1], x.line)
            return self.read(st, x.ty, f"(select {arr} {t})")
        if x.op == "dget":
            d, k = self.visit(st, x.a[0]), self.terms[id(x)]
            if not last:
                return d
            self.need(st, f"(select {d[0]} {k})", x.line, "this key may be missing from the dictionary")
            self.fact(st, f"(=> (select {d[0]} {k}) (<= 1 {d[2]}))")
            return self.read(st, x.ty, f"(select {d[1]} {k})")
        return self.x(x, st)

    def replace(self, st, x, new):
        """Put a new value at a place that was visited before."""
        if x.op in ("var", "listref"):
            st.env[x.a_name] = new
            return
        if x.op == "idx":
            arr, n = st.env[x.a_name]
            st.env[x.a_name] = self.keep(st, f"list[{x.ty}]", (f"(store {arr} {self.terms[id(x)]} {self.pack(x.ty, new)})", n))
            return
        old, ty = self.now(st, x.a[0]), x.a[0].ty
        if x.op == "field":
            i = [f for f, _ in self.types[ty[4:]]].index(x.f)
            return self.replace(st, x.a[0], old[:i] + (new,) + old[i + 1:])
        at = 0 if x.op == "pick" else 1
        put = f"(store {old[at]} {self.terms[id(x)]} {self.pack(x.ty, new)})"
        self.replace(st, x.a[0], self.keep(st, ty, old[:at] + (put,) + old[at + 1:]))

    def now(self, st, x):
        """What a visited place holds, without asking again if it exists."""
        if x.op in ("var", "listref"):
            return st.env[x.a_name]
        if x.op == "idx":
            return self.unpack(x.ty, f"(select {st.env[x.a_name][0]} {self.terms[id(x)]})")
        v = self.now(st, x.a[0])
        if x.op == "field":
            return v[[f for f, _ in self.types[x.a[0].ty[4:]]].index(x.f)]
        return self.unpack(x.ty, f"(select {v[0 if x.op == 'pick' else 1]} {self.terms[id(x)]})")

    def s_put(self, s, st):
        v = self.x(s.x, st) if s.x is not None and s.value_first else None
        self.keys(st, s.to)
        if s.x is not None and not s.value_first:
            v = self.x(s.x, st)
        to, how = s.to, s.how
        if how in ("append", "clear") or to.op != "dget":
            old = self.visit(st, to)
            if how == "append":
                v = self.keep(st, to.ty, (f"(store {old[0]} {old[1]} {self.pack(s.x.ty, v)})", f"(+ {old[1]} 1)"))
                self.fact(st, f"(<= {v[1]} 4611686018427387904)")  # memory runs out long before this
            elif how == "clear":
                v = self.empty(st, to.ty)
            self.replace(st, to, v)
            return st
        d, k = self.visit(st, to, False), self.terms[id(to)]
        self.replace(st, to.a[0], self.change(st, to.a[0].ty, d, k, v, how, s.line))
        return st

    def empty(self, st, ty):
        d = self.fresh(ty)
        self.fact(st, f"(and (= {d[0]} ((as const (Array Int Bool)) false)) (= {d[2]} 0))")
        return d

    def change(self, st, ty, d, k, v, how, line):
        has = f"(select {d[0]} {k})"
        self.fact(st, f"(=> {has} (<= 1 {d[2]}))")
        if ty.startswith("dict[str"):
            st.exact = False
        if how == "add":
            self.need(st, f"(not {has})", line, "this key may already be in the dictionary")
        if how == "del":
            self.need(st, has, line, "this key may be missing from the dictionary")
        if how in ("set", "add"):
            new = self.keep(st, ty, (f"(store {d[0]} {k} true)", f"(store {d[1]} {k} {self.pack(parts(ty)[1], v)})", f"(ite {has} {d[2]} (+ {d[2]} 1))"))
            self.fact(st, f"(<= {new[2]} 4611686018427387904)")
            return new
        return self.keep(st, ty, (f"(store {d[0]} {k} false)", d[1], f"(ite {has} (- {d[2]} 1) {d[2]})"))

    def x_ref(self, x, st, a):
        self.keys(st, a)
        return self.visit(st, a)

    def x_field(self, x, st, a):
        v = self.x(a, st)[[f for f, _ in self.types[a.ty[4:]]].index(x.f)]
        return v

    def x_make(self, x, st, *vals): return tuple(self.x(v, st) for v in vals)
    def x_copy(self, x, st, a): return self.x(a, st)

    def x_dict(self, x, st, *items):
        d = self.empty(st, x.ty)
        for k, v in zip(items[::2], items[1::2]):
            d = self.change(st, x.ty, d, self.x(k, st), self.x(v, st), "add" if x.adds else "set", x.line)
        return d

    def held(self, st, d, a, k):
        """Is this key in the dictionary?"""
        if a.ty.startswith("dict[str"):
            st.exact = False
        self.fact(st, f"(=> (select {d[0]} {k}) (<= 1 {d[2]}))")
        return f"(select {d[0]} {k})"

    def x_dget(self, x, st, a, k):
        d, k = self.x(a, st), self.x(k, st)
        self.need(st, self.held(st, d, a, k), x.line, "this key may be missing from the dictionary")
        return self.read(st, x.ty, f"(select {d[1]} {k})")

    def x_dgetor(self, x, st, a, k, v):
        d, k, v = self.x(a, st), self.x(k, st), self.x(v, st)
        return self.read(st, x.ty, f"(ite {self.held(st, d, a, k)} (select {d[1]} {k}) {self.pack(x.ty, v)})")

    def x_dhas(self, x, st, a, k):
        d, k = self.x(a, st), self.x(k, st)
        return self.held(st, d, a, k)

    def x_dslots(self, x, st, a):
        st.exact = False
        r = self.anything(st, x.ty)
        self.fact(st, f"(= {r[1]} {self.x(a, st)[2]})")
        return r

    x_dkeys = x_dvals = x_dslots

    def slot(self, st, a, i):
        """The key at the place where a loop over a dictionary is now. It is surely in the dictionary: nothing is removed during the loop."""
        self.x(i, st)
        st.exact = False
        at = (i.a_name, st.env[i.a_name][0], st.env[i.a[0].a_name])
        if at not in self.slot_keys:
            self.slot_keys[at] = self.anything(st, parts(a.ty)[0])
        d, k = self.x(a, st), self.slot_keys[at]
        if parts(a.ty)[0] in RANGE:
            self.fact(st, self.in_range(parts(a.ty)[0], k))
        self.fact(st, f"(and (select {d[0]} {k}) (<= 1 {d[2]}))")
        return d, k

    def x_dkey(self, x, st, a, i): return self.slot(st, a, i)[1]

    def x_dval(self, x, st, a, i):
        d, k = self.slot(st, a, i)
        return self.read(st, x.ty, f"(select {d[1]} {k})")

    def x_dsame(self, x, st, a, b):
        self.need(st, f"(= {self.x(a, st)} {self.x(b, st)})", x.line, "a key can be added to the dictionary while looping over it")
        return "true"

    # ---- symbols

    def new(self, srt, hint="v"):
        self.n += 1
        s = f"{hint}!{self.n}"
        self.z.send(f"(declare-const {s} {srt})")
        return s

    def fact(self, st, c):
        if c != "true":
            self.z.send(f"(assert (=> {st.p} {c}))" if st.p != "true" else f"(assert {c})")

    def name(self, st, ty, term):
        if len(term) < 30:
            return term
        s = self.new(sort(ty))
        self.fact(st, f"(= {s} {term})")
        return s

    def in_range(self, ty, t):
        lo, hi = RANGE[ty]
        return f"(<= {num(lo)} {t} {num(hi)})"

    def anything(self, st, ty, hint="v"):
        """A value about which nothing is known, except its type."""
        if ty.startswith("rec:"):
            return tuple(self.anything(st, t, f"{hint}.{f}") for f, t in self.types[ty[4:]])
        if ty.startswith("dict"):
            has, val, n = self.new("(Array Int Bool)", hint), self.new(self.inside(ty)[1][1], hint), self.new("Int", hint + ".len")
            self.fact(st, f"(<= 0 {n} 4611686018427387904)")
            return (has, val, n)
        if ty.startswith("list"):
            arr, n = self.new(f"(Array Int {self.pack_type(ty[5:-1])})", hint), self.new("Int", hint + ".len")
            self.fact(st, f"(<= 0 {n} 4611686018427387904)")
            return (arr, n)
        s = self.new(sort(ty), hint)
        if ty in RANGE:
            self.fact(st, self.in_range(ty, s))
        if ty == "str" and getattr(self.z, "text", False):
            self.nothing(s)
        return s

    def unknown(self, st, ty):
        st.exact = False
        if self.math and ty in RANGE:  # numbers in rules have no size limit, so nothing at all is known
            return self.new("Int")
        return self.anything(st, ty)

    def opaque(self, st, ty, what, *terms):
        """The result of an operation the solver is not told about."""
        return self.unknown(st, ty)

    # ---- questions

    def need(self, st, goal, line, what, kind="safety"):
        """Ask whether `goal` always holds here. Afterwards it is assumed, because the program stops otherwise.
        Returns True only when it was asked and proved."""
        proved = goal == "true"
        if not self.math and not self.quiet and goal != "true":
            key = (line, what)
            show = [t for _, t in self.shown]
            claims = [st.p, f"(not {goal})"]
            r, vals = "unknown", ""
            if time.time() < self.deadline:
                r, vals = self.z.check(claims, show, self.ms)
                if r == "unknown" and time.time() < self.deadline:
                    r, vals = self.z.fresh_check(claims, show, self.ms * 2, self.path)
            self.count += 1
            if r == "unknown":
                self.unsure = True
            proved = r == "unsat"
            if not proved:
                broken = r == "sat" and st.exact
                old = self.found.get(key)
                if old is None or (broken and old["verdict"] != "broken"):
                    inputs = self.inputs(vals) if broken else {}
                    returned = inputs.pop("result", None)  # no input can have this name
                    self.found[key] = {"line": line, "what": what, "kind": kind, "verdict": "broken" if broken else "unproven", "inputs": inputs,
                                       "returned": returned, "example": listed(inputs) + ("" if returned is None else f" gives result = {written(returned)}")}
        if not self.math:
            self.fact(st, goal)
        return proved and not self.math and not self.quiet

    def inputs(self, vals):
        got = dict(re.findall(r"\(\s*([^\s()]+!\d+)\s+(\(-\s+\d+\)|-?\d+|true|false)\s*\)", vals))
        out = {}
        for label, t in self.shown:
            v = got.get(t, t if re.fullmatch(r"\(- \d+\)|\d+|true|false", t) else None)
            if v is not None:
                v = re.sub(r"[()\s]", "", v)
                out[label] = v == "true" if v in ("true", "false") else int(v)
        sizes = {k[1:]: out.pop(k) for k in list(out) if k[0] == "\0"}
        made = {}
        for k, n in sizes.items():
            if k in out:
                out[k] = self.sample(out[k], n, made)
        return out

    def sample(self, number, size, made):
        """A real text for a number that the solver chose: the text of a constant, or a new one that differs from all others."""
        if number not in made:
            word = self.says.get(str(number))
            if word is None or self.sized and size != text_sizes(word)[int(UNIT[CODE[self.f.lang]][-1])]:
                many = ("".join(p) for n in ([min(size, 40)] if self.sized else range(1, 9)) for p in itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=n))
                word = next((w for w in many if w not in self.words and w not in made.values()), "?")
                if self.sized and size > 40:
                    word = f"{word}... ({size} long)"
            made[number] = word
        return made[number]

    def holds(self, st, goal):
        """Quick yes/no used while searching for loop facts."""
        r = "unknown"
        if time.time() <= self.deadline:
            r = self.z.check([st.p, f"(not {goal})"], [], 300)[0]
        if r == "unknown":
            self.unsure = True
        return r == "unsat"

    # ---- functions

    def start(self, f):
        """Any inputs that the 'requires' rules allow."""
        st = State("true", {}, True)
        self.shown = []
        for p, ty in f.params:
            label = re.sub(r"__u\d+$", "", p)
            v = self.anything(st, ty, "a_" + label)
            st.env[p] = v
            if "dict" in ty or ty.startswith("rec:") and "dict" in str(self.types):
                st.exact = False  # an example could have keys that do not match its size
            self.example(label, ty, v)
        self.entry = dict(st.env)
        for r in f.requires:
            self.fact(st, self.rule(r, st))
        for p, ty in f.given_types:
            self.given(st, ty, st.env[p])
        return st

    def given(self, st, ty, v):
        """The rules of the types inside this input."""
        name = ty[4:]
        if name in self.ruled and (ty[:4] == "fit:" or name in self.with_fields):
            for r in self.ruled[name]:
                self.fact(st, self.rule(r, State(st.p, self.parts_of(name, v), st.exact)))
        if ty[:4] == "rec:" and not is_opt(ty):
            for (_, t), part in zip(self.f_plan.get(name, ()), v):
                self.given(st, t, part)

    def nothing_fits(self):
        r = self.z.check([], [], self.ms)[0]
        self.timed |= r == "unknown"
        return r == "unsat"

    def impossible_types(self, f):
        """A type that no value fits: everything would be true about it, so nothing about it means anything."""
        self.entry = {}
        for name, rules in self.ruled.items():
            self.z.push()
            st = State("true", {}, True)
            v = self.anything(st, "rec:" + name if name in self.with_fields else next(b for n, b, _ in f.ruled if n == name))
            for r in rules:
                self.fact(st, self.rule(r, State("true", self.parts_of(name, v), True)))
            if self.nothing_fits():
                line = rules[-1].src_line
                self.found[(line, "always")] = {"line": line, "kind": "rule", "verdict": "broken", "example": "", "inputs": {}, "returned": None,
                                                "what": f"no value can ever follow the 'always' rules of '{shown(name)}'"}
            self.z.pop()

    def example(self, label, ty, v):
        """What an example of a broken rule can show."""
        if ty.startswith("list"):
            self.shown.append((f"length of {label}", v[1]))
        elif ty.startswith("rec:"):
            for (f, t), p in zip(self.types[ty[4:]], v):
                if f != ODD:
                    self.example(label + (f'["{key_text(f)}"]' if key_text(f) != f else "." + f), t, p)
        elif ty in RANGE or ty == "bool":
            self.shown.append((label, v))
        elif ty == "str" and getattr(self.z, "text", False):
            n = self.new("Int")
            self.z.send(f"(assert (= {n} ({UNIT[CODE[self.f.lang]]} {v})))")
            self.shown += [(label, v), ("\0" + label, n)]  # which text, and how long it is

    def answers(self, f):
        """Do the rules allow one answer for each input, or several? A proof says little when even 'return 0' passes the rules.
        This only informs. It has its own solver, so it cannot change a proof."""
        if not f.ensures:
            return {"kind": "no rule"}
        if f.changes or not (f.ret in RANGE or f.ret in FLOATS or f.ret == "bool"):
            return {"kind": "unknown"}
        if time.time() > self.deadline:
            self.complete = False
            return {"kind": "unknown"}
        self.z, self.f, self.n, self.math, self.quiet, self.loops = Z3(self.path), f, 0, False, 0, []
        try:
            if uses_text(f, f.types if self.types is None else self.types):
                self.z.send(TEXT_START)
                self.z.text = True
            self.declare_types(f)
            st = self.start(f)
            one, two = self.anything(st, f.ret), self.anything(st, f.ret)
            kept = lambda answer: [self.rule(r, st, None, answer) for r in f.ensures]
            claims = kept(one) + kept(two) + [f"(not (= {one} {two}))"]
            self.shown += [("result", one), ("result 2", two)]
            show = [t for _, t in self.shown]
            bools = {v for p, v in st.env.items() if self.type_of(p) == "bool"} | ({one, two} if f.ret == "bool" or f.ret in FLOATS else set())
            small = [f"(<= (- 10) {t} 10)" for _, t in self.shown if t not in bools] if not any("rec:" in t for _, t in f.params) else []
            r, vals = self.z.check(claims + small, show, 300)  # an example with small numbers is easier to read
            if r != "sat":
                r, vals = self.z.check(claims, show, 500)
            if r == "unknown":
                r, vals = self.z.fresh_check(claims, show, 1000, self.path)
            if r != "sat" or not st.exact:
                return {"kind": "exact" if r == "unsat" else "unknown"}
            inputs = self.inputs(vals)
            both = [inputs.pop(k) for k in ("result", "result 2") if k in inputs]
            word = {"true": "True", "false": "False"} if f.lang == "python" else {}
            tries = [("true", word.get("true", "true")), ("false", word.get("false", "false"))] if f.ret == "bool" else (
                [("0", "0"), ("1", "1")] if f.ret in RANGE else [(fp(0.0, f.ret), "0.0")])
            tries += [(st.env[p], re.sub(r"__u\d+$", "", p)) for p, ty in f.params if ty == f.ret]
            stub = next((text for t, text in tries if self.z.check([f"(not (and true {' '.join(kept(t))}))"], [], 300)[0] == "unsat"), None)
            return {"kind": "loose", "inputs": inputs, "answers": sorted(both), "stub": stub}
        finally:
            self.z.close()

    def function(self, f):
        self.z = Z3(self.path)
        self.f, self.n, self.count, self.found = f, 0, 0, {}
        self.math, self.quiet, self.loops, self.calls = False, 0, [], set()
        self.tries, self.caught = [], {}  # kinds of errors that the blocks around this place catch, and what each caught error can be
        self.unsure, vacuous, self.sums, self.ends = False, False, {}, True
        try:
            types = f.types if self.types is None else self.types
            if uses_text(f, types) or any(uses_text(g, types) for g in self.funcs.values()):
                self.z.send(TEXT_START)
                self.z.text = True
            self.declare_types(f)
            self.impossible_types(f)
            vacuous = bool(self.found)
            st = self.start(f)
            if not vacuous and (f.requires or f.ruled) and self.nothing_fits():
                vacuous = True
                line = f.requires[0].src_line if f.requires else f.said[0]
                self.found[(line, "requires")] = {
                    "line": line, "kind": "rule", "verdict": "broken", "example": "", "inputs": {},
                    "what": "these 'requires' rules can never all be true" + (" (with the 'always' rules of the types)" if f.ruled else ""), "returned": None}
            end = self.block(f.body, st)
            if end and f.ret == "void":
                self.finish(f, end, None)
        finally:
            self.z.close()
        self.timed |= self.unsure
        if not self.ends and time.time() > self.deadline or self.unsure and self.found:  # everything proved is final, however many guesses ran out of time
            self.complete = False
        items = sorted(self.found.values(), key=lambda d: d["line"])
        rules = [i for i in items if i["kind"] == "rule"]
        nodes = checked_sums(f)
        free = [i for i, (x, times) in enumerate(nodes) if all(self.sums.get(id(x), [False])) and len(self.sums[id(x)]) >= times]
        said = [r.src_line for r in f.requires + f.ensures] + [r.src_line for s in walk(f.body) if s.k == "while" for r in s.rules] + f.said
        return {"name": f.name, "top": f.top, "ends": self.ends, "sums": len(nodes), "free": free, "said": sorted(set(said)), "line": f.line, "checks": self.count, "items": items, "calls": sorted(self.calls),
                "rules": len(f.requires) + len(f.ensures) + sum(len(s.rules) for s in walk(f.body) if s.k == "while"),
                "loops": sorted({s.line for s in walk(f.body) if s.k == "while"}), "never": vacuous, "raises": bool(f.throws - {0}), "exits": any(s.k == "exit" for s in walk(f.body)),
                "rests": bool(rules) or vacuous, "weak": []}

    def rule(self, r, st, entry=None, result=None):
        saved = self.math, self.entry, getattr(self, "result", None)
        self.math, self.entry, self.result = True, entry or self.entry, result
        t = self.x(r, st)
        self.math, self.entry, self.result = saved
        return t

    def finish(self, f, st, result):
        shown = self.shown
        if f.ensures and not self.quiet and (f.ret in RANGE or f.ret in ("bool", "str")):
            if not re.fullmatch(r"[^\s()]+|\(- \d+\)", result):  # examples can only show a named value
                s = self.new(sort(f.ret))
                self.z.send(f"(assert (= {s} {result}))")
                result = s
            self.shown = list(shown)
            self.example("result", f.ret, result)
        for r in f.ensures:
            self.need(st, self.rule(r, st, None, result), r.src_line, "this 'ensures' does not always hold", "rule")
        self.shown = shown

    # ---- statements return the state after them, or None when the path has left

    def block(self, body, st):
        for s in body:
            if st is None:
                return None
            st = getattr(self, "s_" + s.k)(s, st)
        return st

    def merge(self, states):
        states = [s for s in states if s]
        if len(states) < 2:
            return states[0] if states else None
        p = self.new("Bool", "p")
        self.z.send(f"(assert (= {p} (or {' '.join(s.p for s in states)})))")
        env = {}
        for k in states[0].env:
            vals = [s.env.get(k) for s in states]
            if any(v is None for v in vals):
                continue
            if all(v == vals[0] for v in vals):
                env[k] = vals[0]
                continue
            ty = self.type_of(k)
            if composite(ty):
                env[k] = self.join(states, vals, ty)
            else:
                env[k] = self.new(sort(ty))
                for s, v in zip(states, vals):
                    self.fact(s, f"(= {env[k]} {v})")
        return State(p, env, all(s.exact for s in states))

    def join(self, states, vals, ty):
        """One value that is, on each path, the value from that path. Parts that are the same everywhere stay as they are."""
        out = []
        for i, (t, srt) in enumerate(self.inside(ty)):
            each = [v[i] for v in vals]
            if all(v == each[0] for v in each):
                out.append(each[0])
            elif t and composite(t):
                out.append(self.join(states, each, t))
            else:
                out.append(self.new(srt))
                for s, v in zip(states, each):
                    self.fact(s, f"(= {out[-1]} {v})")
        return tuple(out)

    def type_of(self, k):
        return self.f.vars.get(k) or dict(self.f.params)[k]

    def when(self, st, c, yes=True):
        p = self.new("Bool", "p")
        c = c if yes else f"(not {c})"
        self.z.send(f"(assert (= {p} (and {st.p} {c})))")
        return State(p, dict(st.env), st.exact)

    def s_assign(self, s, st):
        v = self.x(s.x, st)
        st.env[s.name] = v if isinstance(v, tuple) else self.name(st, s.x.ty, v)
        return st

    def position(self, st, name, i, py, line):
        n, t = self.value(name, st)[1], self.x(i, st)
        return self.bounds(st, n, t, py, i, line)

    def value(self, name, st): return self.result if name == "result" and self.math else st.env[name]

    def bounds(self, st, n, t, py, i, line):
        if py:
            if i.op != "const" or i.v < 0:
                t = self.name(st, "i64", f"(ite (< {t} 0) (+ {t} {n}) {t})")
        self.need(st, f"(and (<= 0 {t}) (< {t} {n}))", line, "this list position can be outside the list")
        return t

    def s_setidx(self, s, st):
        if s.value_first:
            v, i = self.x(s.x, st), self.position(st, s.name, s.i, s.py, s.line)
        else:
            i, v = self.position(st, s.name, s.i, s.py, s.line), self.x(s.x, st)
        arr, n = st.env[s.name]
        new = self.new(f"(Array Int {self.pack_type(s.x.ty)})")
        self.fact(st, f"(= {new} (store {arr} {i} {self.pack(s.x.ty, v)}))")
        st.env[s.name] = (new, n)
        return st

    def s_append(self, s, st):
        v = self.x(s.x, st)
        arr, n = st.env[s.name]
        new, m = self.new(f"(Array Int {self.pack_type(s.x.ty)})"), self.new("Int")
        self.fact(st, f"(and (= {new} (store {arr} {n} {self.pack(s.x.ty, v)})) (= {m} (+ {n} 1)))")
        self.fact(st, f"(<= {m} 4611686018427387904)")  # memory runs out long before this
        st.env[s.name] = (new, m)
        return st

    def s_if(self, s, st):
        c = self.name(st, "bool", self.x(s.c, st))
        return self.merge([self.block(s.t, self.when(st, c)), self.block(s.f, self.when(st, c, False))])

    def loose(self, throws):
        """The kinds that no handler in this function catches. 0 is not a real one."""
        return set(throws) - {0} - set().union(*self.tries)

    def escapes(self, st, throws, line):
        if self.f.top and self.loose(throws):
            self.maybe_stops(st, line, "nothing catches the error that can happen here, so it can stop the program")

    def s_raise(self, s, st):
        if s.x is not None:
            self.x(s.x, st)
        self.escapes(st, self.caught.get(s.name, ()) if s.again else {s.what}, s.line)

    def s_exit(self, s, st):
        self.x(s.x, st)

    def s_halt(self, s, st):
        """A failed assert: show that no input comes here. The path ends, so behind the assert its condition is known."""
        if s.x is not None and s.x.op != "const":
            exact = st.exact
            self.x(s.x, st)
            st.exact = exact  # the input that leads here is known, whatever the text says
        self.need(st, "false", s.line, "this assert can fail")

    def s_try(self, s, st):
        hits = [h for h in s.handlers if h.hit]
        if not hits:
            return self.block(s.other, self.block(s.body, st))
        # The body and the handlers get conditions of their own: 'went well' and 'went wrong here'. The solver may pick them freely, so
        # everything in the body is asked for every input. But what is known because the body went on is never used in a handler.
        def part():
            p = self.new("Bool", "p")
            self.z.send(f"(assert (=> {p} {st.p}))")
            return State(p, dict(st.env), st.exact)
        mod, grow = self.touched(S("part", s.line, body=s.body, update=[], c=[]))
        self.tries.append(set().union(*(h.hit for h in hits)))
        end = self.block(s.body, part())
        self.tries.pop()
        ends = [self.block(s.other, end)]
        for h in hits:
            here = self.havoc(part(), mod, grow)  # the error can come at any moment, so all that the body changes is unknown
            here.env[h.name] = self.new("Int")
            self.caught[h.name] = h.hit
            ends.append(self.block(h.body, here))
        return self.merge(ends)

    def s_break(self, s, st):
        self.loops[-1][0].append(st)

    def s_continue(self, s, st):
        self.loops[-1][1].append(st)

    def s_return(self, s, st):
        v = None if s.x is None else self.x(s.x, st)
        self.finish(self.f, st, v)

    def s_print(self, s, st):
        for p in s.parts:
            if not isinstance(p, str):
                self.x(p, st)
        return st

    def s_expr(self, s, st):
        self.x(s.x, st)
        return st

    # ---- loops

    def touched(self, s):
        mod, grow = Changed(), set()
        fields, whole = {}, set()  # structs: which fields, and which may change completely

        def inside(place):
            chain = [place]
            while chain[-1].op in ("pick", "field", "dget"):
                chain.append(chain[-1].a[0])
            name = chain[-1].a_name
            mod.add(name)
            if len(chain) > 1 and chain[-1].op == "var" and chain[-2].op == "field":
                fields.setdefault(name, set()).add(chain[-2].f)
            else:
                whole.add(name)
        for n in walk([s.body, s.update]):
            if n.k == "put":
                inside(n.to)
            if n.k == "assign":
                whole.add(n.name)
            if n.k in ("assign", "setidx", "append"):
                mod.add(n.name)
                if n.k != "setidx":
                    grow.add(n.name)
        for x in self.exprs([s.body, s.update, s.c]):
            if x.op == "call":
                g = self.funcs[x.fn]
                for i, a in enumerate(x.a):
                    if a.op == "ref" and i in g.changes:
                        inside(a.a[0])
                    if a.op == "listref" and i in g.changes:
                        mod.add(a.a_name)
                        whole.add(a.a_name)
                        if i in g.grows:
                            grow.add(a.a_name)
        mod.only = {k: v for k, v in fields.items() if k not in whole}
        return mod, grow

    def exprs(self, body):
        """Every typed expression inside statements."""
        stack = [v for n in walk(body) if n.k for v in n.__dict__.values()] + (body if isinstance(body, list) else [])
        while stack:
            v = stack.pop()
            if isinstance(v, (list, tuple)):
                stack += [i for i in v if not hasattr(i, "k")]
            elif hasattr(v, "op"):
                yield v
                stack += list(v.a)

    def havoc(self, st, mod, grow):
        """Forget everything the loop may change."""
        out = State(st.p, dict(st.env), False)
        for k in mod:
            if k not in out.env:
                continue
            ty = self.type_of(k)
            new = self.anything(out, ty)
            if ty.startswith("list") and k not in grow:
                new = (new[0], out.env[k][1])
            if k in mod.only:
                new = tuple(n if f in mod.only[k] else o for (f, _), n, o in zip(self.types[ty[4:]], new, out.env[k]))
            out.env[k] = new
        return out

    def side(self, e, x):
        saved, self.math = self.math, True
        t = self.x(x, e)
        self.math = saved
        return t

    def loop_comparisons(self, c):
        """The comparisons that must all be true for a loop to go on."""
        out, todo = [], [c]
        while todo:
            x = todo.pop()
            if x.op == "and":
                todo += x.a
            elif x.op == "cmp" and x.a[0].ty in RANGE and not any(y.op == "call" for y in self.exprs([x])):
                out.append(x)
        return out

    def finishes(self, s, start, end):
        """Is some whole number, never below 0 at the start of a round, smaller after every round?"""
        if end is None:
            return True
        for x in self.loop_comparisons(s.c):
            def left(e, a=x.a[0], b=x.a[1], rel=x.rel):
                ta, tb = self.side(e, a), self.side(e, b)
                return f"(- {tb} {ta})" if rel[0] == "<" else f"(- {ta} {tb})" if rel[0] == ">" else f"(abs (- {ta} {tb}))"
            if x.rel == "==":
                continue
            unsure = self.unsure
            ok = self.holds(start, f"(>= {left(start)} 0)") and self.holds(end, f"(< {left(end)} {left(start)})")
            self.unsure = unsure  # not knowing this never changes another answer
            if ok:
                return True
        return False

    def guesses(self, s, st, mod, grow):
        """Simple facts that often stay true in loops. Each is a function from a state to a claim."""
        ints = [k for k in sorted(mod) if k in st.env and self.type_of(k) in RANGE]
        lists = [k for k in sorted(mod & grow) if k in st.env and self.type_of(k).startswith("list")]
        nums = [(st.env[k], lambda e, k=k: e.env[k]) for k in ints] + [(st.env[k][1], lambda e, k=k: e.env[k][1]) for k in lists]
        for k in sorted(mod):
            ty = self.type_of(k) if k in st.env else ""
            if ty.startswith("rec:"):
                nums += [(st.env[k][i], lambda e, k=k, i=i: e.env[k][i]) for i, (f, t) in enumerate(self.types[ty[4:]]) if t in RANGE and f in mod.only.get(k, {f})]
        side, out = self.side, []
        for v0, v in nums:
            out += [lambda e, v0=v0, v=v: f"(>= {v(e)} {v0})", lambda e, v0=v0, v=v: f"(<= {v(e)} {v0})", lambda e, v=v: f"(>= {v(e)} 0)"]
        if len(nums) <= 8:
            for u0, u in nums:
                for v0, v in nums:
                    if u is not v:
                        out.append(lambda e, u0=u0, u=u, v0=v0, v=v: f"(<= (- {u(e)} {u0}) (- {v(e)} {v0}))")
        # A bounded contribution per iteration gives a linear bound on a
        # running sum. These are candidates only. s_while checks both base
        # case and preservation, including paths that skip an increment.
        if len(ints) <= 6:
            steps = [n for n in walk(s.body) if n.k == "assign" and n.name in ints and
                     n.x.op == "arith" and n.x.sym == "+" and n.x.a[0].op == "var" and n.x.a[0].a_name == n.name]
            for condition in self.loop_comparisons(s.c):
                index = condition.a[0]
                if index.op != "var" or condition.rel not in ("<", "<=") or index.a_name not in ints:
                    continue
                i = index.a_name
                for step in steps:
                    k, v = step.name, step.x.a[1]
                    if k == i:
                        continue
                    if v.op == "const" and v.v > 1:
                        out.append(lambda e, i=i, k=k, n=v.v:
                                   f"(<= (- {e.env[k]} {st.env[k]}) (* {n} (- {e.env[i]} {st.env[i]})))")
                    elif v.op == "var" and v.a_name == i:
                        out.append(lambda e, i=i, k=k:
                                   f"(= (* 2 (- {e.env[k]} {st.env[k]})) (- (* {e.env[i]} (- {e.env[i]} 1)) (* {st.env[i]} (- {st.env[i]} 1))))")
        for x in self.loop_comparisons(s.c):
            a, b = x.a
            if x.rel in ("<", "!="):
                out.append(lambda e, a=a, b=b: f"(<= {side(e, a)} {side(e, b)})")
            if x.rel in (">", "!="):
                out.append(lambda e, a=a, b=b: f"(>= {side(e, a)} {side(e, b)})")
            if x.rel == "<=":
                out.append(lambda e, a=a, b=b: f"(<= {side(e, a)} (+ {side(e, b)} 1))")
            if x.rel == ">=":
                out.append(lambda e, a=a, b=b: f"(>= {side(e, a)} (- {side(e, b)} 1))")
            if x.rel in "<=>=" and a.op == "var" and a.a_name in ints:
                v0, op = st.env[a.a_name], "<=" if x.rel[0] == "<" else ">="
                out.append(lambda e, a=a, b=b, v0=v0, op=op: f"(or (= {side(e, a)} {v0}) ({op} {side(e, a)} {side(e, b)}))")
        return out

    def round(self, s, st, mod, grow, facts):
        """One round from any point in the loop: (state when the test fails, breaks, state at the end, state at its start)."""
        head = self.havoc(st, mod, grow)
        for g in facts:
            self.fact(head, g(head))
        for r in s.rules:
            self.fact(head, self.rule(r, head))
        c = self.name(head, "bool", self.x(s.c, head))
        self.loops.append(([], []))
        start = self.when(head, c)
        end = self.block(s.body, start.copy())
        end = self.merge([end] + self.loops[-1][1])
        if end:
            end = self.block(s.update, end)
        breaks = self.loops.pop()[0]
        return self.when(head, c, False), breaks, end, start

    def mark(self): return None
    def reset(self, mark): pass

    def s_while(self, s, st):
        mod, grow = self.touched(s)
        for r in s.rules:
            self.need(st, self.rule(r, st), r.src_line, "this 'invariant' can be false when the loop starts", "rule")
        # Keep only the guesses that are true at the start and stay true every round.
        # Inside an outer search the inner one still runs, but asks no reported questions.
        facts = [g for g in self.guesses(s, st, mod, grow) if self.holds(st, g(st))]
        while facts:
            mark = self.mark()
            self.z.push()
            self.quiet += 1
            _, _, end, _ = self.round(s, st, mod, grow, facts)
            kept = [g for g in facts if self.holds(end, g(end))] if end else facts
            self.quiet -= 1
            self.z.pop()
            self.reset(mark)
            if len(kept) == len(facts):
                break
            facts = kept
            if time.time() > self.deadline:
                facts = []
        out, breaks, end, start = self.round(s, st, mod, grow, facts)
        if not self.quiet and not self.finishes(s, start, end):
            self.ends = False
        if end:
            for r in s.rules:
                self.need(end, self.rule(r, end), r.src_line, "this 'invariant' does not stay true every round", "rule")
        return self.merge([out] + breaks)

    # ---- values

    def x(self, x, st):
        t = getattr(self, "x_" + x.op)(x, st, *x.a)
        if isinstance(t, str) and x.op not in ("const", "var", "entry", "result"):
            t = self.name(st, x.ty, t)
        if x.op != "always" and getattr(x, "known", None):
            self.follows(x, st, t, x.known)
        if x.ty[4:] in self.with_fields and x.op not in ("always", "make"):
            self.follows(x, st, t, x.ty[4:])
        return t

    def follows(self, x, st, t, name):
        """This value was read from a place of a type with 'always' rules. The program checks every value before it gets there, so the rules hold."""
        there = "true"
        if self.math:  # a rule can speak of places that do not exist, like xs[99]. Nothing is known about those
            y = x
            while y.op == "field" and y.f != VALUE:
                y = y.a[0]
            if y.op not in ("var", "entry", "result"):
                return
        if x.op == "field" and x.f == VALUE:
            there = self.x(x.a[0], st)[0]
        if self.once("always", name, t, st.p, there):
            for r in self.ruled[name]:
                self.fact(st, f"(=> {there} {self.rule(r, State(st.p, self.parts_of(name, t), st.exact))})")

    def parts_of(self, name, t):
        """The variables of the rules of this type, for the value t."""
        return dict(zip([f for f, _ in self.types[name]], t)) if name in self.with_fields else {"value": t}

    def x_always(self, x, st, a):
        """The program checks this value here, on every run. Afterwards the rules hold, because it stops otherwise."""
        v = self.x(a, st)
        if x.deep:
            return v
        for r in self.ruled[x.fit]:
            here = State(st.p, self.parts_of(x.fit, v), st.exact)
            self.x(exact(r), here)  # working out the rule itself can stop the program too
            st.exact, st.p = here.exact, here.p
            self.need(st, self.rule(r, State(st.p, here.env, st.exact)), x.line, f"this value can break the 'always' rule of '{shown(x.fit)}' (line {r.src_line})")
        return v

    def x_const(self, x, st):
        if x.ty == "bool":
            return "true" if x.v else "false"
        if x.ty == "str":
            return self.word(x.v)
        return fp(x.v, x.ty) if x.ty in FLOATS else num(x.v)

    def x_var(self, x, st): return st.env[x.a_name]
    def x_entry(self, x, st): return self.entry[x.a_name]
    def x_result(self, x, st): return self.result
    def x_listref(self, x, st): return st.env[x.a_name]
    def x_len(self, x, st): return self.value(x.a_name, st)[-1]

    def x_idx(self, x, st, i):
        t = self.position(st, x.a_name, i, x.py, x.line)
        return self.read(st, x.ty, f"(select {self.value(x.a_name, st)[0]} {t})")

    def fit(self, st, ty, t, line, what="this can overflow", node=None):
        t = self.name(st, ty, t)
        if not self.math:
            ok = self.need(st, self.in_range(ty, t), line, what)
            if node is not None and not self.quiet:
                self.sums.setdefault(id(node), []).append(ok)
        return t

    def wrap(self, st, ty, t):
        if self.math:
            return t
        lo, hi = RANGE[ty]
        t = self.name(st, ty, t)
        return f"(ite {self.in_range(ty, t)} {t} (+ (mod (- {t} {num(lo)}) {hi - lo + 1}) {num(lo)}))"

    def x_arith(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if x.sym in "+-*":
            t = f"({x.sym} {ta} {tb})"
            return self.wrap(st, x.ty, t) if x.mode == "wrap" else self.fit(st, x.ty, t, x.line, f"this can overflow in '{x.sym}'", x)
        self.need(st, f"(not (= {tb} 0))", x.line, "this can divide by zero")
        if x.sym == "/":
            self.mirror(st, ta, tb)
            q = (f"(ite (>= {ta} 0) (ite (> {tb} 0) (div {ta} {tb}) (- (div {ta} (- {tb})))) "
                 f"(ite (> {tb} 0) (- (div (- {ta}) {tb})) (div (- {ta}) (- {tb}))))")
            return self.fit(st, x.ty, q, x.line)
        if x.ty[0] != "u" and not self.math:
            self.need(st, f"(not (and (= {ta} {num(RANGE[x.ty][0])}) (= {tb} (- 1))))", x.line, "this can overflow")
        self.mirror(st, ta, tb)
        return f"(ite (>= {ta} 0) (mod {ta} (abs {tb})) (- (mod (- {ta}) (abs {tb}))))"

    def mirror(self, st, a, b): pass  # only comparing two functions needs this, and it is slow

    def floor(self, st, x, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        self.need(st, f"(not (= {tb} 0))", x.line, "this can divide by zero")
        self.mirror(st, ta, tb)
        return ta, tb

    def x_floordiv(self, x, st, a, b):
        ta, tb = self.floor(st, x, a, b)
        return self.fit(st, x.ty, f"(ite (> {tb} 0) (div {ta} {tb}) (div (- {ta}) (- {tb})))", x.line)

    def x_floormod(self, x, st, a, b):
        ta, tb = self.floor(st, x, a, b)
        if not self.math:
            self.need(st, f"(not (and (= {ta} {num(RANGE[x.ty][0])}) (= {tb} (- 1))))", x.line, "this can overflow")
        return f"(ite (> {tb} 0) (mod {ta} {tb}) (- (mod (- {ta}) (- {tb}))))"

    def x_bits(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        lo, hi = RANGE[x.ty]
        if b.op == "const":
            if x.sym == "^" and b.v == (hi if lo == 0 else -1):
                return f"(- {num(b.v)} {ta})"
            if x.sym == "&" and b.v >= 0 and (b.v + 1) & b.v == 0:
                return f"(mod {ta} {b.v + 1})"
        r = self.opaque(st, x.ty, "bits" + x.sym, ta, tb)
        both = f"(and (>= {ta} 0) (>= {tb} 0))"
        if x.sym == "&":
            self.fact(st, f"(=> (>= {ta} 0) (<= 0 {r} {ta}))")
            self.fact(st, f"(=> (>= {tb} 0) (<= 0 {r} {tb}))")
        else:
            self.fact(st, f"(=> {both} (<= 0 {r} (+ {ta} {tb})))")
        if x.sym == "|":
            self.fact(st, f"(=> {both} (and (>= {r} {ta}) (>= {r} {tb})))")
        return r

    def x_shift(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if b.op != "const" or not 0 <= b.v < BITS[x.ty]:
            self.need(st, f"(<= 0 {tb} {BITS[x.ty] - 1})", x.line, "this shift amount can be out of range")
            return self.opaque(st, x.ty, "right" if x.sym == ">>" else "left_" + x.ty, ta, tb)
        if x.sym == ">>":
            return f"(div {ta} {1 << b.v})"
        saved, self.math = self.math, False
        t = self.wrap(st, x.ty, f"(* {ta} {1 << b.v})")
        self.math = saved
        return t

    def x_pyshl(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if b.op == "const" and 0 <= b.v < 63:
            return self.fit(st, x.ty, f"(* {ta} {1 << b.v})", x.line)
        return self.maybe(st, x, f"(<= 0 {tb})")

    def x_pyshr(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if b.op == "const" and 0 <= b.v < 63:
            return f"(div {ta} {1 << b.v})"
        self.need(st, f"(<= 0 {tb})", x.line, "this shift amount can be negative")
        return self.opaque(st, x.ty, "right", ta, tb)

    def x_pow(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if b.op == "const" and 0 <= b.v <= 4:
            return self.fit(st, x.ty, "(* " + " ".join([ta] * b.v + ["1", "1"]) + ")", x.line)
        return self.maybe(st, x, f"(<= 0 {tb})")

    def maybe(self, st, x, also):
        """An operation the verifier cannot follow: it may stop the program, and the result is unknown."""
        self.need(st, also, x.line, "this amount can be negative")
        st.exact = False
        self.need(st, self.new("Bool"), x.line, "this can overflow")
        return self.unknown(st, x.ty)

    def x_farith(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if x.sym == "%":
            return self.unknown(st, x.ty)
        return f"({ {'+': 'fp.add', '-': 'fp.sub', '*': 'fp.mul', '/': 'fp.div'}[x.sym] } RNE {ta} {tb})"

    def x_fneg(self, x, st, a): return f"(fp.neg {self.x(a, st)})"

    def x_nonzero(self, x, st, a):
        t = self.x(a, st)
        self.need(st, f"(not (fp.isZero {t}))", x.line, "this can divide by zero")
        return t

    def x_pyfmod(self, x, st, a, b):
        self.x(a, st)
        self.need(st, f"(not (fp.isZero {self.x(b, st)}))", x.line, "this can divide by zero")
        return self.unknown(st, x.ty)

    def x_cmp(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if a.ty == "str":
            r = self.new("Bool")
            self.fact(st, f"(= {r} (= {ta} {tb}))")
            return f"(not {r})" if x.rel == "!=" else r
        if a.ty in FLOATS:
            op = {"<": "fp.lt", "<=": "fp.leq", ">": "fp.gt", ">=": "fp.geq"}.get(x.rel, "fp.eq")
            return f"(not ({op} {ta} {tb}))" if x.rel == "!=" else f"({op} {ta} {tb})"
        return f"(not (= {ta} {tb}))" if x.rel == "!=" else f"({'=' if x.rel == '==' else x.rel} {ta} {tb})"

    def branchy(self, st, c, yes, x):
        """Evaluate x only on the paths where it really runs."""
        sub = self.when(st, c, yes)
        before = dict(sub.env)
        t = self.x(x, sub)
        if not sub.exact:
            st.exact = False
        if sub.env != before:  # a call in here changed a list
            m = self.merge([sub, self.when(st, c, not yes)])
            st.env = m.env
        return t

    def x_and(self, x, st, a, b):
        ta = self.x(a, st)
        return f"(and {ta} {self.branchy(st, ta, True, b)})"

    def x_or(self, x, st, a, b):
        ta = self.x(a, st)
        return f"(or {ta} {self.branchy(st, ta, False, b)})"

    def x_not(self, x, st, a): return f"(not {self.x(a, st)})"

    def x_cond(self, x, st, c, t, f):
        tc = self.x(c, st)
        a, b = self.branchy(st, tc, True, t), self.branchy(st, tc, False, f)
        if not isinstance(a, tuple):
            return f"(ite {tc} {a} {b})"
        r = self.fresh(x.ty)
        self.fact(st, f"(=> {tc} {self.equal(r, a)})")
        self.fact(st, f"(=> (not {tc}) {self.equal(r, b)})")
        return r

    def x_none(self, x, st): return ("false",) + self.fresh(x.ty)[1:]

    def x_must(self, x, st, a):
        v = self.x(a, st)
        self.need(st, v[0], x.line, "this value can be empty")
        return v[1]

    def x_errtext(self, x, st, a):
        st.exact = False
        return self.unknown(st, x.ty)

    x_errname = x_erris = x_errid = x_errtext

    def x_conv(self, x, st, a):
        t, src, to = self.x(a, st), a.ty, x.ty
        if src in RANGE and to in RANGE:
            if x.how == "wrap" or self.math:
                return self.wrap(st, to, t)
            if a.op in ("len", "size"):  # .NET itself allows at most this many items; ulf still checks while running
                self.fact(st, f"(<= {t} {RANGE[to][1]})")
            return self.fit(st, to, t, x.line, "this number may not fit here")
        if src in FLOATS and to in FLOATS:
            return f"((_ to_fp {'11 53' if to == 'f64' else '8 24'}) RNE {t})"
        if src in RANGE:
            r = self.unknown(st, to)
            zero = fp(0.0, to)
            self.fact(st, f"(and (not (fp.isNaN {r})) (not (fp.isInfinite {r})) (= (> {t} 0) (fp.gt {r} {zero})) "
                          f"(= (< {t} 0) (fp.lt {r} {zero})))")
            return r
        r = self.unknown(st, to)
        if x.how == "fit":
            lo, hi = RANGE[to]
            wide = t if src == "f64" else f"((_ to_fp 11 53) RNE {t})"
            low = f"(fp.geq {wide} {fp(float(lo), 'f64')})" if BITS[to] == 64 and lo else f"(fp.gt {wide} {fp(float(lo - 1), 'f64')})"
            self.need(st, f"(and {low} (fp.lt {wide} {fp(float(hi + 1), 'f64')}))", x.line, "this number may not fit a whole number")
        return r

    def x_pyfn(self, x, st, *args):
        vals = [self.x(a, st) for a in args]
        if x.fn == "isqrt":
            self.need(st, f"(>= {vals[0]} 0)", x.line, "math.isqrt of a negative number")
        if x.fn == "factorial":
            self.need(st, f"(and (>= {vals[0]} 0) (<= {vals[0]} 20))", x.line, "math.factorial needs a number from 0 to 20 here")
        st.exact = False
        r = self.unknown(st, x.ty)
        if x.ty == "i64":
            self.fact(st, f"(>= {r} 0)")
        return r

    def x_math(self, x, st, a):
        t = self.x(a, st)
        if x.fn == "sqrt":
            if x.py:
                self.need(st, f"(not (fp.lt {t} {fp(0.0, 'f64')}))", x.line, "this can take the square root of a negative number")
            r = self.unknown(st, x.ty)
            self.fact(st, f"(=> (fp.geq {t} {fp(0.0, 'f64')}) (fp.geq {r} {fp(0.0, 'f64')}))")
            return r
        return f"(fp.roundToIntegral { {'floor': 'RTN', 'ceil': 'RTP', 'trunc': 'RTZ'}[x.fn] } {t})"

    def x_abs(self, x, st, a):
        t = self.x(a, st)
        return f"(fp.abs {t})" if x.ty in FLOATS else self.fit(st, x.ty, f"(abs {t})", x.line)

    def x_minmax(self, x, st, a, b):
        ta, tb = self.x(a, st), self.x(b, st)
        if x.ty in FLOATS:
            return self.unknown(st, x.ty)
        return f"(ite ({'<' if x.fn == 'min' else '>'} {tb} {ta}) {tb} {ta})"

    def x_list(self, x, st, *items):
        el = x.ty[5:-1]
        arr = self.new(f"(Array Int {self.pack_type(el)})")
        for i, it in enumerate(items):
            self.fact(st, f"(= (select {arr} {i}) {self.pack(el, self.x(it, st))})")
        return (arr, str(len(items)))

    def x_fill(self, x, st, v, n):
        tv, tn = self.x(v, st), self.x(n, st)
        if not x.clip:
            self.need(st, f"(>= {tn} 0)", x.line, "this list size can be negative")
        size = self.new("Int")
        self.fact(st, f"(= {size} (ite (< {tn} 0) 0 {tn}))")
        el = self.pack_type(x.ty[5:-1])
        arr = self.new(f"(Array Int {el})")
        self.fact(st, f"(= {arr} ((as const (Array Int {el})) {self.pack(x.ty[5:-1], tv)}))")
        return (arr, size)

    def texty(self, x, st, *parts):
        for p in parts:
            self.x(p, st)
        return self.unknown(st, "str")

    x_hex = x_chr = x_fixed = texty

    def x_digits(self, x, st, a):
        # Decimal i64 has 1..20 characters, plus at most six commas.
        self.x(a, st)
        r = self.unknown(st, "str")
        for i in range(3):
            self.fact(st, f"(<= {max(1,x.width)} (tlen{i} {r}) {max(x.width,20) if x.width else 26})")
        return r

    def x_show(self, x, st, a):
        t = self.x(a, st)
        if a.ty == "char":
            self.need(st, f"(not (<= 55296 {t} 57343))", x.line, "this can be half of a character like an emoji, which cannot be text")
        if a.ty == "str":
            return t
        r = self.unknown(st, "str")
        if a.ty in RANGE and a.ty != "char" and not (a.ty == "big" and x.mode == "jslog"):  # digits, the same in every language
            self.fact(st, f"(= {r} (tshow {t}))")
            self.fact(st, f"(= (tnum (tshow {t})) {t})")
        for i in range(3):
            self.fact(st, f"(= (tlen{i} {r}) 1)" if a.ty == "char" and i < 2 else f"(<= 1 (tlen{i} {r}) 400)")
        return r

    def x_join(self, x, st, *parts):
        ts = []
        for p in parts:
            for t in self.atoms(self.x(p, st)):
                if t in self.says and ts and ts[-1] in self.says:
                    t = self.word(self.says[ts.pop()] + self.says[t])
                if self.says.get(t) != "":
                    ts.append(t)
        if len(ts) < 2:
            return ts[0] if ts else self.word("")
        r = self.unknown(st, "str")
        whole = ts[-1]
        for t in reversed(ts[:-1]):
            whole = f"(tjoin {t} {whole})"
        self.z.send(f"(assert (= {r} {whole}))")
        self.joined[r] = ts
        self.know(r)
        for u in ("tlen0", "tlen1", "tlen2"):
            for t in ts:
                self.fact(st, f"(<= 0 ({u} {t}))")
            self.fact(st, f"(= ({u} {r}) (+ 0 0 {' '.join(f'({u} {t})' for t in ts)}))")
        return r

    def maybe_stops(self, st, line, what):
        st.exact = False
        self.need(st, self.new("Bool"), line, what)

    def x_input(self, x, st, *args):
        vals = [self.x(a, st) for a in args]
        why, throws = x.why if hasattr(x, "why") else INPUT[x.fn][1], getattr(x, "throws", ())
        if x.fn in SYS and not throws:  # proved where the numbers allow it
            if x.fn in ("m_sin", "m_cos", "m_tan"):
                self.need(st, f"(not (fp.isInfinite {vals[0]}))", x.line, SYS_WHY[x.fn])
            elif x.fn in ("m_log", "m_log2", "m_log10"):
                self.need(st, f"(not (fp.leq {vals[0]} {fp(0.0, 'f64')}))", x.line, SYS_WHY[x.fn])
            elif x.fn in SYS_WHY:
                self.maybe_stops(st, x.line, SYS_WHY[x.fn])
        if why and set(throws) - {0} and not self.loose(throws):
            why = CAUGHT.get(why, why)
        if why and not (why in (FILE_WHY, CAUGHT[FILE_WHY], NET_WHY, CAUGHT[NET_WHY], PKG_WHY, CAUGHT[PKG_WHY]) and any(w == why for _, w in self.found)):  # once for each function is enough
            self.maybe_stops(st, x.line, why)
        st.exact = False
        if x.ty == "void":
            return None
        r = self.unknown(st, x.ty)
        if x.ty == REPLY and x.op == "input":  # Python raises an error for every other status
            self.fact(st, f"(<= {200} {r[1]} {299 if x.lang == 0 else 999})")
        if x.fn in ("args", "argcut"):
            self.fact(st, lengths(x, vals, r[1]))
        if x.fn == "ecode":
            self.fact(st, f"(<= 200 {r} 999)")
        if x.fn == "byte":
            self.fact(st, f"(<= (- 1) {r} 255)")
        if x.fn == "fopen" and x.lang != 2:
            self.fact(st, f"(> {r} 0)")
        return r

    def x_size(self, x, st, xs): return self.x(xs, st)[-1]

    def x_pick(self, x, st, xs, i):
        (arr, n), t = self.x(xs, st), self.x(i, st)
        return self.read(st, x.ty, f"(select {arr} {self.bounds(st, n, t, x.py, i, x.line)})")

    def x_lhas(self, x, st, xs, v):
        n, _ = self.x(xs, st)[1], self.x(v, st)
        r = self.unknown(st, "bool")
        self.fact(st, f"(=> {r} (< 0 {n}))")
        return r

    # What texts say. Everything sent here is true for all texts, so it does not depend on the path.

    def word(self, v):
        """The number of a text that is written in the program."""
        r = str(self.words.setdefault(v, len(self.words)))
        self.says[r] = v
        if self.once("word", r):
            for i, n in enumerate(text_sizes(v)):
                self.z.send(f"(assert (= (tlen{i} {r}) {n}))")
            self.know(r)
        return r

    def once(self, *what):
        """True the first time in this part of the question. What was sent inside a (push) is gone after its (pop)."""
        key = (id(self.z.frames[-1]), len(self.z.frames)) + what
        if any((id(f), i + 1) + what in self.told for i, f in enumerate(self.z.frames)):
            return False
        self.told[key] = self.z.frames[-1]  # keeping it means that no later frame gets the same id
        return True

    def here(self, frame): return any(f is frame for f in self.z.frames)

    def nothing(self, t):
        """Only the empty text has no characters."""
        no = self.word("")
        for i in range(3):
            self.z.send(f"(assert (and (<= 0 (tlen{i} {t})) (= (= {t} {no}) (= (tlen{i} {t}) 0))))")

    def atoms(self, t): return self.joined.get(t, [t])

    def know(self, t):
        """A text whose parts are known. A variable can hold it on some path, so the questions about variables are answered for it too."""
        self.known.append((self.z.frames[-1], t))
        for frame, fn, s, p in list(self.asked):
            if self.here(frame) and s not in self.says and s not in self.joined:
                self.about(fn, t, p)

    def ask(self, fn, s, p):
        """Does s contain p, or start or end with it? Returns the solver's word for that."""
        self.about(fn, s, p)
        if s not in self.says and s not in self.joined and self.once("asked", fn, s, p):
            self.asked.append((self.z.frames[-1], fn, s, p))
            for frame, t in self.known[-40:]:
                if self.here(frame):
                    self.about(fn, t, p)
        return f"(t{fn} {s} {p})"

    def about(self, fn, s, p):
        if not self.once(fn, s, p):
            return
        this, tell = f"(t{fn} {s} {p})", lambda c: self.z.send(f"(assert {c})")
        tell(f"(=> {this} (and (<= (tlen0 {p}) (tlen0 {s})) (=> (= (tlen0 {p}) (tlen0 {s})) (= {p} {s}))))")
        if fn != "has":
            tell(f"(=> {this} (thas {s} {p}))")
        a, b = self.atoms(s), self.atoms(p)
        if s in self.says and p in self.says:
            v, w = self.says[s], self.says[p]
            return tell(this if (w in v if fn == "has" else v.startswith(w) if fn == "starts" else v.endswith(w)) else f"(not {this})")
        if s == p or self.says.get(p) == "":
            return tell(this)
        if fn == "has":
            if any(a[i:i + len(b)] == b for i in range(len(a))):
                return tell(this)
            if len(a) > 1:
                parts = [self.ask("has", t, p) for t in a]
                tell(f"({'=' if len(self.says.get(p, '')) == 1 else '=>'} (or {' '.join(parts)}) {this})")  # one character is always inside one part
            return
        if fn == "ends":
            a, b = a[::-1], b[::-1]
        while a and b and a[0] == b[0]:
            a, b = a[1:], b[1:]
        if not b:
            return tell(this)
        if a and a[0] in self.says and b[0] in self.says:
            v, w = (self.says[t] if fn == "starts" else self.says[t][::-1] for t in (a[0], b[0]))
            if v.startswith(w) and len(b) == 1:
                return tell(this)
            if not v.startswith(w) and not w.startswith(v):
                return tell(f"(not {this})")
        if len(a) > 1 and b == [p]:
            tell(f"(=> {self.ask(fn, a[0], p)} {this})")

    def x_text(self, x, st, *args):
        """What is known about a text operation: when it can stop, how long its result is, and how big numbers can get."""
        fn, u, line, t = x.fn, x.lang, x.line, [self.x(a, st) for a in args]
        need = lambda goal, what: self.need(st, goal, line, what)

        def size(s, unit=UNIT[u]):
            self.fact(st, f"(<= 0 ({unit} {s}) 4611686018427387904)")
            return f"({unit} {s})"
        n = size(t[0]) if args[0].ty == "str" else None
        if fn == "len":
            self.sized = True
            return n
        st.exact = False
        plain = lambda i: args[i].op == "const" and args[i].v != ""
        if fn in ("at", "unit", "byte"):
            i = self.name(st, "i64", f"(ite (< {t[1]} 0) (+ {t[1]} {n}) {t[1]})") if u == 0 else t[1]
            need(f"(<= 0 {i} {n})" if fn == "byte" else f"(and (<= 0 {i}) (< {i} {n}))", "this text position can be outside the text")
        if fn in ("replace", "split", "count") and not plain(1):
            need(f"(< 0 {size(t[1])})", TEXT[fn][2])
        if fn in ("replace", "replace1") and u == 1 and not (args[2].op == "const" and "$" not in args[2].v):
            self.maybe_stops(st, line, "the new text can contain a $, which is special in JavaScript")
        if fn in ("upper", "lower", "toint", "tofloat", "fromunits", "isdigit", "isalpha"):
            caught = getattr(x, "throws", None) and not self.loose(x.throws)
            self.maybe_stops(st, line, "a number that is too big for ulf, or written in an unusual way, stops the program here (text that is no number is caught)" if caught else TEXT[fn][2])
        if fn == "jschars" or u in (1, 3, 4) and fn in ("at", "cut", "sub", "jssub", "jsat", "jpart"):
            self.maybe_stops(st, line, "this can cut a character like an emoji in two")
        if fn == "times" and u != 0:
            need(f"(<= 0 {t[1]})", "the text can be repeated a negative number of times")
        if fn == "ord":
            need(f"(= {size(t[0], 'tlen0')} 1)", TEXT[fn][2])
        if fn == "chr":
            c = f"(mod {t[0]} 65536)" if u == 1 else t[0]
            need(f"(or (<= 0 {c} 55295) (<= 57344 {c} 1114111))", TEXT[fn][2])
        if fn == "ctype" and u >= 3:
            need(f"(<= 0 {t[0]} 127)", TEXT[fn][2])
        if fn == "sub":
            t[2] = f"(- {n} {t[1]})" if args[2].op == "const" and args[2].v == END else t[2]
            need(f"(and (<= 0 {t[1]}) (<= 0 {t[2]}) (<= (+ {t[1]} {t[2]}) {n}))", TEXT[fn][2])
        if fn == "jsplit" and not plain(1):
            need(f"(< 0 {size(t[1])})", "the separator can be empty")
        if fn == "jpart":
            t[2] = n if args[2].op == "const" and args[2].v == END else t[2]
            need(f"(<= 0 {t[1]} {t[2]} {n})", TEXT[fn][2])
        if fn == "ctype":
            c, up, low, digit = t[0], f"(<= 65 {t[0]} 90)", f"(<= 97 {t[0]} 122)", f"(<= 48 {t[0]} 57)"
            what = {0: digit, 1: f"(or {up} {low})", 2: f"(or (= {c} 32) (<= 9 {c} 13)" + (f" (<= 28 {c} 31))" if u == 4 else ")"), 5: f"(or {up} {low} {digit})"}
            return {3: f"(ite {low} (- {c} 32) {c})", 4: f"(ite {up} (+ {c} 32) {c})"}.get(args[1].v) or f"(ite {what[args[1].v]} 1 0)"
        r = self.unknown(st, x.ty)
        if fn == "toint" and getattr(x, "throws", None) and u >= 3:  # int.Parse: what does not fit was an error before this
            self.fact(st, self.in_range(x.fits, r))
        if fn == "find":
            self.fact(st, f"(<= (- 1) {r} {n})")
            self.fact(st, f"(= {r} (tfind{UNIT[u][-1]} {t[0]} {t[1]}))")
            self.fact(st, f"(and (= (<= 0 {r}) {self.ask('has', *t[:2])}) (= (= 0 {r}) {self.ask('starts', *t[:2])}))")
        elif fn == "cmp":
            self.fact(st, f"(<= (- 1) {r} 1)")
        elif fn == "count":
            self.fact(st, f"(<= 0 {r} {n})")
        elif fn == "ord":
            self.fact(st, f"(<= 0 {r} 1114111)")
        elif fn == "byte":
            self.fact(st, f"(=> (= {t[1]} {n}) (= {r} 0))")
        elif fn in ("has", "starts", "ends"):
            self.fact(st, f"(=> {r} (<= {size(t[1])} {n}))")
            self.fact(st, f"(= {r} {self.ask(fn, *t[:2])})")
        elif fn == "split":
            self.fact(st, f"(<= 1 {r[1]})")
        elif fn in ("chars", "jschars"):
            self.fact(st, f"(= {r[1]} {n})" if u == 0 or fn == "jschars" else f"(<= {r[1]} {n})")
        elif fn == "units":
            self.fact(st, f"(= {r[1]} {n})")
        elif x.ty == "str":
            m = size(r)
            if fn in ("strip", "upper", "lower") and len(t) == 1:
                self.fact(st, f"(= {r} (t{fn}{u} {t[0]}))")
                v = self.says.get(t[0])
                if v is not None and v.isascii() and fn != "strip":
                    self.fact(st, f"(= {r} {self.word(getattr(v, fn)())})")
            clip = lambda v: f"(let ((k (ite (< {v} 0) (+ {v} {n}) {v}))) (ite (< k 0) 0 (ite (> k {n}) {n} k)))"
            if fn in ("at",):
                self.fact(st, f"(= {m} 1)")
            elif fn == "chr":
                self.fact(st, f"(= {size(r, 'tlen0')} 1)")
            elif fn == "cut":
                self.fact(st, f"(= {m} (let ((lo {clip(t[1])}) (hi {clip(t[2])})) (ite (< lo hi) (- hi lo) 0)))")
            elif fn == "sub":
                self.fact(st, f"(= {m} {t[2]})")
            elif fn == "jpart":
                self.fact(st, f"(= {m} (- {t[2]} {t[1]}))")
            elif fn == "pad":
                self.fact(st, f"(= {m} (ite (< {n} {t[1]}) {t[1]} {n}))")
            elif fn in ("strip", "jssub", "trim"):
                self.fact(st, f"(<= {m} {n})")
            elif fn == "jsat":
                self.fact(st, f"(= {m} (ite (and (<= 0 {t[1]}) (< {t[1]} {n})) 1 0))")
            elif fn in ("upper", "lower", "rev") and not self.math:  # a rule does not stop for other letters, and some of them get longer
                self.fact(st, f"(= {m} {n})")
        return r

    def x_call(self, x, st, *args):
        g = self.funcs[x.fn]
        self.calls.add(x.fn)
        vals = [self.x(a, st) for a in args]
        entry = {p: v for (p, _), v in zip(g.params, vals)}
        here = State(st.p, dict(entry), st.exact)
        for r in g.requires:
            if getattr(r, "by_type", False):
                continue  # checked where the value was given, see x_always
            self.need(st, self.rule(r, here, entry), x.line, f"this call can break a 'requires' of '{re.sub('__u.*', '', x.fn)}' (rule {x.fn}:{r.src_line - g.line})", "rule")
        for i, ((p, ty), a) in enumerate(zip(g.params, args)):
            if composite(ty) and i in g.changes:
                new = self.anything(st, ty)
                if not ty.startswith("list"):
                    pass
                elif i not in g.grows:
                    new = (new[0], vals[i][1])
                else:
                    self.fact(st, f"(>= {new[1]} {vals[i][1]})")  # lists only ever grow
                here.env[p] = new
                if a.op == "ref":
                    self.replace(st, a.a[0], new)
                else:
                    st.env[a.a_name] = new
        st.exact = False
        if x.ty == "void":
            r = None
        else:
            r = self.anything(st, x.ty)
        self.escapes(st, g.throws, x.line)
        for e in g.ensures:
            self.fact(st, self.rule(e, here, entry, r))
        return r if r is not None else "true"
