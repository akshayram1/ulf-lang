"""ulf model: tries every order of steps of a small state machine, and shows the shortest way to a broken rule.

The machine is ordinary code:
  state    a type with fields: whole numbers, true/false, text, or one of these that can be missing
  start    functions called start or start_..., which give a first state
  steps    every function that takes the state and gives the next one, or changes the one it got. Its 'requires' says when it is possible
  rules    'always' above the state type, 'ensures' and asserts of the steps, and functions that take the state and answer true or false:
           always_... (true in every state), never_... (false in every state), reach_... (true in at least one state)

The search goes through the states in order of distance from the start, so the first way that is found to any state is a shortest one.
Steps run in the interpreter of same.py, extended with structs and text. It reads the same typed core that the compiler reads, and
gives up on everything it does not know. "Every reachable state" is said only when no state was left and nothing was given up.
Every way that is shown is also run by a real program first, made by the same compiler as always, which compares each state with the search.

When the search cannot finish, the verifier tries induction instead: the rule of the type holds at the start, and each step keeps it.
"""
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import time

from .fits import exact
from .lower import X, expressions, walk
from .same import KNOWN, Broken, Endless, Runner, Stop, TooLong
from .testing import Rules, Tests, Unsure, letters, written
from .tree import HAS, RANGE, VALUE, UlfError, held, is_opt, shown, tname

MOST = 1000  # values of one parameter
EFFORT = 100_000  # what one step may do, counted in small pieces of work
LONGEST = 300  # steps of a way that is run by a real program
TEXTS = ("len", "has", "starts", "ends", "find", "strip", "upper", "lower", "cmp")
OPS = KNOWN | {"idx", "len", "list", "fill", "listref", "ref", "copy", "field", "make", "none", "must", "call", "join", "size"}
STATEMENTS = ("assign", "put", "if", "while", "break", "continue", "return", "setidx", "append", "expr", "halt")
CLAIM = re.compile(r"([Aa]lways|[Nn]ever|[Rr]each)(?=_|[A-Z0-9])")
START = re.compile(r"[Ss]tart(?=_|[A-Z0-9]|$)")
MARK = "ulf-model: "


class Trouble(Exception):
    """Something is wrong on this way: (kind, line, what, the state that breaks the rule or None)."""


class GiveUp(Exception):
    """The search cannot go on, for this reason."""


def last(f): return shown(f.name).split(".")[-1]
def label(p): return re.sub(r"__u\d+$", "", p)
def scalar(t): return t in RANGE or t in ("bool", "str")
def simple(t): return scalar(t) or is_opt(t) and scalar(held(t))


# ---- running one step

class Walk(Rules):
    """Runs a function exactly as the compiled program does, also with structs. A struct is a dictionary here, a missing value is None."""
    watch, depth, math, exact_rules = True, 0, False, {}

    def __init__(self, f, funcs, steps=EFFORT):
        Runner.__init__(self, f, steps)
        self.funcs = funcs

    def go(self, args):
        """The result. Every rule on the way is checked."""
        f = self.f
        self.env = {p: v.copy() if p in f.copied and isinstance(v, dict) else v for (p, _), v in zip(f.params, args)}
        self.entry = {p: v.copy() if isinstance(v, (dict, list)) else v for p, v in self.env.items()}
        self.result = self.block(f.body)[1]
        try:
            self.check(f.ensures, "ensures")
        except Broken as e:
            after = self.result if isinstance(self.result, dict) else next((self.env[p] for i, (p, _) in enumerate(f.params) if i in f.changes and isinstance(self.env[p], dict)), None)
            raise Trouble("rule", e.args[0], "this 'ensures' does not hold", None if self.depth or after is None else (None, after, e.args[0]))
        return self.result.copy() if isinstance(self.result, dict) else self.result

    def check(self, rules, word):
        try:
            Runner.check(self, rules, word)
        except Stop:
            raise Unsure

    def own(self, x):
        v = self.x(x)
        return v.copy() if isinstance(v, dict) else v

    def put(self, s):
        v = self.own(s.x)
        self.x(s.to.a[0])[s.to.f] = v

    def x(self, x):
        do = MORE.get(x.op)
        if do:
            self.tick()
            return do(self, x)
        return Rules.x(self, x)

    def words(self, x, s, *more):
        if x.fn == "cmp":  # by characters, and in JavaScript by UTF-16 units
            a, b = ((t.encode("utf-16-be" if x.lang in (1, 4) else "utf-8")) for t in (s, more[0]))
            return (a > b) - (a < b)
        return Rules.words(self, x, s, *more)

    def x_field(self, x):
        v = self.x(x.a[0])
        if not is_opt(x.a[0].ty):
            return v[x.f]
        if x.f == VALUE and v is None:
            raise Unsure
        return v is not None if x.f == HAS else v

    def x_make(self, x):
        if is_opt(x.ty):
            return self.x(x.a[1]) if self.x(x.a[0]) else None
        return dict(zip([n for n, _ in self.f.types[x.ty[4:]]], [self.x(i) for i in x.a]))

    def x_must(self, x):
        v = self.x(x.a[0])
        if v is None:
            raise Stop(x.line, "empty")
        return v

    def x_always(self, x):
        v, env, what = self.x(x.a[0]), self.env, f"this breaks the 'always' rule of {shown(x.fit)}"
        self.env = v if isinstance(v, dict) else {"value": v}
        for r in next(rules for n, _, rules in self.f.ruled if n == x.fit):
            y = self.exact_rules.get(id(r)) or self.exact_rules.setdefault(id(r), (exact(r), r))  # r is kept, so its id stays its own
            try:
                ok = self.x(y[0])
            except Stop:
                raise Trouble("stop", x.line, f"{what}: a number in the rule gets too big, or it divides by zero", None)
            if not ok:
                raise Trouble("always", r.src_line, what, (x.fit, v, x.line))
        self.env = env
        return v

    def x_call(self, x):
        g, args = self.funcs[x.fn], [self.x(i) for i in x.a]
        inner = Walk(g, self.funcs, self.limit - self.steps)
        inner.depth = self.depth + 1
        if inner.depth > 40:
            raise TooLong
        try:
            bad = inner.refuses(args)
            if bad:
                raise Trouble("rule", x.line, f"this call breaks a 'requires' of '{shown(x.fn)}' (line {bad.src_line})", None)
            inner.math = False
            return inner.go(args)
        finally:
            self.steps += inner.steps

    def refuses(self, args):
        """The first 'requires' that does not allow these inputs, or None."""
        self.math = True
        self.env = self.entry = {p: v for (p, _), v in zip(self.f.params, args)}
        try:
            return next((r for r in self.f.requires if not self.x(r)), None)
        except Stop:
            raise Unsure


