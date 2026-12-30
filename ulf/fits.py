"""Rules on a type: 'always' above a type, true for every value of it.

While lower.py checks types, such a type is one of its own (fit:NAME), so a value can only get into it through fitted().
That puts a check in front of every store, and this check is done on every run, proved or not. That is why everything that
reads such a value may rely on the rule: it does not rest on a proof, but on a program that would have stopped.
erase() then leaves the plain types, so nothing behind lower.py has to know about this. What it keeps:
  X 'always'      a value that is checked here. fit: the type's name; deep: the whole type, when the rules are for values inside it (JSON, packages)
  x.known         the name of the ruled type that this value was read from
  g.ruled         the types with rules that a function uses, as [name, plain type, rules]; the value is the variable 'value'.
                  For a type with fields the plain type is None, and every field is a variable
  g.plan          for deep checks: the fields of structs with such types in them, [struct, [(field, type)]]
"""
import copy

from .tree import INTS, RANGE, RULED, UlfError, bare, composite, held, is_fit, is_opt, line_of, parts, plain, shown

TEXTS = ("len", "has", "starts", "ends", "find", "strip", "cmp")  # those that never stop, whatever the text is
OPS = {"const", "var", "cmp", "and", "or", "not", "cond", "arith", "bits", "shift", "conv", "floordiv", "floormod", "pow", "pyshl", "pyshr", "abs", "minmax",
       "farith", "fneg", "nonzero", "math", "pyfmod"}


def exact(x):
    """A rule for checking while running. Rules mean exact numbers, so a sum that does not fit must stop, never wrap around."""
    if x.op not in OPS and not (x.op == "text" and x.fn in TEXTS) or x.op == "shift" and x.sym == "<<" or x.op == "conv" and x.a[0].ty not in RANGE and x.ty in RANGE:
        raise UlfError("this 'always' rule uses something that cannot be checked while running (it can compare numbers and texts, and use the length, start, end and parts of a text)", x.line, "contract")
    y = copy.copy(x)
    y.a = tuple(exact(i) for i in x.a)
    if y.op == "arith":
        y.mode = "trap"
    if y.op == "conv" and y.ty in RANGE:
        y.how = "fit"
    return y


def about(rule, name):
    """The same rule, about the variable `name`."""
    y = copy.copy(rule)
    y.a = tuple(about(i, name) for i in rule.a)
    if y.op == "var":
        y.a_name = name
    return y


def settled(x, v):
    """What a rule says about these constants, {variable: value}, or None when that is not worked out here."""
    if x.op == "const":
        return x.v
    if x.op == "var":
        return v.get(x.a_name)
    a = [settled(i, v) for i in x.a]
    if x.op in ("and", "or"):
        stop = x.op == "or"
        return a[0] if a[0] is None or a[0] is stop else a[1]
    if None in a:
        return None
    if x.op == "not":
        return not a[0]
    if x.op == "cmp":
        return {"<": a[0] < a[1], "<=": a[0] <= a[1], ">": a[0] > a[1], ">=": a[0] >= a[1], "==": a[0] == a[1], "!=": a[0] != a[1]}[x.rel]
    if x.op == "arith" and x.sym in "+-*":
        r = a[0] + a[1] if x.sym == "+" else a[0] - a[1] if x.sym == "-" else a[0] * a[1]
        return r if RANGE[x.ty][0] <= r <= RANGE[x.ty][1] else None
    if x.op in ("floormod", "floordiv") and a[1] > 0:
        return a[0] % a[1] if x.op == "floormod" else a[0] // a[1]
    if x.op == "conv" and x.a[0].ty in INTS and x.ty in INTS and INTS[x.ty][0] <= a[0] <= INTS[x.ty][1]:
        return a[0]
    if x.op == "text":
        if x.fn == "len":
            return len(a[0]) if x.lang == 0 else len(a[0].encode("utf-16-le")) // 2 if x.lang in (1, 3, 4) else len(a[0].encode())
        if x.fn in ("has", "starts", "ends"):
            return a[1] in a[0] if x.fn == "has" else a[0].startswith(a[1]) if x.fn == "starts" else a[0].endswith(a[1])
    return None


def uses(x):
    """The variables of a rule."""
    return ({x.a_name} if x.op == "var" else set()).union(*(uses(i) for i in x.a))


def ruled_in(ty, types):
    """The names of all ruled types inside this type, also in the fields of structs."""
    out, seen, todo = [], set(), [ty]
    while todo:
        t = todo.pop()
        if t in seen:
            continue
        seen.add(t)
        if is_fit(t):
            out += [n for n in line_of(t[4:]) if n not in out]
        elif is_opt(t):
            todo.append(held(t))
        elif composite(t) and t[:4] != "rec:":
            todo += [t[5:-1]] if t[:4] == "list" else parts(t)
        elif t[:4] == "rec:" and t[4:] in types:
            out += [t[4:]] if t[4:] in RULED and t[4:] not in out else []
            todo += [f for _, f, _ in types[t[4:]].fields]
    return out


def seen(x):
    """A value was read from a place of a ruled type: from here on it is a plain value that is known to follow the rules."""
    if is_fit(x.ty):
        x.known, x.ty = x.ty[4:], plain(x.ty)
    return x


