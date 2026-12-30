"""Do two functions give the same answer for every input? Used to check a translation, like old C to new Python.

An input counts when it fits the OLD function's parameter types and its 'requires'. For each one, both functions must return
the same number, or both must stop (overflow, division by zero, a value that does not fit). Anything else is a difference.

Two independent ways are used:
  trying   a small interpreter runs both functions on many inputs. Every reported difference was really run.
  proving  Z3 looks for a difference among all inputs. "same" is said only when it proves there is none, and that both end.

Loops: the prover does not know how often a loop runs, so it treats "somewhere in the loop" as any state that is possible.
Loops that sit at the same place in both functions are walked side by side, looking for variables that always stay equal,
and it is proved that both loops leave in the same round and in the same way.
"""
import itertools
import random
import re
import time

from .fits import exact
from .lower import expressions, walk
from .tree import BITS, INTS, RANGE, UlfError, tname
from .verify import State, Verifier, listed, sort

PLAIN = tuple(INTS) + ("big", "bool")
KNOWN = {"const", "var", "entry", "result", "cmp", "and", "or", "not", "cond", "arith", "bits", "shift", "floordiv", "floormod", "pow",
         "pyshl", "pyshr", "conv", "abs", "minmax", "always"}


class Stop(Exception):
    """The program would stop here."""


class TooLong(Exception):
    pass


class Endless(Exception):
    """A loop came back to exactly the same values, so it will do so forever: (its line,)."""


class Broken(Exception):
    """An invariant was false: (its line, a word of the message about it)."""