MORE = {"field": Walk.x_field, "make": Walk.x_make, "must": Walk.x_must, "always": Walk.x_always, "call": Walk.x_call,
        "none": lambda w, x: None, "ref": lambda w, x: w.x(x.a[0]), "copy": lambda w, x: w.own(x.a[0]), "join": lambda w, x: "".join([w.x(i) for i in x.a]),
        "list": Runner.x, "fill": Runner.x}


def stops(e):
    """What a Stop of the interpreter means."""
    word = e.args[1] if len(e.args) > 1 else ""
    return {"assert": "this assert fails", "list position": "a list position is outside the list", "empty": "this value is empty (null)",
            "": "the program stops here (a division by zero, or a value that is not allowed)", "can ": "a number does not fit here"}.get(word, f"a whole number gets too big or too small {word}")


def unknown(f, funcs, done):
    """The first thing in this function, or in one that it calls, that the interpreter does not know: a sentence, or None."""
    if f.name in done:
        return None
    done.add(f.name)

    def fine(t):
        if t == "void" or simple(t) or t[:5] == "list[" and scalar(t[5:-1]):
            return True
        return t[:4] == "rec:" and not is_opt(t) and t[4:] in f.types and all(simple(x) for _, x in f.types[t[4:]])
    name = shown(f.name)
    tip = " (for whole numbers, write int instead of number)" if f.lang == "js" else ""
    if any(x.op == "input" for x in expressions(f.body)):
        line = next(x.line for x in expressions(f.body) if x.op == "input")
        return f"line {line or f.line}: '{name}' uses files, JSON, requests, packages or other things from outside. A step can only calculate the next state"
    for v, t in list(f.params) + [("the result", f.ret)] + list(f.vars.items()):
        if not fine(t):
            return f"line {f.line}: '{name}' uses {tname(t, f.lang)} for {label(v)}. A machine can have whole numbers, true/false, text, structs of these and lists of these{tip if t == 'f64' else ''}"
    said = {id(x) for n in walk(f.body) if n.k == "halt" for x in expressions([[n.x]]) if n.x}  # the text of an assert is not needed
    for n in walk(f.body):
        if n.k and n.k not in STATEMENTS or n.k == "put" and (n.how != "set" or n.to.op != "field"):
            what = {"print": "prints", "raise": "raises an error (say when a step is possible with 'requires')", "try": "catches errors"}.get(n.k, "does something that cannot be followed")
            return f"line {n.line}: '{name}' {what}. A step can only calculate the next state"
    rules = list(f.requires) + list(f.ensures) + [r for n in walk(f.body) if n.k == "while" for r in n.rules] + [r for _, _, rs in f.ruled for r in rs]
    for x in list(expressions(f.body)) + list(expressions([rules])):
        if id(x) in said:
            continue
        if x.op not in OPS and not (x.op == "text" and x.fn in TEXTS) or not fine(x.ty) or x.op == "always" and x.deep or x.op == "size" and x.a[0].ty[:5] != "list[":
            what = "decimal numbers" if x.ty in ("f64", "f32") else "something that cannot be followed (like turning a number into text)"
            return f"line {x.line or f.line}: '{name}' uses {what}{tip if x.ty == 'f64' else ''}"
        why = unknown(funcs[x.fn], funcs, done) if x.op == "call" else None
        if why:
            return why
    return f"line {f.line}: '{name}' can raise an error" if f.throws else None


