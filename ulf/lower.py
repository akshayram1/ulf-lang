"""Type-checks the tree and turns it into one small typed core.

Both the Blood generator (emit.py) and the verifier (verify.py) read this core, so what is proved
is what is compiled. All rules that differ between languages are decided here.
"""
import re

from .argslib import no_handler, untouched
from .errors import RAISES, Flow, Kinds, Settle, used
from .fits import Fits, about, erase, seen
from .iolib import FILES, ODD
from .syslib import HASHES, SYS
from .netlib import CLIENT, NETS, STILL, NetTypes
from .pkglib import JS, PKGS, PY, PkgTypes, inside_only
from .textlib import CODE, INPUT, TEXT
from .javalower import JavaTypes
from .tree import BITS, DROPPED, FLOATS, HAS, INTS, N, KEYS, OPTIONS, RANGE, VALUE, UlfError, bare, composite, held, is_fit, is_opt, key_name, looser, optional, parts, plain, tname, walk
from .uilib import UIS, check as check_ui

END = (1 << 63) - 1
# How each language calls its text operations: (name, number of values) -> the shared operation.
METHODS = {
    "python": {("upper", 0): "upper", ("lower", 0): "lower", ("strip", 0): "strip", ("isdigit", 0): "isdigit", ("isalpha", 0): "isalpha", ("isspace", 0): "isspace",
               ("split", 0): "words", ("split", 1): "split", ("find", 1): "find", ("count", 1): "count", ("startswith", 1): "starts", ("endswith", 1): "ends",
               ("replace", 2): "replace", ("join", 1): "glue"},
    "js": {("toUpperCase", 0): "upper", ("toLowerCase", 0): "lower", ("trim", 0): "strip", ("includes", 1): "has", ("startsWith", 1): "starts", ("endsWith", 1): "ends",
           ("indexOf", 1): "find", ("charAt", 1): "jsat", ("charCodeAt", 1): "unit", ("split", 1): "split", ("replaceAll", 2): "replace", ("replace", 2): "replace1",
           ("slice", 1): "cut", ("slice", 2): "cut", ("substring", 1): "jssub", ("substring", 2): "jssub", ("repeat", 1): "times"},
    "csharp": {("ToUpperInvariant", 0): "upper", ("ToLowerInvariant", 0): "lower", ("Trim", 0): "strip", ("Contains", 1): "has", ("StartsWith", 1): "starts",
               ("EndsWith", 1): "ends", ("IndexOf", 1): "find", ("Replace", 2): "replace", ("Split", 1): "split", ("Substring", 1): "sub", ("Substring", 2): "sub",
               ("ToCharArray", 0): "units"},
    "java": {("toUpperCase", 0): "upper", ("toLowerCase", 0): "lower", ("strip", 0): "strip", ("trim", 0): "trim", ("contains", 1): "has", ("startsWith", 1): "starts",
             ("endsWith", 1): "ends", ("indexOf", 1): "find", ("charAt", 1): "unit", ("replace", 2): "replace", ("substring", 1): "jpart", ("substring", 2): "jpart",
             ("repeat", 1): "times", ("split", 1): "jsplit", ("toCharArray", 0): "units"},
    "c": {},
}
CHANGING = ("add_header", "ParseAdd", "set", "delete", "clear", "pop", "Add", "Remove", "Clear")  # functions of a dictionary that change it
PLACES = ("var", "listref", "entry", "idx", "pick", "field", "dget")
RULE_TEXT = ("len", "has", "starts", "ends", "find", "strip", "upper", "lower")


class X:
    """A typed expression: op, type, inputs, and named extras."""
    def __init__(self, op, ty, *a, line=0, **kw):
        self.op, self.ty, self.a, self.line = op, ty, a, line
        self.__dict__.update(kw)


S = N  # Lowered statements reuse the same simple node class.


def expressions(body):
    """Every typed expression inside statements."""
    stack = [v for n in walk(body) if n.k for v in n.__dict__.values()] + (body if isinstance(body, list) else [])
    while stack:
        v = stack.pop()
        if isinstance(v, (list, tuple)):
            stack += [i for i in v if not hasattr(i, "k")]
        elif hasattr(v, "op"):
            yield v
            stack += list(v.a)


def base(e):
    """The variable that a place like a.b[i].c belongs to, or None."""
    while e.k != "var":
        if e.k in ("idx", "field") or e.k == "method" and e.name == "get":
            e = e.obj
        elif e.k == "addr":
            e = e.a
        else:
            return None
    return e.name


def is_place(x):
    """Is this value somewhere inside a variable, instead of new?"""
    while x.op in ("pick", "field", "dget"):
        x = x.a[0]
    return x.op in PLACES


def owner(x):
    while x.op in ("pick", "field", "dget"):
        x = x.a[0]
    return x.a_name if x.op in PLACES else None


def path(e):
    """The steps from a variable to a place inside it: field names, and None for an item."""
    out = []
    while e.k != "var" and hasattr(e, "obj"):
        out.append(e.f if e.k == "field" else None)
        e = e.obj
    return out[::-1]


def always_returns(body):
    for s in body:
        if s.k in ("return", "raise", "exit", "halt"):
            return True
        if s.k == "try" and (always_returns(s.body) or always_returns(s.other)) and all(always_returns(h.body) for h in s.handlers):
            return True
        if s.k == "if" and s.f and always_returns(s.t) and always_returns(s.f):
            return True
        if s.k == "while" and s.c.k == "bool" and s.c.v and not has_break(s.body + s.update):
            return True
    return False


def has_break(body):
    return any(s.k == "break" or (s.k == "if" and (has_break(s.t) or has_break(s.f))) or
               s.k == "try" and any(has_break(b) for b in [s.body, s.other] + [h.body for h in s.handlers]) for s in body)


def leaves(body):
    return always_returns(body) or any(
        s.k in ("break", "continue") or (s.k == "if" and s.f and leaves(s.t) and leaves(s.f)) or
        s.k == "try" and (leaves(s.body) or leaves(s.other)) and all(leaves(h.body) for h in s.handlers) for s in body)


def spot(e):
    """A place that a check like 'x.name is not None' can be about: (variable, field, field...), or None."""
    if e.k == "var":
        return (e.name,)
    f = e.f if e.k == "field" else key_name(e.i.v) if e.k == "idx" and e.i.k == "str" else None
    up = spot(e.obj) if f is not None else None
    return up and up + (f,)


class LFunc:
    """A checked function, ready for the generator and the verifier."""


from .together import Together  # noqa: E402  (it uses X and expressions from above)