class Fits:
    """The part of Lower that knows ruled types."""

    def fit_rules(self):
        """Type-checks the rules themselves."""
        self.fits = {}
        for name, r in RULED.items():
            self.fresh_scope(r.lang)
            self.vars = {"value": r.base} if r.base else {f: t for f, t, _ in self.types[name].fields}
            self.ready = set(self.vars)
            try:
                out = []
                for rule in r.rules:
                    c = self.rule(rule)
                    exact(c)
                    many = [f for f in sorted(uses(c)) if composite(self.vars[f])]
                    if many:  # its inside can change without this type knowing it
                        self.no(f"'{many[0]}' in an 'always' rule (only fields that are numbers, text or true/false)", c.line)
                    self.forget_types(c)
                    out.append(c)
                self.fits[name] = out
            except UlfError as e:
                self.errors.append(e)
                self.fits[name] = []

    def forget_types(self, x):
        x.known = None
        for i in x.a:
            self.forget_types(i)

    def built(self, x, line):
        """A new value of a type with fields. The rules of the type are checked right here, for all fields together."""
        from .lower import X
        name = x.ty[4:]
        if name not in RULED or self.unchecked:
            return x
        fields = [f for f, _, _ in self.types[name].fields]
        says = [settled(exact(c), {f: v.v for f, v in zip(fields, x.a) if v.op == "const"}) for c in self.fits[name]]
        for c, s in zip(self.fits[name], says):
            if s is False:
                raise UlfError(f"these values of {shown(name)} break its rule on line {c.src_line}", line, "rule")
        return X("always", x.ty, x, fit=name, deep=None, line=line)

    def fixed(self, x, line):
        """A field that a rule of its type is about cannot change on its own: halfway through, the rule would not hold."""
        name = x.a[0].ty[4:]
        for c in self.fits.get(name, ()):
            if x.f in uses(c):
                raise UlfError(f"'{x.f}' cannot change on its own, because the rule of {shown(name)} on line {c.src_line} is about it. Build a new {shown(name)} instead", line, "rule")

    def always(self, name):
        """Every rule of this type, those of the type it was made from first."""
        return [c for n in reversed(line_of(name)) for c in self.fits[n]]

    def fitted(self, x, want, line, why=""):
        """The value x, on its way into a place of a ruled type."""
        from .lower import X
        name = want[4:]
        known = getattr(x, "known", None)
        if known and name in line_of(known):
            return x
        rules = self.always(name)
        if x.op == "const":
            says = [settled(exact(c), {"value": x.v}) for c in rules]
            for c, s in zip(rules, says):
                if s is False:
                    v = f'"{x.v}"' if x.ty == "str" else str(x.v).lower() if x.ty == "bool" else x.v
                    raise UlfError(f"{why or 'this'} is {shown(name)}, but {v} breaks its rule on line {c.src_line}", line, "rule")
            if all(s is True for s in says):
                y = copy.copy(x)
                y.known = name
                return y
        y = X("always", x.ty, x, fit=name, deep=None, line=line)
        y.known = name
        return y

    def deep(self, x, want, line):
        """A value from outside with ruled types somewhere inside: all of it is checked at once."""
        from .lower import X
        if not ruled_in(want, self.types):
            return x
        return X("always", want, x, fit=None, deep=want, line=line)

    def widen(self, x, want):
        """list[Month] read as list[int]: the same value, seen as the plainer type. The new place never gives it back as the ruled one."""
        y = copy.copy(x)
        y.ty = want
        return y


def erase(g, types, fits):
    """Only plain types from here on."""
    used, done, plan = set(), set(), {}

    def note(ty):
        if ty and ("fit:" in ty or composite(ty)):
            used.update(ruled_in(ty, types))

    def visit(v):
        if isinstance(v, (list, tuple)):
            for i in v:
                visit(i)
        elif isinstance(v, dict):
            for i in v.values():
                visit(i)
        elif hasattr(v, "op"):
            if id(v) in done:
                return
            done.add(id(v))
            seen(v)
            if v.op == "always":
                note(v.deep or ("fit:" + v.fit if RULED[v.fit].base else "rec:" + v.fit))
            if v.ty[:4] == "rec:" and v.ty[4:] in RULED:
                used.add(v.ty[4:])
            if getattr(v, "known", None):
                used.update(line_of(v.known))
            v.ty = bare(v.ty)
            for k, i in v.__dict__.items():
                if k == "shape":
                    v.shape = clean(i)
                else:
                    visit(i)
        elif hasattr(v, "k"):
            if id(v) in done:
                return
            done.add(id(v))
            for k, i in v.__dict__.items():
                if k != "done":
                    visit(i)

    def clean(s):
        """The plan for writing JSON has types in it."""
        if isinstance(s, tuple) and s and s[0] == "val":
            return ("val", s[1], bare(s[2]))
        return type(s)(clean(i) for i in s) if isinstance(s, (list, tuple)) else s
    visit([g.requires, g.ensures, g.body])
    for t in [t for _, t in g.params] + [g.ret]:
        used.update(line_of(t[4:]) if is_fit(t) else [t[4:]] if t[4:] in RULED else ())
    g.said = sorted({c.src_line for n in used for c in fits[n]})
    g.ruled = [[n, RULED[n].base, [c for m in reversed(line_of(n)) for c in fits[m]]] for n in sorted(used)]
    border = sorted({n for _, t in g.params for n in ruled_in(t, types)})  # what a library checks when such a value comes in
    g.border = [[n, RULED[n].base, [c for m in reversed(line_of(n)) for c in fits[m]]] for n in border]
    g.plan = [[n, [[f, t] for f, t, _ in s.fields]] for n, s in sorted(types.items()) if n in RULED or any(ruled_in(t, types) for _, t, _ in s.fields)]
    g.given_types = g.params
    g.params = [(p, bare(t)) for p, t in g.params]
    g.ret, g.vars = bare(g.ret), {v: bare(t) for v, t in g.vars.items()}