# ---- which values a parameter can have

def names(x): return {y.a_name for y in expressions([[x]]) if hasattr(y, "a_name")}


def span(r, p, free, walk, yes=True):
    """The values of p for which this rule can be true (or false, without yes): a set, a pair (lowest, highest), or None when it does not say.
    This may be too much, never too little. The rules themselves have the last word."""
    if r.op == "not":
        return span(r.a[0], p, free, walk, not yes)
    if r.op in ("and", "or"):
        a, b = (span(i, p, free, walk, yes) for i in r.a)
        if (r.op == "and") == yes:
            return b if a is None else a if b is None else both(a, b)
        return None if a is None or b is None else either(a, b)
    if not names(r) & free:
        try:
            return None if walk.x(r) == yes else set()
        except (Stop, Unsure):
            return None
    if r.op != "cmp":
        return None
    a, b = (inner(i) for i in r.a)
    rel = r.rel if yes else {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}[r.rel]
    if b.op in ("var", "entry") and b.a_name == p:
        a, b, rel = b, a, {"<": ">", "<=": ">=", ">": "<", ">=": "<="}.get(rel, rel)
    if a.op not in ("var", "entry") or a.a_name != p or names(b) & free or rel == "!=":
        return None
    try:
        v = walk.x(b)
    except (Stop, Unsure):
        return None
    if rel == "==":
        return {v}
    if isinstance(v, str):
        return None
    return {"<": (-BIG, v - 1), "<=": (-BIG, v), ">": (v + 1, BIG), ">=": (v, BIG)}[rel]


BIG = 1 << 70


def inner(x):
    while x.op == "conv":  # numbers in rules have no size limit, so this changes nothing
        x = x.a[0]
    return x


def both(a, b):
    if isinstance(a, set) and isinstance(b, set):
        return a & b
    if isinstance(a, set) or isinstance(b, set):
        some, (lo, hi) = (a, b) if isinstance(a, set) else (b, a)
        return {v for v in some if lo <= v <= hi}
    return max(a[0], b[0]), min(a[1], b[1])


def either(a, b):
    if isinstance(a, set) and isinstance(b, set):
        return a | b
    lows, highs = zip(*[(min(s), max(s)) if isinstance(s, set) else s for s in (a, b) if s] or [(0, -1)])
    return min(lows), max(highs)


def choices(f, args, tick):
    """Every allowed list of inputs. args: {parameter: value} for those that are known, which is the state."""
    todo = [(p, t) for p, t in f.params if p not in args]
    w = Walk(f, {})
    w.math = True
    tick()
    if not todo:
        order = [args[p] for p, _ in f.params]
        if not w.refuses(order):
            yield order
        return
    w.env = w.entry = args
    best = None
    for p, t in todo:
        got = [False, True] if t == "bool" else None
        if got is None and scalar(t):
            s = RANGE.get(t)
            for r in f.requires:
                w.steps = 0
                new = span(r, p, {q for q, _ in todo}, w)
                s = s if new is None else new if s is None else both(s, new)
            size = None if s is None else len(s) if isinstance(s, set) else max(0, s[1] - s[0] + 1)
            got = None if size is None or size > MOST else sorted(s) if isinstance(s, set) else list(range(s[0], s[1] + 1))
        if got is not None and (best is None or len(got) < len(best[1])):
            best = p, got
    if best is None:
        p, t = todo[0]
        raise GiveUp(f"line {f.line}: '{label(p)}' of '{shown(f.name)}' has too many values to try them all ({tname(t, f.lang)}). "
                     + (f"Limit it to at most {MOST} values with a 'requires', like: {label(p)} >= 0 {'and' if f.lang == 'python' else '&&'} {label(p)} < 4" if t in RANGE else
                        "Name its values in a 'requires'" if t == "str" else "A step can take the state, whole numbers, true/false and text"))
    for v in best[1]:
        yield from choices(f, {**args, best[0]: v}, tick)


# ---- the machine

