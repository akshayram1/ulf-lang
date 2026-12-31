"""Reads Python into the shared tree."""
import ast
import re
import sys

from .argslib import PY_ARGS, cut, give, no_rule, var
from .netlib import REPLY, REQUEST, net, use_types
from .pkglib import BUILTINS, PY
from . import uilib
from .errors import KINDS, MADE_ELSEWHERE, SAME, STOPS
from .together import Pools
from .syslib import CLOCKS, HASHES, MATH, SYS
from .tree import KEYS, NEWTYPES, RULED, N, Contracts, Func, Struct, UlfError, check_name, is_fit, is_opt, key_name, literal, must, named, optional, own_rules, plain, rule_names, walk

PY_BIN = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//",
          ast.Mod: "%", ast.BitAnd: "&", ast.BitOr: "|", ast.BitXor: "^",
          ast.LShift: "<<", ast.RShift: ">>", ast.Pow: "**", ast.MatMult: "@"}
PY_CMP = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}


TYPE_LINE = re.compile(r"type(\s+\w+\s*)=(?!=)")


def py_tree(src):
    """ast.parse, but 'type Month = int' (Python 3.12) is read as 'Month: TypeAlias = int' in every version."""
    if "FastAPI" in src:
        from .server import active
        module = active.get()
        if module and module.code == src:
            from copy import deepcopy
            return deepcopy(module.module)
    lines = src.split("\n")
    while True:
        try:
            tree = ast.parse("\n".join(lines))
            break
        except SyntaxError as e:
            n = (e.lineno or 0) - 1
            if not 0 <= n < len(lines) or not TYPE_LINE.match(lines[n]):
                if sys.version_info < (3, 10) and re.search(r"^[ \t]*match\s", src, re.M):
                    from .py_classes import patterns_39
                    tree = patterns_39("\n".join(lines), e)
                    break
                raise
            lines[n] = TYPE_LINE.sub(r"\1: TypeAlias =", lines[n], count=1).lstrip()
    for i, s in enumerate(tree.body):
        if type(s).__name__ == "TypeAlias" and not s.type_params:
            tree.body[i] = ast.copy_location(ast.AnnAssign(s.name, ast.copy_location(ast.Name("TypeAlias", ast.Load()), s), s.value, 1), s)
            s.name.ctx = ast.Store()
    return tree