class Lower(JavaTypes, PkgTypes, NetTypes, Together, Fits):
    caught_as = {}  # {name of a caught error: the kinds its handler names}

    def __init__(self, funcs, top, types):
        self.funcs, self.errors, self.types = {}, [], types
        for f in funcs:
            if f.name in self.funcs:
                raise UlfError(f"function '{f.name}' is defined twice", f.line, "name")
            self.funcs[f.name] = f
        self.top, self.kinds = top, Kinds(types)
        self.packs = PY[4:] in types
        no_handler(funcs, top)
        self.on = used([f.body for f in funcs] + [b for _, b in top if b])  # does the program raise or catch anything?
        settle = Settle(self.on)
        for f in funcs:
            f.body = settle.body(f.body, f.ret)
        self.top = [(lang, b and settle.body(b, "void")) for lang, b in top]
        self.json_types()
        self.find_effects()
        check_ui(self)

    def json_types(self):
        """An object read by Python or JavaScript keeps every field of the JSON, also those its type does not name. ulf only remembers that there were some,
        in a hidden field, so that writing such an object as JSON stops instead of leaving something out."""
        every = [(f.lang, n) for f in self.funcs.values() for n in walk(f.body)] + [(lang, n) for lang, b in self.top if b for n in walk(b)]
        langs = {lang for lang, n in every if n.k == "input" and n.fn == "json" and not n.strict}
        self.writes = {lang for lang, n in every if n.k == "input" and n.fn == "jput"}
        for s in self.types.values():
            if s.lang in langs and (s.typed or s.lang == "js") and not s.error and s.fields[-1][0] != ODD:
                s.fields = s.fields + [(ODD, "bool", N("bool", s.line, v=False))]

    def by_value(self, ty, p="", f=None):
        """Does giving this value away make a copy, as structs do in C and C#? Then nobody else sees later changes."""
        if ty in PKGS:
            return True  # the program only has a number for it: every copy is the same object, as in Python and JavaScript
        s = self.types.get(ty[4:]) if ty.startswith("rec:") else None
        if s and s.opt:
            return not composite(s.opt) or self.by_value(s.opt)
        if f and f.lang == "csharp" and p == "this":
            return False  # a function of a struct works on the struct itself
        return bool(s and s.value and p not in getattr(f, "refs", ()) and all(not composite(t) or self.by_value(t) for _, t, _ in s.fields))

    def free(self, ty):
        """Can a copy never be told apart from the thing itself? True for plain values, copied structs, and types that no code ever changes."""
        if not composite(ty) or self.by_value(ty):
            return True
        return ty.startswith("rec:") and all(n not in self.set_fields and self.free(t) for n, t, _ in self.types[ty[4:]].fields)

    def callees(self, n):
        """[(function name, values)] this node may call. A call like a.f(x) is matched by name only: the type of a is not known yet."""
        if n.k == "call" and n.name in self.funcs:
            return [(n.name, n.args)]
        return [(f, [n.obj] + n.args) for f in self.methods.get(n.name, ())] if n.k == "method" else []

    def touches(self, body):
        """Which variables a piece of code changes from the inside, which lists get longer, and which may lose keys."""
        ch, gr, cut = set(), set(), set()
        for n in walk(body):
            if n.k in ("setidx", "append", "push"):
                r = n.name or base(n.obj)
                ch.add(r)
                if n.name and n.k != "setidx":
                    gr.add(r)
            elif n.k == "set":
                ch.add(base(n.target))
            elif n.k == "del":
                ch.add(base(n.target))
                cut.add(base(n.target))
            elif n.k == "method" and (n.name in CHANGING or getattr(n, "alters", False)):
                ch.add(base(n.obj))
                if n.name == "add" and n.obj.k == "var":
                    gr.add(n.obj.name)
                if n.name not in ("set", "Add", "put", "merge", "putIfAbsent"):
                    cut.add(base(n.obj))
            for fn, args in self.callees(n):
                for i, a in enumerate(args):
                    if i in self.changes[fn]:
                        ch.add(base(a))
                        cut.add(base(a))
                        if i in self.grows[fn] and a.k == "var":
                            gr.add(a.name)
        return ch - {None}, gr, cut - {None}

    def find_effects(self):
        """Which list, dictionary and struct parameters each function changes, and which functions print or read input."""
        self.methods = {}
        for n in self.funcs:
            if "__dot_" in n:
                self.methods.setdefault(n.split("__dot_")[1], []).append(n)
        every = [f.body for f in self.funcs.values()] + [b for _, b in self.top if b]
        self.set_fields = {n.target.f for n in walk(every) if n.k == "set" and n.target.k == "field"}
        self.set_fields |= {key_name(i.v) for n in walk(every) for i in [n.idx if n.k == "setidx" else n.target.i if n.k == "set" and n.target.k == "idx" else None] if i is not None and i.k == "str"}
        self.reads = set()
        self.changes = {n: set() for n in self.funcs}
        self.grows = {n: set() for n in self.funcs}
        self.prints, self.halts, again = set(), set(), True  # a failed assert prints too, except inside a library
        self.reads = {name for name, f in self.funcs.items() if self.reading(f.body) or any(t in PKGS for t in [f.ret] + [t for _, t in f.params])}
        callers = {}
        for name, f in self.funcs.items():
            for fn in {fn for n in walk(f.body) for fn, _ in self.callees(n)}:
                callers.setdefault(fn, []).append(name)
        todo = list(self.reads)
        while todo:  # reading spreads to everything that calls it
            more = [n for n in callers.get(todo.pop(), ()) if n not in self.reads]
            self.reads.update(more)
            todo += more
        while again:
            again = False
            for name, f in self.funcs.items():
                ch, gr, _ = self.touches(f.body)
                ch, gr = ({i for i, (p, ty) in enumerate(f.params) if p in names and not self.by_value(ty, p, f)} for names in (ch, gr))
                if name not in self.halts and any(n.k in ("halt", "same") or any(fn in self.halts for fn, _ in self.callees(n)) for n in walk(f.body)):
                    self.halts.add(name)
                    again = True
                pr = any(n.k in ("print", "printf") or n.k == "same" or n.k == "halt" and n.value and n.value.k != "str" or n.k == "input" and n.fn == "ask" or any(fn in self.prints for fn, _ in self.callees(n)) for n in walk(f.body))
                if ch != self.changes[name] or gr != self.grows[name] or (pr and name not in self.prints):
                    self.changes[name], self.grows[name] = ch, gr
                    if pr:
                        self.prints.add(name)
                    again = True

    def reading(self, body):
        return any(n.k in ("input", "exit", "pack", "pkgload") or any(fn in self.reads for fn, _ in self.callees(n)) for n in walk(body))

    def run(self):
        """Lower everything. One bad function does not hide errors in the others."""
        out, tops, self.wholes = {}, [], []
        self.fit_rules()
        for s, lang in DROPPED:  # constants of other files, like LIMIT: Month = 5
            self.fresh_scope(lang)
            try:
                self.own(s.value, s.ty, f"'{s.name}'")
            except UlfError as e:
                self.errors.append(e)
        for name, s in self.types.items():
            self.fresh_scope(s.lang)
            try:
                for f, t, default in s.fields:
                    if default is not None:
                        self.own(default, t, f"'{f}'")
            except UlfError as e:
                self.errors.append(e)
        for name, f in self.funcs.items():
            try:
                out[name] = self.function(f)
            except UlfError as e:
                self.errors.append(e)
        for i, (lang, body) in enumerate(self.top):
            if body is None:
                tops.append(None)
                continue
            try:
                g = N("top", body[0].line, name=f"top{i}", params=[], ret="void", body=body, lang=lang, requires=[], ensures=[])
                tops.append(self.function(g, True))
            except UlfError as e:
                self.errors.append(e)
        for g in [] if self.errors else list(out.values()) + [t for t in tops if t]:
            erase(g, self.types, self.fits)
        fields = {n: [[a, bare(t)] for a, t, _ in s.fields] for n, s in list(self.types.items()) if not s.error}
        labels = {n: {f: s.in_json(f) for f, _, _ in s.fields if s.in_json(f) != f} for n, s in self.types.items()}
        for g in list(out.values()) + [t for t in tops if t]:
            g.labels = labels
            g.types = {**fields, **{n: [[a, bare(t)] for a, t, _ in s.fields] for n, s in list(OPTIONS.items())}}
            g.types = {n: f for n, f in g.types.items() if bare("rec:" + n) == "rec:" + n}
            g.throws, g.on, g.kind_ids, g.kind_names = set(), self.on, self.kinds.ids, self.kinds.names()
        if self.wholes and not self.errors:
            self.whole_all({**out, **{t.name: t for t in tops if t}})
        if self.on and not self.errors:
            Flow(out, tops)
            again = True  # turning text into a number can say why it stops, and that needs the same right as printing
            while again:
                more = [g for g in out.values() if not g.says and any(hasattr(x, "fits") or x.op == "call" and out[x.fn].says for x in expressions(g.body))]
                again = bool(more)
                for g in more:
                    g.prints = g.says = True
        return out, tops

    def fresh_scope(self, lang):
        """For code outside functions: no variables at all."""
        self.lang, self.vars, self.ready = lang, {}, set()
        self.params, self.refs, self.alias, self.lent, self.moved, self.loop_ready, self.pairs, self.constants = set(), (), {}, set(), {}, [], {}, {}
        self.sure, self.gone, self.written, self.hoist, self.kept = set(), set(), set(), None, set()

    def function(self, f, top=False):
        self.lang, self.ret, self.is_top = f.lang, f.ret, top
        self.vars, self.ready, self.hidden, self.constants = {}, set(), 0, {}
        self.params = {p for p, _ in f.params}
        self.refs = getattr(f, "refs", ())
        self.changed = self.touches(f.body)[0]
        self.looping = {n.name for n in walk(f.body) if n.k == "each"}
        self.alias, self.lent, self.moved, self.loop_ready, self.pairs, self.hoist = {}, set(), {}, [], {}, None
        self.sure = set()  # places that surely have a value here, although their type says they may have none
        self.gone = set()  # variables that were moved at any time
        self.kept = set()  # Java: variables with a list or map that cannot change
        if len(self.params) != len(f.params):
            raise UlfError("two parameters have the same name", f.line, "name")
        self.written = {n.name for n in walk(f.body) if n.k in ("assign", "range", "each")}
        self.written |= {name for n in walk(f.body) if n.k == "unpack" for name in n.names}
        self.written |= {n.first for n in walk(f.body) if n.k == "each" and getattr(n, "first", None)}
        self.written |= {p for p, ty in f.params if p in self.changed and self.by_value(ty, p, f)}
        for p, ty in f.params:
            if ty == "void":
                raise UlfError("a parameter cannot be void", f.line)
            if p in self.written and composite(ty) and not self.by_value(ty, p, f):
                raise UlfError(f"replacing the {self.kind(ty)} parameter '{p}' is not supported (change its {'fields' if ty[:3] == 'rec' else 'items'} instead)", f.line, "unsupported")
            if p in self.changed and p != "this" and ty.startswith("rec:") and not is_opt(ty) and self.types[ty[4:]].value and p not in self.refs and not self.by_value(ty, p, f):
                self.no(f"changing the struct parameter '{p}', which has a list or dictionary inside, (C# would change only some of it for the caller)", f.line)
            self.vars[p] = ty
            self.ready.add(p)
        g = LFunc()
        g.requires = [self.rule(r) for r in f.requires]
        for p, ty in f.params:  # the caller has checked these
            for c in self.always(ty[4:]) if is_fit(ty) else ():
                g.requires.append(about(c, p))
                g.requires[-1].by_type = True
        if f.ret != "void":
            self.vars["result"], had = f.ret, self.vars.get("result")
            self.ready.add("result")
        self.in_ensures = True
        g.ensures = [self.rule(r) for r in f.ensures]
        self.in_ensures = False
        g.olds = sorted({x.a_name for x in expressions([[r] for r in g.ensures]) if x.op == "entry" and composite(x.ty) and x.a_name not in self.written})
        if f.ret != "void":
            self.ready.discard("result")
            del self.vars["result"]
            if had:
                raise UlfError("a parameter cannot be called 'result' (rules use that name)", f.line, "name")
        g.body = self.block(f.body)
        untouched(f, self.changed, self.gone)
        if f.ret != "void" and not always_returns(f.body):
            raise UlfError(f"'{f.name}' can reach its end without returning a {tname(f.ret, f.lang)}", f.line)
        g.name, g.params, g.ret, g.lang, g.line, g.top = f.name, f.params, f.ret, f.lang, f.line, top
        g.vars = {v: t for v, t in self.vars.items() if v not in self.params}
        g.copied = [p for p, _ in f.params if p in self.written]
        g.may = None if top else f.touches
        g.changes = set() if top else self.changes[f.name]
        g.grows = set() if top else self.grows[f.name]
        g.says = top or f.name in self.prints
        g.prints = g.says or f.name in self.halts
        g.ruled, g.border, g.plan, g.said, g.given_types = [], [], [], [], []
        self.apart([g.requires, g.ensures, g.body])
        g.reads = self.reading(f.body) or not top and f.name in self.reads
        g.values = [p for p, ty in f.params if self.by_value(ty, p, f)]
        return g

    def apart(self, body):
        """f(p.name, change(p)): the first value would be a look at something that the second one replaces."""
        def root(x):
            x = x.a[0] if x.op == "ref" else x
            return owner(x) if plain(x.ty) == "str" or composite(x.ty) else None
        for x in expressions(body):
            if len(x.a) < 2:
                continue
            mine = [root(a) for a in x.a]
            if any(mine):
                theirs = [{root(y) for y in expressions([[a]]) if y.op in ("listref", "ref") and y.mut and y is not a} for a in x.a]
                for i, r in enumerate(mine):
                    if r and any(r in t for j, t in enumerate(theirs) if j != i):
                        self.no(f"using '{r}' next to a call that changes it (put the result of the call in a variable first)", x.line)

    in_ensures = False

    def rule(self, r):
        kind, e, line = r
        c = self.cond(e)
        if any(isinstance(n, N) and n.k == "call" and n.name != "old" for n in walk(e)) or any(x.op == "call" for x in expressions([[c]])):
            raise UlfError(f"'{kind}' cannot call functions yet", line, "contract")
        for x in expressions([[c]]):
            if x.op in ("input", "lhas", "dkeys", "dvals", "dslots", "list", "dict", "make", "copy", "fill") or x.op == "text" and x.fn not in RULE_TEXT:
                raise UlfError(f"'{kind}' cannot use this. About text, rules can use the length, 'contains', 'starts with', 'ends with', 'find', upper and lower case, and cutting off spaces", line, "contract")
        c.src_line = line
        return c

    def t(self, ty): return tname(ty, self.lang)
    def bad(self, msg, line): raise UlfError(msg, line, "type")
    def no(self, msg, line): raise UlfError(f"{msg} is not supported yet", line, "unsupported")

    # ---- statements. self.ready holds the variables that surely have a value here.

    def block(self, body):
        out, saved = [], self.hoist
        for s in body:
            # A list comprehension becomes a loop before the statement that uses it.
            self.hoist = [] if s.k in ("assign", "return", "append", "print", "set", "setidx", "expr", "each", "range", "if", "raise", "exit", "unpack", "group", "halt", "same") else None
            self.statement = s
            got = self.packs and self.pk_stmt(s) or getattr(self, "s_" + s.k)(s)
            out += (self.hoist or []) + got
            if s.k == "exit":  # nothing behind it can run
                break
        self.hoist = saved
        return out

    def hidden_from(self, fn, *a):
        """Works something out that may not always run, so nothing can move in front of it."""
        saved, self.hoist = self.hoist, None
        try:
            return fn(*a)
        finally:
            self.hoist = saved

    def branch(self, body, sure=()):
        """sure: places that have a value because of the condition in front of this part."""
        keep, known = set(self.ready), set(self.sure)
        self.sure |= set(sure)
        out = self.block(body)
        got, self.ready = (self.ready, self.sure), keep
        self.sure = known
        return out, (None if leaves(body) else got)

    def meet(self, ends):
        """What is known where several ways come together."""
        ends = [e for e in ends if e is not None]
        if ends:
            self.ready = set.intersection(*[e[0] for e in ends])
            self.sure = set.intersection(*[e[1] for e in ends])

    # ---- values that can be missing. self.sure holds the places that were checked; there, the value itself is used.

    def opt(self, ty, undef=False):
        t = optional(ty, undef)
        self.types.setdefault(t[4:], OPTIONS[t[4:]])
        return t

    def forget(self, name, whole=True, at=None):
        """This variable, or something inside it (only at this place, when that is known), may be different now. So may a second name for a part of it."""
        second = {n for n, to in self.alias.items() if to == name}
        gone = lambda p: p[0] in second or p[0] == name and (whole or p[:len(at)] == at if at else whole or len(p) > 1)
        self.sure = {p for p in self.sure if not gone(p)}

    def has(self, x): return X("field", "bool", x, f=HAS, line=x.line)
    def take_out(self, x): return seen(X("field", held(x.ty), x, f=VALUE, line=x.line))
    def none(self, ty, line): return X("none", ty, line=line)
    def some(self, x, ty): return X("make", ty, X("const", "bool", v=True, line=x.line), x, line=x.line)

    def narrow(self, x, e):
        return self.take_out(x) if is_opt(x.ty) and spot(e) in self.sure else x

    def facts(self, c):
        """(places that have a value if this condition is true, the same if it is false)"""
        if c.k == "not":
            return self.facts(c.a)[::-1]
        if c.k == "truth":
            return self.facts(c.a)
        if c.k == "logic":
            (a, b), (d, e) = self.facts(c.a), self.facts(c.b)
            ch = self.touches([N("expr", c.line, e=c.b)])[0]  # a call on the right can change what the left has checked
            a, b = ({p for p in s if p[0] not in ch and self.alias.get(p[0]) not in ch} for s in (a, b))
            return (a | d, b & e) if c.op == "&&" else (a & d, b | e)
        if c.k == "cmp" and "null" in (c.a.k, c.b.k) and c.op in ("==", "!="):
            p = spot(c.b if c.a.k == "null" else c.a)
            got = {p} if p else set()
            return (got, set()) if c.op == "!=" else (set(), got)
        if c.k == "field" and c.f == "HasValue" and spot(c.obj):
            return {spot(c.obj)}, set()
        return ({spot(c)} if c.k in ("var", "field") and spot(c) else set()), set()

    def later(self, sure, fn, *a):
        """Works out a part that runs only when these places have a value."""
        known = set(self.sure)
        self.sure |= sure
        x = self.hidden_from(fn, *a)
        self.sure &= known
        return x

    def e_must(self, e, want):
        """x! : ulf checks it while running."""
        x = self.expr(e.a, want and self.opt(want) if e.a.k == "input" and e.a.fn == "line" else want)
        return X("must", held(x.ty), x, line=e.line) if is_opt(x.ty) else x

    def e_chain(self, e, want):
        """a?.b"""
        x, p = self.expr(e.obj, None), spot(e.obj)
        if not is_opt(x.ty):
            return self.expr(e.then, want)
        if not p:
            self.no("?. behind this (put the value in a variable first)", e.line)
        y = self.later({p}, self.expr, e.then, None)
        if y.ty == "void" or composite(y.ty) and not self.free(y.ty):
            self.no("?. for this (check it with an if)", e.line)
        ty = y.ty if is_opt(y.ty) else self.opt(y.ty, self.lang == "js")
        if self.lang == "js" and ty[10] != "1":
            self.no("?. for a field that can be null (the result could be null or undefined)", e.line)
        return X("cond", ty, self.has(x), y if is_opt(y.ty) else self.some(y, ty), self.none(ty, e.line), line=e.line)

    def null_check(self, e):
        """x == null"""
        a, none = (e.b, e.a) if e.a.k == "null" else (e.a, e.b)
        if a.k == "null":
            self.bad("both sides are empty", e.line)
        if self.lang == "java" and a.k == "method" and a.name == "get" and self.is_dict(a.obj):  # map.get(key) == null
            has = self.dict_has(a.obj, a.args[0], e.line)
            return has if e.op == "!=" else X("not", "bool", has, line=e.line)
        x = self.raw(a)
        if not is_opt(x.ty):
            if x.ty in ("void", "err", "file"):
                self.bad(f"cannot compare {self.t(x.ty)} with nothing", e.line)
            if not spot(a):
                self.no(f"this check (the value is {self.t(x.ty)}, so it is never empty)", e.line)
            return X("const", "bool", v=e.op != "==", line=e.line)
        if self.lang == "js" and getattr(e, "strict", False) and getattr(none, "undef", False) != (x.ty[10] == "1"):
            self.bad(f"this is {self.t(x.ty)}, so compare it with {'undefined' if x.ty[10] == '1' else 'null'} (or write == null, which checks both)", e.line)
        return self.has(x) if e.op == "!=" else X("not", "bool", self.has(x), line=e.line)

    def raw(self, e):
        """The value with its 'or nothing', also where it was checked already."""
        p, known = spot(e), self.sure
        if p in known:
            self.sure = known - {p}
        try:
            return self.expr(e, None)
        finally:
            self.sure = known

    # ---- errors

    def s_raise(self, s):
        if s.again:
            if not s.name or self.use(s.name, s.line) != "err":
                self.bad("there is no caught error to raise again here", s.line)
            return [S("raise", s.line, again=True, name=s.name, what=None, x=None)]
        kind, x = self.kinds.ids[self.kinds.key(s.what, self.lang)], None
        if s.value:
            x = self.show(s.value.a)
            if s.value.k == "text_only" and self.expr(s.value.a, None).ty != "str":
                self.bad("the message of an error must be text", s.line)
        return [S("raise", s.line, again=False, name=None, what=kind, x=x)]

    def s_exit(self, s):
        """The program ends here, with this number."""
        code = X("const", "i64", v=0, line=s.line)
        if s.value is None or self.lang == "python" and s.value.k == "null":
            return [S("exit", s.line, x=code)]
        x = self.expr(s.value, None)
        if x.ty == "void" and self.lang == "python":  # sys.exit(main())
            return self.s_expr(N("expr", s.line, e=s.value)) + [S("exit", s.line, x=code)]
        if x.ty == "str" and self.lang == "python":  # the text goes to stderr
            code.v = 1
            return [S("print", s.line, parts=[self.show(s.value, True), "\n"], err=True), S("exit", s.line, x=code)]
        return [S("exit", s.line, x=self.conv(self.own(s.value, "i32" if self.lang in ("c", "csharp", "java") else "i64", "the exit code"), "i64"))]

    def s_halt(self, s):
        """What a failed assert does."""
        return [S("halt", s.line, x=s.value and self.show(s.value))]

    def s_same(self, s):
        """JavaScript: assert.strictEqual(a, b) and assert.equal(a, b). NaN is the same as NaN there, and strictEqual tells 0 from -0."""
        ln, c = s.line, self.expr(N("cmp", s.line, op="==", a=s.a, b=s.b, strict=True), "bool")
        if c.op != "cmp" or composite(c.a[0].ty):
            self.no("this comparison in an assert (write assert(a === b))", ln)
        out, two = [], []
        for x in c.a:
            two.append(X("var", x.ty, a_name=self.hide("side", x.ty), line=ln))
            out.append(S("assign", ln, name=two[-1].a_name, x=x))
        a, b = two
        cmp = lambda p, rel, q: X("cmp", "bool", p, q, rel=rel, line=ln)
        c = cmp(a, "==", b)
        if a.ty in FLOATS:
            one, zero = (X("const", a.ty, v=v, line=ln) for v in (1.0, 0.0))
            if s.strict:
                under = [X("farith", a.ty, one, x, sym="/", line=ln) for x in two]
                c = X("and", "bool", c, X("or", "bool", cmp(a, "!=", zero), cmp(under[0], "==", under[1]), line=ln), line=ln)
            c = X("or", "bool", c, X("and", "bool", cmp(a, "!=", a), cmp(b, "!=", b), line=ln), line=ln)
        text = self.show(s.value) if s.value else X("join", "str", *[x if isinstance(x, X) and x.ty == "str" else X("show", "str", x, mode="jslog", line=ln)
                                                                     for x in (a, X("const", "str", v=" is not ", line=ln), b)], line=ln)
        return out + [S("if", ln, c=X("not", "bool", c, line=ln), t=[S("halt", ln, x=text)], f=[])]

    def s_try(self, s):
        before, sure, old = set(self.ready), set(self.sure), self.gone
        self.gone = set()
        body = self.block(s.body)
        ends = [None if leaves(s.body) else (self.ready, self.sure)]
        # The error can come at any place in the body: what the body moved or changed is not known any more.
        ch, moved = self.touches(s.body)[0] | {n.name for n in walk(s.body) if n.k in ("assign", "declare", "range", "each")}, self.gone
        other = self.block(s.other)
        if s.other:
            ends = [None if leaves(s.body) or leaves(s.other) else (self.ready, self.sure)]
        handlers = []
        for h in s.handlers:
            self.ready, self.sure = before - moved, {p for p in sure if p[0] not in ch}
            self.set_type(h.name, "err", h.line)
            self.caught_as = {**self.caught_as, h.name: h.kinds}
            self.ready.add(h.name)
            ids = None
            if h.kinds is not None:
                each = [self.kinds.covers(self.kinds.key(k, self.lang)) for k in h.kinds]
                ids = None if None in each else sorted({i for c in each for i in c})
            inside = self.block(h.body)
            self.ready.discard(h.name)
            ends.append(None if leaves(h.body) else (self.ready, self.sure))
            handlers.append(S("handler", h.line, name=h.name, ids=ids, body=inside, last=getattr(h, "last", False), hit=set()))
        self.gone |= old
        self.meet(ends)
        return [S("try", s.line, body=body, other=other, handlers=handlers, left=set())]

    def error_of(self, e):
        x = self.expr(e, None)
        return x if x.ty == "err" else None

    def e_errname(self, e, want):
        x = self.error_of(e.a)
        return X("errname", "str", x, line=e.line) if x else self.no("type(...) of something that is not an error", e.line)

    def e_isa(self, e, want):
        each = [self.kinds.covers(self.kinds.key(k, self.lang)) for k in e.kinds]
        if None in each:
            return X("const", "bool", v=True, line=e.line)
        return X("erris", "bool", self.expr(e.a, None), ids=sorted({i for c in each for i in c}), line=e.line)

    def set_type(self, name, ty, line):
        if inside_only(ty):
            self.no("a list, dictionary or struct with values of a package inside", line)
        if self.vars.get(name, ty) != ty:
            self.bad(f"'{name}' is already {self.t(self.vars[name])} and cannot become {self.t(ty)}", line)
        self.vars[name] = ty

    def s_declare(self, s):
        self.set_type(s.name, s.ty, s.line)
        self.ready.discard(s.name)
        self.forget(s.name)
        return []

    def s_assign(self, s):
        cut = self.taken_out(s)
        if cut:
            return cut
        if s.value.k == "null" and not s.ty and s.name not in self.vars:
            self.bad("ulf must know what this can be later. Write its type, like: " + {"python": "name: str | None = None", "js": "let name: string | null = null", "java": "String name = null"}.get(self.lang, "string? name = null"), s.line)
        want = s.ty or self.vars.get(s.name) or self.expr(s.value, None).ty
        if want == "void":
            self.bad("this function returns nothing, so there is no value to store", s.line)
        self.set_type(s.name, want, s.line)
        if want == "err":
            self.no("a second name for an error", s.line)
        x = self.borrow(s, want) or self.own(s.value, want, f"'{s.name}'")
        if self.lang == "java":
            self.keep(s)
        self.ready.add(s.name)
        self.forget(s.name)
        if self.given(x):
            self.sure.add((s.name,))
        self.moved.pop(s.name, None)
        if getattr(s, "const", False) and x.op == "const":
            self.constants[s.name] = x
        return [S("assign", s.line, name=s.name, x=x)]

    def given(self, x): return is_opt(x.ty) and x.op == "make" and x.a[0].op == "const" and x.a[0].v is True

    def borrow(self, s, want):
        """b = a, or row = grid[i]: a second name for the same thing. A copy does the job if nothing in this function changes either of them."""
        if s.value.k not in ("var", "idx", "field", "method") or not composite(want) or self.free(want):
            return None
        x = self.expr(s.value, want)
        root = owner(x)
        if x.ty != want or root is None or s.name in self.changed or root in self.changed or s.name in self.lent | set(self.moved) or root in self.moved:
            return None
        self.alias[s.name] = root
        self.lent.add(root)
        return x

    def taken_out(self, s):
        """x = d.pop(key): take the value, then remove the key."""
        v = s.value
        if self.lang != "python" or v.k != "method" or v.name != "pop" or not self.is_dict(v.obj):
            return None
        if any(n.k in ("call", "input", "compr", "method") for a in [v.obj] + v.args for n in walk(a)):
            self.no("a call inside this pop (put it in a variable first), which", s.line)
        k, el = parts(self.expr(v.obj, None).ty)
        x = seen(self.dict_get(v.obj, v.args[0], v.args[1] if len(v.args) == 2 else None, s.line))
        self.set_type(s.name, s.ty or (self.vars.get(s.name) if is_fit(self.vars.get(s.name, "")) else x.ty), s.line)
        if plain(self.vars[s.name]) != x.ty:
            self.bad(f"'{s.name}' is {self.t(self.vars[s.name])}, but this value is {self.t(el)}", s.line)
        if is_fit(self.vars[s.name]):
            x = self.fitted(x, self.vars[s.name], s.line, f"'{s.name}'")
        self.ready.add(s.name)
        return [S("assign", s.line, name=s.name, x=x)] + self.s_expr(N("expr", s.line, e=v))

    def is_dict(self, e): return self.expr(e, None).ty.startswith("dict[")

    def kind(self, ty): return "list" if ty.startswith("list") else "dictionary" if ty.startswith("dict") else "struct" if self.lang in ("c", "csharp") else "object"

    def put(self, line, to, how, x=None, at=None):
        """A change somewhere inside a variable. `to` is the place, read like a value."""
        name = owner(to)
        if name is None:
            self.no("changing something that is not in a variable", line)
        if name in self.alias:
            self.no(f"changing '{name}' here, because it is a second name for part of '{self.alias[name]}',", line)
        self.forget(name, False, at if at and at[0] == name else None)
        return [S("put", line, name=name, to=to, how=how, x=x, value_first=self.lang == "python")]

    def s_set(self, s):
        got = self.net_set(s)
        if got:
            return got
        to = self.raw(s.target)
        if to.op not in ("idx", "pick", "field", "dget"):
            self.bad("cannot assign to this", s.line)
        if to.op == "field" and self.types[to.a[0].ty[4:]].frozen:
            self.bad(f"'{to.f}' cannot change, because its type is frozen", s.line)
        if to.op == "field":
            self.fixed(to, s.line)
        known = set(self.sure)
        x = self.own(s.value, "fit:" + to.known if getattr(to, "known", None) else to.ty, f"'{to.f}'" if to.op == "field" else "an item")
        if self.sure != known:  # the new value came from a call that changed something: is the place still there?
            self.raw(s.target)
        out = self.put(s.line, to, "set", x, spot(s.target))
        if self.given(x) and to.op == "field" and spot(s.target):
            self.sure.add(spot(s.target))
        return out

    def s_del(self, s):
        to = self.expr(s.target, None)
        if to.op != "dget":
            self.no("del on a list", s.line)
        return self.put(s.line, to, "del")

    def list_type(self, name, line):
        ty = self.use(name, line)
        if is_opt(ty):
            self.empty(ty, line)
        if not ty.startswith("list"):
            self.bad(f"'{name}' is {self.t(ty)}, not a list", line)
        return ty[5:-1]

    def position(self, i):
        x = self.expr(i, "i64")
        if x.ty in PKGS:
            return self.pk_as(x, "i64", i.line, "a position")
        if x.ty not in RANGE or x.ty == "big":
            self.bad(f"a list position must be a whole number, not {self.t(x.ty)}", i.line)
        return x

    def s_setidx(self, s):
        if self.use(s.name, s.line)[:4] in ("dict", "rec:"):  # also a list that can be missing
            return self.s_set(N("set", s.line, target=N("idx", s.line, name=s.name, obj=N("var", s.line, name=s.name), i=s.idx), value=s.value))
        el = self.list_type(s.name, s.line)
        if s.name in self.alias:
            self.no(f"changing '{s.name}' here, because it is a second name for part of '{self.alias[s.name]}',", s.line)
        return [S("setidx", s.line, name=s.name, i=self.position(s.idx), x=self.own(s.value, el, f"an item of '{s.name}'"),
                  value_first=self.lang == "python", py=self.lang == "python")]

    def s_append(self, s):
        if s.name is None or is_opt(self.vars.get(s.name, "")):
            to = self.expr(s.obj if s.name is None else N("var", s.line, name=s.name), None)
            if not to.ty.startswith("list"):
                self.bad(f"cannot add an item to {self.t(to.ty)}", s.line)
            return self.put(s.line, to, "append", self.own(s.value, to.ty[5:-1], "an item"))
        if self.vars.get(s.name) == "list[?]":  # a list comprehension: the first item says what the list holds
            self.vars[s.name] = f"list[{self.expr(s.value, None).ty}]"
            if "void" in self.vars[s.name]:
                self.bad("a list cannot hold the result of a function that returns nothing", s.line)
        el = self.list_type(s.name, s.line)
        if s.name in self.alias:
            self.no(f"changing '{s.name}' here, because it is a second name for part of '{self.alias[s.name]}',", s.line)
        return [S("append", s.line, name=s.name, x=self.own(s.value, el, "an item"))]

    def s_free(self, s):
        self.list_type(s.name, s.line)
        if s.name in self.params:
            self.no("freeing a parameter", s.line)
        self.ready.discard(s.name)
        return []

    def truth(self, x, line):
        if x.ty == "bool":
            return x
        if x.ty in PKGS:
            return self.pk_to(x, ("bool",), "bool", line)
        if is_opt(x.ty) and self.lang in ("python", "js"):  # if user:
            t, v = plain(held(x.ty)), self.take_out(x)
            if composite(t) and self.lang == "js" or t.startswith("rec:"):
                return self.has(x)
            zero = X("const", t, v="" if t == "str" else 0, line=line)
            if t in ("str", "i64", "big", "bool"):
                return X("and", "bool", self.has(x), v if t == "bool" else X("cmp", "bool", v, zero, rel="!=", line=line), line=line)
        if x.ty == "file" and self.lang == "c":
            return X("cmp", "bool", x, X("const", "file", v=0, line=line), rel="!=", line=line)
        if self.lang == "c" and (x.ty in INTS or x.ty in FLOATS):
            zero = X("const", x.ty, v=0 if x.ty in INTS else 0.0, line=line)
            return X("cmp", "bool", x, zero, rel="!=", line=line)
        self.bad(f"a condition must be true/false, not {self.t(x.ty)} (write a comparison, like x != 0)", line)

    def cond(self, e):
        if e.k == "text":
            e.ok = True
        return self.truth(self.expr(e, "bool"), e.line)

    def s_if(self, s):
        c = self.cond(s.c)
        yes, no = self.facts(s.c)
        t, a = self.branch(s.t, yes)
        f, b = self.branch(s.f, no)
        self.meet([a, b])
        return [S("if", s.line, c=c, t=t, f=f)]

    def steady(self, body):
        """Before a loop: what a round changes is not known at the start of the next one."""
        for n in self.touches(body)[0] | {n.name for n in walk(body) if n.k in ("assign", "declare", "range", "each")}:
            self.forget(n)

    def s_while(self, s):
        self.steady([s.body, s.update])
        c, (yes, no) = self.hidden_from(self.cond, s.c), self.facts(s.c)
        rules = [self.rule(r) for r in s.rules]
        self.loop_ready.append(set(self.ready))
        body, _ = self.branch(s.body, yes)
        self.loop_ready.pop()
        keep, known = set(self.ready), set(self.sure)
        self.ready |= {n.name for n in walk(s.body) if n.k == "assign"}
        update = self.block(s.update)
        self.ready, self.sure = keep, known | (set() if has_break(s.body + s.update) else no)
        return [S("while", s.line, c=c, body=body, update=update, rules=rules)]

    def hide(self, what, ty="i64"):
        self.hidden += 1
        name = f"{what}__h{self.hidden}"
        self.vars[name] = ty
        self.ready.add(name)
        return name

    def looped(self, s, setup, c, first, update=()):
        self.steady(s.body)
        self.forget(s.name)
        for f in first:
            self.forget(f.name)
        keep = set(self.ready)
        self.loop_ready.append(set(keep))
        self.ready |= {s.name} | {f.name for f in first}
        body, _ = self.branch(s.body)
        self.loop_ready.pop()
        keep -= set(self.moved)
        # The loop variable has its value inside the loop, but rules are checked before each round.
        self.ready = keep
        rules = self.round_rules(s, first)
        return setup + [S("while", s.line, c=c, body=first + body, update=list(update), rules=rules)]

    def round_rules(self, s, first):
        """In a rule, the loop variable means the value the next round will use."""
        if not s.rules:
            return []
        if s.k == "each":
            if any(isinstance(n, N) and n.k == "var" and n.name == s.name for r in s.rules for n in walk(r[1])):
                raise UlfError("a rule on this loop cannot use the loop variable", s.line, "contract")
            return [self.rule(r) for r in s.rules]
        self.swap = {s.name: first[0].x.a_name}
        self.ready.add(s.name)
        out = [self.rule(r) for r in s.rules]
        self.ready.discard(s.name)
        self.swap = {}
        return out

    swap = {}

    def s_range(self, s):
        lo, hi = self.own(s.lo, "i64", "a range limit"), self.own(s.hi, "i64", "a range limit")
        self.set_type(s.name, "i64", s.line)
        at, end = self.hide("at"), self.hide("end")
        ln = s.line
        setup = [S("assign", ln, name=at, x=lo), S("assign", ln, name=end, x=hi)]
        v = X("var", "i64", a_name=at, line=ln)
        step = X("arith", "i64", v, X("const", "i64", v=abs(s.step), line=ln), sym="+" if s.step > 0 else "-", mode="trap", line=ln)
        c = X("cmp", "bool", v, X("var", "i64", a_name=end, line=ln), rel="<" if s.step > 0 else ">", line=ln)
        return self.looped(s, setup, c, [S("assign", ln, name=s.name, x=v), S("assign", ln, name=at, x=step)])

    def s_each(self, s):
        ln, before = s.line, []
        first, numbered = getattr(s, "first", None), getattr(s, "numbered", False)
        source = N("var", ln, name=s.xs) if isinstance(s.xs, str) else s.xs
        pack = self.pk_type(source) if self.packs else None
        if pack:
            return self.pk_each(s, source, pack, first)
        what, d = None, source
        if source.k in ("method", "field") and not getattr(source, "args", None):
            f = source.name if source.k == "method" else source.f
            if f in ("keys", "values", "items", "entries", "Keys", "Values") and self.is_dict(source.obj):
                what, d = {"entries": "items"}.get(f, f.lower()), source.obj
        if not what and self.lang != "java" and self.is_dict(d):
            what = "keys" if self.lang == "python" else "items"
        if what:
            return self.each_key(s, what, d, first, numbered)
        if first and not numbered:
            self.no("two loop variables here", ln)
        x = self.expr(source, None)
        if x.ty == "str" and self.lang == "java":
            self.no("for over text (write: for (char c : text.toCharArray()))", ln)
        if self.lang == "java" and what is None and x.ty.startswith("dict"):
            self.no("for over a map (use entrySet(), keySet() or values())", ln)
        if x.ty == "str" and self.lang != "c":  # going over text gives its characters
            x = self.text("units" if self.lang == "csharp" else "chars", [x], ln)
        if x.op != "var":
            if not x.ty.startswith("list"):
                self.bad(f"cannot loop over {self.t(x.ty)}", ln)
            s.xs = self.hide("items", x.ty)
            root = owner(x)
            if root and self.disturbed(s.body, source, root):
                self.no("changing a list while looping over it, when it is inside something else (loop over the positions)", ln)
            before = [S("assign", ln, name=s.xs, x=x)]
        else:
            s.xs = root = x.a_name
        el = self.list_type(s.xs, s.line)
        if composite(el) and not self.free(el) and x.op in ("dvals", "dgetor"):
            self.no("looping over these (they are second names for objects inside a dictionary), which", ln)
        self.lend(s, s.name, root, el)
        if self.lang in ("csharp", "java") and root in self.touches(s.body)[0]:
            self.no(f"changing '{root}' while looping over it" + (" (C# stops there too)" if self.lang == "csharp" else " (loop over the positions)"), ln)
        if any(n.k == "assign" and n.name == s.xs for n in walk(s.body)):
            self.no(f"replacing '{s.xs}' while looping over it", ln)
        if getattr(s, "ty", None) not in (None, el, plain(el)):
            self.bad(f"the items of '{s.xs}' are {self.t(el)}", ln)
        self.loop_type(s.name, el, ln, getattr(s, "ty", None))
        at = self.hide("at")
        v = X("var", "i64", a_name=at, line=ln)
        c = X("cmp", "bool", v, X("len", "i64", a_name=s.xs, line=ln), rel="<", line=ln)
        item = X("idx", el, v, a_name=s.xs, py=False, line=ln)
        count = []
        if numbered:
            self.set_type(first, "i64", ln)
            count = [S("assign", ln, name=first, x=v)]
        step = X("arith", "i64", v, X("const", "i64", v=1, line=ln), sym="+", mode="trap", line=ln)
        return self.looped(s, before + [S("assign", ln, name=at, x=X("const", "i64", v=0, line=ln))], c,
                           count + [S("assign", ln, name=s.name, x=item), S("assign", ln, name=at, x=step)])

    def loop_type(self, name, ty, line, said=None):
        """The type of a loop variable: a plain one, unless the program itself says Month."""
        self.set_type(name, ty if ty in (said, self.vars.get(name)) else plain(ty), line)

    def disturbed(self, body, source, root):
        """Can this code change the list `source`, which is somewhere inside `root`?"""
        def near(e):  # two different fields of one object do not touch each other
            return base(e) == root and all(a is None or b is None or a == b for a, b in list(zip(path(e), path(source)))[:1])
        for n in walk(body):
            e = n.target if n.k in ("set", "del") else n.obj if n.k in ("append", "push") and getattr(n, "obj", None) or n.k == "method" and (n.name in CHANGING or getattr(n, "alters", False)) else None
            if e is not None and near(e) or n.k in ("setidx", "append", "push") and n.name == root:
                return True
            if any(i in self.changes[fn] and near(a) for fn, args in self.callees(n) for i, a in enumerate(args)):
                return True
        return any(n.k == "assign" and n.name == root for n in walk(body))

    def lend(self, s, name, root, ty):
        """The loop variable is a second name for something inside `root`. That is fine while the loop changes neither."""
        if not composite(ty) or self.free(ty) or root is None or "__h" in root:
            return
        ch = self.touches(s.body)[0]
        if name in ch or root in ch:
            self.no(f"changing '{name if name in ch else root}' while '{name}' is a second name for part of '{root}' (loop over the positions and use {root}[i])", s.line)
        if name in self.ready:
            self.no(f"using the name '{name}' for something else before this loop", s.line)
        self.alias[name] = root

    def each_key(self, s, what, d, first, numbered):
        """Going over a dictionary: over the places that are in use now, in this language's order."""
        ln, before = s.line, []
        self.in_order(ln)
        if numbered:
            self.no("enumerate over a dictionary", ln)
        x = self.expr(d, None)
        root = owner(x)
        if root is None:
            root = self.hide("items", x.ty)
            before = [S("assign", ln, name=root, x=x)]
            x = X("var", x.ty, a_name=root, line=ln)
        again = {n.name for n in walk(s.body) if n.k in ("assign", "range", "each")} & {y.a_name for y in expressions([[x]]) if hasattr(y, "a_name")}
        if again:
            self.no(f"giving '{again.pop()}' a new value while looping over this dictionary", ln)
        k, el = parts(x.ty)
        for n in walk(s.body):  # self.d = {} inside 'for k in self.d'
            steps = path(n.target) if n.k == "set" else [None] if n.k == "setidx" else None
            whole = path(d)
            if steps and (base(n.target) if n.k == "set" else n.name) == root and len(steps) <= len(whole) and all(a is None or b is None or a == b for a, b in zip(steps, whole)):
                self.no("replacing a dictionary while looping over it", ln)
        if what == "items" and not first:
            if self.lang not in ("csharp", "java"):
                self.no("a pair in one variable (write two loop variables)", ln)
            first, value = self.hide(s.name, k), self.hide(s.name, plain(el))
            self.ready -= {first, value}
            self.pairs[s.name] = {"Key": first, "Value": value}
        elif first and what != "items":
            self.bad("these are not pairs, so use one loop variable", ln)
        else:
            value = s.name
        ch, _, cut = self.touches(s.body)
        if root in cut:
            self.no(f"removing keys of '{root}' while looping over it (collect them in a list first)", ln)
        if what != "keys":
            self.lend(s, value, root, el)
        slots, at = self.hide("items", "list[i64]"), self.hide("at")
        v = X("var", "i64", a_name=at, line=ln)
        slot = X("idx", "i64", v, a_name=slots, py=False, line=ln)
        step = X("arith", "i64", v, X("const", "i64", v=1, line=ln), sym="+", mode="trap", line=ln)
        names = []
        for name, op, ty in ((first or value, "dkey", k), (value, "dval", el)) if what == "items" else ((value, "dkey", k),) if what == "keys" else ((value, "dval", el),):
            self.loop_type(name, ty, ln)
            names.append(S("assign", ln, name=name, x=X(op, ty, x, slot, line=ln)))
        before += [S("assign", ln, name=slots, x=X("dslots", "list[i64]", x, line=ln)), S("assign", ln, name=at, x=X("const", "i64", v=0, line=ln))]
        update = []
        if root in ch:  # changing values is fine, but a new key stops the loop, as in Python and C#
            size = self.hide("size")
            before.append(S("assign", ln, name=size, x=X("size", "i64", x, line=ln)))
            update = [S("expr", ln, x=X("dsame", "void", X("size", "i64", x, line=ln), X("var", "i64", a_name=size, line=ln), line=ln))]
        c = X("cmp", "bool", v, X("len", "i64", a_name=slots, line=ln), rel="<", line=ln)
        s.name = value
        return self.looped(s, before, c, names + [S("assign", ln, name=at, x=step)], update)

    def s_return(self, s):
        if self.is_top:
            self.bad("return outside a function", s.line)
        if s.value is None:
            if self.ret != "void":
                self.bad(f"this must return a {self.t(self.ret)}", s.line)
            return [S("return", s.line, x=None)]
        if self.ret == "void":
            self.bad("this function returns a value but has no return type", s.line)
        if self.lang == "java":
            self.keep(s)
        if s.value.k == "var" and composite(self.ret) and not self.free(self.ret) and self.vars.get(s.value.name) == self.ret:
            if s.value.name in self.params:
                self.no(f"returning {'an' if self.kind(self.ret) == 'object' else 'a'} {self.kind(self.ret)} parameter", s.line)
            if s.value.name in self.alias:
                self.no(f"returning '{s.value.name}', a second name for part of '{self.alias[s.value.name]}',", s.line)
            if self.use(s.value.name, s.line) != self.ret:
                self.bad(f"this must return a {self.t(self.ret)}", s.line)
            return [S("return", s.line, x=X("var", self.ret, a_name=s.value.name, line=s.line))]
        return [S("return", s.line, x=self.own(s.value, self.ret, "the return value"))]

    def s_break(self, s): return [S("break", s.line)]
    def s_continue(self, s): return [S("continue", s.line)]

    def s_print(self, s):
        parts = []
        for i, a in enumerate(s.args):
            parts += ([getattr(s, "sep", " ")] if i else []) + [self.show(a, True)]
        return [S("print", s.line, parts=parts + [getattr(s, "end", "\n")], err=getattr(s, "err", False))]

    def s_printf(self, s): return [S("print", s.line, parts=self.formatted(s))]

    def e_fmt(self, e, want):
        """The text of fprintf."""
        return X("join", "str", *[X("const", "str", v=p, line=e.line) if isinstance(p, str) else p for p in self.formatted(e)], line=e.line)

    def formatted(self, s):
        parts = []
        for p in s.parts:
            if isinstance(p, str):
                parts.append(p)
                continue
            fmt, e = p
            x, kind = self.expr(e, None), fmt[-1]
            if x.ty == "bool":
                x = self.cast(x, "i32", e.line)
            if kind == "s":
                if x.ty != "str":
                    self.bad(f"%s needs text, not {self.t(x.ty)}", e.line)
            elif kind in "fF":
                if x.ty not in FLOATS:
                    self.bad(f"{fmt} needs a double, not {self.t(x.ty)} (add a cast)", e.line)
                digits = re.search(r"\.(\d+)", fmt)
                n = int(digits.group(1)) if digits else 6
                if n > 60:
                    self.no("more than 60 decimals", e.line)
                x = X("fixed", "str", self.conv(x, "f64"), n=n, line=e.line)
            else:
                size = re.search(r"(hh|h|ll|l|z|t)?[diuxc]$", fmt).group(1) or ""
                want = "i32" if kind in "dic" else "u32"
                if size in ("l", "ll", "z", "t"):
                    want = "i64" if kind in "di" else "u64"
                have = "i32" if BITS.get(x.ty, 64) < 32 else x.ty
                if have not in INTS or BITS[have] != BITS[want]:
                    self.bad(f"{fmt} does not fit a {self.t(x.ty)}", e.line)
                x = self.conv(self.conv(x, have), want)
                if size in ("hh", "h"):
                    x = self.conv(x, want[0] + ("8" if size == "hh" else "16"))
                x = X("chr" if kind == "c" else "hex" if kind == "x" else "show", "str", x, mode="c", line=e.line)
            parts.append(x)
        return parts

    def s_expr(self, s):
        e = s.e
        if self.lang == "java":
            got = self.java_stmt(s, e)
            if got is not None:
                return got
        if self.packs and self.pk_type(e):
            x = self.expr(e, None)
            return [S("expr", s.line, x=self.pk_to(x, ("void",), "void") if x.op == "input" else x)]
        got = self.net_stmt(e) if e.k == "method" else None
        if got:
            return got
        if e.k == "method" and not self.is_heads(e.obj) and self.is_dict(e.obj):
            d, n = self.expr(e.obj, None), len(e.args)
            k, el = parts(d.ty)
            how = {("python", "pop", 1): "del", ("python", "pop", 2): "drop", ("python", "clear", 0): "clear", ("js", "set", 2): "set", ("js", "delete", 1): "drop",
                   ("js", "clear", 0): "clear", ("csharp", "Add", 2): "add", ("csharp", "Remove", 1): "drop", ("csharp", "Clear", 0): "clear"}.get((self.lang, e.name, n))
            if not how:
                self.no(f".{e.name}(...) on {self.t(d.ty)} here", s.line)
            if how == "clear":
                return self.put(s.line, d, how)
            to = X("dget", el, d, self.own(e.args[0], k, "the key"), line=s.line)
            return self.put(s.line, to, how, self.own(e.args[1], el, "the value") if how in ("set", "add") else None)
        if e.k == "method" and not self.expr(e.obj, None).ty.startswith("rec:"):
            raise UlfError("this line does nothing", s.line, "syntax")
        return [S("expr", s.line, x=self.expr(e, None))]

    # ---- values

    def use(self, name, line):
        if name not in self.vars:
            raise UlfError(f"'{name}' has no value yet (functions cannot use outside variables)", line, "name")
        if name not in self.ready and name in self.moved:
            raise UlfError(f"'{name}' was stored in {self.moved[name][0]} on line {self.moved[name][1]}, and one {self.kind(self.vars[name])} cannot have two names in ulf. "
                           f"Use the new place instead", line, "name")
        if name not in self.ready and self.lang == "c" and self.vars[name].startswith("rec:"):
            raise UlfError(f"'{name}' might not have a value here; start it with zeros: {self.t(self.vars[name])} {name.split('__')[0]} = {{0}};", line, "name")
        if name not in self.ready:
            raise UlfError(f"'{name}' might not have a value here; set it before the loop or if", line, "name")
        return self.vars[name]

    def conv(self, x, to, how="wrap"):
        """Change a number's type. how: wrap (cut bits), fit (stop if it does not fit), sat (clamp)."""
        if x.ty == to:
            return x
        if x.op == "const" and x.ty != "bool" and to in RANGE and x.ty in RANGE:
            lo, hi = RANGE[to]
            v = x.v if how != "wrap" else (x.v - lo) % (hi - lo + 1) + lo
            if lo <= v <= hi:
                return X("const", to, v=v, line=x.line)
        if x.op == "const" and x.ty in RANGE and to == "f64" and abs(x.v) <= 2 ** 53:
            return X("const", to, v=float(x.v), line=x.line)
        return X("conv", to, x, how=how, line=x.line)

    def own(self, node, want, why):
        """A value to store in a place of type `want`, using this language's own conversion rules."""
        if is_fit(want):
            return self.fitted(self.own(node, plain(want), why), want, node.line, why)
        if want == "str" and node.k == "input" and node.fn == "byte":
            self.bad(f"{why} is text, but this is a number", node.line)
        if node.k == "cast" and node.ty == "target":
            x = self.expr(node.a, want)
            if self.lang == "java" and x.ty == "str" == want:  # s += 1
                return x
            if self.lang == "csharp" and x.ty in FLOATS and want in RANGE:
                self.bad(f"{why} is {self.t(want)}, so it cannot take a {self.t(x.ty)}", node.line)
            return self.cast(x, want, node.line)
        if self.packs and (want in PKGS or self.pk_type(node)):
            x = self.expr(node, None)
            if x.ty == want:
                return x
            if want in PKGS and x.ty not in PKGS:
                vals = []
                return self.pk_new(want, self.pk_all([node], want, vals)[0], vals, node.line)
            return self.deep(self.pk_as(x, bare(want), node.line, why), want, node.line)
        if is_opt(want) and node.k == "cond":  # each choice can be a value or nothing
            c, (yes, no) = self.cond(node.c), self.facts(node.c)
            return X("cond", want, c, self.later(yes, self.own, node.t, want, why), self.later(no, self.own, node.f, want, why), line=node.line)
        x = self.expr(node, want)
        if x.ty == want:
            self.take(x, why, node.line)
            return x
        if looser(x.ty, want):
            self.take(x, why, node.line)
            return self.widen(x, want)
        if is_opt(want) and not is_opt(x.ty):
            if self.lang == "java":
                self.boxed(x, held(want), node.line)
            return self.some(self.own(node, held(want), why), want)
        if is_opt(x.ty) and not is_opt(want):
            self.empty(x.ty, node.line)
        if self.allowed(x, want):
            return self.cast(x, want, node.line)
        a, b = self.t(x.ty), self.t(want)
        tip = ""
        if self.lang == "python" and (x.ty, want) == ("i64", "f64"):
            tip = " (write it as a float, like 3.0 or float(x))"
        elif self.lang == "python" and (x.ty, want) == ("f64", "i64"):
            tip = " (give the variable a float starting value)"
        elif self.lang in ("csharp", "java") and x.ty in BITS and want in BITS or self.lang in ("csharp", "java") and x.ty in FLOATS and want in BITS or self.lang == "csharp" and x.ty in FLOATS:
            tip = f" (add a cast: ({b})value)"
        self.bad(f"{why} is {b}, but this value is {a}{tip}", node.line)

    def empty(self, ty, line):
        way = {"python": "if x is not None:", "js": f"if (x !== {'undefined' if ty[10] == '1' else 'null'})"}.get(self.lang, "if (x != null)")
        self.bad(f"this value can be empty, because its type is {self.t(ty)}. Check it first ({way}). If it is a list item or the result of a call, put it in a variable, and check that", line)

    def take(self, x, why, line):
        """Something gets a new place. In Python, JavaScript and C# classes both places would then be the same object, but ulf makes a copy.
        So the old name must not be used any more, unless nobody could see a difference."""
        if x.ty == "err":
            self.no("storing an error", line)
        if self.kept and x.op == "var" and x.a_name in self.kept:
            self.not_kept(line)
        if x.op == "field" and x.f == VALUE and x.a[0].op == "var":
            x = x.a[0]
        if self.free(x.ty) or not is_place(x) and x.op not in ("dgetor", "dvals"):
            return
        name, kind = x.a_name if x.op == "var" else None, self.kind(x.ty)
        if name and name not in self.params and name not in self.alias and name not in self.lent and not any(name in r for r in self.loop_ready):
            self.ready.discard(name)
            self.moved[name] = (why, line)
            self.gone.add(name)
            return
        label = f" ('{name or owner(x)}')" if name or owner(x) else ""
        self.no(f"two names for one {kind}{label}. Build a new {kind} for the second place, or use the first place directly. This", line)

    def allowed(self, x, want):
        a = x.ty
        if self.lang == "js":
            return (a, want) == ("i64", "f64")
        num = lambda t: t in INTS or t in FLOATS or t == "bool"
        if self.lang == "c":
            return num(a) and num(want)
        if self.lang == "csharp":
            if x.op == "const" and a in ("i32", "i64") and want in INTS:
                return INTS[want][0] <= x.v <= INTS[want][1] and (a == "i32" or want == "u64")
            if a in RANGE and want in FLOATS:
                return True
            if a in RANGE and want in INTS:
                return RANGE[want][0] <= RANGE[a][0] and RANGE[a][1] <= RANGE[want][1]
            return (a, want) == ("f32", "f64")
        return self.lang == "java" and self.java_allowed(x, want)

    def cast(self, x, to, line):
        """An explicit conversion, as this language does it."""
        if x.ty == to:
            return x
        if is_opt(x.ty):
            self.empty(x.ty, line)
        if to == "bool" and self.lang == "c":
            return self.truth(x, line)
        if x.ty == "str" and self.lang in ("python", "js") and to in ("i64", "f64"):
            return self.text("toint" if to == "i64" else "tofloat", [x], line)
        if x.ty == "bool":
            if self.lang != "c" or to not in INTS and to not in FLOATS:
                self.bad(f"cannot turn {self.t('bool')} into {self.t(to)}", line)
            one, zero = (X("const", "i32", v=v, line=line) for v in (1, 0))
            return self.conv(X("cond", "i32", x, one, zero, line=line), to)
        if to not in RANGE and to not in FLOATS or x.ty not in RANGE and x.ty not in FLOATS:
            self.bad(f"cannot turn {self.t(x.ty)} into {self.t(to)}", line)
        if x.ty in FLOATS and to in RANGE and self.lang == "java" and BITS[to] < 32:  # (byte) 300.5 goes through int
            return self.conv(self.conv(x, "i32", "sat"), to)
        if x.ty in FLOATS and to in RANGE:
            return self.conv(x, to, "sat" if self.lang in ("csharp", "java") else "fit")
        return self.conv(x, to)

    def expr(self, e, want):
        """Each expression is worked out once, or long chains would take exponential time."""
        want = want and plain(want)
        done = e.__dict__.setdefault("done", {})
        key = (want, bool(self.swap), self.in_ensures, self.old, self.unchecked, frozenset(self.sure))
        if key not in done:
            x = self.packs and self.pk(e, want) or getattr(self, "e_" + e.k)(e, want)
            x.line = x.line or e.line
            done[key] = seen(x)
        return done[key]

    def num(self, e, want=None):
        x = self.expr(e, want)
        if x.ty == "bool" and self.lang == "c":
            return self.cast(x, "i32", e.line)
        if is_opt(x.ty):
            self.empty(x.ty, e.line)
        if x.ty not in RANGE and x.ty not in FLOATS:
            self.bad(f"expected a number here, not {self.t(x.ty)}" + (" (give it a type first, like " + ("x: float = ...)" if x.ty == PY else "const x: number = ...)") if x.ty in PKGS else ""), e.line)
        return x

    def promote(self, x):
        return self.conv(x, "i32") if self.lang in ("c", "csharp", "java") and BITS.get(x.ty, 64) < 32 and x.ty != "f32" else x

    def same(self, a, b, line):
        """Bring two numbers to the type this language would calculate in."""
        if self.lang == "csharp":  # C# keeps uint + byte as uint, instead of going through int
            small = ("u8", "u16", "char")
            if a.ty in ("u32", "u64") and b.ty in small:
                b = self.conv(b, a.ty)
            elif b.ty in ("u32", "u64") and a.ty in small:
                a = self.conv(a, b.ty)
        a, b = self.promote(a), self.promote(b)
        if a.ty == b.ty:
            return a, b
        tys = (a.ty, b.ty)
        if "big" in tys:
            self.bad("a bigint cannot mix with other numbers (use BigInt(x))", line)
        for f in FLOATS:
            if f in tys:
                return self.conv(a, f), self.conv(b, f)
        if self.lang == "csharp":
            for x, y in ((a, b), (b, a)):
                if x.op == "const" and x.v >= 0 and x.ty[0] == "i" and y.ty[0] == "u" and BITS[x.ty] <= BITS[y.ty]:
                    return self.conv(a, y.ty), self.conv(b, y.ty)
            if "u64" in tys and tys[0][0] != tys[1][0]:
                self.bad("C# does not mix ulong with signed numbers (add a cast)", line)
            to = "u64" if "u64" in tys else "i64"
        else:
            order = ["i32", "u32", "i64", "u64"]
            to = max(tys, key=order.index)
        return self.conv(a, to), self.conv(b, to)

    def fold(self, x):
        """C# and Java work out constants while compiling, and a constant int may become a byte and so on."""
        if self.lang not in ("csharp", "java") or any(i.op != "const" or i.ty in FLOATS or i.ty == "str" for i in x.a):
            return x
        a, b = x.a[0].v, x.a[-1].v
        if x.op == "cmp":
            v = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b, "==": a == b, "!=": a != b}[x.rel]
            return X("const", "bool", v=v, line=x.line)
        if x.sym in "/%" and b == 0 and self.lang == "java":  # Java compiles this, and stops when it gets there
            return x
        if x.sym in "/%" and b == 0:
            self.bad("this divides by zero", x.line)
        if x.sym in ("/", "%"):
            q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            v = q if x.sym == "/" else a - b * q
        else:
            v = {"+": a + b, "-": a - b, "*": a * b, "&": a & b, "|": a | b, "^": a ^ b,
                 "<<": a << b if x.op == "shift" else 0, ">>": a >> b if x.op == "shift" else 0}[x.sym]
        lo, hi = RANGE[x.ty]
        if x.op == "shift" or self.lang == "java":
            v = (v - lo) % (hi - lo + 1) + lo
        if not lo <= v <= hi:
            self.bad(f"this constant is too big for {self.t(x.ty)}", x.line)
        return X("const", x.ty, v=v, line=x.line)

    def mode(self, ty):
        """Overflow: C# and Java wrap, C wraps only unsigned numbers. Everything else stops the program."""
        return "wrap" if self.lang in ("csharp", "java") or self.lang == "c" and ty[0] == "u" else "trap"

    def e_int(self, e, want):
        lo, hi = RANGE[e.ty]
        if not lo <= e.v <= hi:
            self.bad("this whole number is too big (64-bit limit)", e.line)
        return X("const", e.ty, v=e.v, line=e.line)

    def e_zero(self, e, want):
        return X("const", e.ty, v={"bool": False, "f64": 0.0, "f32": 0.0}.get(e.ty, 0), line=e.line)

    def e_float(self, e, want):
        if e.v in (float("inf"), float("-inf")):
            self.bad("this number is too big", e.line)
        return X("const", e.ty, v=e.v, line=e.line)

    def e_bool(self, e, want): return X("const", "bool", v=e.v, line=e.line)
    def e_str(self, e, want): return X("const", "str", v=e.v, line=e.line)
    def e_truth(self, e, want): return self.cond(e.a)

    def e_var(self, e, want):
        ty = self.use(e.name, e.line)
        if e.name in self.constants:
            return X("const", ty, v=self.constants[e.name].v, line=e.line)
        if e.name in self.pairs:
            self.no("using a key-value pair as one value (use " + ("getKey() and getValue()" if self.lang == "java" else ".Key and .Value") + ")", e.line)
        if e.name == "result" and self.in_ensures:
            return X("result", ty, line=e.line)
        if self.in_ensures and e.name in self.params and (self.old or not composite(ty) or e.name in self.written):
            return self.narrow(X("entry", ty, a_name=e.name, line=e.line), e)
        return self.narrow(X("var", ty, a_name=self.swap.get(e.name, e.name), line=e.line), e)

    def e_neg(self, e, want):
        x = self.promote(self.num(e.a, want))
        if x.op == "const" and x.ty in FLOATS:
            return X("const", x.ty, v=-x.v, line=e.line)
        if x.ty == "u32" and self.lang == "csharp":
            x = self.conv(x, "i64")
        if x.ty == "u64" and self.lang == "csharp":
            self.bad("C# cannot negate a ulong", e.line)
        if x.op == "const" and self.lang == "java":
            return X("const", x.ty, v=x.v if x.v == RANGE[x.ty][0] else -x.v, line=e.line)
        if x.op == "const":
            return self.conv(X("const", x.ty, v=-x.v, line=e.line), x.ty) if RANGE[x.ty][0] <= -x.v <= RANGE[x.ty][1] else \
                X("const", x.ty, v=-x.v % (1 << BITS[x.ty]), line=e.line)
        if x.ty in FLOATS:
            return X("fneg", x.ty, x, line=e.line)
        return X("arith", x.ty, X("const", x.ty, v=0, line=e.line), x, sym="-", mode=self.mode(x.ty), line=e.line)

    def e_inv(self, e, want):
        x = self.promote(self.num(e.a))
        if x.ty in FLOATS:
            self.bad("~ needs a whole number", e.line)
        if self.lang == "js" and x.ty == "i64":
            return self.conv(X("bits", "i32", self.conv(x, "i32"), X("const", "i32", v=-1), sym="^", line=e.line), "i64")
        return self.fold(X("bits", x.ty, x, X("const", x.ty, v=RANGE[x.ty][1] if x.ty[0] == "u" else -1), sym="^", line=e.line))

    def e_not(self, e, want): return X("not", "bool", self.cond(e.a), line=e.line)

    def e_logic(self, e, want):
        if self.lang == "js" and e.op == "||" and e.a.k in ("var", "field") and is_opt(self.raw(e.a).ty) and self.expr(e.b, None).ty != "bool":
            self.no("|| here, which also replaces 0 and empty text (use ??)", e.line)
        a = self.cond(e.a)
        return X("and" if e.op == "&&" else "or", "bool", a, self.later(self.facts(e.a)[e.op != "&&"], self.cond, e.b), line=e.line)

    def e_bin(self, e, want):
        py, ln = self.lang == "python", e.line
        if e.op == "@":
            raise UlfError("Python feature not supported yet: this operator (it works for values of a package)", ln, "unsupported")
        if e.op == "+" and self.lang != "c":
            ta = self.expr(e.a, None).ty
            tb = ta if e.b.k == "one" else self.expr(e.b, None).ty
            if "str" in (ta, tb) and (not py or ta == tb):
                return self.e_join(N("join", ln, parts=[e.a, e.b]), want)
        if e.op == "*" and py:
            a, b = self.expr(e.a, None), self.expr(e.b, None)
            if {a.ty, b.ty} == {"str", "i64"}:
                return self.text("times", [a, b] if a.ty == "str" else [b, a], ln, swap=a.ty != "str")
        a = self.num(e.a)
        if e.b.k == "one":
            b = X("const", a.ty if a.ty in ("big",) else "i32" if self.lang in ("c", "csharp", "java") else "i64", v=1, line=ln)
        else:
            b = self.num(e.b)
        if e.op in ("<<", ">>", ">>>"):
            return self.shift(e, a, b)
        a, b = self.same(a, b, ln)
        ty = a.ty
        if e.op == "/":
            if ty == "i64" and self.lang in ("python", "js"):
                a, b, ty = self.conv(a, "f64"), self.conv(b, "f64"), "f64"
            if ty in FLOATS and py and not (b.op == "const" and b.v):
                b = X("nonzero", ty, b, line=ln)
        if ty in FLOATS:
            if e.op == "%":
                return X("pyfmod" if py else "farith", ty, a, b, sym="%", line=ln)
            if e.op == "//":
                self.no("// on floats (use math.floor(a / b))", ln)
            if e.op == "**":
                self.no("** on floats", ln)
            if e.op not in "+-*/":
                self.bad(f"{e.op} needs whole numbers", ln)
            return X("farith", ty, a, b, sym=e.op, line=ln)
        if e.op in ("&", "|", "^"):
            if self.lang == "js" and ty == "i64":
                return self.conv(X("bits", "i32", self.conv(a, "i32"), self.conv(b, "i32"), sym=e.op, line=ln), "i64")
            return self.fold(X("bits", ty, a, b, sym=e.op, line=ln))
        if e.op == "//" or e.op == "%" and py:
            return X("floordiv" if e.op == "//" else "floormod", ty, a, b, line=ln)
        if e.op == "**":
            return X("pow", ty, a, b, line=ln)
        return self.fold(X("arith", ty, a, b, sym=e.op, mode=self.mode(ty), line=ln))

    def shift(self, e, a, b):
        ln = e.line
        if a.ty in FLOATS or b.ty in FLOATS:
            self.bad(f"{e.op} needs whole numbers", ln)
        if self.lang == "python":
            return X("pyshl" if e.op == "<<" else "pyshr", "i64", a, b, line=ln)
        if self.lang == "js":
            if a.ty == "big":
                self.no("shifting a bigint", ln)
            mid = "u32" if e.op == ">>>" else "i32"
            n = X("bits", mid, self.conv(b, mid), X("const", mid, v=31), sym="&", line=ln)
            return self.conv(X("shift", mid, self.conv(a, mid), n, sym=e.op[:2], line=ln), "i64")
        if self.lang == "java":
            return self.java_shift(e.op, a, b, ln)
        a, b = self.promote(a), self.promote(b)
        if b.ty not in ("i32", "u32") or self.lang == "csharp" and b.ty != "i32":
            self.bad("the shift amount must be an int (add a cast)", ln)
        n = self.conv(b, a.ty)
        if self.lang == "csharp":
            n = self.fold(X("bits", a.ty, n, X("const", a.ty, v=BITS[a.ty] - 1), sym="&", line=ln))
        return self.fold(X("shift", a.ty, a, n, sym=e.op, line=ln))

    def e_cmp(self, e, want):
        if any(n.k == "int" and hasattr(n, "code") for n in (e.a, e.b)):  # r.StatusCode == HttpStatusCode.OK
            e.a.number = e.b.number = True
        if e.a.k == "text" and e.b.k == "int" and e.b.v == 0:
            e.a.ok = True
        if e.b.k == "null" and self.lang == "c" and e.op in ("==", "!="):  # f == NULL
            x = self.truth(self.expr(e.a, None), e.line)
            return x if e.op == "!=" else X("not", "bool", x, line=e.line)
        if "null" in (e.a.k, e.b.k) and e.op in ("==", "!="):
            return self.null_check(e)
        a, b = self.expr(e.a, None), self.expr(e.b, None)
        if self.lang == "java":
            a, b = self.java_cmp(e, a, b)
        if is_opt(a.ty) or is_opt(b.ty):
            return self.same_opt(e, a, b)
        if a.ty == b.ty and a.ty.startswith("rec:") and e.op in ("==", "!="):
            return self.equal(a, b, e.op == "==", e.line)
        if a.ty == b.ty and a.ty in ("str", "bool") and not (a.ty == "bool" and self.lang == "c"):
            if a.ty == "str" and self.lang == "c":
                self.no("comparing text with == in C", e.line)
            if e.op not in ("==", "!=") and a.ty == "str" and self.lang not in ("csharp", "java"):
                return X("cmp", "bool", self.text("cmp", [a, b], e.line), X("const", "i64", v=0, line=e.line), rel=e.op, line=e.line)
            if e.op not in ("==", "!="):
                self.no(f"{e.op} on {self.t(a.ty)}", e.line)
            return X("cmp", "bool", a, b, rel=e.op, line=e.line)
        a, b = self.same(self.num(e.a), self.num(e.b), e.line)
        return self.fold(X("cmp", "bool", a, b, rel=e.op, line=e.line))

    def same_opt(self, e, a, b):
        """x == 5, where x can be missing: then the answer is no."""
        x, y = (a, b) if is_opt(a.ty) else (b, a)
        if e.op not in ("==", "!=") or not all(is_place(i) or i.op == "const" for i in (a, b)) or composite(held(x.ty)):
            self.empty(x.ty, e.line)
        def eq(p, q):
            if p.ty in ("str", "bool") and p.ty == q.ty:
                return X("cmp", "bool", p, q, rel="==", line=e.line)
            if "str" in (p.ty, q.ty) or "bool" in (p.ty, q.ty):
                self.bad(f"cannot compare {self.t(a.ty)} with {self.t(b.ty)}", e.line)
            return X("cmp", "bool", *self.same(p, q, e.line), rel="==", line=e.line)
        if is_opt(y.ty):
            if x.ty != y.ty:
                self.bad(f"cannot compare {self.t(a.ty)} with {self.t(b.ty)}", e.line)
            both = X("cmp", "bool", self.has(x), self.has(y), rel="==", line=e.line)
            r = X("and", "bool", both, X("or", "bool", X("not", "bool", self.has(x), line=e.line), eq(self.take_out(x), self.take_out(y)), line=e.line), line=e.line)
        else:
            r = X("and", "bool", self.has(x), eq(self.take_out(x), y), line=e.line)
        return r if e.op == "==" else X("not", "bool", r, line=e.line)

    def e_cond(self, e, want):
        if want and is_opt(want):
            return self.own(e, want, "this value")
        c, (yes, no) = self.cond(e.c), self.facts(e.c)
        t, f = self.later(yes, self.expr, e.t, want), self.later(no, self.expr, e.f, want)
        ty = t.ty
        pack = next((x.ty for x in (t, f) if x.ty in PKGS), None)
        if pack:
            t, f = self.later(yes, self.own, e.t, pack, "this value"), self.later(no, self.own, e.f, pack, "this value")
            return X("cond", pack, c, t, f, line=e.line)
        if self.lang == "csharp" and c.op == t.op == f.op == "const" and t.ty == f.ty:
            return t if c.v else f
        if self.lang == "java":
            t, f = self.java_choice(t, f)
        if t.ty != f.ty and self.lang in ("js", "c", "csharp", "java") and {t.ty, f.ty} <= set(RANGE) | set(FLOATS):
            a, b = self.same(t, f, e.line)
            return X("cond", a.ty, c, a, b, line=e.line)
        if t.ty != f.ty:
            self.bad(f"both choices must have the same type, not {self.t(t.ty)} and {self.t(f.ty)}", e.line)
        if composite(ty) or ty == "void":
            self.no(f"choosing between two {self.kind(ty)}s" if composite(ty) else "choosing between two calls that return nothing", e.line)
        return X("cond", ty, c, t, f, line=e.line)

    def text(self, fn, args, line, swap=False):
        """A text operation, counted the way this language counts."""
        out = []
        for x, want in zip(args, TEXT[fn][0]):
            if x.ty == "char" and want == "str":
                x = self.text("chr", [self.conv(x, "i64")], line)
            if want == "i64" and x.ty in INTS:
                x = self.conv(x, "i64", "fit")
            if is_opt(x.ty):
                self.empty(x.ty, line)
            if bare(x.ty) != want:
                self.bad(f"this needs {self.t(want)}, not {self.t(x.ty)}", line)
            out.append(x)
        self.ordered(swap, out, line)
        x = X("text", TEXT[fn][1], *out, fn=fn, lang=CODE[self.lang], swap=swap, line=line)
        if self.on and fn in ("toint", "tofloat") and self.lang in ("python", "csharp", "java"):
            x.throws, x.fits = self.kinds.raised(fn, self.lang), "i64"
        return x

    def ordered(self, swap, args, line):
        """ulf works these values out in another order than the language does. That only shows when two of them do something."""
        if swap and sum(any(y.op in ("call", "input") for y in expressions([[a]])) for a in args) > 1:
            self.no("two calls in one operation like this (put one in a variable first), which", line)

    def e_text(self, e, want):
        if getattr(e, "sign", False) and not getattr(e, "ok", False):
            self.no("using this result as a number (its size differs between systems, so compare it with 0), which", e.line)
        if e.fn == "chars" and self.lang == "python":  # list(d) and list(xs)
            x = self.expr(e.args[0], None)
            if x.ty.startswith("dict"):
                return X("dkeys", f"list[{parts(x.ty)[0]}]", x, line=e.line)
            if x.ty.startswith("list"):
                if not self.free(x.ty[5:-1]):
                    self.no("copying a list of things that change", e.line)
                return X("copy", x.ty, x, line=e.line) if is_place(x) else x
        x = self.text(e.fn, [self.expr(a, None) for a in e.args], e.line)
        if getattr(e, "yes", False):
            return X("cmp", "bool", x, X("const", "i64", v=0, line=e.line), rel="!=", line=e.line)
        if hasattr(x, "fits"):
            x.fits = e.to if getattr(e, "to", None) else "i64"
        return self.conv(x, e.to, "fit") if getattr(e, "to", None) else x

    # ---- files and JSON

    def e_null(self, e, want):
        if want == "file" and self.lang == "c":
            return X("const", "file", v=0, line=e.line)
        if self.lang == "c":
            self.no("NULL here", e.line)
        word = "None" if self.lang == "python" else "undefined" if getattr(e, "undef", False) else "null"
        if not want or not is_opt(want) or self.lang == "js" and (want[10] == "1") != (word == "undefined"):
            self.bad(f"{word} does not fit here" + (f": this is {self.t(want)}" if want else "") + ". A value that can be empty needs a type like " +
                     {"python": "str | None", "js": f"string | {word}", "java": "Integer, or String (then compare it with null somewhere in the function)"}.get(self.lang, "string?"), e.line)
        return self.none(want, e.line)

    def e_anon(self, e, want): self.no("new { } here (it works inside JsonSerializer.Serialize)", e.line)
    def e_entries(self, e, want): self.no("Object.fromEntries here (it works inside JSON.stringify)", e.line)

    def file_call(self, e):
        tys, ret, why = (UIS if e.fn in UIS else FILES)[e.fn]
        args = []
        for a, t in zip(e.args, tys):
            x = self.expr(a, t)
            if bare(x.ty) != t:
                x = self.cast(x, t, e.line) if t == "i64" and x.ty in INTS else self.bad(f"this needs {'an open file' if t == 'file' else 'text' if t == 'str' else 'a whole number' if t == 'i64' else 'true or false' if t == 'bool' else 'a list of text'}, not {self.t(x.ty)}", e.line)
            args.append(x)
        self.ordered(self.lang == "c" and e.fn in ("hput", "hputb"), args, e.line)
        x = X("input", ret, *args, fn=e.fn, lang=CODE[self.lang], line=e.line, why=why, throws=self.raises(e.fn))
        return self.conv(x, "i32") if self.lang == "c" and ret == "i64" else x

    def raises(self, fn): return self.kinds.raised(fn, self.lang) if self.on and fn in RAISES else set()

    def json_fits(self, ty, line, reads, top=True, strict=False):
        """Refuses types that JSON of this language cannot hold in the way ulf would do it."""
        what, ty = "reading" if reads else "writing", plain(ty)
        if ty in PKGS:
            self.bad("JSON of a package value is not supported. Give it a plain type first, like " + ("xs: list[float] = a.tolist()" if ty == PY else "const xs: number[] = ..."), line)
        if is_opt(ty):
            if ty[10] == "1" and top != "field":
                self.no(f"{what} {self.t(ty)} as JSON here (it works for a field: x?: string)", line)
            return self.json_fits(held(ty), line, reads, False if top == "field" else top, strict)
        top = top if top != "field" else False
        if ty.startswith("list"):
            return self.json_fits(ty[5:-1], line, reads, False, strict)
        if ty.startswith("dict"):
            k, el = parts(ty)
            if self.lang == "js" and top != "map":
                self.no(f"{what} a Map as JSON like this (JavaScript gives {{}} for a Map; write " +
                        ("new Map(Object.entries(JSON.parse(text)))" if reads else "JSON.stringify(Object.fromEntries(map))") + "), which", line)
            if k == "char" or k == "big" or reads and k != "str" and self.lang != "csharp":
                self.bad(f"JSON keys are always text, so this needs a dictionary with text keys, not {self.t(ty)}", line)
            return self.json_fits(el, line, reads, False, strict)
        if ty.startswith("rec:"):
            s, name = self.types[ty[4:]], self.t(ty)
            if hasattr(s, "init_params"):
                self.no("JSON conversion of a class with a custom initializer", line)
            if self.lang == "python" and not s.typed and not (strict is True and top) and strict != "asdict":
                self.bad(f"json.loads gives dictionaries, not {name} objects. Make {name} a TypedDict, or write {name}(**json.loads(text)) if all its fields are plain values" if reads else
                         f"json.dumps cannot write the @dataclass {name} (use json.dumps(asdict(x)))", line)
            if s.hidden:
                self.bad(f"JSON leaves out '{sorted(s.hidden)[0]}' of {name}, because it is not a public property (write: public int X {{ get; set; }})", line)
            if reads and s.unset:
                self.bad(f"JSON cannot fill '{sorted(s.unset)[0]}' of {name} (write {{ get; set; }})", line)
            for _, t, _ in s.fields:
                self.json_fits(t, line, reads, "field", "asdict" if strict == "asdict" else False)
            return
        if ty in ("big", "file", "void") or reads and ty == "f32":
            self.no(f"{what} {self.t(ty)} as JSON", line)

    def json_read(self, e, want):
        text, ty, ln = self.expr(e.args[0], "str"), plain(e.ty or want or "") or None, e.line
        if text.ty != "str":
            self.bad(f"JSON is read from text, not from {self.t(text.ty)}", ln)
        entries = getattr(e, "entries", False)
        if ty == "map":
            ty = want
        if self.lang == "csharp" and want and is_opt(want) and plain(held(want)) == ty:
            ty = want  # User? u = JsonSerializer.Deserialize<User>(text): the text null gives null
        if not ty or "?" in ty:
            self.bad({"python": 'ulf must know the type of this JSON. Give the variable a type, like: user: User = json.loads(text), where User is a TypedDict',
                      "js": "ulf must know the type of this JSON. Write: const user: User = JSON.parse(text)"}.get(self.lang, "ulf must know the type of this JSON"), ln)
        if entries and not ty.startswith("dict"):
            self.bad(f"a Map does not fit {self.t(ty)}", ln)
        self.json_fits(ty, ln, True, "map" if entries else True, e.strict)
        if e.floats and re.search(r"\bi64\b", bare(ty) + str([bare(t) for n in self.inside(ty) for _, t, _ in self.types[n].fields])):
            self.bad("with parse_int=float every number is a float, so this type cannot have int in it", ln)
        for n in self.inside(ty):
            for _, t, _ in self.types[n].fields:
                bare(t)
        self.types.update({n: s for n, s in OPTIONS.items() if n not in self.types})
        fill, self.unchecked = {}, True  # the whole value is checked after reading it, see deep()
        try:
            for n in self.inside(ty):  # what a missing field gets
                s = self.types[n]
                if (s.lang == "csharp" or e.strict) and not s.opt:
                    fields = [(f, bare(t), d) for f, t, d in s.fields]
                    fill[n] = {f: None if f in s.must else self.own(d, t, f"'{f}'") if d is not None else
                               self.none(t, ln) if is_opt(t) and s.lang == "csharp" else None if s.lang != "csharp" or t == "str" or composite(t) and not self.by_value(t) or composite(t) and "str" in str(self.types[t[4:]].fields) else self.nothing(t, ln)
                               for f, t, d in fields}
        finally:
            self.unchecked = False
        x = X("input", bare(ty), text, fn="json", lang=CODE[self.lang], strict=e.strict, floats=e.floats, fill=fill, must={n: self.types[n].must for n in fill}, throws=self.raises("json"), line=ln)
        return self.deep(x, ty, ln)

    unchecked = False

    def inside(self, ty):
        """Every struct inside this type."""
        out, todo = [], [ty]
        while todo:
            for n in re.findall(r"rec:(\w+)", todo.pop()):
                if n not in out:
                    out.append(n)
                    todo += [t for _, t, _ in self.types[n].fields]
        return out

    def json_write(self, e):
        vals = []

        def shape(n):
            if n.k == "null":
                return ("null",)
            if n.k == "jobj":
                if len({k for k, _ in n.kw}) < len(n.kw):
                    self.bad("a field is there twice", n.line)
                return ("obj", [(k, shape(v)) for k, v in n.kw])
            if n.k == "jlist":
                return ("list", [shape(v) for v in n.items])
            as_map, as_dict = n.k == "entries", n.k == "asdict"
            x = self.expr(n.a if as_map or as_dict else n, None)
            if as_map and not x.ty.startswith("dict") or as_dict and not x.ty.startswith("rec:"):
                self.bad(f"this does not work for {self.t(x.ty)}", n.line)
            self.json_fits(x.ty, n.line, False, "map" if as_map else True, "asdict" if as_dict else False)
            vals.append(x)
            return ("val", len(vals) - 1, bare(x.ty))
        made = shape(e.args[0])
        odd = any(self.types[n].fields[-1][0] == ODD for v in vals for n in self.inside(v.ty))
        inf = self.lang == "csharp" and any(t in FLOATS or t[:4] in ("list", "dict") and ("f64" in t or "f32" in t) for v in vals for t in [v.ty] + [t for n in self.inside(v.ty) for _, t, _ in self.types[n].fields])
        why = "this object may have come from JSON with other fields" if odd else "this number may be infinite, which JSON cannot hold" if inf else None
        return X("input", "str", *vals, fn="jput", lang=CODE[self.lang], shape=made, ascii=e.ascii, indent=e.indent, why=why, throws=self.raises("jput") if inf else set(), line=e.line)

    def e_jobj(self, e, want): self.no("this here", e.line)

    def e_pyfn(self, e, want):
        args = [self.expr(a, None) for a in e.args]
        if e.fn not in HASHES:
            args = [self.num(a) for a in e.args]
            if any(a.ty != "i64" for a in args):
                self.bad(f"math.{e.fn} needs whole numbers", e.line)
        return X("pyfn", "str" if e.fn in HASHES else "i64", *args, fn=e.fn, line=e.line)

    def e_input(self, e, want):
        if e.fn in SYS:
            args = [self.conv(x, "f64") if x.ty != "f64" else x for x in (self.num(a) for a in e.args)]
            return X("input", "f64", *args, fn=e.fn, lang=CODE[self.lang], line=e.line, why=None, throws=self.raises(e.fn))
        if e.fn in NETS or e.fn in ("send", "fetch", "netmake", "read"):
            return self.net_input(e, want)
        if e.fn in FILES or e.fn in UIS:
            return self.file_call(e)
        if e.fn == "json":
            return self.json_read(e, want)
        if e.fn == "jput":
            return self.json_write(e)
        if e.fn == "line" and want and is_opt(want) and (self.lang == "csharp" or getattr(e, "maybe", False)):  # string? line = Console.ReadLine()
            line = X("input", "str", fn="line", lang=CODE[self.lang], line=e.line, why=None, scan=False)
            return X("cond", want, X("input", "bool", fn="more", lang=CODE[self.lang], line=e.line), self.some(line, want), self.none(want, e.line), line=e.line)
        if e.fn == "argcut":
            return X("input", "list[str]", self.expr(e.args[0], None), *[self.own(a, "i64", "a position") for a in e.args[1:]], fn=e.fn, lang=CODE[self.lang], line=e.line)
        x = X("input", INPUT[e.fn][0], *[self.show(a) for a in e.args], fn=e.fn, lang=CODE[self.lang], line=e.line)
        x.scan = self.lang == "java" and e.fn == "line" and not e.maybe
        return self.conv(x, "i32") if e.fn == "byte" else x

    def e_in(self, e, want):
        a, b = self.expr(e.a, None), self.expr(e.b, None)
        if b.ty == "str":
            return self.text("has", [b, a], e.line, swap=True)
        if b.ty.startswith("dict"):
            return self.dict_has(e.b, e.a, e.line)
        return self.contains(b, self.own(e.a, plain(b.ty[5:-1]), "the item") if b.ty.startswith("list") else a, e.line, True)

    def contains(self, xs, x, line, swap=False):
        if not xs.ty.startswith("list"):
            self.bad(f"cannot look inside {self.t(xs.ty)}", line)
        if x.ty in FLOATS or composite(x.ty):
            self.no(f"looking for a {self.t(x.ty)} in a list", line)
        self.ordered(swap, [xs, x], line)
        return X("lhas", "bool", xs, x, swap=swap, line=line)

    def e_method(self, e, want):
        if getattr(e, "kw", None):
            raise UlfError("Python feature not supported yet: name=value in this call", e.line, "unsupported")
        got = self.net_method(e, want)
        if got:
            return got
        x, ln = self.expr(e.obj, None), e.line
        if is_opt(x.ty):
            self.empty(x.ty, ln)
        if self.lang == "java":
            got = self.java_method(e, x, want)
            if got is not None:
                return got
        if x.ty.startswith("rec:"):
            name = f"{x.ty[4:]}__dot_{e.name}"
            if name not in self.funcs:
                self.bad(f"{self.t(x.ty)} has no function '{e.name}'", ln)
            return self.expr(N("call", ln, name=name, args=[e.obj] + e.args), want)
        if x.ty.startswith("dict"):
            return self.dict_method(e, x, want)
        if e.name == "ToString" and self.lang == "csharp" and not e.args:
            return self.show(e.obj)
        exact = bool(e.args) and e.args[-1].k == "ordinal"
        args = e.args[:-1] if exact else e.args
        if x.ty.startswith("list"):
            if (self.lang, e.name) in (("js", "join"),) and len(args) == 1:
                return self.text("glue", [self.expr(args[0], None), x], ln, swap=True)
            if (self.lang, e.name) in (("js", "includes"), ("csharp", "Contains")) and len(args) == 1:
                return self.contains(x, self.own(args[0], plain(x.ty[5:-1]), "the item"), ln)
        fn = METHODS[self.lang].get((e.name, len(args))) if x.ty == "str" else None
        if fn is None:
            tips = {"ToUpper": "ToUpperInvariant()", "ToLower": "ToLowerInvariant()"}
            self.no(f".{e.name}({'...' if args else ''}) on {self.t(x.ty)}" + (f" (use {tips[e.name]})" if e.name in tips else ""), ln)
        vals = [self.expr(a, None) for a in args]
        if self.lang == "csharp" and e.name in ("IndexOf", "StartsWith", "EndsWith") and not exact and vals[0].ty == "str":
            self.no(f"{e.name} with the computer's own language rules (add StringComparison.Ordinal), which", ln)
        if fn == "split" and self.lang == "js" and vals[0].op == "const" and vals[0].v == "":
            return self.text("jschars", [x], ln)
        if fn in ("cut", "sub", "jssub", "jpart") and len(vals) == 1:
            vals.append(X("const", "i64", v=END, line=ln))
        r = self.text(fn, [x] + vals, ln)
        return self.conv(r, "i32", "fit") if self.lang in ("csharp", "java") and r.ty == "i64" else self.conv(r, "i64") if fn == "unit" and self.lang == "js" else r

    def e_ordinal(self, e, want): self.no("StringComparison here", e.line)

    def e_slice(self, e, want):
        if getattr(e, "step", None):
            raise UlfError("Python feature not supported yet: a slice with a step (only [::-1] works)", e.line, "unsupported")
        x = self.expr(e.obj, None)
        if x.ty != "str":
            self.no("slices of a list", e.line)
        if e.back:
            return self.text("rev", [x], e.line)
        ends = [self.expr(i, "i64") if i else X("const", "i64", v=v, line=e.line) for i, v in ((e.lo, 0), (e.hi, END))]
        return self.text("cut", [x] + ends, e.line)

    def e_idx(self, e, want):
        if self.lang == "python" and self.is_heads(e.obj):  # r.headers["name"]
            return self.net_head(e.obj.obj, e.i, first=True)
        x = self.expr(e.obj, None) if e.i.k == "str" else None
        if x and x.ty.startswith("rec:") and (self.types[x.ty[4:]].typed or self.types[x.ty[4:]].lang == "js"):  # user["name"] of a TypedDict, or in JavaScript
            return self.narrow(self.field(x, key_name(e.i.v), e.line), e)
        named = e.obj.k == "var" and not self.at_start(e.obj.name) and not is_opt(self.vars.get(e.obj.name, ""))
        ty = plain(self.use(e.obj.name, e.line)) if named else self.expr(e.obj, None).ty
        if ty.startswith("dict"):
            if self.lang == "java":
                self.bad("a map has no [ ] (write get(key) and put(key, value))", e.line)
            if self.lang == "js":
                self.bad("a Map has no [ ] (write .get(key) and .set(key, value))", e.line)
            return self.dict_get(e.obj, e.i, None, e.line)
        if is_opt(ty):
            self.empty(ty, e.line)
        if ty == "str" and self.lang == "java":
            self.bad("text has no [ ] (write charAt(i))", e.line)
        if ty == "str":
            fn = {"c": "byte", "csharp": "unit"}.get(self.lang, "at")
            return self.text(fn, [self.expr(e.obj, None), self.position(e.i)], e.line)
        if not named:
            if not ty.startswith("list"):
                self.bad(f"cannot take an item from {self.t(ty)}", e.line)
            return X("pick", ty[5:-1], self.expr(e.obj, None), self.conv(self.position(e.i), "i64", "fit"), py=self.lang == "python", line=e.line)
        return X("idx", self.list_type(e.name, e.line), self.position(e.i), a_name=self.swap.get(e.name, e.name), py=self.lang == "python", line=e.line)

    def at_start(self, name):
        """In 'ensures', does this name mean the value from when the function was called?"""
        return self.in_ensures and name in self.params and (self.old or name in self.written)

    def e_len(self, e, want):
        named = e.a.k == "var" and not is_opt(self.vars.get(e.a.name, ""))
        ty = plain(self.use(e.a.name, e.line)) if named else self.expr(e.a, None).ty
        if is_opt(ty):
            self.empty(ty, e.line)
        word = getattr(e, "f", None)
        if ty.startswith("rec:") and word:
            return self.e_field(N("field", e.line, obj=e.a, f=word), want)
        if word and word != ({"js": "size", "csharp": "Count", "java": "size"}[self.lang] if ty.startswith("dict") else {"js": "length", "csharp": word, "java": word if ty[:4] == "list" else "length"}[self.lang]):
            self.bad(f"{self.t(ty)} has no .{word}", e.line)
        if ty == "str":
            x = self.text("len", [self.expr(e.a, None)], e.line)
        elif ty[:5] not in ("list[", "dict["):
            self.bad(f"{self.t(ty)} has no length", e.line)
        elif named and not self.at_start(e.a.name):
            x = X("len", "i64", a_name=e.a.name, line=e.line)
        else:
            x = X("size", "i64", self.expr(e.a, None), line=e.line)
        return self.conv(x, "i32", "fit") if self.lang in ("csharp", "java") else x

    def e_list(self, e, want):
        want = getattr(e, "ty", None) or (held(want) if want and is_opt(want) else want)
        if want and want.startswith("list"):
            el = want[5:-1]
        else:
            tys = {self.expr(i, None).ty for i in e.items}
            el = "f64" if tys == {"i64", "f64"} and self.lang == "js" else tys.pop() if len(tys) == 1 else None
        if el is None or el == "void":
            self.bad("this list needs an item type, like list[int]" if self.lang == "python" else "this list needs an item type, like int[]", e.line)
        if getattr(e, "boxed", False):
            for i in e.items:
                self.boxed(self.expr(i, el), el, i.line)
        return X("list", f"list[{el}]", *[self.own(i, el, "a list item") for i in e.items], line=e.line)

    def e_carray(self, e, want):
        given = e.items
        if e.size is not None and len(given) == 1 and given[0].k == "int" and given[0].v == 0:
            given = []  # {0} sets everything to zero
        items = [self.own(i, e.el, "an array item") for i in given]
        n = len(items)
        if e.size is not None:
            size = self.expr(e.size, None)
            if size.op != "const" or size.ty not in INTS or size.v < max(1, n):
                self.bad("an array size must be a plain number that fits its values", e.line)
            n = size.v
        if plain(e.el) == "str" and n > len(items):
            self.no("an array of text with empty places", e.line)
        zero = self.nothing(e.el, e.line) if n > len(items) else None
        if n > 64:
            if any(i.op != "const" or i.v for i in items):
                self.no("a big array with starting values other than {0}", e.line)
            return X("fill", f"list[{e.el}]", zero, X("const", "i64", v=n), clip=False, line=e.line)
        return X("list", f"list[{e.el}]", *(items + [zero] * (n - len(items))), line=e.line)

    def e_fill(self, e, want):
        el = want[5:-1] if want and want.startswith("list") else e.v.ty if e.v.k == "zero" else self.expr(e.v, None).ty
        if el == "void" or composite(el) and not self.by_value(el):
            self.no("a list with the same object in every place" + (" (write [[0] * m for _ in range(n)])" if self.lang == "python" else ""), e.line)
        n = self.num(e.n)
        if n.ty not in INTS:
            self.bad("a list size must be a whole number", e.line)
        v = self.nothing(el, e.line) if e.v.k == "zero" else self.own(e.v, el, "a list item")
        return X("fill", f"list[{el}]", v, self.conv(n, "i64", "fit"), clip=self.lang == "python", line=e.line)

    def show(self, e, log=False):
        x = self.expr(e, None)
        if self.lang == "java":
            return self.java_show(e, x)
        if x.ty == "str":
            return x
        if x.ty in PKGS:
            if x.ty != (PY if self.lang == "python" else JS):
                self.no("turning a value of a package of another language into text", e.line)
            return self.pk_text(x, None, e.line, log)
        if x.ty == "err":
            if self.lang == "csharp" or self.lang == "js" and log:
                self.no("printing a whole error, with the list of calls in it, (use e.Message)" if self.lang == "csharp" else "printing a whole error, with the list of calls in it, (use e.message)", e.line)
            return X("errtext", "str", x, js=self.lang == "js", line=e.line)
        if is_opt(x.ty) and (is_place(x) or x.op == "cond") and not composite(held(x.ty)):
            empty = X("const", "str", v={"python": "None", "js": "undefined" if x.ty[10] == "1" else "null"}.get(self.lang, ""), line=e.line)

            def words(y):
                if y.op == "cond":
                    return X("cond", "str", y.a[0], words(y.a[1]), words(y.a[2]), line=e.line)
                if y.op == "none":
                    return empty
                t = y.a[1] if y.op == "make" else self.take_out(y)
                t = t if t.ty == "str" else X("show", "str", t, mode="jslog" if log and self.lang == "js" else self.lang, line=e.line)
                return t if y.op == "make" else X("cond", "str", self.has(y), t, empty, line=e.line)
            return words(x)
        if is_opt(x.ty):
            self.empty(x.ty, e.line)
        if composite(x.ty) or x.ty == "void":
            self.no(f"turning {self.t(x.ty)} into text", e.line)
        mode = "jslog" if log and self.lang == "js" else self.lang
        return X("show", "str", x, mode=mode, line=e.line)

    def e_tostr(self, e, want):
        if getattr(e, "spec", None):
            x = self.expr(e.a, None)
            fixed = re.fullmatch(r"\.([0-9]{1,2})f", e.spec)
            if fixed and x.ty in ("i64", "f64"):
                return X("fixed", "str", self.conv(x, "f64"), n=int(fixed[1]), line=e.line)
            width = re.fullmatch(r">([1-9][0-9]{0,3})", e.spec)
            if x.ty == "i64" and (width or e.spec == ","):
                return X("digits", "str", x, width=int(width[1]) if width else 0, line=e.line)
            raise UlfError("Python feature not supported yet: format options inside f-strings (use .2f for numbers, >5 or , for int)", e.line, "unsupported")
        return self.show(e.a)

    def e_join(self, e, want):
        return X("join", "str", *[self.show(p) for p in e.parts], line=e.line)

    def e_cast(self, e, want):
        e.a.number = True
        x = self.expr(e.a, None)
        if self.lang == "js" and e.ty == "big" and x.ty != "i64" and x.ty != "big":
            self.bad(f"BigInt needs a whole number, not {self.t(x.ty)}", e.line)
        x = self.cast(x, plain(e.ty), e.line)
        return self.fitted(x, e.ty, e.line) if is_fit(e.ty) else x

    def e_fitted(self, e, want):
        """Python: Month(5)"""
        return self.own(e.a, e.ty, "this value")

    def e_math(self, e, want):
        x = self.num(e.a)
        whole = self.lang in ("python", "js") and e.fn != "sqrt"
        if whole and x.ty in RANGE:
            return x
        if whole and x.op == "farith" and x.sym == "/" and e.fn == "floor":
            a, b = x.a
            b = b.a[0] if b.op == "nonzero" else b
            ints = [i.a[0] if i.op == "conv" else X("const", "i64", v=int(i.v), line=i.line) if i.op == "const" and self.was_int(n) else None
                    for i, n in ((a, e.a.a), (b, e.a.b))]
            if all(i is not None and i.ty == "i64" for i in ints):
                return X("floordiv", "i64", *ints, line=e.line)  # exact, even past 2^53
        x = X("math", "f64", self.conv(x, "f64"), fn=e.fn, py=self.lang == "python", line=e.line)
        return self.conv(x, "i64", "fit") if whole else x

    def was_int(self, n): return self.expr(n, None).ty == "i64"

    def e_abs(self, e, want):
        x = self.promote(self.num(e.a))
        return X("abs", x.ty, x, line=e.line)

    def e_minmax(self, e, want):
        a, b = self.num(e.a), self.num(e.b)
        if a.ty != b.ty and self.lang == "python":
            self.no(f"{e.op} of an int and a float", e.line)
        a, b = self.same(a, b, e.line)
        return X("minmax", a.ty, a, b, fn=e.op, py=self.lang == "python", line=e.line)

    def e_push(self, e, want): self.no("push or Add inside an expression", e.line)
    def e_one(self, e, want): return X("const", "i64", v=1, line=e.line)

    # ---- structs and dictionaries

    def e_field(self, e, want):
        if e.obj.k == "var" and e.obj.name in self.pairs and e.f in ("Key", "Value"):
            return self.expr(N("var", e.line, name=self.pairs[e.obj.name][e.f]), want)
        if e.f == "Name" and e.obj.k == "method" and e.obj.name == "GetType" and not e.obj.args and self.error_of(e.obj.obj):
            return X("errname", "str", self.error_of(e.obj.obj), line=e.line)
        if e.f == "HasValue" and self.lang == "csharp" and is_opt(self.raw(e.obj).ty):
            return self.has(self.raw(e.obj))
        x = self.expr(e.obj, None)
        got = self.net_field(e, x)
        if got:
            return got
        if e.f == "Value" and self.lang == "csharp" and is_opt(self.raw(e.obj).ty) and not composite(held(self.raw(e.obj).ty)):
            return x if not is_opt(x.ty) else X("must", held(x.ty), x, line=e.line)
        if x.ty == "err":
            if (self.lang, e.f) in (("js", "message"), ("csharp", "Message"), ("java", "Message")):
                return X("errtext", "str", x, js=False, line=e.line)
            if (self.lang, e.f) == ("js", "name"):
                return X("errname", "str", x, line=e.line)
            self.no(f".{e.f} of an error" + (" (write str(e))" if self.lang == "python" else ""), e.line)
        if is_opt(x.ty):
            self.empty(x.ty, e.line)
        if x.ty.startswith("rec:"):
            if self.types[x.ty[4:]].typed:
                self.bad(f'{self.t(x.ty)} is a TypedDict: write ["{e.f}"], not .{e.f}', e.line)
            return self.narrow(self.field(x, e.f, e.line), e)
        if x.ty.startswith("dict") and self.lang == "csharp" and e.f in ("Keys", "Values"):
            self.no(f".{e.f} outside a foreach", e.line)
        self.bad(f"{self.t(x.ty)} has no field '{e.f}'", e.line)

    def field(self, x, f, line):
        ty = self.types[x.ty[4:]].type_of(f)
        if ty is None or f == ODD:
            self.bad(f"{self.t(x.ty)} has no field '{f}'", line)
        return X("field", ty, x, f=f, line=line)

    def nothing(self, ty, line):
        """The value that C and C# give to something without a value of its own."""
        if is_opt(ty):
            return self.none(ty, line)
        if is_fit(ty):
            x = self.nothing(plain(ty), line)
            return x if self.unchecked else self.fitted(x, ty, line, "a value that starts as zero")
        if ty.startswith("rec:") and self.types[ty[4:]].value:
            return self.built(X("make", ty, *[self.nothing(t, line) for _, t, _ in self.types[ty[4:]].fields], line=line), line)
        if composite(ty) or ty == "str":
            self.bad(f"give every {self.t(ty)} a value of its own", line)
        return self.e_zero(N("zero", line, ty=ty), None)

    def e_new(self, e, want):
        want = held(want) if want and is_opt(want) else want
        if want == CLIENT and not (e.args or e.kw or e.items):  # HttpClient http = new();
            return self.net_make(N("input", e.line, fn="netmake", ty=CLIENT, kw={}))
        if want and want.startswith("rec:"):
            return self.expr(N("make", e.line, ty=want, args=e.args, kw=e.kw, rest="default"), want)
        if want and want[:5] in ("list[", "dict[") and not e.args and not e.kw:
            return self.expr(N(want[:4], e.line, items=e.items, ty=want, adds=e.adds), want)
        self.bad("write the type behind 'new' here", e.line)

    def e_make(self, e, want):
        ty, ln = e.ty or (held(want) if want and is_opt(want) else want), e.line
        if ty and ty.startswith("rec:") and self.types[ty[4:]].error:
            self.no("an error as a value (errors can only be raised and caught)", ln)
        if not ty or not ty.startswith("rec:"):
            self.bad("ulf cannot see which type this object has. Give the variable a type, like: const p: Point = {...}" if self.lang == "js" else
                     f"these fields do not fit {self.t(ty)}" if ty else "write the type of this value, like (Point){1, 2}", ln)
        s, name = self.types[ty[4:]], self.t(ty)
        rest, args = getattr(e, "rest", None), e.args
        if rest == "zero" and len(args) == 1 and args[0].k == "int" and args[0].v == 0 and not e.kw:
            args = []
        if self.lang == "java":
            if len(args) != len(s.made or ()):
                self.bad(f"new {name}(...) takes {len(s.made or ())} value(s), but got {len(args)}", ln)
            e = N("make", ln, kw=list(zip(s.made or (), args)))
            args, rest = [], "default"
        if self.lang == "csharp" and args and not getattr(s, "by_place", False) or self.lang == "csharp" and not args and getattr(s, "by_place", False):
            self.bad(f"write new {name} {{ Field = value }}" if args else f"give {name} its values in ( )", ln)
        if args and s.typed:
            self.bad(f"write {name}(field=value, ...)", ln)
        if len(args) > len(s.fields):
            self.bad(f"{name} has {len(s.fields)} field(s), but got {len(args)}", ln)
        keywords = e.kw
        if hasattr(s, "init_params"):
            fields = dict(zip(s.init_params, (f[0] for f in s.fields)))
            if len(args) > len(fields) or any(k not in fields for k, _ in keywords):
                self.bad(f"{name} expects these parameters: {', '.join(fields) or 'none'}", ln)
            keywords = [(fields[k], a) for k, a in keywords]
        given = [(f[0], a) for f, a in zip(s.fields, args)] + [(key_name(f), a) for f, a in keywords]
        seen = {}
        for f, a in given:
            t = s.type_of(f)
            if t is None or f in seen:
                self.bad(f"{name} has no field '{f}'" if t is None else f"field '{f}' is there twice", ln)
            seen[f] = self.own(a, t, f"'{f}'")
        order = [f for f, _ in given]
        if s.lang in self.writes and (s.typed or s.lang == "js") and order != [f for f, _, _ in s.fields if f in seen]:
            self.bad(f"write the fields in the order of {name} ({', '.join(f for f, _, _ in s.fields if f != ODD)}), because JSON shows them in that order", ln)
        self.ordered(order != [f for f, _, _ in s.fields if f in seen], list(seen.values()), ln)
        for f, t, default in s.fields:
            if f not in seen:
                if default is None and t[:11] == "rec:opt__h1":  # x?: T
                    seen[f] = self.none(t, ln)
                    continue
                if default is None and (rest is None or rest == "default" and not is_opt(t) and (composite(t) and not self.by_value(t) or plain(t) == "str") or getattr(s, "by_place", False) and s.lang != "java"):
                    self.bad(f"{name} needs a value for '{f}'", ln)
                seen[f] = self.own(default, t, f"'{f}'") if default is not None else self.nothing(t, ln)
        return self.built(X("make", ty, *[seen[f] for f, _, _ in s.fields], line=ln), ln)

    def e_with(self, e, want):
        """A copy of a struct with some fields changed."""
        x, ln = self.expr(e.obj, want), e.line
        if not x.ty.startswith("rec:"):
            self.bad(f"cannot copy the fields of {self.t(x.ty)}", ln)
        if not is_place(x) or any(y.op in ("call", "input") for y in expressions([[x]])):
            self.no("copying a value that is not in a variable, which", ln)
        kw = [(key_name(f), v) for f, v in e.kw]
        s, new = self.types[x.ty[4:]], dict(kw)
        if hasattr(s, "init_params"):
            self.no("dataclass replacement on an ordinary class", ln)
        for f in new:
            if s.type_of(f) is None:
                self.bad(f"{self.t(x.ty)} has no field '{f}'", ln)
        self.ordered([f for f, _ in kw] != [f for f, _, _ in s.fields if f in new], [self.expr(v, s.type_of(f)) for f, v in kw], ln)
        vals = []
        for f, t, _ in s.fields:
            old = X("field", t, x, f=f, line=ln)
            if f not in new and not self.free(t):
                self.no(f"a copy that shares the {self.kind(t)} '{f}' with the old one, which", ln)
            vals.append(self.own(new[f], t, f"'{f}'") if f in new else old)
        return self.built(X("make", x.ty, *vals, line=ln), ln)

    def equal(self, a, b, yes, ln):
        s = self.types[a.ty[4:]]
        if self.lang == "java" and not s.record:
            self.no("comparing objects of a class with equals (compare their fields, or make it a record)", ln)
        if hasattr(s, "init_params") or s.typed or self.lang in ("js", "c") or self.lang == "csharp" and not getattr(s, "by_place", False):
            self.no("comparing whole objects (compare their fields)", ln)
        if any(composite(t) or plain(t) in FLOATS for _, t, _ in s.fields) or not is_place(a) or not is_place(b):
            self.no("comparing these with " + ("equals (records work when both are in variables, and have no double, float, list or object inside)" if self.lang == "java" else "== (compare their fields)") + ", which", ln)
        out = None
        for f, t, _ in s.fields:
            c = X("cmp", "bool", X("field", t, a, f=f, line=ln), X("field", t, b, f=f, line=ln), rel="==", line=ln)
            out = c if out is None else X("and", "bool", out, c, line=ln)
        return out if yes else X("not", "bool", out, line=ln)

    def e_dict(self, e, want):
        want, items, ln = getattr(e, "ty", None) or (held(want) if want and is_opt(want) else want), e.items, e.line
        if want and want.startswith("rec:") and self.types[want[4:]].typed:  # user: User = {"name": "Ann"}
            if any(k.k != "str" for k in items[::2]):
                self.bad(f"the fields of {self.t(want)} must be written as plain text", ln)
            return self.expr(N("make", ln, ty=want, args=[], kw=[(k.v, v) for k, v in zip(items[::2], items[1::2])]), want)
        if want and want.startswith("dict"):
            k, v = parts(want)
        elif items:
            k, v = self.expr(items[0], None).ty, self.expr(items[1], None).ty
            if self.lang == "js" and v == "i64" and any(self.expr(i, None).ty == "f64" for i in items[1::2]):
                v = "f64"
        else:
            self.bad("this dictionary needs a type, like: d: dict[str, int] = {}" if self.lang == "python" else "this dictionary needs a type, like Map<string, int>", ln)
        if k not in KEYS or v == "void":
            self.no(f"a dictionary with keys of type {self.t(k)}", ln)
        return X("dict", f"dict[{k},{v}]", *[self.own(i, v if n % 2 else k, "a value" if n % 2 else "a key") for n, i in enumerate(items)],
                 adds=self.lang in ("csharp", "java") and getattr(e, "adds", False), lang=CODE[self.lang], line=ln)

    def dict_get(self, d, key, default, ln):
        x = self.expr(d, None)
        k, el = parts(x.ty)
        i = self.own(key, k, "the key")
        if default is None:
            return X("dget", el, x, i, line=ln)
        el = plain(el)  # the value for a missing key does not have to follow the rules of the others: d.get(name, 0)
        return X("dgetor", el, x, i, self.own(default, el, "the value for a missing key"), line=ln)

    def dict_has(self, d, key, ln):
        x = self.expr(d, None)
        i = self.own(key, parts(x.ty)[0], "the key")
        self.ordered(True, [x, i], ln)
        return X("dhas", "bool", x, i, line=ln)

    def e_tryget(self, e, want):
        if any(n.k in ("call", "input", "method") for a in (e.obj, e.key) for n in walk(a)):
            self.no("a call inside TryGetValue (put it in a variable first), which", e.line)
        return self.dict_has(e.obj, e.key, e.line)

    def dict_method(self, e, x, want):
        n, ln, a = len(e.args), e.line, e.args
        k, el = parts(x.ty)
        if self.lang == "java":
            return self.java_map(e, x, want)
        op = (self.lang, e.name, n)
        if op in (("js", "get", 1), ("python", "get", 2), ("csharp", "GetValueOrDefault", 2)):
            if n == 1 and want and is_opt(want) and plain(held(want)) == plain(el) and want[10] == "1":  # const v: int | undefined = map.get(key)
                return self.maybe_get(e, x, a[0], self.opt(el, True))
            return self.dict_get(e.obj, a[0], a[1] if n == 2 else None, ln)
        if op == ("python", "get", 1):
            return self.maybe_get(e, x, a[0], el if is_opt(el) else self.opt(el))
        if op == ("csharp", "GetValueOrDefault", 1):
            if composite(el) and not self.by_value(el):
                self.no(f"{e.name} here (a missing {self.kind(el)} would be null; check ContainsKey first), which", ln)
            el = plain(el)
            zero = X("const", "str", v="", line=ln) if el == "str" else self.nothing(el, ln)
            if el == "str":
                self.no("text that can be null (check ContainsKey first), which", ln)
            return X("dgetor", el, x, self.own(a[0], k, "the key"), zero, line=ln)
        if op in (("js", "has", 1), ("csharp", "ContainsKey", 1)):
            return self.dict_has(e.obj, a[0], ln)
        if op in (("python", "keys", 0), ("js", "keys", 0)):
            return X("dkeys", f"list[{k}]", x, line=ln)
        if op in (("python", "values", 0), ("js", "values", 0)):
            return X("dvals", f"list[{el}]", x, line=ln)
        tip = " without a second value (write .get(key, 0), or check 'key in d' first)" if op == ("python", "get", 1) else \
            " inside another expression (put it on its own line)" if e.name in CHANGING else ""
        self.no(f".{e.name}(){tip}", ln)

    def maybe_get(self, e, x, key, ty):
        """d.get(key): the value, or nothing."""
        if any(n.k in ("call", "input", "method") for n in walk([e.obj, key])):
            self.no("a call inside this get (put it in a variable first), which", e.line)
        el = parts(x.ty)[1]
        if not self.free(el):
            self.no(f"a second name for {self.kind(el)}s inside a dictionary (check 'key in d' first, and use d[key])", e.line)
        got = self.dict_get(e.obj, key, None, e.line)
        return X("cond", ty, self.dict_has(e.obj, key, e.line), got if is_opt(el) else self.some(got, ty), self.none(ty, e.line), line=e.line)

    def e_orelse(self, e, want):
        """map.get(key) ?? value, and x ?? value"""
        if e.a.k == "input" and e.a.fn == "line" and self.lang == "csharp":  # Console.ReadLine() ?? ""
            x = self.own(e.b, "str", "the value behind ??")
            return X("cond", "str", X("input", "bool", fn="more", lang=CODE[self.lang], line=e.line), X("input", "str", fn="line", lang=CODE[self.lang], line=e.line, why=None), x, line=e.line)
        if e.a.k != "method" or self.is_heads(e.a.obj):
            x, p = self.raw(e.a), spot(e.a)
            if is_opt(x.ty) and (p or x.op == "cond"):
                if e.falsy:
                    self.no("|| here, which also replaces 0 and empty text (use ??)", e.line)
                if e.b.k == "null":
                    self.no("null behind ??", e.line)
                if x.op == "cond" and any(y.op == "call" or y.op == "input" and y.fn not in STILL for y in expressions([[x]])):
                    self.no("a call in front of ?? (put it in a variable first)", e.line)
                y = self.later(set(), self.expr, e.b, held(x.ty))
                ty = x.ty if y.ty == x.ty else plain(held(x.ty))
                y = self.later(set(), self.own, e.b, ty, "the value behind ??")
                if composite(ty) and not self.free(ty):
                    self.no("?? for things that change (check with an if)", e.line)
                return X("cond", ty, self.has(x), x if ty == x.ty else self.take_out(x), y, line=e.line)
        if e.a.k != "method" or e.a.name != "get" or not self.is_dict(e.a.obj):
            self.no("?? here (it works behind map.get(key))" if not e.falsy else "|| here", e.line)
        el = plain(parts(self.expr(e.a.obj, None).ty)[1])
        x = self.own(e.b, el, "the value for a missing key")
        if e.falsy and (x.op != "const" or x.v or el == "f64"):
            self.no("|| behind map.get(key), which also replaces 0 and empty text (use ??)", e.line)
        if x.op in ("const", "var") or composite(el):
            if composite(el) and x.op not in ("list", "dict", "make"):
                self.no("this value behind ??", e.line)
            return self.dict_get(e.a.obj, e.a.args[0], e.b, e.line)
        if any(n.k in ("call", "input") for n in walk([e.a.obj, e.a.args])):
            self.no("a call inside this get (put it in a variable first), which", e.line)
        return X("cond", el, self.dict_has(e.a.obj, e.a.args[0], e.line), self.dict_get(e.a.obj, e.a.args[0], None, e.line), x, line=e.line)

    def e_compr(self, e, want):
        """The loop goes in front of the statement, and here only its list is left."""
        if hasattr(e, "made"):
            return e.made
        calls = lambda n: sum(x.k in ("call", "input", "method") for x in walk(n))
        if self.hoist is None or calls(e) and calls([v for v in self.statement.__dict__.values() if isinstance(v, (N, list))]) > calls(e):
            self.no("a list comprehension here (give it a line of its own)", e.line)
        ty = want if want and want.startswith("list") else "list[?]"
        self.vars[e.name] = ty
        self.ready.add(e.name)
        start = X("list", ty, line=e.line)
        statement = self.statement
        out = self.block([e.loop])
        self.statement = statement
        start.ty = self.vars[e.name]
        self.hoist += [S("assign", e.line, name=e.name, x=start)] + out
        e.made = X("var", start.ty, a_name=e.name, line=e.line)
        return e.made

    def e_addr(self, e, want): self.no("& here (it works for a struct in a call, like move(&p))", e.line)

    old = False

    def e_old(self, e, want):
        """In 'ensures': the value when the function was called."""
        if not self.in_ensures or len(e.args) != 1:
            self.bad("old(...) works only in an 'ensures' rule, with one value", e.line)
        self.old = True
        try:
            return self.expr(e.args[0], want)
        finally:
            self.old = False

    def e_call(self, e, want):
        if e.name == "old" and "old" not in self.funcs:
            return self.e_old(e, want)
        f = self.funcs.get(e.name)
        if getattr(e, "kw", None):
            raise UlfError("Python feature not supported yet: name=value in this call", e.line, "unsupported")
        if f is None:
            raise UlfError(f"function '{e.name}' does not exist or is not supported yet", e.line, "name")
        if len(e.args) != len(f.params):
            self.bad(f"'{e.name}' takes {len(f.params)} value(s), but got {len(e.args)}", e.line)
        out, refs = [], getattr(f, "refs", ())
        roots = [base(a) for (_, ty), a in zip(f.params, e.args) if composite(ty)]
        for i, ((p, ty), a) in enumerate(zip(f.params, e.args)):
            ref, change = p in refs, i in self.changes[e.name]
            p = re.sub(r"__u\d+$", "", p)
            if self.lang == "c" and f.lang == "c" and ty.startswith("rec:"):
                if ref and a.k != "addr" and not (a.k == "var" and a.name in self.refs):
                    self.bad(f"'{p}' is a pointer, so pass an address, like &{a.name.split('__')[0] if a.k == 'var' else 'value'}", a.line)
                if a.k == "addr" and not ref:
                    self.bad(f"'{p}' is not a pointer, or '{e.name}' never uses it as {p}->field", a.line)
                a = a.a if a.k == "addr" else a
            if composite(ty) and a.k in ("var", "idx", "field", "method") and not (self.packs and ty != self.pk_type(a) and (ty in PKGS or self.pk_type(a))) and not (is_opt(ty) and self.expr(a, ty).ty == plain(held(ty))):
                x = self.expr(a, ty)
                if is_opt(x.ty) and not is_opt(ty):
                    self.empty(x.ty, a.line)
                if x.ty != ty and not change and looser(x.ty, ty):
                    x = self.widen(x, ty)
                if x.ty != ty:
                    self.bad(f"'{p}' must be {self.t(ty)}, not {self.t(x.ty)}", a.line)
                name = owner(x)
                if change and self.lang == "csharp" and self.types[ty[4:]].value if ty.startswith("rec:") else False:
                    if a.k != "var" or a.name in self.looping:
                        self.no("a function that changes a struct inside something else (C# may change only a copy; put it in a variable first), which", a.line)
                if name and change:
                    self.forget(name)
                    if roots.count(name) > 1:
                        self.no(f"passing '{name}' twice to a function that changes it", a.line)
                    if name in self.alias:
                        self.no(f"changing '{name}' here, because it is a second name for part of '{self.alias[name]}',", a.line)
                if x.op == "var":
                    out.append(X("listref", ty, a_name=x.a_name, mut=change, line=a.line))
                    continue
                if name:
                    out.append(X("ref", ty, x, mut=change, line=a.line))
                    continue
            # A literal of scalars has a fresh owner. Materialize it once for
            # a mutable parameter. Never move a call or a read across another
            # argument, or hoist values outside a repeated condition.
            if (change and self.lang == f.lang == "python" and self.hoist is not None
                    and a.k in ("list", "dict") and all(v.k in ("int", "float", "str", "bool") for v in a.items)):
                value = self.pass_value(a, ty, f, p)
                name = self.hide("argument", ty)
                self.hoist.append(S("assign", a.line, name=name, x=value))
                out.append(X("listref", ty, a_name=name, mut=True, line=a.line))
                continue
            if change:
                self.bad(f"'{e.name}' changes this {self.kind(ty)}, so pass a {self.kind(ty)} variable", a.line)
            out.append(self.pass_value(a, ty, f, p))
        r = seen(X("call", f.ret, *out, fn=e.name, line=e.line))
        if f.lang != self.lang and r.ty in RANGE | dict.fromkeys(FLOATS) and self.lang in ("python", "js"):
            r = self.conv(r, "f64" if r.ty in FLOATS else "i64", "fit")
        return r

    def pass_value(self, a, ty, f, p):
        """Across languages, whole numbers may change size, but stop the program if they do not fit."""
        if is_fit(ty):
            return self.fitted(self.pass_value(a, plain(ty), f, p), ty, a.line, f"'{p}'")
        x = self.expr(a, ty if f.lang == self.lang else None)
        if f.lang != self.lang and x.ty != ty:
            if x.ty in RANGE and ty in RANGE:
                return self.conv(x, ty, "fit")
            if x.ty in FLOATS and ty in FLOATS:
                return self.conv(x, ty)
        return self.own(a, ty, f"'{p}'")


def lower(funcs, top, types=None):
    lo = Lower(funcs, top, types or {})
    out, tops = lo.run()
    if not lo.errors:
        from .touch import settle
        lo.errors += settle(out, tops)
    if lo.errors:
        lo.errors.sort(key=lambda e: e.line)
        raise ManyErrors(lo.errors)
    return out, tops


class ManyErrors(UlfError):
    def __init__(self, errors):
        UlfError.__init__(self, errors[0].msg, errors[0].line, errors[0].code)
        self.errors = errors