class Machine:
    def __init__(self, core, funcs):
        self.core, self.ty, self.funcs, self.name = core, "rec:" + core, funcs, shown(core)
        self.starts, self.steps, self.claims, self.notes = [], [], [], []
        for f in funcs.values():
            self.sort(f)
        self.starts.sort(key=lambda f: f.line)
        self.steps.sort(key=lambda f: f.line)
        self.fields = [(n, t) for n, t in self.starts[0].types[core]]
        self.rules = next((rules for n, _, rules in self.starts[0].ruled if n == core), [])

    def sort(self, f):
        """What is this function for the machine?"""
        at = [i for i, (_, t) in enumerate(f.params) if t == self.ty]
        gives, name = f.ret == self.ty, shown(f.name)
        claim = CLAIM.match(last(f))
        if claim and at and f.ret == "bool":
            if len(f.params) != 1 or f.changes or f.requires:
                raise UlfError(f"'{name}' is read as a rule about {self.name}, so it takes only the state, does not change it, and has no 'requires'. Give it another name if it is something else", f.line, "contract")
            self.claims.append((claim.group(1).lower(), f))
        elif claim and at and not gives and not f.changes & set(at):
            raise UlfError(f"'{name}' is read as a rule about {self.name}, so it must answer true or false. Give it another name if it is something else", f.line, "contract")
        elif not at and gives and START.match(last(f)):
            self.starts.append(f)
        elif at and is_opt(f.ret) and held(f.ret) == self.ty:
            raise UlfError(f"'{name}' does not always give a next state. Say when it is possible with a 'requires', and always return a {self.name}", f.line, "unsupported")
        elif at and self.ty in f.ret and not gives:
            raise UlfError(f"'{name}' returns several states. A step returns one; give it a parameter for the choice, limited by a 'requires'", f.line, "unsupported")
        elif at and not gives and not f.changes & set(at) and any(f.params[i][0] in f.copied for i in at):
            self.notes.append(f"'{name}' is not a step: it changes only its own copy of the {self.name}, and does not return it")
        elif gives or f.changes & set(at):
            if not at:
                self.notes.append(f"'{name}' is not used: it takes no {self.name}, and is not called start or start_...")
            elif last(f).startswith("_"):
                self.notes.append(f"'{name}' is not a step of its own, because its name starts with _")
            elif len(at) > 1:
                raise UlfError(f"'{name}' takes more than one {self.name}, so it cannot be a step. Start its name with _ if it only helps other functions", f.line, "unsupported")
            elif gives and f.changes:
                raise UlfError(f"'{name}' changes the state it gets and also returns one, so it is not clear which is next. Do one of the two", f.line, "unsupported")
            else:
                self.steps.append(f)

    def every(self): return self.starts + self.steps + [f for _, f in self.claims]


def machines(funcs):
    found = []
    for f in funcs.values():
        if START.match(last(f)) and f.ret[:4] == "rec:" and not is_opt(f.ret) and f.ret[4:] in f.types and not any(t == f.ret for _, t in f.params) and f.ret[4:] not in found:
            found.append(f.ret[4:])
    if not found:
        raise UlfError("there is no state machine in this file. It needs a type with fields for the state, a function called start that returns the first one, "
                       "and functions that take a state and return the next one", 0, "model")
    out = [Machine(core, funcs) for core in found]
    for m in out:
        if not m.steps:
            raise UlfError(f"there are no steps for {m.name}. A step is a function that takes a {m.name} and returns the next one", m.starts[0].line, "model")
    used = {f.name for m in out for f in m.every()}
    for f in funcs.values():
        if CLAIM.match(last(f)) and f.ret == "bool" and f.name not in used and any(t[:4] == "rec:" for _, t in f.params):
            out[0].notes.append(f"'{shown(f.name)}' is not used: no start function gives the type it is about")
    return out