class Runner:
    """Runs one function on whole numbers, true/false and lists of them, step by step."""
    watch, steps, line, word, result, funcs = False, 0, 0, "", None, {}

    def __init__(self, f, steps=20000):
        self.f, self.limit = f, steps

    def call(self, args):
        self.steps, self.math = 0, False
        self.env = {p: v for (p, _), v in zip(self.f.params, args)}
        self.entry = dict(self.env)
        return self.block(self.f.body)[1]

    def allowed(self, args):
        """Do the 'requires' rules accept these inputs? Rules use numbers without limits."""
        self.steps, self.math = 0, True
        self.env = self.entry = {p: v for (p, _), v in zip(self.f.params, args)}
        try:
            return all(self.x(r) for r in self.f.requires)
        except Stop:
            return False

    def tick(self):
        self.steps += 1
        if self.steps > self.limit:
            raise TooLong

    def block(self, body):
        for s in body:
            self.tick()
            if s.k == "assign":
                self.env[s.name] = self.own(s.x)
            elif s.k == "put":
                self.put(s)
            elif s.k == "if":
                got = self.block(s.t if self.x(s.c) else s.f or [])
                if got[0]:
                    return got
            elif s.k == "while":
                first, turn, old = True, 0, None
                while True:
                    if self.watch:
                        now = {k: v.copy() if isinstance(v, (list, dict)) else v for k, v in self.env.items()} if turn < 64 or turn & (turn - 1) == 0 else None
                        if old is not None and self.env == old:
                            raise Endless(s.line)
                        old, turn = now or old, turn + 1
                        self.check(s.rules, "when the loop starts" if first else "every round")
                        first = False
                    if not self.x(s.c):
                        break
                    self.tick()
                    got = self.block(s.body)
                    if got[0] == "return":
                        return got
                    if got[0] == "break":
                        break
                    self.block(s.update)
            elif s.k == "return":
                return "return", None if s.x is None else self.x(s.x)
            elif s.k == "setidx":
                v = self.x(s.x) if s.value_first else None
                i = self.position(s.name, s.i, s.py, s.line)
                self.env[s.name][i] = v if s.value_first else self.x(s.x)
            elif s.k == "append":
                self.env[s.name].append(self.x(s.x))
            elif s.k == "expr":
                self.x(s.x)
            elif s.k in ("break", "continue"):
                return s.k, None
            elif s.k == "halt":
                raise Stop(s.line, "assert")
        return None, None

    def own(self, x): return self.x(x)  # model.py also runs code with structs, and copies them here

    def position(self, name, i, py, line):
        n, p = len(self.env[name]), self.x(i)
        p = p + n if py and p < 0 else p
        if not 0 <= p < n:
            raise Stop(line, "list position")
        return p

    def lists(self, x):
        """Lists, and calls of other functions."""
        if x.op in ("listref", "len", "var"):
            xs = self.env[x.a_name]
            return len(xs) if x.op == "len" else xs
        if x.op == "idx":
            return self.env[x.a_name][self.position(x.a_name, x.a[0], x.py, x.line)]
        v = [self.x(i) for i in x.a]
        if x.op == "list":
            return v
        if x.op == "fill":
            if v[1] < 0 and not x.clip:
                raise Stop(x.line)
            if v[1] > 5000:
                raise TooLong
            return [v[0]] * v[1]
        inner = Runner(self.funcs[x.fn], self.limit - self.steps)  # a call
        inner.funcs, inner.depth = self.funcs, getattr(self, "depth", 0) + 1
        if inner.depth > 40:
            raise TooLong
        try:
            if not inner.allowed(v):  # reported where the call is, not here
                raise TooLong
            return inner.call(v)
        except Stop:
            raise Stop(0)
        finally:
            self.steps += inner.steps

    def check(self, rules, word):
        self.math = True
        try:
            for r in rules:
                if not self.x(r):
                    raise Broken(r.src_line, word)
        finally:
            self.math = False

    def fit(self, ty, v):
        if not self.math and not RANGE[ty][0] <= v <= RANGE[ty][1]:
            raise Stop(self.line, self.word)
        return v

    def wrap(self, ty, v):
        lo, hi = RANGE[ty]
        return v if self.math else (v - lo) % (hi - lo + 1) + lo

    def x(self, x):
        self.tick()
        op, a = x.op, x.a
        if op == "const":
            return x.v
        if op == "var":
            return self.env[x.a_name]
        if op == "entry":
            return self.entry[x.a_name]
        if op in ("idx", "len", "list", "fill", "listref", "call"):
            return self.lists(x)
        if op == "always":
            v, env, self.line = self.x(a[0]), self.env, x.line
            self.env = {"value": v}
            try:
                for r in next(rules for n, _, rules in self.f.ruled if n == x.fit):
                    if not self.x(exact(r)):
                        raise Stop(x.line, "'always'")
            finally:
                self.env = env
            return v
        if op == "result":
            return self.result
        if op == "and":
            return self.x(a[0]) and self.x(a[1])
        if op == "or":
            return self.x(a[0]) or self.x(a[1])
        if op == "not":
            return not self.x(a[0])
        if op == "cond":
            return self.x(a[1] if self.x(a[0]) else a[2])
        v = [self.x(i) for i in a]
        p, q, self.line, self.word = v[0], v[-1], x.line, "can "
        if op == "cmp":
            return {"<": p < q, "<=": p <= q, ">": p > q, ">=": p >= q, "==": p == q, "!=": p != q}[x.rel]
        if op == "arith":
            if x.sym in "+-*":
                self.word = f"in '{x.sym}'"
                r = p + q if x.sym == "+" else p - q if x.sym == "-" else p * q
                return self.wrap(x.ty, r) if x.mode == "wrap" else self.fit(x.ty, r)
            if q == 0:
                raise Stop(x.line)
            d = abs(p) // abs(q) * (1 if (p < 0) == (q < 0) else -1)
            self.fit(x.ty, d)
            return d if x.sym == "/" else p - q * d
        if op in ("floordiv", "floormod"):
            if q == 0:
                raise Stop(x.line)
            self.fit(x.ty, p // q)
            return p // q if op == "floordiv" else p % q
        if op == "bits":
            return p & q if x.sym == "&" else p | q if x.sym == "|" else p ^ q
        if op == "shift":
            if not 0 <= q < BITS[x.ty]:
                raise Stop(x.line)
            return p >> q if x.sym == ">>" else self.wrap(x.ty, p << q)
        if op == "pyshr":
            if q < 0:
                raise Stop(x.line)
            return p >> min(q, 64)
        if op in ("pyshl", "pow"):
            if q < 0 or q > 64 and abs(p) > 1:
                raise Stop(x.line)
            if op == "pow":
                r, k, b = 1, q, p  # squares may overflow before the result does, exactly as in the built program
                while k > 0:
                    if k & 1:
                        r = self.fit("i64", r * b)
                    k >>= 1
                    if k:
                        b = self.fit("i64", b * b)
                return r
            if p and q >= 63:
                raise Stop(x.line)
            return self.fit(x.ty, p << q if p else 0)
        if op == "conv":
            return self.wrap(x.ty, p) if x.how == "wrap" else self.fit(x.ty, p)
        if op == "abs":
            return self.fit(x.ty, abs(p))
        return min(p, q) if x.fn == "min" else max(p, q)


def guesses(fs, types, others):
    """Inputs worth trying: small and extreme ones, numbers that appear in the code, then random ones."""
    near = {0, 1, 2, 3, 5, 10, 100}
    for f in fs:
        for x in list(expressions(f.body)) + [y for r in f.requires for y in expressions([[r]])]:
            if x.op == "const" and x.ty in RANGE and len(near) < 40:
                near |= {x.v - 1, x.v, x.v + 1}
    spots, size, rnd = [], 1, random.Random(1)
    for a, b in zip(types, others):
        if a == "bool":
            spots.append([False, True])
        elif a.startswith("list"):
            spots.append([[], [1], [0], [0, 1], [1, 0], [1, 1], [3, 1, 2], [0, 0, 0]] if a != "list[bool]" else [[], [True], [False], [True, False]])
        else:
            lo, hi = RANGE[a]
            edge = {lo, lo + 1, hi, hi - 1, *RANGE[b]} | near | {-v for v in near}
            spots.append(sorted((v for v in edge if lo <= v <= hi), key=lambda v: (abs(v), v < 0)))
        size *= len(spots[-1])
    if not spots:
        yield ()
        return
    if size <= 4000:
        yield from itertools.product(*spots)
    else:
        yield from itertools.product(*[s[:6] for s in spots[:5]], *[s[:1] for s in spots[5:]])
        for _ in range(4000):
            yield tuple(rnd.choice(s) for s in spots)

    def some(t):
        if t.startswith("list"):
            return [some(t[5:-1]) for _ in range(rnd.randint(0, 7))]
        return rnd.choice([False, True]) if t == "bool" else max(RANGE[t][0], min(RANGE[t][1], rnd.choice([
            rnd.randint(-50, 50), rnd.randint(-10 ** 4, 10 ** 4), rnd.randint(*RANGE[t])])))
    for _ in range(4000):
        yield tuple(some(t) for t in types)


def tame(f, name):
    """Can the small interpreter work out the rules of this type?"""
    return all(base and y.op in KNOWN for n, base, rules in f.ruled if n == name for r in rules for y in expressions([[r]]))


def runs(f, funcs, seen=()):
    """Can the small interpreter run this function, and everything it calls?"""
    plain = lambda t: t in PLAIN or t == "void" or t.startswith("list") and t[5:-1] in PLAIN
    if f.top or not all(plain(t) for t in [t for _, t in f.params] + [f.ret] + list(f.vars.values())):
        return False
    if any(n.k not in ("assign", "if", "while", "break", "continue", "return", "setidx", "append", "expr", "halt") for n in walk(f.body)):
        return False
    said = {id(x) for n in walk(f.body) if n.k == "halt" for x in expressions([[n.x]]) if n.x}  # the text of an assert is not run
    rules = list(f.requires) + list(f.ensures) + [r for n in walk(f.body) if n.k == "while" for r in n.rules]
    for x in list(expressions(f.body)) + list(expressions([rules])):
        if x.op == "always" and (x.deep or not tame(f, x.fit)):
            return False
        if x.op == "call":
            if x.fn != f.name and x.fn not in seen and not runs(funcs[x.fn], funcs, seen + (f.name,)):
                return False
        elif id(x) not in said and x.op not in KNOWN and x.op not in ("idx", "len", "list", "fill", "listref"):
            return False
    return True


def really_breaks(f, funcs, items, ends, seconds=0.4):
    """The solver could not decide something about this function. Run it on many inputs: a problem that really happens is shown with its input."""
    open_, stuck = [i for i in items if i["verdict"] == "unproven"], not ends
    if not runs(f, funcs):
        return
    types, stop_at = [t for _, t in f.params], time.thread_time() + seconds  # other threads must not use up this time
    for args in guesses([f], types, types):
        if time.thread_time() > stop_at or not open_ and not stuck:
            return
        own = lambda: [list(v) if isinstance(v, list) else v for v in args]
        r = Runner(f)
        r.funcs, r.watch = funcs, True
        if not r.allowed(own()):
            continue
        result, line, word, kind = None, None, "", "rule"
        try:
            result = r.call(own())
            r.math, r.result = True, result
            for e in f.ensures:
                if not r.x(e):
                    line, word = e.src_line, "ensures"
                    break
        except Broken as e:
            line, word = e.args
        except Endless as e:
            line, word = e.args[0], "ends"
        except Stop as e:
            line, word, kind = (None if r.math and result is not None else e.args[0]), e.args[1] if len(e.args) > 1 else "", "safety"
        except TooLong:
            pass
        if not line:
            continue
        shown = {re.sub(r"__u\d+$", "", p): v for (p, _), v in zip(f.params, args)}
        returned = result if word == "ensures" else None
        proof = {"verdict": "broken", "inputs": shown, "returned": returned,
                 "example": listed(shown) + (f" gives result = {str(returned).lower()}" if returned is not None else "")}
        if word == "ends":
            if stuck:
                items.append({"line": line, "what": "this loop can run forever", "kind": "safety", **proof})
                stuck = False
            continue
        same = [i for i in open_ if i["line"] == line and i["kind"] == kind and word in i["what"]]
        if len(same) == 1:  # several on one line: it is not sure which one this was
            same[0].update(proof)
            open_.remove(same[0])


class Same(Verifier):
    """The verifier, holding two functions at once. `self.at` says which one is being walked."""
    def __init__(self, funcs, old, new, path, seconds=30, old_works=False):
        for n in (old, new):
            if n not in funcs:
                raise UlfError(f"there is no function '{n}' in this file (it has: {', '.join(funcs) or 'none'})", 0, "name")
        super().__init__(funcs, [], path, max(2000, seconds * 1000 // 15), seconds)
        self.pair, self.seconds, self.old_works = (funcs[old], funcs[new]), seconds, old_works

    # ---- the whole answer

    def answer(self):
        old, new = self.pair
        covers = "inputs that fit " + ", ".join(f"{self.label(p)}: {tname(t, old.lang)}" for p, t in old.params) if old.params else "the call without inputs"
        rule = [r for r in old.requires]
        base = {"old": old.name, "new": new.name, "covers": covers + (f" and the 'requires' of {old.name}" if rule else "")
                + (f", where {old.name} does not stop" if self.old_works else ""), "inputs": {}, "old_result": None, "new_result": None}
        why = self.unsupported()
        if why:
            return dict(base, answer="not_proved", reason=why)
        hit, tried = self.search()
        base["tried"] = tried
        if not hit:
            why, hit = self.prove()
        if hit:
            args, a, b = hit
            return dict(base, answer="different", reason="this input gives different answers", inputs=self.named(args), old_result=a, new_result=b)
        if why:
            if self.endless is not None:
                where = listed(self.named(self.endless))
                why = f"with {where}, {old.name} finished quickly but {new.name} was still running after {Runner(new).limit} steps. Check that its loop can end. ({why})"
            return dict(base, answer="not_proved", reason=why)
        return dict(base, answer="same", reason="proved for every input")

    def label(self, p): return re.sub(r"__u\d+$", "", p)
    def named(self, args): return {self.label(p): v for (p, _), v in zip(self.pair[0].params, args)}

    def unsupported(self):
        old, new = self.pair
        if len(old.params) != len(new.params):
            return "the two functions take a different number of inputs"
        kinds = [(a, b) for (_, a), (_, b) in zip(old.params, new.params)] + [(old.ret, new.ret)]
        for f in self.pair:
            for t in [t for _, t in f.params] + [f.ret] + list(f.vars.values()):
                if t not in PLAIN:
                    return f"'{f.name}' uses {tname(t, f.lang)}; only whole numbers and true/false can be compared so far"
            for n in walk(f.body):
                if n.k not in ("assign", "if", "while", "break", "continue", "return"):
                    return f"'{f.name}' does more than calculate (line {n.line}); only pure calculations can be compared so far"
            for x in list(self.exprs(f.body)) + [y for r in f.requires for y in self.exprs([[r]])]:
                if x.op == "call":
                    return f"'{f.name}' calls another function (line {x.line}); that cannot be compared so far"
                if x.op not in KNOWN or x.op == "always" and (x.deep or not tame(f, x.fit)):
                    return f"'{f.name}' uses something that cannot be compared so far (line {x.line})"
        if any((a == "bool") != (b == "bool") for a, b in kinds):
            return "one function uses true/false where the other uses a number"
        return None

    # ---- trying

    def run_both(self, args):
        """None if this input does not count or takes too long, else (same?, old result, new result) in words or numbers."""
        old, new = self.pair
        ra, rb = Runner(old), Runner(new)
        if not ra.allowed(args):
            return None

        def result(r, f):
            try:
                if r is rb and (not all(t == "bool" or RANGE[t][0] <= v <= RANGE[t][1] for v, (_, t) in zip(args, f.params))):
                    return "refused: the input does not fit its type"
                if r is rb and not r.allowed(args):
                    return "refused by its 'requires'"
                return r.call(args)
            except Stop:
                return "stops"
        try:
            a = result(ra, old)
            if self.old_works and a == "stops":
                return None
            b = result(rb, new)
        except TooLong:
            if rb.steps > rb.limit and ra.steps * 20 < rb.limit and not getattr(self, "endless", None):
                self.endless = args
            return None
        both_stop = isinstance(a, str) and isinstance(b, str)
        return both_stop or type(a) == type(b) and a == b, a, b

    def search(self):
        """Try small and extreme inputs, then random ones. Returns (difference or None, how many inputs counted)."""
        old, new = self.pair
        end, tried, self.endless = time.time() + min(3, self.seconds / 4), 0, None
        self.samples = []
        for args in guesses(self.pair, [a for _, a in old.params], [b for _, b in new.params]):
            if time.time() > end:
                break
            got = self.run_both(args)
            if got:
                tried += 1
                if not got[0]:
                    return (args, got[1], got[2]), tried
                if len(self.samples) < 6 or tried % 400 == 0 and len(self.samples) < 12:
                    self.samples.append(args)
        return None, tried

    # ---- proving

    def prove(self):
        """(why it is not proved, a real difference). Both None means proved."""
        # The loop rules are used below, so they must be proved first, by the ordinary verifier.
        stops = []
        for f in self.pair:
            r = Verifier(self.funcs, [], self.path, self.ms, max(1, self.deadline - time.time())).function(f)
            for i in r["items"]:
                if "invariant" in i["what"] or "never all be true" in i["what"] or "no value can ever" in i["what"]:
                    return f"a rule in '{f.name}' is not proved (line {i['line']}): {i['what']}", None
                if i["kind"] == "safety" and f is self.pair[0]:
                    stops.append(f"line {i['line']}: {i['what']}")
        try:
            why, hit = self.prove_all()
        finally:
            if getattr(self, "z", None):
                self.z.close()
        if why and stops and not self.old_works and not hit:
            # Often only the inputs that stop the old function are in the way. Then say exactly that.
            old, rest = self.pair[0].name, self.deadline - time.time()
            if rest > 2:
                easier = Same(self.funcs, old, self.pair[1].name, self.path, int(rest), True)
                easier.samples = [s for s in self.samples if easier.run_both(s)]
                if easier.prove() == (None, None):
                    return (f"proved for every input where {old} does not stop, but {old} might stop ({'; '.join(stops)}). Rule that out with an 'invariant' "
                            f"or 'requires' in {old} (a comment, the code stays the same), or leave those inputs out with --where-old-works"), None
            why += f". Also, {old} might stop ({'; '.join(stops)}): try --where-old-works"
        return why, hit

    def prove_all(self):
        from .verify import Z3
        old, new = self.pair
        self.z, self.n, self.count, self.found, self.shown = Z3(self.path), 0, 0, {}, []
        self.no_texts()
        self.math, self.quiet, self.calls, self.unsure, self.ends, self.sums = False, 0, set(), False, True, {}
        self.halts, self.rets, self.nests, self.entries = ([], []), ([], []), ([], []), [None, None]
        for name in ["bits38", "bits124", "bits94", "right"] + ["left_" + t for t in RANGE]:  # & | ^ >> <<
            self.z.send(f"(declare-fun f_{name} (Int Int) Int)")
        a, b = State("true", {}, False), State("true", {}, False)
        args = []
        self.switch(0)
        for p, ty in old.params:
            v = self.anything(a, ty, "in")
            a.env[p] = v
            args.append(v)
        self.entries[0] = self.entry = dict(a.env)
        for r in old.requires:
            self.z.send(f"(assert {self.rule(r, a)})")
        self.switch(1)
        for (p, ty), v, (_, was) in zip(new.params, args, old.params):
            if ty != "bool" and not (RANGE[ty][0] <= RANGE[was][0] and RANGE[was][1] <= RANGE[ty][1]):
                self.need(b, self.in_range(ty, v), 0, "")
            b.env[p] = v
        self.entries[1] = self.entry = dict(b.env)
        for r in new.requires:
            self.need(b, self.rule(r, b), 0, "")
        self.walk_pair(old.body, new.body, a, b)

        stop, back = [self.any(h) for h in self.halts], [self.any(p for p, _ in r) for r in self.rets]
        values = []
        for i, f in enumerate(self.pair):
            v = self.new(sort(f.ret), "out")
            for p, t in self.rets[i]:
                self.z.send(f"(assert (=> {p} (= {v} {t})))")
            values.append(v)
        # Self-test: inputs that really work must still be possible here, or the questions themselves would be wrong.
        for s in self.samples:
            if self.z.check([f"(= {v} {self.lit(x)})" for v, x in zip(args, s)], [], 1000)[0] == "unsat":
                raise UlfError("internal verifier problem: a possible input was ruled out. Please report it", 0, "verifier")
        equal = f"(= {values[0]} {values[1]})"
        asks = [f"(and {back[0]} (not {stop[0]}) {back[1]} (not {stop[1]}) (not {equal}))", f"(and {back[0]} (not {stop[0]}) {stop[1]})"]
        if not self.old_works:
            asks.append(f"(and {stop[0]} {back[1]} (not {stop[1]}))")
        for q in asks:
            r, vals = "unknown", ""
            if time.time() < self.deadline:
                r, vals = self.z.check([q], args, self.ms)
                if r == "unknown" and time.time() < self.deadline:
                    r, vals = self.z.fresh_check([q], args, self.ms * 3, self.path)
            if r == "sat" and args:
                got = self.model(vals, args)
                res = self.run_both(got) if got else None
                if res and not res[0]:
                    return None, (got, res[1], res[2])
            if r != "unsat":
                loops = sorted({n.line for f in self.pair for n in walk(f.body) if n.k == "while"})
                return ("no difference was found, but it could not be proved" + (
                    f". Loops are hard: give both the same shape, or add an 'invariant' above them (lines {', '.join(map(str, loops))})" if loops else ". Write the calculation in the same steps as in the old function")), None
        if not self.ends:
            return "no difference was found, but it could not be proved that both functions always end", None
        return None, None

    def lit(self, v): return str(v).lower() if isinstance(v, bool) else str(v) if v >= 0 else f"(- {-v})"

    def model(self, vals, args):
        got = dict(re.findall(r"\(\s*([^\s()]+!\d+)\s+(\(-\s+\d+\)|-?\d+|true|false)\s*\)", vals))
        out = [re.sub(r"[()\s]", "", got[t]) if t in got else None for t in args]
        return None if None in out else tuple(v == "true" if v in ("true", "false") else int(v) for v in out)

    def any(self, ps):
        ps = list(ps)
        return "false" if not ps else ps[0] if len(ps) == 1 else f"(or {' '.join(ps)})"

    def sure(self, *claims):
        """Can these never be true together?"""
        if time.time() > self.deadline:
            return False
        return self.z.check(list(claims), [], 500)[0] == "unsat"

    def switch(self, i):
        self.at, self.f, self.entry, self.loops = i, self.pair[i], self.entries[i], self.nests[i]
        self.ruled, self.with_fields = {name: rules for name, _, rules in self.f.ruled}, set()  # types with fields cannot be compared yet

    # A stop does not end the question here: it is an outcome to compare. So nothing is ever assumed to "not happen";
    # the path is narrowed instead, and the stop is written down.

    def need(self, st, goal, line, what, kind="safety"):
        if self.math or kind == "rule" or goal == "true":
            return False
        halt, go = self.new("Bool", "halt"), self.new("Bool", "go")
        self.z.send(f"(assert (= {halt} (and {st.p} (not {goal}))))\n(assert (= {go} (and {st.p} {goal})))")
        self.halts[self.at].append(halt)
        st.p = go
        return False

    def branchy(self, st, c, yes, x):
        sub = self.when(st, c, yes)
        before = sub.p
        t = self.x(x, sub)
        if sub.p != before:  # a stop inside this part also ends the paths around it
            go = self.new("Bool", "go")
            self.z.send(f"(assert (= {go} (and {st.p} (=> {before} {sub.p}))))")
            st.p = go
        return t

    def opaque(self, st, ty, what, *terms):
        """The solver may not know what 'a ^ b' is, but it is the same number every time for the same a and b."""
        name = "f_" + re.sub(r"\W", lambda m: str(ord(m.group())), what)
        r = self.unknown(st, ty)
        self.fact(st, f"(= {r} ({name} {' '.join(terms)}))")
        return r

    def mirror(self, st, a, b):
        """How a % b and -a % b belong together. The solver does not see this by itself when b is not a plain number,
        and C and Python round in different directions, so comparing them needs it. The solver's own mod is never negative."""
        if not re.fullmatch(r"\d+|\(- \d+\)", b):
            c = f"(ite (> {b} 0) {b} (- {b}))"
            self.fact(st, f"(=> (not (= {b} 0)) (and (= (mod {a} {b}) (mod {a} {c})) (= (mod (- {a}) {b}) (mod (- {a}) {c})) "
                          f"(= (mod (- {a}) {c}) (ite (= (mod {a} {c}) 0) 0 (- {c} (mod {a} {c}))))))")
            self.fact(st, f"(=> (not (= {b} 0)) (= (div (- {a}) {c}) (ite (= (mod {a} {c}) 0) (- (div {a} {c})) (- (- (div {a} {c})) 1))))")

    def finish(self, f, st, result):
        self.rets[self.at].append((st.p, result))

    def mark(self):
        return [len(v) for pair in (self.halts, self.rets) for v in pair]

    def reset(self, mark):
        for v, n in zip([v for pair in (self.halts, self.rets) for v in pair], mark):
            del v[n:]

    # ---- side by side

    def one(self, i, body, st):
        self.switch(i)
        return self.block(body, st)

    def walk_pair(self, one, two, a, b):
        """Walk two blocks. Loops at the same place are taken together."""
        la, lb = [i for i, s in enumerate(one) if s.k == "while"], [i for i, s in enumerate(two) if s.k == "while"]
        if len(la) != len(lb) or not la:
            return self.one(0, one, a), self.one(1, two, b)
        pa = pb = 0
        for i, j in zip(la, lb):
            a, b = self.one(0, one[pa:i], a), self.one(1, two[pb:j], b)
            if a and b:
                a, b = self.loops_together(one[i], two[j], a, b)
            else:
                a, b = self.one(0, [one[i]], a), self.one(1, [two[j]], b)
            pa, pb = i + 1, j + 1
        return self.one(0, one[pa:], a), self.one(1, two[pb:], b)

    def loops_together(self, s, t, a, b):
        pair, states = (s, t), (a, b)
        info, facts = [], []
        for i in (0, 1):
            self.switch(i)
            mod, grow = self.touched(pair[i])
            info.append((mod, grow))
            facts.append([g for g in self.guesses(pair[i], states[i], mod, grow) if self.holds(states[i], g(states[i]))])
        names = [[k for k in sorted(info[i][0]) if k in states[i].env] for i in (0, 1)]
        kind = [lambda k, f=f: (f.vars.get(k) or dict(f.params)[k]) == "bool" for f in self.pair]
        equal = [(k, m) for k in names[0] for m in names[1] if kind[0](k) == kind[1](m)][:150]
        equal = [e for e in equal if self.sure(a.p, b.p, f"(not (= {a.env[e[0]]} {b.env[e[1]]}))")]
        good = False
        while equal:
            mark = self.mark()
            self.z.push()
            self.quiet += 1
            r = self.rounds(pair, states, info, facts, equal)
            both = [r["at"]]
            if self.old_works:
                both.append(f"(not {r['halt'][0]})")
            ends = r["end"]
            keep, kept = equal, facts
            if ends[0] and ends[1]:
                keep = [e for e in equal if self.sure(*both, ends[0].p, ends[1].p, f"(not (= {ends[0].env[e[0]]} {ends[1].env[e[1]]}))")]
            kept = []
            for i in (0, 1):
                self.switch(i)
                # Each function's own facts, on rounds that both take.
                kept.append([g for g in facts[i] if not ends[i] or self.sure(*both, ends[i].p, f"(not {g(ends[i])})")])
            stable = len(keep) == len(equal) and all(len(x) == len(y) for x, y in zip(kept, facts))
            if stable:
                good = all(self.sure(*both, f"(not (= {x} {y}))") for x, y in (r["exit"], r["break"], r["back"]))
                good = good and (self.sure(*both, r["halt"][1]) if self.old_works else self.sure(*both, f"(not (= {r['halt'][0]} {r['halt'][1]}))"))
            self.quiet -= 1
            self.z.pop()
            self.reset(mark)
            if stable:
                break
            equal, facts = keep, kept
        if not good:  # walk them one at a time instead
            return self.one(0, [s], a), self.one(1, [t], b)
        r = self.rounds(pair, states, info, facts, equal)
        if not self.quiet:
            alone = []
            for i in (0, 1):
                self.switch(i)
                alone.append(self.finishes(pair[i], r["start"][i], r["end"][i]))
            # Loops in step end together. If only one function gets here, its loop must end by itself.
            if not all(alone) and not self.sure(f"(not (= {a.p} {b.p}))"):
                self.ends = False
        return tuple(self.merge_side(i, [r["out"][i]] + r["breaks"][i]) for i in (0, 1))

    def merge_side(self, i, states):
        self.switch(i)
        return self.merge(states)

    def rounds(self, pair, states, info, facts, equal):
        """One round of both loops, from any state where the facts hold and the pairs in `equal` are equal."""
        heads, starts, outs, cs = [], [], [], []
        mark = self.mark()
        for i in (0, 1):
            self.switch(i)
            heads.append(self.havoc(states[i], *info[i]))
        at = f"(and {states[0].p} {states[1].p})"
        for k, m in equal:
            self.z.send(f"(assert (=> {at} (= {heads[0].env[k]} {heads[1].env[m]})))")
        for i in (0, 1):
            self.switch(i)
            for g in facts[i]:  # proved only for rounds that both functions take
                self.z.send(f"(assert (=> {at} {g(heads[i])}))")
            for r in pair[i].rules:
                self.fact(heads[i], self.rule(r, heads[i]))
            cs.append(self.name(heads[i], "bool", self.x(pair[i].c, heads[i])))
            starts.append(self.when(heads[i], cs[i]))
            outs.append(self.when(heads[i], cs[i], False))
            self.loops.append(([], []))
        ends = list(self.walk_pair(pair[0].body, pair[1].body, starts[0].copy(), starts[1].copy()))
        breaks = []
        for i in (0, 1):
            self.switch(i)
            br, cont = self.loops.pop()
            ends[i] = self.merge([ends[i]] + cont)
            if ends[i]:
                ends[i] = self.block(pair[i].update, ends[i])
            breaks.append(br)
        new = [self.halts[0][mark[0]:], self.halts[1][mark[1]:], self.rets[0][mark[2]:], self.rets[1][mark[3]:]]
        return {"at": at, "start": starts, "end": ends, "out": outs, "breaks": breaks, "exit": [o.p for o in outs],
                "break": [self.any(s.p for s in x) for x in breaks], "back": [self.any(p for p, _ in x) for x in new[2:]],
                "halt": [self.any(x) for x in new[:2]]}


def explain(got):
    old, new = got["old"], got["new"]
    if got["answer"] == "same":
        return f"same: {old} and {new} give the same answer for every input\n  covers: {got['covers']}\n  also tried: {got['tried']} inputs"
    if got["answer"] == "different":
        where = ", ".join(f"{k} = {str(v).lower() if isinstance(v, bool) else v}" for k, v in got["inputs"].items()) or "no inputs"
        tip = ""
        if got["old_result"] == "stops":
            tip = f"\n  If inputs that stop {old} do not matter, add --where-old-works. Or rule them out with a 'requires' above {old}."
        return f"DIFFERENT: {where}\n  {old}: {got['old_result']}\n  {new}: {got['new_result']}{tip}"
    return f"not proved: {got['reason']}" + (f"\n  tried: {got['tried']} inputs, all the same" if got.get("tried") else "")