class PyFront(Pools):
    lang, types = "python", ()
    packs = {}  # names from pip packages: {name: front.Pack}
    given, modules = {}, ()  # constants, and other files that are used by name
    recs, foreign = {}, {}  # this file's own types: {name: core name}, and those of other languages: {name: language}
    renames, count = {}, 0  # variables of list comprehensions
    local = None  # inside a function: the names that belong to it
    files = set()  # names of open files
    web = {}  # names from 'from urllib.request import urlopen' and so on: {name: its full name}
    raw = frozenset()  # names of variables that hold bytes: text.encode(), or r.read()
    around = None  # the function that is being read
    WEB = ("urllib.request", "urllib.error", "urllib.parse", "http.client", "time", "socket")
    errs = {}  # this file's own kinds of errors: {name: core name}
    view = state = None  # in a function that draws: the names of the View and of the state
    caught = ()  # names of the errors that the handlers around this line have

    def scan(self, src, first):
        """Constants of this section: top-level names that get one plain value, once."""
        self.contracts = Contracts(src, "#", first)
        tree, values = self.read(src, 0, first), {}
        set_ = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)]
        self.given, self.local = values, ()
        for s in tree.body:
            if self.alias(s, tree):
                continue
            target = s.targets[0] if isinstance(s, ast.Assign) and len(s.targets) == 1 else s.target if isinstance(s, ast.AnnAssign) and s.value else None
            if isinstance(target, ast.Name) and set_.count(target.id) == 1 and isinstance(s.value, (ast.Constant, ast.UnaryOp, ast.BinOp)):
                try:
                    v = literal(self.expr(s.value))
                except UlfError:
                    v = None
                if v:
                    values[target.id] = v
        self.given, self.local = {}, None
        return values

    def type_names(self, src, first):
        tree = self.read(src, 0, first)
        return [(s.name if isinstance(s, ast.ClassDef) else self.by_text(s) or self.alias(s, tree)[0], s.lineno) for s in tree.body if isinstance(s, ast.ClassDef) or self.by_text(s) or self.alias(s, tree)]

    def by_text(self, s):
        """The name of a type made with User = TypedDict("User", {"user-name": str}). Its fields are texts, so they can have any name."""
        v = s.value if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name) else None
        return s.targets[0].id if isinstance(v, ast.Call) and getattr(v.func, "attr", getattr(v.func, "id", "")) == "TypedDict" else None

    def text_fields(self, s):
        name, v = self.by_text(s), s.value
        if v.keywords or len(v.args) != 2 or getattr(v.args[0], "value", None) != name or not isinstance(v.args[1], ast.Dict) or \
                not all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in v.args[1].keys):
            self.no(s, f'this TypedDict (write: {name} = TypedDict("{name}", {{"user-name": str, "id": int}}))')
        if any("\ud800" <= ch <= "\udfff" for k in v.args[1].keys for ch in k.value):
            self.no(s, "half a character in the name of a field")
        made = Struct([(key_name(k.value), self.type(t), None) for k, t in zip(v.args[1].keys, v.args[1].values)], "python", s.lineno)
        made.typed = True
        return made

    def alias(self, s, tree):
        """(name, the type it stands for, made with NewType?) for a second name for a type: Month = int, Month: TypeAlias = int, Month = NewType("Month", int)."""
        word = lambda e: getattr(e, "attr", getattr(e, "id", ""))
        if isinstance(s, ast.AnnAssign) and word(s.annotation) == "TypeAlias" and isinstance(s.target, ast.Name) and s.value is not None:
            return s.target.id, s.value, False
        if not isinstance(s, ast.Assign) or len(s.targets) != 1 or not isinstance(s.targets[0], ast.Name):
            return None
        name, v = s.targets[0].id, s.value
        if isinstance(v, ast.Call) and word(v.func) == "NewType" and len(v.args) == 2 and not v.keywords:
            return name, v.args[1], True
        if isinstance(v, ast.Name):
            ok = v.id in ("int", "float", "bool", "str") or any(isinstance(c, ast.ClassDef) and c.name == v.id or self.by_text(c) == v.id for c in tree.body) or \
                v.id != name and any(c is not s and isinstance(c, (ast.Assign, ast.AnnAssign)) and v.id in [getattr(t, "id", "") for t in getattr(c, "targets", [getattr(c, "target", None)])] and self.alias(c, tree) for c in tree.body[:tree.body.index(s)])
        elif isinstance(v, ast.Subscript):
            ok = isinstance(v.value, ast.Name) and v.value.id in ("list", "dict", "List", "Dict", "Optional")
        else:
            ok = isinstance(v, ast.BinOp) and isinstance(v.op, ast.BitOr) and any(isinstance(x, ast.Constant) and x.value is None for x in (v.left, v.right))
        return (name, v, False) if ok else None

    def aliases(self, src, first):
        """[(name, line, what works out its type)]"""
        tree = self.read(src, 0, first)
        names = [n.id for c in tree.body if not isinstance(c, (ast.FunctionDef, ast.ClassDef)) for n in ast.walk(c) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)]
        out = []
        for s in tree.body:
            a = self.alias(s, tree)
            if a:
                if names.count(a[0]) > 1:
                    raise UlfError(f"'{a[0]}' is a type here, so it cannot get another value", s.lineno, "name")
                NEWTYPES.update([self.recs[a[0]]] if a[2] else [])
                out.append((a[0], s.lineno, lambda t=a[1]: self.type(t)))
        return out

    def always(self, name, line, names):
        """The 'always' rules directly above this type."""
        saved, self.local = self.local, set(names)
        rules = self.contracts.always(line, names) and self.rules(line, "always")
        self.local = saved
        return rules

    def structs(self, src, first):
        """{name: Struct} for every @dataclass."""
        out = self.made = {}
        for c in self.read(src, 0, first).body:
            if self.by_text(c):
                out[self.by_text(c)] = self.text_fields(c)
            if not isinstance(c, ast.ClassDef):
                continue
            if len(c.bases) == 1 and not c.keywords and not c.decorator_list and getattr(c.bases[0], "attr", getattr(c.bases[0], "id", "")) == "TypedDict":
                fields = []
                for s in c.body:
                    if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is None:
                        fields.append((s.target.id, self.type(s.annotation), None))
                    elif not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)):
                        self.no(s, "this inside a TypedDict (only fields with a type)")
                out[c.name] = Struct(fields, "python", c.lineno)
                out[c.name].typed = True
                continue
            if len(c.bases) == 1 and not c.keywords and not c.decorator_list and (self.kind(c.bases[0]) or self.dotted(c.bases[0]) in self.recs):
                if any(not isinstance(s, ast.Pass) and not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in c.body):
                    self.no(c, "fields or functions in an error class (write: class MyError(Exception): pass)")
                out[c.name] = Struct((), "python", c.lineno)
                out[c.name].error = self.kind(c.bases[0]) or "rec:" + self.recs[self.dotted(c.bases[0])]
                continue
            d = c.decorator_list[0] if len(c.decorator_list) == 1 else None
            opts = {k.arg: getattr(k.value, "value", None) for k in d.keywords} if isinstance(d, ast.Call) and not d.args else {}
            if getattr(d.func if isinstance(d, ast.Call) else d, "id", "") != "dataclass" or set(opts) - {"frozen", "slots"}:
                self.no(c, "a class without @dataclass (put '@dataclass' above it, and list its fields like 'x: int')")
            if c.bases or c.keywords:
                self.no(c, "a class that extends another class")
            fields = []
            for s in c.body:
                if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                    fields.append((s.target.id, self.type(s.annotation), s.value and self.default(s.value)))
                elif not isinstance(s, (ast.FunctionDef, ast.Pass)) and not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)):
                    self.no(s, "this inside a class (only fields with a type, and functions)")
            out[c.name] = Struct(fields, "python", c.lineno, frozen=opts.get("frozen") is True)
            if getattr(c, "identity", False):
                out[c.name].init_params = c.parameters
        return out

    def default(self, v):
        if isinstance(v, ast.Call) and getattr(v.func, "id", "") == "field" and len(v.keywords) == 1 and v.keywords[0].arg == "default_factory":
            made = getattr(v.keywords[0].value, "id", "")
            if made in ("list", "dict"):
                return N(made, v.lineno, items=[])
        if isinstance(v, ast.Call) and getattr(v.func, "attr", getattr(v.func, "id", "")) == "field" and any(k.arg == "metadata" for k in v.keywords):
            self.no(v, 'metadata of a field (Python\'s json does not look at it. For a name in JSON that is no Python name, write: User = TypedDict("User", {"user-name": str}))')
        if isinstance(v, ast.Constant) and v.value is None:
            return N("null", v.lineno)
        x = literal(self.expr(v)) if isinstance(v, (ast.Constant, ast.UnaryOp, ast.BinOp)) else None
        return x or self.no(v, "this default value (use a plain value, or field(default_factory=list))")

    def parse(self, src, first=1):
        PyFront.count = 0
        self.contracts = Contracts(src, "#", first)
        tree = self.read(src, 0, first)
        funcs, top, self.local, self.files = [], [], self.main_names(tree), set()
        self.web = {a.asname or a.name: f"{s.module}.{a.name}" for s in ast.walk(tree) if isinstance(s, ast.ImportFrom) and s.module in self.WEB + ("os", "sys", "concurrent.futures") for a in s.names}
        self.web.update({a.asname or a.name: f"{s.module}.{a.name}" for s in ast.walk(tree) if isinstance(s, ast.ImportFrom) and s.module == uilib.MODULE for a in s.names})
        self.web.update({a.asname or a.name: a.name for s in ast.walk(tree) if isinstance(s, ast.Import) for a in s.names if a.name == uilib.MODULE})
        wrong = next(((n, f) for n, f in self.web.items() if f.startswith(uilib.MODULE + ".") and f not in (uilib.RUN, uilib.VIEW)), None)
        if wrong:
            uilib.no(f"{wrong[0]} from ulf_ui (it has run and View)", next(s.lineno for s in tree.body if isinstance(s, ast.ImportFrom) and s.module == uilib.MODULE))
        self.raw, self.around = frozenset(), ast.Module([s for s in tree.body if not isinstance(s, (ast.FunctionDef, ast.ClassDef))], [])
        for s in tree.body:
            also = self.alias(s, tree)
            if also:
                if self.recs[also[0]] in RULED:
                    RULED[self.recs[also[0]]].rules = self.always(also[0], s.lineno, ("value",))
            elif self.by_text(s):
                made = self.made[self.by_text(s)]
                own_rules(self.recs[self.by_text(s)], made, self.always(self.by_text(s), s.lineno, rule_names([f for f, _, _ in made.fields])))
            elif isinstance(s, ast.FunctionDef):
                funcs.append(self.func(s))
            elif isinstance(s, ast.ClassDef):
                made = self.made[s.name]
                # Internal types share a source line with the expression that created them.
                rules = [] if getattr(s, "collection_helper", False) else self.always(s.name, min([s.lineno] + [d.lineno for d in s.decorator_list]), [f for f, _, _ in made.fields])
                own_rules(self.recs[s.name], made, rules)
                funcs += [self.func(m, self.recs[s.name]) for m in s.body if isinstance(m, ast.FunctionDef)]
            elif isinstance(s, ast.Import) and all(a.name in ("math", "sys", "json", "os", "os.path", "typing", "dataclasses", "pathlib", "concurrent.futures", "hashlib", "asyncio", "functools") + self.WEB and a.asname is None or a.name == uilib.MODULE or (a.asname or a.name) in self.modules or (a.asname or a.name.split(".")[0]) in self.packs for a in s.names):
                pass
            elif isinstance(s, ast.ImportFrom) and (s.module not in ("math", "sys") or s.module == "sys" and all(a.name in ("argv", "exit") for a in s.names)):
                pass  # front.py already followed it
            elif (isinstance(s, ast.If) and isinstance(s.test, ast.Compare)
                  and isinstance(s.test.left, ast.Name) and s.test.left.id == "__name__" and not s.orelse):
                top += self.block(s.body)
            else:
                top += self.stmt(s)
        self.contracts.finish()
        return funcs, give(top, PY_ARGS)

    def read(self, src, line=0, first=1):
        try:
            tree = py_tree(src)
        except SyntaxError as e:
            raise UlfError(f"Python syntax: {e.msg}", line or (e.lineno or 1) + first - 1, "syntax")
        ast.increment_lineno(tree, first - 1)
        if line:
            for n in ast.walk(tree):
                if hasattr(n, "lineno"):
                    n.lineno = line
        from . import py_native
        py_native.expand(tree, self, line)
        return tree

    def rules(self, line, *kinds):
        if getattr(self.around, "collection_helper", False):
            return []  # a generated loop cannot use the enclosing line's invariant
        out = []
        for kind, text, ln in self.contracts.take(line, kinds):
            body = self.read(text, ln).body
            if len(body) != 1 or not isinstance(body[0], ast.Expr):
                raise UlfError(f"'{kind}' needs one true/false expression", ln, "contract")
            out.append((kind, self.expr(body[0].value), ln))
        return out

    def no(self, node, what=None):
        raise UlfError(f"Python feature not supported yet: {what or type(node).__name__}", getattr(node, "lineno", 0), "unsupported")

    def pack(self, e):
        """Does this name start at a package, like np.linalg.norm?"""
        while isinstance(e, (ast.Attribute, ast.Subscript)):
            e = e.value
        return isinstance(e, ast.Name) and e.id in self.packs and e.id not in (self.local or ())

    def type(self, t):
        ty = self.type_(t)
        if ty != PY and PY[4:] in str(ty) or is_opt(str(ty)) and PY.encode().hex() in ty:
            self.no(t, "a list, dictionary or None together with a type of a package (a variable or a parameter can be one, like a: np.ndarray)")
        return ty

    def type_(self, t):
        if self.pack(t):
            return PY
        if isinstance(t, ast.Constant) and t.value is None:
            return "void"
        either = [t.left, t.right] if isinstance(t, ast.BinOp) and isinstance(t.op, ast.BitOr) else None
        if isinstance(t, ast.Subscript) and getattr(t.value, "attr", getattr(t.value, "id", "")) == "Optional":
            either = [t.slice.value if type(t.slice).__name__ == "Index" else t.slice, ast.copy_location(ast.Constant(None), t)]
        if either:
            tys = [self.type(x) for x in either]
            if tys.count("void") != 1:
                self.no(t, "a type with several choices (only one type and None, like str | None)")
            el = tys[tys[0] == "void"]
            if el == "file":
                self.no(t, "a file that can be None")
            return el if is_opt(el) else optional(el)
        if self.dotted(t) in self.errs or self.kind(t):
            self.no(t, "an error as a value (errors can only be raised and caught)")
        if self.full(t) == uilib.VIEW:
            raise UlfError("a View can only be the second parameter of a function: def draw(state: State, v: ui.View)", t.lineno, "type")
        names = {"int": "i64", "float": "f64", "bool": "bool", "str": "str"}
        if isinstance(t, ast.Name) and t.id in names:
            return names[t.id]
        if self.full(t) in ("http.client.HTTPResponse", "urllib.request.Request"):
            use_types()
            return REQUEST if self.full(t).endswith("Request") else REPLY
        if getattr(t, "attr", getattr(t, "id", "")) == "TextIO":
            return "file"
        if isinstance(t, ast.Name) and t.id in self.recs:
            return named(self.recs[t.id], t.lineno)
        if isinstance(t, ast.Name) and t.id in self.foreign:
            self.no(t, f"using the {self.foreign[t.id]} type '{t.id}' in Python code (pass its fields instead)")
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and f"{t.value.id}.{t.attr}" in self.recs:
            return named(self.recs[f"{t.value.id}.{t.attr}"], t.lineno)
        if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in ("list", "List", "dict", "Dict"):
            inner = t.slice.value if type(t.slice).__name__ == "Index" else t.slice
            if t.value.id in ("list", "List"):
                el = self.type(inner)
                if el != "void":
                    return f"list[{el}]"
            elif isinstance(inner, ast.Tuple) and len(inner.elts) == 2:
                k, v = (self.type(x) for x in inner.elts)
                if k not in KEYS:
                    self.no(t, "keys of a type with 'always' rules (use the plain type for the keys)" if is_fit(k) else "a dictionary with these keys (use int or str)")
                if v != "void":
                    return f"dict[{k},{v}]"
        self.no(t, "this type (use int, float, bool, str, a @dataclass, or list[...] and dict[..., ...] of these)")

    def func(self, f, owner=None):
        """A function, or with `owner` one that belongs to that type and gets the object as its first value."""
        a = f.args
        if a.vararg or a.kwarg or a.kwonlyargs or a.defaults or a.posonlyargs or f.decorator_list:
            self.no(f, "default/star arguments and decorators")
        saved, self.local = self.local, {p.arg for p in a.args} | {n.id for n in ast.walk(f) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)} | {"result"}
        ps = []
        if owner and (not a.args or a.args[0].arg != "self" or f.name.startswith("__")):
            self.no(f, f"'{f.name}' in a class (@dataclass makes __init__ and ==; other functions here start with 'self')")
        views, view = [p.arg for p in a.args if p.annotation is not None and self.full(p.annotation) == uilib.VIEW], self.view
        self.view = views[0] if views and not owner and a.args[1:] and a.args[1].arg == views[0] else None
        state, self.state = self.state, a.args[0].arg if self.view else None
        for i, p in enumerate(a.args):
            if p.arg == self.view:
                continue
            if owner and not i:
                ps.append(("self", "rec:" + owner))
                continue
            if p.annotation is None:
                raise UlfError(f"parameter '{p.arg}' needs a type, like {p.arg}: int", p.lineno)
            ps.append((check_name(p.arg, p.lineno), self.type(p.annotation)))
        kept, self.files = self.files, {p for p, ty in ps if ty == "file"}
        ret = "void" if f.returns is None else self.type(f.returns)
        from .py_collections import scope
        scope(self, f)
        if getattr(f, "collection_helper", False):
            rules, touches = [], None
        else:
            rules, touches = self.rules(f.lineno, "requires", "ensures"), self.contracts.touches(f.lineno)
        old, self.raw, self.around = (self.raw, self.around), frozenset(), f
        no_rule(rules, PY_ARGS)
        body = give(self.block(f.body), PY_ARGS)
        self.raw, self.around = old
        self.local, self.files = saved, kept
        mine, self.view, self.state = self.view, view, state
        name = check_name(f.name, f.lineno)
        made = Func(f"{owner}__dot_{name}" if owner else name, ps, ret, body, "python", f.lineno,
                    [r for r in rules if r[0] == "requires"], [r for r in rules if r[0] == "ensures"])
        made.touches = touches
        made.view = mine
        return made

    def on_view(self, e):
        """Is this v.something(...), where v is the View of this function?"""
        return bool(self.view) and isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and isinstance(e.func.value, ast.Name) and e.func.value.id == self.view

    def widget(self, c):
        ln, word = c.lineno, uilib.widget_named("python", c.func.attr, c.lineno)
        if c.keywords:
            uilib.no("name=value here", ln)
        if word in uilib.BOXES:
            uilib.no(f"this '{word}' (write: with {self.view}.{word}():)", ln)
        n = uilib.WIDGETS[word][1]
        handler = self.function_name(c.args[n]) if word != "label" and len(c.args) > n else None
        return uilib.widget(ln, "python", self.state, word, [self.expr(x) for x in c.args[:n]], handler, [self.expr(x) for x in c.args[n + 1:]])

    def function_name(self, e):
        if isinstance(e, ast.Name) or isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id in self.modules:
            return self.dotted(e)
        uilib.no("this handler (give the name of a function, like set_price, without brackets)", e.lineno)

    def main_names(self, tree):
        body = ast.Module([s for s in tree.body if not isinstance(s, (ast.FunctionDef, ast.ClassDef))], [])
        return {n.id for n in ast.walk(body) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)}

    def block(self, body):
        return [x for s in body for x in self.stmt(s)]

    def assign(self, target, value, line, ty=None):
        if isinstance(target, ast.Name):
            return N("assign", line, name=check_name(target.id, line), value=value, ty=ty, decl=False)
        if isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name):
            return N("setidx", line, name=target.value.id, idx=self.index(target), value=value)
        if isinstance(target, (ast.Subscript, ast.Attribute)):
            return N("set", line, target=self.expr(target), value=value)
        self.no(target, "this assignment target")

    def index(self, s):
        i = s.slice.value if type(s.slice).__name__ == "Index" else s.slice
        return self.part(i)

    def part(self, i):
        """What stands between [ and ]: also 1:3, or several with commas. Only values of packages take those."""
        if isinstance(i, ast.Slice):
            return N("slicer", getattr(i, "lineno", 0) or 0, **{n: x and self.expr(x) for n, x in (("lo", i.lower), ("hi", i.upper), ("step", i.step))})
        if isinstance(i, ast.ExtSlice if sys.version_info < (3, 9) else ()):
            return N("tuple", 0, items=[self.part(x.value if type(x).__name__ == "Index" else x) for x in i.dims])
        return N("tuple", i.lineno, items=[self.part(x) for x in i.elts]) if isinstance(i, ast.Tuple) else self.expr(i)

    def stmt(self, s):
        ln = s.lineno
        if isinstance(s, ast.Pass):
            return []
        if isinstance(s, ast.Assign):
            if len(s.targets) != 1:
                self.no(s, "chained assignment")
            if isinstance(s.targets[0], ast.Tuple) and s.targets[0].elts and all(isinstance(x, ast.Name) for x in s.targets[0].elts) and not isinstance(s.value, ast.Tuple):
                return [N("unpack", ln, names=[check_name(x.id, ln) for x in s.targets[0].elts], value=self.expr(s.value))]
            v = self.as_bytes(s.targets[0], s.value) or self.expr(s.value)
            if isinstance(s.targets[0], ast.Name) and v.k == "input" and v.fn == "fopen":
                self.files.add(s.targets[0].id)
            return [self.assign(s.targets[0], v, ln)]
        if isinstance(s, ast.With):
            return self.with_(s, s.items, ln)
        if isinstance(s, ast.AnnAssign) and s.value is not None:
            return [self.assign(s.target, self.expr(s.value), ln, self.type(s.annotation))]
        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
            return [N("declare", ln, name=check_name(s.target.id, ln), ty=self.type(s.annotation))]
        if isinstance(s, ast.AugAssign):
            if type(s.op) not in PY_BIN:
                self.no(s, "this operator")
            if isinstance(s.target, (ast.Subscript, ast.Attribute)) and any(isinstance(x, ast.Call) for x in ast.walk(s.target)):
                self.no(s, "a call inside the index of an update like xs[f()] += 1")
            v = N("bin", ln, op=PY_BIN[type(s.op)], a=self.expr(s.target), b=self.expr(s.value))
            out = self.assign(s.target, v, ln)
            out.inplace = True
            return [out]
        if isinstance(s, ast.If):
            return [N("if", ln, c=self.expr(s.test), t=self.block(s.body), f=self.block(s.orelse))]
        if isinstance(s, ast.While):
            if s.orelse:
                self.no(s, "while/else")
            return [N("while", ln, c=self.expr(s.test), body=self.loop(s.body), update=[], rules=self.rules(ln, "invariant"))]
        if isinstance(s, ast.For):
            it, first = s.iter, None
            two = [x.id for x in s.target.elts if isinstance(x, ast.Name)] if isinstance(s.target, ast.Tuple) and len(s.target.elts) == 2 else []
            if s.orelse or not isinstance(s.target, ast.Name) and len(two) != 2:
                self.no(s, "this for loop")
            if two:
                numbered = isinstance(it, ast.Call) and getattr(it.func, "id", "") == "enumerate" and len(it.args) == 1 and not it.keywords
                xs = self.expr(it.args[0] if numbered else it)
                first, name = (check_name(x, ln) for x in two)
                return [N("each", ln, name=name, first=first, numbered=numbered, xs=xs.name if xs.k == "var" else xs, body=self.loop(s.body), decl=False,
                          rules=self.rules(ln, "invariant"))]
            name = check_name(s.target.id, ln)
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range":
                a = [self.expr(x) for x in it.args]
                step = 1
                if len(a) == 3:
                    st = a[2]
                    step = -st.a.v if st.k == "neg" and st.a.k == "int" else st.v if st.k == "int" else 0
                    if step == 0:
                        self.no(s, "a range step that is not a plain number")
                lo, hi = (N("int", ln, v=0, ty="i64"), a[0]) if len(a) == 1 else (a[0], a[1])
                return [N("range", ln, name=name, lo=lo, hi=hi, step=step, body=self.loop(s.body), rules=self.rules(ln, "invariant"))]
            if isinstance(it, ast.Attribute) and isinstance(it.value, ast.Name) and it.value.id == "sys" and it.attr != "argv":
                self.no(s, "looping over this (use sys.stdin.read().split(...) for input lines)")
            if self.is_open(it):
                f = self.fresh()
                return self.closing(f, self.expr(it), lambda: self.lines(s, name, f), ln)
            if isinstance(it, ast.Name) and it.id in self.files:
                return self.lines(s, name, it.id)
            return [N("each", ln, name=name, xs=it.id if isinstance(it, ast.Name) and self.full(it) != "sys.argv" else self.expr(it), body=self.loop(s.body), decl=False,
                      rules=self.rules(ln, "invariant"))]
        if isinstance(s, ast.Return):
            v = None if s.value is None else self.expr(s.value)
            return [N("return", ln, value=v)]
        if isinstance(s, (ast.Break, ast.Continue)):
            return [N(type(s).__name__.lower(), ln)]
        if isinstance(s, ast.Try):
            return self.try_(s, ln)
        if isinstance(s, ast.Raise):
            return [self.raise_(s, ln)]
        if isinstance(s, ast.Assert):
            return must(ln, self.expr(s.test), s.msg and self.expr(s.msg))
        if isinstance(s, ast.Delete) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Subscript):
            return [N("del", ln, target=self.expr(s.targets[0]))]
        if isinstance(s, ast.Expr):
            c = s.value
            if isinstance(c, ast.Constant) and isinstance(c.value, str):
                return []
            if isinstance(c, ast.Call) and self.full(c.func) == "sys.exit":
                if len(c.args) > 1 or c.keywords:
                    self.no(s, "sys.exit with these values")
                return [N("exit", ln, value=self.expr(c.args[0]) if c.args else None)]
            if self.on_view(c):
                return self.widget(c)
            if isinstance(c, ast.Call) and self.full(c.func) == uilib.RUN:
                if c.keywords or len(c.args) != 5:
                    raise UlfError("write this as ui.run(\"title\", width, height, state, draw), where draw is the name of a function", ln, "type")
                return uilib.run(ln, [self.expr(x) for x in c.args[:4]], self.function_name(c.args[4]), self.fresh())
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name) and c.func.id == "print":
                    opt, to = {"sep": " ", "end": "\n"}, None
                    for k in c.keywords:
                        if k.arg == "file" and isinstance(k.value, ast.Name) and k.value.id in self.files:
                            to = self.expr(k.value)
                            continue
                        if k.arg == "file" and self.dotted(k.value) == "sys.stderr":
                            opt["err"] = True
                            continue
                        if k.arg not in ("sep", "end") or not (isinstance(k.value, ast.Constant) and isinstance(k.value.value, str)):
                            self.no(s, "print options other than sep=\"...\" and end=\"...\"")
                        opt[k.arg] = k.value.value
                    if to:
                        text = [p for i, x in enumerate(c.args) for p in ([N("str", ln, v=opt["sep"])] if i else []) + [N("tostr", ln, a=self.expr(x))]]
                        return [N("expr", ln, e=N("input", ln, fn="hput", args=[to, N("join", ln, parts=text + [N("str", ln, v=opt["end"])])]))]
                    return [N("print", ln, args=[self.expr(x) for x in c.args], **opt)]
                if (isinstance(c.func, ast.Attribute) and c.func.attr == "append"
                        and isinstance(c.func.value, ast.Name) and len(c.args) == 1):
                    return [N("append", ln, name=c.func.value.id, value=self.expr(c.args[0]))]
                if isinstance(c.func, ast.Attribute) and c.func.attr == "append" and len(c.args) == 1:
                    return [N("append", ln, name=None, obj=self.expr(c.func.value), value=self.expr(c.args[0]))]
                return [N("expr", ln, e=self.expr(c))]
        self.no(s)

    # ---- errors

    def kind(self, e):
        """The name of a built-in error, or None."""
        n = self.full(e)
        n = SAME.get(n, n)
        return n if n not in (self.local or ()) and n not in self.recs and (n in KINDS["python"] or n in STOPS) else None

    def error(self, e):
        """The kind that this expression names: a built-in error, or rec:NAME for one of the program's own."""
        n, k = self.dotted(e), self.kind(e)
        if n in self.errs:
            return "rec:" + self.errs[n]
        if k in STOPS:
            self.no(e, f"{k}: ulf stops the program there, and no 'except' can catch that ({STOPS[k]}). This")
        if not k:
            self.no(e, f"the error '{n}' (use Exception, ValueError, OSError and so on, or your own: class MyError(Exception): pass)")
        return k

    def try_(self, s, ln):
        handlers = []
        for h in s.handlers:
            if h.name and (h.name in (self.local or ()) or h.name in self.given):
                self.no(h, f"the name '{h.name}' for an error and for something else in the same function")
            kinds = None if h.type is None else [self.error(x) for x in (h.type.elts if isinstance(h.type, ast.Tuple) else [h.type])]
            saved, self.caught = self.caught, self.caught + ((h.name,) if h.name else ())
            handlers.append(N("handler", h.lineno, kinds=kinds, name=h.name and check_name(h.name, h.lineno), body=self.block(h.body),
                              every=h.type is not None and any(getattr(x, "id", "") == "BaseException" for x in ast.walk(h.type))))
            self.caught = saved
        final = self.block(s.finalbody)
        if any(n.k in ("return", "break", "continue") for n in walk(final)):
            self.no(s, "return, break or continue inside 'finally'")
        return [N("try", ln, body=self.block(s.body), handlers=handlers, other=self.block(s.orelse), final=final, user=bool(final))]

    def raise_(self, s, ln):
        e = s.exc
        if s.cause is not None and not isinstance(s.cause, (ast.Name, ast.Constant)):
            self.no(s, "this 'from' (write the name of the caught error)")
        if e is None or isinstance(e, ast.Name) and e.id in self.caught:
            return N("raise", ln, again=True, name=e and e.id, what=None, value=None)
        args = []
        if isinstance(e, ast.Call):
            if e.keywords or len(e.args) > 1:
                self.no(s, "an error with more than one value (use one text)")
            e, args = e.func, e.args
        k = self.error(e)
        if k in MADE_ELSEWHERE:
            self.no(s, f"raising {k} yourself (use ValueError)")
        return N("raise", ln, again=False, name=None, what=k, value=N("tostr", ln, a=self.expr(args[0])) if args else None)

    # ---- files

    def fresh(self):
        PyFront.count += 1
        return f"f__h{PyFront.count + 900}"

    def is_open(self, e): return isinstance(e, ast.Call) and getattr(e.func, "id", "") == "open" and "open" not in (self.local or ())

    def loop(self, body):
        return self.block(body)

    def closing(self, name, value, body, ln):
        """However the block is left, the file gets closed. errors.py writes that at every place."""
        close = N("expr", ln, e=N("input", ln, fn="hclose", args=[N("var", ln, name=name)]))
        return [N("assign", ln, name=name, value=value, ty=None, decl=False), N("try", ln, body=body(), handlers=[], other=[], final=[close], user=False)]

    def with_(self, s, items, ln):
        if not items:
            return self.block(s.body)
        it, *more = items
        if self.on_view(it.context_expr):
            word = uilib.widget_named("python", it.context_expr.func.attr, ln)
            if word not in uilib.BOXES or it.optional_vars or it.context_expr.args or it.context_expr.keywords:
                uilib.no(f"this 'with' (write: with {self.view}.row(): or with {self.view}.column():)", ln)
            return uilib.box(ln, word, self.with_(s, more, ln))
        if self.is_pool(it.context_expr):
            return self.with_pool(it, lambda: self.with_(s, more, ln), ln)
        if isinstance(it.context_expr, ast.Call) and self.full(it.context_expr.func) == "urllib.request.urlopen" and isinstance(it.optional_vars, ast.Name):
            name = check_name(it.optional_vars.id, ln)
            r = self.closing(name, self.expr(it.context_expr), lambda: self.with_(s, more, ln), ln)
            r[1].final[0].e = N("method", ln, obj=N("var", ln, name=name), name="close", args=[])
            return r
        if not self.is_open(it.context_expr) or not isinstance(it.optional_vars, ast.Name):
            self.no(s, "this 'with' (it works for files: with open(path) as f)")
        name = check_name(it.optional_vars.id, ln)
        value = self.expr(it.context_expr)
        self.files.add(name)
        return self.closing(name, value, lambda: self.with_(s, more, ln), ln)

    def lines(self, s, name, f):
        """for line in f: read a line until an empty one comes."""
        ln, t = s.lineno, self.fresh()
        get = N("assign", ln, name=t, value=N("input", ln, fn="hline", args=[N("var", ln, name=f)]), ty=None, decl=False)
        out = N("if", ln, c=N("cmp", ln, op="==", a=N("var", ln, name=t), b=N("str", ln, v="")), t=[N("break", ln)], f=[])
        rules = self.rules(ln, "invariant")
        return [N("while", ln, c=N("bool", ln, v=True), body=[get, out, N("assign", ln, name=name, value=N("var", ln, name=t), ty=None, decl=False)] + self.loop(s.body), update=[], rules=rules)]

    # ---- requests

    def full(self, e):
        """The full name of something from a module: urlopen -> urllib.request.urlopen"""
        n = self.dotted(e)
        first, _, rest = n.partition(".")
        if first in (self.local or ()) or first in self.modules:
            return n
        return self.web[first] + ("." + rest if rest else "") if first in self.web else n

    def bytes_of(self, e):
        """The text inside bytes: text.encode(), b"...", or a variable that holds bytes. None if these are no bytes."""
        plain = lambda c: not c.keywords and (not c.args or len(c.args) == 1 and str(getattr(c.args[0], "value", "")).lower() in ("utf-8", "utf8"))
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr == "encode" and plain(e):
            return self.expr(e.func.value)
        if isinstance(e, ast.Constant) and isinstance(e.value, bytes) and e.value.isascii():
            return N("str", e.lineno, v=e.value.decode())
        if isinstance(e, ast.Name) and e.id in self.raw:
            return N("var", e.lineno, name=e.id)
        if self.is_read(e):
            return net(e.lineno, "read", [self.expr(e.func.value)], how=2)
        return None

    def is_read(self, e):
        """r.read(), where r is not a file"""
        return isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and e.func.attr == "read" and not e.args and not e.keywords and \
            not self.is_open(e.func.value) and self.dotted(e.func.value) not in self.files | {"sys.stdin"}

    def as_bytes(self, target, value):
        """data = text.encode(): from here on this name holds bytes, so it can only be sent or decoded."""
        if not isinstance(target, ast.Name):
            return None
        v = self.bytes_of(value)
        if v is None:
            if target.id in self.raw:
                self.no(target, f"a new kind of value for '{target.id}', which holds bytes (use another name)")
            return None
        for n in ast.walk(self.around):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For)):
                ts = n.targets if isinstance(n, ast.Assign) else [n.target]
                if any(isinstance(t, ast.Name) and t.id == target.id for t in ts) and not (isinstance(n, ast.Assign) and (n.value is value or self.looks_raw(n.value))):
                    self.no(target, f"bytes and something else in the same variable '{target.id}' (use another name for the bytes)")
        if target.id in [p.arg for p in getattr(getattr(self.around, "args", None), "args", [])]:
            self.no(target, f"bytes in the parameter '{target.id}' (use another name for the bytes)")
        self.raw |= {target.id}
        return v

    def looks_raw(self, e):
        return isinstance(e, ast.Constant) and isinstance(e.value, bytes) or isinstance(e, ast.Name) and e.id in self.raw or \
            isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and (e.func.attr == "encode" or self.is_read(e))

    def request(self, e):
        """urllib, os.environ, time.sleep and .decode(), or None."""
        ln, a, name = e.lineno, e.args, self.full(e.func)
        kw = {k.arg: k.value for k in e.keywords}
        none = ast.copy_location(ast.Constant(None), e)

        def take(*names):
            """The values by name, given in their place or with name="""
            if len(a) > len(names) or set(kw) - set(names) or set(names[:len(a)]) & set(kw) or any(isinstance(x, ast.Starred) for x in a):
                self.no(e, f"{name} with these values")
            got = {**dict(zip(names, a)), **kw}
            return [got.get(n, none) for n in names]

        def data(x):
            if isinstance(x, ast.Constant) and x.value is None:
                return N("null", ln)
            v = self.bytes_of(x)
            return v if v is not None else self.no(x, "this data= (it must be bytes: json.dumps(value).encode())")
        if name == "urllib.request.urlopen":
            u, d, t = take("url", "data", "timeout")
            return net(ln, "send", [self.expr(u), data(d), self.expr(t)], how="urlopen")
        if name == "urllib.request.Request":
            u, d, h, m = take("url", "data", "headers", "method")
            given = lambda x: None if x is none else self.expr(x)
            return net(ln, "netmake", [], ty=REQUEST, kw=dict(url=self.expr(u), body=data(d), heads=given(h), method=given(m)))
        if name in ("os.environ.get", "os.getenv"):
            k, d = take("key", "default")
            return net(ln, "env", [self.expr(k)] + ([] if isinstance(d, ast.Constant) and d.value is None else [self.expr(d)]), how="maybe")
        if name == "urllib.parse.quote":
            s, safe = take("string", "safe")
            if safe is not none and getattr(safe, "value", None) not in ("", "/"):
                self.no(e, 'this safe= (use safe="" or leave it out)')
            return net(ln, "quote", [self.expr(s), N("int", ln, v=int(safe is not none and safe.value == ""), ty="i64")])
        if name == "urllib.parse.quote_plus":
            return net(ln, "quote", [self.expr(take("string")[0]), N("int", ln, v=2, ty="i64")])
        if name == "urllib.parse.urlencode":
            return net(ln, "urlenc", [self.expr(take("query")[0])])
        if name in CLOCKS and not a and not kw:
            return net(ln, CLOCKS[name], [])
        if name == "time.sleep":
            s = self.expr(take("seconds")[0])
            return net(ln, "nap", [N("bin", ln, op="*", a=N("cast", ln, a=s, ty="f64"), b=N("float", ln, v=1000.0, ty="f64"))])
        if name.startswith(tuple(m + "." for m in self.WEB)) and name.split(".")[0] not in self.packs:
            self.no(e, name)
        if isinstance(e.func, ast.Attribute) and e.func.attr == "decode":
            if kw or len(a) > 1 or a and str(getattr(a[0], "value", "")).lower() not in ("utf-8", "utf8"):
                self.no(e, "this decode (write .decode() for UTF-8 text)")
            if self.is_read(e.func.value):
                return net(ln, "read", [self.expr(e.func.value.func.value)], how=0)
            v = self.bytes_of(e.func.value)
            return v if v is not None else self.no(e, "decode here (it works for r.read().decode())")
        return None

    def outside(self, e):
        """Calls that work with files and JSON, or None."""
        ln, f, a = e.lineno, e.func, e.args
        if isinstance(f, ast.Attribute) and f.attr == "hexdigest" and isinstance(f.value, ast.Call) and self.full(f.value.func).startswith("hashlib."):
            h, made = self.full(f.value.func)[8:], f.value
            text = self.bytes_of(made.args[0]) if h in HASHES and len(made.args) == 1 and not made.keywords and not a and not e.keywords else None
            if text is None:
                self.no(e, "this hash (write hashlib.sha256(text.encode()).hexdigest(); md5 and sha1 too)")
            return N("pyfn", ln, fn=h, args=[text])
        got = self.pooled(e) or self.request(e)
        if got:
            return got
        kw = {k.arg: k.value for k in e.keywords}
        def io(fn, *args): return N("input", ln, fn=fn, args=[self.expr(x) if isinstance(x, ast.AST) else x for x in args])
        def options(*allowed):
            for k in kw:
                if k not in allowed:
                    self.no(e, f"the option {k}= here")
        if self.is_open(e):
            options("mode", "encoding")
            mode = a[1] if len(a) == 2 else kw.get("mode", ast.Constant("r"))
            enc = kw.get("encoding", ast.Constant("utf-8"))
            if not 1 <= len(a) <= 2 or not isinstance(enc, ast.Constant) or str(enc.value).lower() not in ("utf-8", "utf8"):
                self.no(e, "this open (write open(path), open(path, \"w\") or open(path, \"a\"); files are UTF-8 text)")
            how = {"r": 1, "rt": 1, "w": 2, "wt": 2, "a": 3, "at": 3}.get(getattr(mode, "value", None))
            if not how:
                self.no(e, "this file mode (use \"r\", \"w\" or \"a\")")
            return io("fopen", a[0], N("int", ln, v=how, ty="i64"))
        if not isinstance(f, ast.Attribute):
            return None
        whole = ast.unparse(f) if hasattr(ast, "unparse") else self.dotted(f)
        root = whole.split(".")[0]
        if whole.startswith(("json.", "os.")) and root not in (self.local or ()) and root not in self.modules:
            if whole in ("json.loads", "json.load") and len(a) == 1:
                options("parse_int")
                if "parse_int" in kw and getattr(kw["parse_int"], "id", "") != "float":
                    self.no(e, "parse_int= with something other than float")
                text = self.bytes_of(a[0]) if whole == "json.loads" else None
                if whole == "json.loads" and self.is_read(a[0]):
                    text = net(ln, "read", [self.expr(a[0].func.value)], how=1)
                if whole == "json.load":
                    text = io("hread", a[0]) if self.is_open(a[0]) or self.dotted(a[0]) in self.files else net(ln, "read", [self.expr(a[0])], how=1)
                return N("input", ln, fn="json", args=[text or self.expr(a[0])], ty=None, strict=False, floats="parse_int" in kw)
            if whole == "json.dumps" and len(a) == 1 or whole == "json.dump" and len(a) == 2:
                options("indent", "ensure_ascii")
                x = self.dumps(e, a[0], kw)
                return x if len(a) == 1 else io("hput", a[1], x)
            one = {"os.path.exists": "fexists", "os.path.isfile": "fisfile", "os.remove": "fremove", "os.unlink": "fremove"}
            if whole in one and len(a) == 1 and not kw:
                return io(one[whole], a[0])
            self.no(e, whole)
        if self.is_open(f.value) and f.attr in ("read", "write") and not kw:
            o = self.outside(f.value)
            if f.attr == "read" and o.args[1].v == 1 and not a:
                return io("ftext", o.args[0])
            if f.attr == "write" and any(isinstance(x, ast.Call) for v in a for x in ast.walk(v)):
                self.no(e, "a call inside this write, because Python empties the file first (put the text in a variable)")
            if f.attr == "write" and o.args[1].v > 1 and len(a) == 1:
                return io("fwrite" if o.args[1].v == 2 else "fappend", o.args[0], a[0])
        if self.is_open(f.value):
            self.no(e, "this on a file without a name (write: with open(path) as f)")
        if isinstance(f.value, ast.Call) and getattr(f.value.func, "id", "") == "Path" and "Path" not in (self.local or ()) and len(f.value.args) == 1:
            options("encoding")
            one = {("read_text", 0): "ftext", ("write_text", 1): "fwrite", ("exists", 0): "fexists", ("is_file", 0): "fisfile", ("unlink", 0): "fremove"}
            if (f.attr, len(a)) in one and (not kw or "text" in f.attr and str(getattr(kw["encoding"], "value", "")).lower() in ("utf-8", "utf8")):
                return io(one[f.attr, len(a)], f.value.args[0], *a)
            self.no(e, f"Path(...).{f.attr}")
        if isinstance(f.value, ast.Name) and f.value.id in self.files and not kw:
            one = {("read", 0): "hread", ("readline", 0): "hline", ("readlines", 0): "hlines", ("write", 1): "hput", ("close", 0): "hclose"}
            if (f.attr, len(a)) in one:
                return io(one[f.attr, len(a)], f.value, *a)
            self.no(e, f".{f.attr}(...) on a file")

    def dotted(self, f): return f"{self.dotted(f.value)}.{f.attr}" if isinstance(f, ast.Attribute) else getattr(f, "id", "?")

    def dumps(self, e, value, kw):
        ind, asc = kw.get("indent"), kw.get("ensure_ascii")
        if ind is not None and not (isinstance(ind, ast.Constant) and (ind.value is None or type(ind.value) is int and 0 <= ind.value <= 20)):
            self.no(e, "this indent= (use a plain number)")
        if asc is not None and not (isinstance(asc, ast.Constant) and isinstance(asc.value, bool)):
            self.no(e, "this ensure_ascii= (use True or False)")
        return N("input", e.lineno, fn="jput", args=[self.json_value(value)], ascii=asc is None or asc.value, indent=ind.value if ind is not None else None)

    def json_value(self, v):
        """What json.dumps gets. {...} and [...] written right here can mix types; None is null."""
        ln = v.lineno
        if isinstance(v, ast.Constant) and v.value is None:
            return N("null", ln)
        if isinstance(v, ast.Dict) and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in v.keys):
            return N("jobj", ln, kw=[(k.value, self.json_value(x)) for k, x in zip(v.keys, v.values)])
        if isinstance(v, ast.List):
            return N("jlist", ln, items=[self.json_value(x) for x in v.elts])
        if isinstance(v, ast.Call) and getattr(v.func, "attr", getattr(v.func, "id", "")) == "asdict" and len(v.args) == 1 and not v.keywords:
            return N("asdict", ln, a=self.expr(v.args[0]))
        return self.expr(v)

    def comprehension(self, e):
        """[value for x in ... if ...] is a loop that fills a new list."""
        ln, saved = e.lineno, self.renames
        if len(e.generators) != 1 or not isinstance(e.generators[0].target, ast.Name):
            self.no(e, "a list comprehension with several loops (write normal loops)")
        g = e.generators[0]
        PyFront.count += 1
        tmp, name = f"list__h9{PyFront.count}", f"{check_name(g.target.id, ln)}__u9{PyFront.count}"
        loop = ast.copy_location(ast.For(ast.copy_location(ast.Name("x", ast.Store()), e), g.iter, [], []), e)
        loop = self.stmt(loop)[0]
        self.renames = dict(saved, **{g.target.id: name})
        body = [N("append", ln, name=tmp, value=self.expr(e.elt))]
        for c in reversed(g.ifs):
            body = [N("if", ln, c=self.expr(c), t=body, f=[])]
        self.renames = saved
        loop.name, loop.body = name, body
        return N("compr", ln, name=tmp, loop=loop)

    def constant(self, name, ln):
        x = self.given[name]
        return N(x.k, ln, **{k: v for k, v in x.__dict__.items() if k in ("v", "ty")})

    def expr(self, e):
        ln = e.lineno
        if isinstance(e, ast.Constant):
            v = e.value
            if isinstance(v, bool):
                return N("bool", ln, v=v)
            if isinstance(v, int):
                return N("int", ln, v=v, ty="i64")
            if isinstance(v, float):
                return N("float", ln, v=v, ty="f64")
            if isinstance(v, str):
                return N("str", ln, v=v)
            if v is None:
                return N("null", ln)
            if v is Ellipsis:
                return N("dots", ln)
            self.no(e, "bytes here (they can be sent with data=)" if isinstance(v, bytes) else repr(v))
        if isinstance(e, ast.Tuple):
            return N("tuple", ln, items=[self.expr(x) for x in e.elts])
        if isinstance(e, (ast.Name, ast.Attribute)) and self.full(e) == "sys.argv":
            return var(PY_ARGS, ln)
        if isinstance(e, ast.Name):
            if self.pack(e):
                return N("pack", ln, lang="python", mod=self.packs[e.id].mod, part=self.packs[e.id].part)
            if e.id in self.raw:
                self.no(e, f"bytes like '{e.id}' here (they can be sent with data=, decoded with .decode(), or read with json.loads)")
            if e.id in self.renames:
                return N("var", ln, name=self.renames[e.id])
            if e.id in self.given and self.local is not None and e.id not in self.local:
                return self.constant(e.id, ln)
            return N("var", ln, name=e.id)
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id in self.modules:
            if f"{e.value.id}.{e.attr}" not in self.given:
                raise UlfError(f"there is no constant '{e.attr}' in {e.value.id}", ln, "import")
            return self.constant(f"{e.value.id}.{e.attr}", ln)
        if isinstance(e, ast.BinOp):
            if isinstance(e.left, ast.List) and isinstance(e.op, ast.Mult) and len(e.left.elts) == 1:
                return N("fill", ln, v=self.expr(e.left.elts[0]), n=self.expr(e.right))
            if type(e.op) not in PY_BIN:
                self.no(e, "this operator")
            return N("bin", ln, op=PY_BIN[type(e.op)], a=self.expr(e.left), b=self.expr(e.right))
        if isinstance(e, ast.UnaryOp):
            if isinstance(e.op, ast.USub):
                return N("neg", ln, a=self.expr(e.operand))
            if isinstance(e.op, ast.Not):
                return N("not", ln, a=self.expr(e.operand))
            if isinstance(e.op, ast.Invert):
                return N("inv", ln, a=self.expr(e.operand))
        if isinstance(e, ast.BoolOp):
            op, r = ("&&" if isinstance(e.op, ast.And) else "||"), self.expr(e.values[0])
            for v in e.values[1:]:
                r = N("logic", ln, op=op, a=r, b=self.expr(v))
            return r
        if isinstance(e, ast.Compare):
            if len(e.ops) == 1 and isinstance(e.ops[0], (ast.In, ast.NotIn)) and self.full(e.comparators[0]) == "os.environ":
                r = net(ln, "henv", [self.expr(e.left)])
                return N("not", ln, a=r) if isinstance(e.ops[0], ast.NotIn) else r
            if len(e.ops) == 1 and isinstance(e.ops[0], (ast.In, ast.NotIn)):
                r = N("in", ln, a=self.expr(e.left), b=self.expr(e.comparators[0]))
                return N("not", ln, a=r) if isinstance(e.ops[0], ast.NotIn) else r
            if len(e.ops) == 1 and isinstance(e.ops[0], (ast.Is, ast.IsNot)) and isinstance(e.comparators[0], ast.Constant) and e.comparators[0].value is None:
                return N("cmp", ln, op="==" if isinstance(e.ops[0], ast.Is) else "!=", a=self.expr(e.left), b=N("null", ln), same=True)
            if any(type(o) not in PY_CMP for o in e.ops):
                self.no(e, "'is' (it works for None), or 'in' inside a chain of comparisons")
            if len(e.ops) > 1 and any(isinstance(x, ast.Call) for x in ast.walk(e)):
                self.no(e, "a chained comparison containing a call")
            parts = [e.left] + e.comparators
            r = None
            for i, o in enumerate(e.ops):
                c = N("cmp", ln, op=PY_CMP[type(o)], a=self.expr(parts[i]), b=self.expr(parts[i + 1]))
                r = c if r is None else N("logic", ln, op="&&", a=r, b=c)
            return r
        if isinstance(e, ast.IfExp):
            return N("cond", ln, c=self.expr(e.test), t=self.expr(e.body), f=self.expr(e.orelse))
        if isinstance(e, ast.Subscript) and self.full(e.value) == "os.environ":
            return net(ln, "env", [self.expr(e.slice.value if type(e.slice).__name__ == "Index" else e.slice)], how="must")
        if isinstance(e, ast.Subscript):
            i, obj = e.slice.value if type(e.slice).__name__ == "Index" else e.slice, self.expr(e.value)
            if isinstance(i, ast.Tuple):
                return N("idx", ln, name=obj.name if obj.k == "var" else None, obj=obj, i=self.part(i))
            if isinstance(i, ast.Slice) and self.full(e.value) == "sys.argv":
                if i.step is not None:
                    self.no(e, "a step in a slice of sys.argv")
                return cut(PY_ARGS, i.lower and self.expr(i.lower), i.upper and self.expr(i.upper), ln)
            if isinstance(i, ast.Slice):
                back = i.step is not None and isinstance(i.step, ast.UnaryOp) and ast.dump(i.step) == ast.dump(ast.parse("-1", mode="eval").body) \
                    and i.lower is None and i.upper is None
                return N("slice", ln, obj=obj, lo=i.lower and self.expr(i.lower), hi=i.upper and self.expr(i.upper), back=back, step=None if back else i.step and self.expr(i.step))
            return N("idx", ln, name=obj.name if obj.k == "var" else None, obj=obj, i=self.expr(i))
        if isinstance(e, ast.List):
            return N("list", ln, items=[self.expr(x) for x in e.elts])
        if isinstance(e, ast.Dict):
            if None in e.keys:
                self.no(e, "** inside a dictionary")
            return N("dict", ln, items=[self.expr(x) for kv in zip(e.keys, e.values) for x in kv])
        if isinstance(e, ast.ListComp):
            return self.comprehension(e)
        if isinstance(e, ast.JoinedStr):
            parts = []
            for p in e.values:
                if isinstance(p, ast.FormattedValue):
                    spec = "" if p.format_spec is None else "".join(x.value if isinstance(x, ast.Constant) else "\0" for x in p.format_spec.values)
                    from .py_native import legacy
                    if spec and legacy.get() or "\0" in spec or p.conversion not in (-1, None):
                        self.no(e, "format options inside f-strings")
                    parts.append(N("tostr", ln, a=self.expr(p.value), spec=spec))
                else:
                    parts.append(N("str", ln, v=p.value))
            return N("join", ln, parts=parts)
        if isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == "math" and e.attr in ("pi", "e", "tau"):
            return N("float", ln, v={"pi": 3.141592653589793, "e": 2.718281828459045, "tau": 6.283185307179586}[e.attr], ty="f64")
        if isinstance(e, ast.Attribute) and e.attr == "__name__" and isinstance(e.value, ast.Call) and getattr(e.value.func, "id", "") == "type" and len(e.value.args) == 1:
            return N("errname", ln, a=self.expr(e.value.args[0]))
        if isinstance(e, ast.Attribute):
            return N("field", ln, obj=self.expr(e.value), f=e.attr)
        if isinstance(e, ast.Call):
            got = self.outside(e)
            if got:
                return got
            made = e.func.id if isinstance(e.func, ast.Name) else f"{getattr(e.func.value, 'id', '')}.{e.func.attr}" if isinstance(e.func, ast.Attribute) else ""
            kw = [(k.arg, self.expr(k.value)) for k in e.keywords if k.arg]
            ty = named(self.recs[made]) if made in self.recs else ""
            if ty and ty[:4] != "rec:":  # Month(5): what the plain type does, and then the rules
                if len(e.args) != 1 or e.keywords:
                    self.no(e, f"this call of '{made}' (it takes one value)")
                word = {"i64": "int", "f64": "float", "bool": "bool", "str": "str"}.get(plain(ty))
                new = self.recs[made] in NEWTYPES
                if not word and not new:
                    self.no(e, f"calling '{made}' (give the variable this type instead)")
                f = ast.copy_location(ast.Name(word, ast.Load()), e)
                return N("fitted", ln, a=self.expr(e.args[0]) if new else self.expr(ast.copy_location(ast.Call(f, e.args, []), e)), ty=ty)
            if made in self.recs and not e.args and len(e.keywords) == 1 and e.keywords[0].arg is None:  # Point(**json.loads(text))
                v = self.expr(e.keywords[0].value)
                if v.k != "input" or v.fn != "json":
                    self.no(e, "** here (it works for json.loads: Point(**json.loads(text)))")
                v.ty, v.strict = ty, True
                return v
            if made in self.recs and len(kw) == len(e.keywords):
                return N("make", ln, ty=ty, args=[self.expr(x) for x in e.args], kw=kw)
            if made == "replace" and len(e.args) == 1 and kw and len(kw) == len(e.keywords):
                return N("with", ln, obj=self.expr(e.args[0]), kw=kw)
        if isinstance(e, ast.Call) and (e.keywords or not isinstance(e.func, (ast.Name, ast.Attribute)) or self.pack(e.func) and isinstance(e.func, ast.Name)):
            f = e.func
            if any(k.arg is None for k in e.keywords) or any(isinstance(x, ast.Starred) for x in e.args):
                self.no(e, "* or ** in a call")
            a, kw = [self.expr(x) for x in e.args], [(k.arg, self.expr(k.value)) for k in e.keywords]
            if isinstance(f, ast.Attribute):
                return N("method", ln, obj=self.expr(f.value), name=f.attr, args=a, kw=kw)
            if isinstance(f, ast.Name) and not self.pack(f):
                return N("call", ln, name=f.id, args=a, kw=kw) if f.id in BUILTINS else self.no(e)
            return N("pcall", ln, f=self.expr(f), args=a, kw=kw)
        if isinstance(e, ast.Call):
            f = e.func
            a = [self.expr(x) for x in e.args] if getattr(f, "id", "") != "isinstance" else []
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "math":
                if f.attr in ("sqrt", "floor", "ceil", "trunc") and len(a) == 1:
                    return N("math", ln, fn=f.attr, a=a[0])
                floats = [N("cast", ln, a=x, ty="f64") for x in a]
                if f.attr in MATH and len(a) == SYS["m_" + f.attr]:
                    return net(ln, "m_" + f.attr, floats)
                if f.attr == "log" and len(a) == 2:
                    return net(ln, "m_logb", floats)
                if f.attr == "fabs" and len(a) == 1:
                    return N("abs", ln, a=floats[0])
                if f.attr in ("gcd", "factorial", "isqrt") and len(a) == (2 if f.attr == "gcd" else 1):
                    return N("pyfn", ln, fn=f.attr, args=a)
                self.no(e, f"math.{f.attr}")
            if isinstance(f, ast.Attribute):
                if ast.dump(f) == ast.dump(ast.parse("sys.stdin.read", mode="eval").body) and not a:
                    return N("input", ln, fn="all", args=[])
                if isinstance(f.value, ast.Name) and f.value.id in self.modules:
                    return N("call", ln, name=f"{f.value.id}.{f.attr}", args=a)
                return N("method", ln, obj=self.expr(f.value), name=f.attr, args=a)
            if isinstance(f, ast.Name):
                if f.id == "isinstance" and len(e.args) == 2 and isinstance(e.args[0], ast.Name) and e.args[0].id in self.caught:
                    return N("isa", ln, a=self.expr(e.args[0]), kinds=[self.error(x) for x in (e.args[1].elts if isinstance(e.args[1], ast.Tuple) else [e.args[1]])])
                if f.id == "input" and len(a) < 2:
                    return N("input", ln, fn="ask" if a else "line", args=a)
                if f.id in ("ord", "chr") and len(a) == 1:
                    return N("text", ln, fn=f.id, args=a)
                if f.id == "list" and len(a) == 1:
                    return N("text", ln, fn="chars", args=a)
                one = {"len": "len", "abs": "abs", "str": "tostr"}
                if f.id in one and len(a) == 1:
                    return N(one[f.id], ln, a=a[0])
                if f.id in ("int", "float") and len(a) == 1:
                    return N("cast", ln, a=a[0], ty="i64" if f.id == "int" else "f64")
                if f.id in ("min", "max") and len(a) == 2:
                    return N("minmax", ln, op=f.id, a=a[0], b=a[1])
                return N("call", ln, name=f.id, args=a)
        self.no(e)