class Search:
    """Goes through the states of one machine, nearest first."""
    def __init__(self, m, states, seconds, strict):
        self.m, self.most, self.seconds, self.strict = m, states, seconds, strict
        self.end = time.monotonic() + seconds
        self.came = {}  # {state: (the state before, function, inputs)}
        self.level = []  # the states whose steps were not tried yet
        self.troubles, self.reached, self.reason = {}, {}, None
        self.tried = self.depth = self.stuck = 0
        self.dead = None  # the first state that no step leads out of

    def tick(self):
        if time.monotonic() > self.end:
            raise GiveUp(f"it was stopped after {self.seconds:g} seconds (--seconds)")

    def run(self):
        done = set()
        lang = self.m.starts[0].lang
        why = next((f"line {self.m.starts[0].line}: the field '{n}' of {self.m.name} is {tname(t, lang)}. A state can have whole numbers, true/false and text"
                    + (" (for whole numbers, write int instead of number)" if t == "f64" and lang == "js" else "") for n, t in self.m.fields if not simple(t)), None)
        why = why or next(filter(None, (unknown(f, self.m.funcs, done) for f in self.m.every())), None)
        try:
            if why:
                raise GiveUp(why)
            for f in self.m.starts:
                self.each(None, f, {})
            if not self.came and not self.troubles:
                raise GiveUp("no start function can run: their 'requires' allow nothing")
            while self.level and not self.troubles and not self.claimed() and not (self.strict and self.dead):
                now, self.level, self.depth = self.level, [], self.depth + 1
                for key in now:
                    self.leave(key)
            self.finished = not self.level and not self.troubles
        except GiveUp as e:
            self.finished, self.reason = False, str(e)
        if not self.level:
            self.depth = max(0, self.depth - 1)
        return self

    def claimed(self): return any(k != "reach" and f.name in self.reached for k, f in self.m.claims)

    def record(self, key): return dict(zip([n for n, _ in self.m.fields], key))

    def leave(self, key):
        """Every step out of this state."""
        moved = False
        for f in self.m.steps:
            state = next(p for p, t in f.params if t == self.m.ty)
            moved |= self.each(key, f, {state: self.record(key)})
        if not moved:
            self.stuck += 1
            self.dead = self.dead or key

    def each(self, key, f, known):
        """Runs this function with every input that is allowed."""
        moved = False
        try:
            for args in choices(f, known, self.tick):
                moved |= self.attempt(key, f, args)
        except (Unsure, TooLong, RecursionError):
            raise GiveUp(f"line {f.requires[0].src_line if f.requires else f.line}: a 'requires' of '{shown(f.name)}' could not be worked out")
        return moved

    def attempt(self, key, f, args):
        """Runs one step. True: something else than the same state came out."""
        self.tick()
        self.tried += key is not None
        at = next((i for i, (_, t) in enumerate(f.params) if t == self.m.ty), None)
        given = [v for i, v in enumerate(args) if i != at]
        args = [v.copy() if isinstance(v, dict) else v for v in args]
        got = self.guard(f, lambda w: w.go(args), key, f, given)
        if got is None:
            return True
        new = tuple((args[at] if f.ret == "void" or f.changes else got[1])[n] for n, _ in self.m.fields)
        if new not in self.came:
            if len(self.came) >= self.most:
                raise GiveUp(f"it was stopped after {self.most} different states (--states)")
            self.came[new] = key, f, given
            self.level.append(new)
            self.look(new)
        return new != key

    def look(self, key):
        """What do the rules say about a new state?"""
        for kind, g in self.m.claims:
            got = self.guard(g, lambda w: w.go([self.record(key)]), key, None, ())
            if got and got[1] != (kind == "always") and g.name not in self.reached:
                self.reached[g.name] = key
        w = Walk(self.m.starts[0], self.m.funcs)
        w.math, w.env = True, self.record(key)
        for r in self.m.rules:
            try:
                ok = w.x(r)
            except (Stop, Unsure):
                raise GiveUp(f"line {r.src_line}: this 'always' could not be worked out")
            if not ok:
                self.troubles.setdefault((r.src_line, "always"), dict(kind="always", line=r.src_line, what=f"this breaks the 'always' rule of {self.m.name}", at=r.src_line, key=key, last=None))

    def guard(self, f, run, key, step, given):
        """(True, result), or None when that is a trouble."""
        broken = None
        try:
            return True, run(Walk(f, self.m.funcs))
        except Trouble as e:
            kind, line, what, broken = e.args
        except Broken as e:
            kind, line, what = "invariant", e.args[0], "this 'invariant' is false " + ("when the loop starts" if "starts" in e.args[1] else "after a round")
        except Endless as e:
            kind, line, what = "endless", e.args[0], "this loop runs forever"
        except Stop as e:
            kind, line, what = "stop", e.args[0], stops(e)
        except (TooLong, RecursionError):
            raise GiveUp(f"line {f.line}: '{shown(f.name)}' does too much work to follow it")
        except Unsure:
            raise GiveUp(f"line {f.line}: '{shown(f.name)}' does something that could not be worked out for some state")
        end = dict(step=step, given=given, state=None) if step else None
        if broken and step and broken[0] in (self.m.core, None):
            end["state"] = tuple(broken[1][n] for n, _ in self.m.fields)
        self.troubles.setdefault((line, what), dict(kind=kind, line=line, what=what, at=broken[2] if broken else line, key=key, last=end, inside=None if step else f))
        return None

    def way(self, key, end=None):
        """[(function, inputs, state)] from the start to this state."""
        out = [(end["step"], end["given"], end["state"])] if end else []
        while key is not None:
            before, f, given = self.came[key]
            out.append((f, given, key))
            key = before
        return out[::-1]


# ---- running a way in a real program

class Replay(Tests):
    """Writes a program that takes the steps of one way, chosen by its input, and compares each state with what the search said."""
    def __init__(self, m, cases, funcs, tops):
        Tests.__init__(self, funcs, tops)
        self.m, self.cases = m, cases

    def wrap(self, emit):
        value = lambda t, v: emit.x_const(X("const", t, v=v))
        emit.w(f"pub fn main() -> u8{emit.needs} {{\nlet ulf_first: UlfIn = ulf_in_new()\nlet ulf_todo: str = ulf_in_all(mut ulf_first)")
        tell = lambda s: emit.w(f'std.sys.Stdio.eprintln("{MARK}{s}")')
        for n, c in enumerate(self.cases):
            emit.w(f'if ulf_todo == "{n}" {{')
            for i, (f, given, state) in enumerate(c["way"]):
                f, given, args = self.every[f.name], iter(given), []
                emit.w(f"let s{i}: S_{self.m.core} = s{i - 1}.clone()" if f.ret == "void" or f.changes else "")
                for j, (_, t) in enumerate(f.params):
                    args.append((f"mut s{i}" if j in f.changes else f"s{i - 1}") if t == self.m.ty else value(t, next(given)))
                call = f"f_{f.name}({', '.join(args)})"
                emit.w(call if f.ret == "void" else f"let r{i}: bool = {call}" if f.ret == "bool" else f"let t{i} = {call}" if f.changes else f"let s{i}: S_{self.m.core} = {call}")
                if state is None or c["stops"] and not c["ask"] and i == len(c["way"]) - 1:
                    tell("went on")
                    continue
                for (name, t), v in zip(self.m.fields, state):
                    at = f"s{i}.f_{name}"
                    same = f"{at} == {value(t, v)}" if not is_opt(t) else f"!{at}.f_{HAS}" if v is None else f"{at}.f_{HAS} && {at}.f_{VALUE} == {value(held(t), v)}"
                    emit.w(f"if !({same}) {{")
                    tell(f"differs {i}")
                    emit.w("}")
                tell(f"at {i}")
            if c["ask"]:
                emit.w(f"let answer: bool = f_{c['ask'].name}(s{len(c['way']) - 1})")
                tell("answer $answer")
            emit.w("}")
        emit.w("0u8\n}")


def replay(m, cases, src):
    """Runs every way in a real program. Sets c["confirmed"], and refuses to go on when the program does something else."""
    from . import cli
    todo = [c for c in cases if len(c["way"]) <= LONGEST and c["kind"] != "endless"]
    for c in cases:
        c["confirmed"] = False
    if not todo:
        return

    def made(funcs, tops):
        r = Replay(m, todo, funcs, tops)
        r.every = funcs
        return r
    with tempfile.TemporaryDirectory(prefix="ulf-") as d:
        exe = os.path.join(d, "app")
        try:
            lines = cli.compile_blood(src, exe, any(c["kind"] in ("rule", "invariant") for c in todo), tests=made)[2]
        except UlfError as e:
            if e.code == "setup":  # no Blood here: the search itself does not need it
                return
            raise
        for n, c in enumerate(todo):
            try:
                r = subprocess.run([exe], input=str(n).encode(), capture_output=True, timeout=20)
            except subprocess.TimeoutExpired:
                continue
            err, texts = r.stderr.decode("utf-8", "replace"), []
            said = re.findall(rf"^{MARK}(.*)$", err, re.M)
            with contextlib.redirect_stderr(io.StringIO()):
                cli.stopped(err, lines, src, "", lambda path, src, line, text: texts.append(text))
            if any("cannot be checked, because a number in it got too big" in t for t in texts):
                continue  # rules have exact numbers here, and 64 bits in the program
            want = [f"at {i}" for i in range(len(c["way"]) - bool(c["stops"] and not c["ask"]))]
            want += [f"answer {str(c['kind'] != 'always claim').lower()}"] if c["ask"] and not c["stops"] else []
            if c["kind"] == "invariant" and said == want + ["went on"]:
                continue  # a running program does not look at it when the loop is over
            if said != want or bool(r.returncode) != bool(c["stops"]):
                raise UlfError(f"the program does not do what the search expected ({', '.join(said) or 'nothing'} instead of {', '.join(want) or 'nothing'}). This is a bug in ulf, please report it", c["line"], "internal")
            c["confirmed"] = True


# ---- the answer

def induction(m, src, a):
    """Do the verifier's proofs cover every start and every step? (the reason why not, or None)"""
    from . import cli
    if not cli.z3_path():
        return "Z3 is missing. Run: ulf add z3"
    need, todo = set(), [f.name for f in m.starts + m.steps]
    while todo:
        n = todo.pop()
        if n not in need:
            need.add(n)
            todo += [x.fn for x in expressions(m.funcs[n].body) if x.op == "call"]
    got = {r["name"]: r for r in cli.verify(src, cli.open_cache(a)) if not r["top"]}
    for n in sorted(need, key=lambda n: m.funcs[n].line):
        r = got.get(n)
        if not r or r["items"] or r["weak"] or r["raises"] or r["exits"]:
            return f"'{shown(n)}' is not proved" + (f" (line {r['items'][0]['line']}: {r['items'][0]['what']})" if r and r["items"] else "")
    return None


def look_at(m, src, a, seconds):
    """Everything about one machine, ready to print."""
    s = Search(m, a.states, seconds, a.strict).run()
    cases, rules = [], []
    said = lambda f, kind: dict(rule=shown(f.name), kind=kind, line=f.line)
    for t in s.troubles.values():
        inside = t.get("inside")
        cases.append(dict(kind=t["kind"], line=t["at"], rule_line=t["line"], what=t["what"], way=s.way(t["key"], t["last"]), stops=bool(t["last"] or inside), ask=inside))
    for kind, f in m.claims:
        r = said(f, kind)
        if f.name in s.reached:
            c = dict(kind=kind + " claim", line=f.line, what=None, way=s.way(s.reached[f.name]), stops=False, ask=f)
            cases.append(c)
            r.update(answer="reached" if kind == "reach" else "broken", case=c)
        else:
            r["answer"] = "not known" if not s.finished else "never reached" if kind == "reach" else "holds"
        rules.append(r)
    if s.dead is not None and (a.strict or s.finished):
        cases.append(dict(kind="dead end", line=0, what=None, way=s.way(s.dead), stops=False, ask=None))
    replay(m, cases, src)
    for i, x in enumerate(m.rules):
        hit = next((c for c in cases if c["kind"] == "always" and c["rule_line"] == x.src_line), None)
        rules.insert(i, dict(rule="always", kind="type", line=x.src_line, answer="broken" if hit else "holds" if s.finished else "not known"))
    bad = bool(s.troubles) or any(r["answer"] in ("broken", "never reached") for r in rules) or a.strict and s.dead is not None
    out = dict(machine=m, search=s, cases=cases, rules=rules, no_proof=None, proved=False)
    if s.reason and not bad:
        out["no_proof"] = induction(m, src, a)
        if out["no_proof"] is None:
            out["proved"] = True
            for r in rules:
                r["answer"] = "proved" if r["kind"] == "type" else r["answer"]
    left = any(r["answer"] == "not known" for r in rules)
    # A dead end can only be ruled out by a finished search.
    out["answer"] = "broken" if bad else "every state checked" if s.finished else "proved by induction" if out["proved"] and not left and not a.strict else "not finished"
    return out


def state_of(m, key): return {n: letters(t, v) if v is not None and t in RANGE else v for (n, t), v in zip(m.fields, key) if "__h" not in n}


def value(v): return "none" if v is None else written(v)


def steps_of(m, way):
    """[(call, line, what changed, state)], ready to show."""
    out, before = [], {}
    for f, given, key in way:
        inputs = {label(p): letters(t, v) for (p, t), v in zip([p for p in f.params if p[1] != m.ty], given)}
        now = state_of(m, key) if key is not None else None
        out.append(dict(step=shown(f.name), line=f.line, inputs=inputs, changed=None if now is None else {k: v for k, v in now.items() if not out or before.get(k) != v or type(before.get(k)) != type(v)}, state=now))
        before = now or before
    return out


def tell(m, c, src):
    """The way, step by step."""
    from .front import where
    many = lambda s: f"{s['step']}({', '.join(f'{k} = {value(v)}' for k, v in s['inputs'].items())})"
    steps = steps_of(m, c["way"])
    size, cut = max(len(many(s)) for s in steps), len(steps) > 30
    if cut:  # the first and the last ones are enough to read
        steps[10:-10] = [None]
    for i, s in enumerate(steps):
        if s is None:
            print(f"      ... {len(c['way']) - 20} more steps (all of them with --json)")
            continue
        no = len(c["way"]) - len(steps) + i if cut and i > 10 else i
        file, line = where(src, s["line"])
        text = "" if s["changed"] is None else ", ".join(f"{k} = {value(v)}" for k, v in s["changed"].items()) or "nothing changes"
        print(f"  {'start' if not no else no:>5}  {many(s):{size}}  {f'{file}:' if file else 'line '}{line:<4} {text}".rstrip())
    if not c["confirmed"]:
        print("    note: this way was worked out by the search only, and not run again in a real program")


def count(n, word): return f"{n} {word}{'' if n == 1 else 's'}"


def report(a, src, got):
    from .front import local, where
    m, s = got["machine"], got["search"]
    lines = src.split("\n")

    def head(line, text):
        file, near = where(src, line)
        path = os.path.join(os.path.dirname(a.file), *file.split("/")) if file else a.file
        print(f"{path}{f':{near}' if line else ''}: {local(src, text)}" + (f"\n    {lines[line - 1].strip()}" if line else ""))
    far = lambda c: "at the start" if len(c["way"]) == 1 else f"after {count(len(c['way']) - 1, 'step')}"
    for c in got["cases"]:
        if c["kind"] in ("dead end", "reach claim"):
            continue
        if c["what"] is None:
            f = c["ask"]
            head(f.line, f"error: '{shown(f.name)}' is {'false' if c['kind'] == 'always claim' else 'true'} {far(c)}")
        else:
            head(c["line"], f"error: {c['what']}{' (line ' + str(c['rule_line']) + ')' if c['rule_line'] != c['line'] else ''}, {far(c)}")
        tell(m, c, src)
    for r in got["rules"]:
        if r["answer"] == "reached":
            print(f"reached: {r['rule']}, {far(r['case'])}")
            tell(m, r["case"], src)
        elif r["answer"] == "never reached":
            head(r["line"], f"error: no reachable state makes '{r['rule']}' true")
    dead = next((c for c in got["cases"] if c["kind"] == "dead end"), None)
    if dead:
        print((f"{a.file}: error" if a.strict else "note") + f": no step leads out of {'this state' if s.stuck == 1 else f'{s.stuck} states'}. Fine if this is the end, a deadlock if it is not. The nearest, {far(dead)}:")
        tell(m, dead, src)
    for n in m.notes:
        print("note: " + n)
    seen = f"{count(len(s.came), 'state')}, {count(s.tried, 'step')} tried"
    print(f"{m.name}: starts with {', '.join(shown(f.name) for f in m.starts)}; steps: {', '.join(shown(f.name) for f in m.steps)}")
    if got["answer"] == "every state checked" or got["answer"] == "broken" and s.finished:
        print(f"every reachable state was checked: {seen}, at most {count(s.depth, 'step')} from the start")
    elif got["answer"] == "broken":
        print(f"the search stopped at the first problem: {seen}")
    else:
        print(local(src, f"{'the search did not finish' if got['answer'][:6] == 'proved' else 'NOT FINISHED'}: {s.reason}")
              + f"\n  seen so far: {seen}, and no problem in them. That proves nothing about the others")
    if got["proved"]:
        print("proved by induction: " + (f"the 'always' rule of {m.name} holds at the start, and every step keeps it. So it holds in every reachable state, however many there are"
                                         if m.rules else "no step can stop or break its own rules, in whatever state it starts"))
    elif got["no_proof"]:
        print(local(src, f"induction does not help either: {got['no_proof']}"))
    for r in got["rules"]:
        name = f"always, line {where(src, r['line'])[1]}" if r["kind"] == "type" else r["rule"]
        if r["answer"] in ("holds", "proved", "not known"):
            print(f"  {r['answer']:9}  {name}")
    if not got["rules"]:
        print(f"  note: there is no rule about the states. Write '{'#' if m.steps[0].lang == 'python' else '//'} always: ...' above {m.name}, or a function called never_... that takes a {m.name}")


def as_json(src, got):
    from .front import local, where
    m, s = got["machine"], got["search"]

    def spot(line):
        file, near = where(src, line)
        return dict(file=file, line=near) if file else dict(line=near)
    way = lambda c: [dict(x, **spot(x["line"])) for x in steps_of(m, c["way"])]
    problems = [dict(**spot(c["line"]), kind=c["kind"], message=local(src, c["what"]) if c["what"] else f"{shown(c['ask'].name)} is {'false' if c['kind'] == 'always claim' else 'true'} here",
                     confirmed=c["confirmed"], way=way(c)) for c in got["cases"] if c["kind"] not in ("dead end", "reach claim")]
    problems += [dict(**spot(r["line"]), kind="never reached", message=f"no reachable state makes {r['rule']} true", confirmed=False, way=[]) for r in got["rules"] if r["answer"] == "never reached"]
    dead = next((c for c in got["cases"] if c["kind"] == "dead end"), None)
    rules = [dict(rule=r["rule"], **spot(r["line"]), answer=r["answer"], **({"confirmed": r["case"]["confirmed"], "way": way(r["case"])} if r["answer"] == "reached" else {})) for r in got["rules"]]
    return dict(state=m.name, answer=got["answer"], finished=s.finished, reason=s.reason and local(src, s.reason), states=len(s.came), steps_tried=s.tried, longest_way=s.depth,
                starts=[shown(f.name) for f in m.starts], steps=[shown(f.name) for f in m.steps], rules=rules, problems=problems,
                dead_ends=s.stuck, dead_end=way(dead) if dead else None, induction_failed=got["no_proof"] and local(src, got["no_proof"]), notes=m.notes)


def run(a):
    from . import cli
    if a.states < 1 or not a.seconds > 0:
        raise UlfError("--states and --seconds must be more than 0", 0, "setup")
    try:
        src = cli.load(a.file)
        funcs = cli.typed(src)[0]
        out = []
        for m in machines(funcs):
            out.append(look_at(m, src, a, a.seconds))
            if not a.json:
                report(a, src, out[-1])
    except UlfError as e:
        if not a.json:
            raise
        problems = [dict(line=x.line, code=x.code, message=x.msg) for x in getattr(e, "errors", [e])]
        print(json.dumps(dict(file=a.file, ok=False, answer="error", problems=problems, machines=[]), indent=2, ensure_ascii=False))
        return 1
    answers = {g["answer"] for g in out}
    code = 1 if "broken" in answers else 3 if "not finished" in answers else 0
    if a.json:
        print(json.dumps(dict(file=a.file, ok=not code, answer="broken" if code == 1 else "not finished" if code else "holds", machines=[as_json(src, g) for g in out]), indent=2, ensure_ascii=False))
    return code
