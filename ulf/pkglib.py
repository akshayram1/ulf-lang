"""Packages from pip and npm, run by the real Python and the real Node.

A program that imports numpy starts Python as a helper process (pkg.c), and sends it whole expressions: np.mean(a) * 2 is one message.
Objects of a package stay in the helper, and the program holds a number for them, of the type PY or JS below. When the program needs a plain
value, because a variable or a parameter has a plain type, the helper checks that the value is exactly of that type and sends it over.
Nobody can prove what a package does. For the prover every answer could be anything, so rules are proved for any package at all.
"""
import json
import os
import re
import shutil
import subprocess

from .errors import KINDS, RAISES, STOPS
from .packages import ready, tool
from .tree import HAS, OPTIONS, VALUE, N, Struct, UlfError, held, is_opt, parts, plain, walk

PY, JS = "rec:Package__h1", "rec:Package__h2"
PKGS = (PY, JS)
HOST = {PY: 0, JS: 1}
OF = {"python": PY, "js": JS}
TOOL = {"python": "Python", "js": "Node"}
PKG_WHY = "a package does a part of the work here: its answer is trusted, not proved. It can raise an error, or give another type than the program says"
PK_NEVER = {"python": ("HTTPError",), "js": ()}  # this one needs more than a message
KNOWN = {lang: [k for k in KINDS[lang] if k not in PK_NEVER[lang]] for lang in ("python", "js")}
RAISES["pkg"] = {lang: tuple(ks) for lang, ks in KNOWN.items()}
BUILTINS = ("sum", "round", "min", "max", "sorted", "abs", "any", "all", "list", "tuple", "dict", "set", "len", "int", "float", "bool", "str", "divmod", "pow", "range", "enumerate", "zip",
            "reversed", "type", "isinstance", "repr", "hash", "complex", "slice", "bytes", "getattr", "hasattr", "iter", "next")
PKG_PACKAGE = 'ffi: Ffi { symbols: [%s], common: Link { c_sources: [%s], c_flags: ["-O2"] }, linux: Link { libs: ["dl", "m"] } }'


def near(name):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8") as f:
        return f.read()


def pkg_c():
    """pkg.c, with the two helpers inside it as text."""
    def c_text(s): return "\n".join('"' + "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\?' else "".join(f"\\{b:03o}" for b in ch.encode()) for ch in line) + '\\n"' for line in s.split("\n"))
    py = near("pkg_host.py").replace('"@KNOWN@"', repr(set(KNOWN["python"]))).replace('"@STOPS@"', repr(set(STOPS)))
    js = near("pkg_host.mjs").replace('"@KNOWN@"', json.dumps([k for k in KNOWN["js"] if k != "Error"]))
    return f"static const char HOST_PY[] =\n{c_text(py)};\nstatic const char HOST_JS[] =\n{c_text(js)};\n" + near("pkg.c")


def use_packages():
    for ty in PKGS:
        if ty[4:] not in OPTIONS:
            s = OPTIONS[ty[4:]] = Struct([("x", "i64", None)], "", 0)
            s.fields, s.hidden = [("id__h0", "i64", None)], {"id__h0"}


def command(lang, own=False):
    """What runs the packages. own: the project has packages from 'ulf add', and those belong to the Python and Node of ulf. pkg.c does the same."""
    said, name = os.environ.get("ULF_PYTHON" if lang == "python" else "ULF_NODE"), "python3" if lang == "python" else "node"
    ours = tool("python" if lang == "python" else "node")
    return said or (ours if own or not shutil.which(name) and os.path.exists(ours) else name)


FIND_PY = """import sys, importlib.util
if sys.path and sys.path[0] == "": del sys.path[0]
sys.path[:0] = [p for p in sys.argv[1:3] if p]
for n in sys.argv[3:]:
    try: ok = importlib.util.find_spec(n.split(".")[0])
    except (ImportError, ValueError): ok = None
    if not ok: print(n)
"""


def missing(lang, names, folder):
    """Which of these packages this computer does not have. Nothing of a package runs here."""
    own = ready(folder, lang)
    folder = os.path.dirname(own) if own and lang == "js" else folder  # pkg.c starts there too
    if lang == "js":
        def there(name):
            root = "/".join(name.split("/")[:2 if name[0] == "@" else 1])
            at = os.path.abspath(folder)
            while not os.path.isdir(os.path.join(at, "node_modules", *root.split("/"))):
                if at == os.path.dirname(at):
                    return False
                at = os.path.dirname(at)
            return True
        return [n for n in names if not n.startswith("node:") and not there(n)]
    try:
        r = subprocess.run([command(lang, own), *(["-s"] if own else []), "-c", FIND_PY, folder, own or "", *names], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                           env={k: v for k, v in os.environ.items() if not own or k not in ("PYTHONPATH", "PYTHONHOME")})
    except OSError:
        raise UlfError(f"this program uses a Python package, but '{command(lang, own)}' was not found on this computer. 'ulf add python' gets it", 0, "import")
    return r.stdout.decode("utf-8", "replace").split() if not r.returncode else list(names)


def inside_only(ty):
    """A package value inside a list, dictionary or struct: ulf cannot keep that."""
    return ty not in PKGS and ("rec:Package__h" in ty or any("rec:Package__h" in held(o) for o in re.findall(r"rec:opt__h\w+", ty)))


def acts(t):
    """Does this piece of work do more than look something up? A number in it stands for a value of the program."""
    if isinstance(t, dict):
        return any(map(acts, t.values()))
    if not isinstance(t, list) or t[:1] == ["c"]:
        return False
    return t[:1] and t[0] in ("call", "meth", "new", "wait", "set", "seta", "iset", "iseta", "iop", "del", "unpack") or any(map(acts, t))


def moved(t, by):
    """The same work, when its values stand further back in the list."""
    if isinstance(t, dict):
        return {k: moved(x, by) for k, x in t.items()}
    if isinstance(t, list):
        return t if t[:1] == ["c"] else [moved(x, by) for x in t]
    return t + by if type(t) is int else t


class PkgTypes:
    """The part of lower.py that knows values of packages."""
    packs = False

    def pk_uses(self, e):
        """Can there be a package value in here? A quick look at the names, before anything is worked out."""
        for n in walk(e):
            if n.k == "pack" or n.k == "var" and self.vars.get(n.name) in PKGS or n.k == "call" and (n.name in self.funcs and self.funcs[n.name].ret in PKGS) or \
                    n.k == "method" and any(self.funcs[f].ret in PKGS for f in self.methods.get(n.name, ())):
                return True
        return False

    def pk_type(self, e):
        """PY or JS if this is a package value, else None."""
        if e is None or e.k in ("tuple", "slicer", "dots", "null", "make", "ordinal") or not self.pk_uses(e):
            return None
        x = self.expr(e, None)
        return x.ty if x.ty in PKGS else None

    def pk_new(self, ty, tree, vals, line, how=("keep",), to=None):
        from .lower import CODE, X
        return X("input", to or ty, *vals, fn="pkg", host=HOST[ty], tree=tree, how=list(how), lang=CODE[self.lang], line=line, why=PKG_WHY, throws=self.raises("pkg"))

    def pk_to(self, x, how, to, line=0):
        """One more step behind a package value, in the same message if it was not stored yet."""
        if x.op == "input" and x.fn == "pkg":
            return self.pk_new(x.ty, x.tree, x.a, line or x.line, how, to)
        return self.pk_new(x.ty, 0, [x], line or x.line, how, to)

    def pk_as(self, x, want, line, what):
        """The value as a plain type. The helper checks it."""
        return self.pk_to(x, ("as", self.pk_shape(want, line, what), self.t(want)), want, line)

    def pk_shape(self, ty, line, what="this", top=True):
        if ty in ("i64", "f64", "bool", "str"):
            return ty
        if is_opt(ty) and ty[10] == ("0" if self.lang == "python" else ty[10]) and (top or ty[10] == "0") and not is_opt(held(ty)):
            return ["opt", self.pk_shape(held(ty), line, what, False), ty[10] == "1"]
        if ty.startswith("list"):
            return ["list", self.pk_shape(ty[5:-1], line, what, False), self.t(ty[5:-1])]
        if ty.startswith("dict") and parts(ty)[0] == "str" and (self.lang == "python" or top):
            return ["dict", self.pk_shape(parts(ty)[1], line, what, False), self.t(parts(ty)[1])]
        if ty in PKGS:
            self.bad(f"{what} belongs to a package of {'JavaScript' if ty == JS else 'Python'}, and this value to one of the other language. Turn it into a plain value first", line)
        self.no(f"{what}: turning a package value into {self.t(ty)} (these work: numbers, text, true/false, lists, and dictionaries with text keys)", line)

    def pk_part(self, e, ty, vals):
        """What the helper must do for this expression. Values of the program are added to vals."""
        from .lower import X, is_place
        ln, py = e.line, ty == PY
        if e.k == "null":
            return ["undef"] if getattr(e, "undef", False) else ["c", None]
        if e.k == "dots":
            return ["dots"]
        if e.k in ("slicer", "tuple") or e.k == "list" and not getattr(e, "ty", None):
            items = [e.lo, e.hi, e.step] if e.k == "slicer" else e.items
            got = self.pk_all([i or N("null", ln) for i in items], ty, vals)
            return ["slice"] + got if e.k == "slicer" else [e.k, got]
        if e.k == "dict" and py:
            got = self.pk_all(e.items, ty, vals)
            return ["dict", [list(p) for p in zip(got[::2], got[1::2])]]
        if e.k == "make" and e.ty is None:
            return ["obj", {n: t for (n, _), t in zip(e.kw, self.pk_all([v for _, v in e.kw], ty, vals))}]
        if e.k == "var" and py and e.name in BUILTINS and e.name not in self.vars:
            return ["b", e.name]
        if e.k == "var" and e.name in self.funcs and e.name not in self.vars:
            self.no("giving a function of the program to a package", ln)
        copied = e.a if e.k == "spread" else e.args[0] if e.k == "text" and e.fn == "chars" and py else None
        if copied is not None and self.expr(copied, None).ty.startswith("list"):  # list(xs), [...xs]: the package may change this one
            x = self.expr(copied, None)
            x = X("copy", x.ty, x, line=ln) if is_place(x) else x
        else:
            x = self.expr(e, None)
        if x.op == "input" and x.fn == "pkg" and x.ty == ty:
            t = moved(x.tree, len(vals))
            vals += x.a
            return t
        if x.ty in PKGS and x.ty != ty:
            self.bad("this mixes a value of a Python package and one of an npm package. Turn one of them into a plain value first, by giving it a type", ln)
        if x.op == "const" and x.ty in ("i64", "bool", "str") and (py or x.ty != "i64" or abs(x.v) < 2 ** 53):
            return ["c", x.v]
        if x.ty not in PKGS:
            self.pk_fits(x.ty, ln)
        vals.append(x)
        return len(vals) - 1

    def pk_fits(self, ty, line, top=True):
        """Can a value of this type go to a package?"""
        ty = plain(ty)
        if ty in ("i64", "f64", "bool", "str"):
            return
        if is_opt(ty) and ty[10] == "0":
            return self.pk_fits(held(ty), line, False)
        if ty.startswith("list"):
            return self.pk_fits(ty[5:-1], line, False)
        if ty.startswith("dict") and parts(ty)[0] == "str" and (self.lang == "python" or top):
            return self.pk_fits(parts(ty)[1], line, False)
        if ty.startswith("rec:") and ty not in PKGS and not is_opt(ty):
            s = self.types[ty[4:]]
            if (s.typed or s.lang == "js") and s.lang == self.lang and not s.error:
                return self.json_fits(ty, line, False)
        if ty == "void":
            self.bad("this function returns nothing, so there is no value to give to the package", line)
        self.no(f"giving {self.t(ty)} to a package (these work: numbers, text, true/false, lists, and dictionaries with text keys)", line)

    def pk_all(self, es, ty, vals):
        """Several pieces, from left to right. The values of the program are worked out before the message is sent, so a call among them must not come after work of the package."""
        from .lower import expressions
        out = []
        for e in es:
            n = len(vals)
            t = self.pk_part(e, ty, vals)
            if any(acts(o) for o in out) and any(y.op == "call" or y.op == "input" for v in vals[n:] for y in expressions([[v]])):
                self.no("a call of your own function behind work of a package, in one expression (put its result in a variable first),", e.line)
            out.append(t)
        return out

    def pk(self, e, want):
        """The typed form of an expression that works on package values, or None if this is an ordinary one."""
        k, ln = e.k, e.line
        if k == "pack":
            return self.pk_new(OF[e.lang], ["m", e.mod, e.part], [], ln)
        if k not in PIECES or not self.pk_uses(e):
            return None
        near_, vals = PIECES[k](e), []
        tys = [self.pk_type(n) for n in near_]
        ty = next((t for t in tys if t), None)
        if not ty:
            return None
        py = ty == PY
        if k == "method" and not tys[0]:  # ", ".join(names): a function of a plain value, but not of a struct or a file
            if self.expr(e.obj, None).ty[:4] in ("rec:", "file"):
                return None
        if self.lang != ("python" if py else "js"):
            self.no(f"working with a value of a {'Python' if py else 'npm'} package in this language (do it in a function in {'Python' if py else 'JavaScript'}, and call that)", ln)
        new = lambda tree: self.pk_new(ty, tree, vals, ln)
        every = lambda *es: self.pk_all(es, ty, vals)
        calls = lambda f, *es: new(["call", ["b", f], every(*es), {}])
        if k == "field":
            return new(["a", *every(e.obj), e.f])
        if k in ("method", "push", "pcall", "pnew"):
            first = e.obj if k in ("method", "push") else e.f
            args = [e.value] if k == "push" else e.args
            kw = getattr(e, "kw", None) or []
            got = every(first, *args, *[v for _, v in kw])
            f, rest = got[0], got[1:1 + len(args)]
            if k == "push" or k == "method":
                name = "push" if k == "push" and not py else "append" if k == "push" else e.name
                if not py:
                    return new(["meth", f, name, rest])
                f = ["a", f, name]
            named = {n: t for (n, _), t in zip(kw, got[1 + len(args):])}
            return new(["new", f, rest] if k == "pnew" else ["call", f, rest, named])
        if k == "call":
            if e.name not in BUILTINS or not py:
                return None
            if e.name == "bool" and len(e.args) == 1:
                return self.pk_to(self.expr(e.args[0], None), ("bool",), "bool", ln)
            kw = getattr(e, "kw", None) or []
            got = every(*e.args, *[v for _, v in kw])
            return new(["call", ["b", e.name], got[:len(e.args)], {n: t for (n, _), t in zip(kw, got[len(e.args):])}])
        if k == "pwait":
            return new(["wait", *every(e.a)])
        if k in ("idx", "slice"):
            i = e.i if k == "idx" else N("slicer", ln, lo=e.lo, hi=e.hi, step=N("int", ln, v=-1, ty="i64") if e.back else getattr(e, "step", None))
            return new(["x", *every(e.obj, i)])
        if k == "bin":
            return new(["op", e.op, *every(e.a, e.b)])
        if k == "cmp":
            if getattr(e, "same", False):
                return self.pk_new(ty, ["is", *every(e.a)], vals, ln, ("bool",), "bool") if e.op == "==" else \
                    self.expr(N("not", ln, a=N("cmp", ln, op="==", a=e.a, b=e.b, same=True)), "bool")
            return new(["op", e.op + ("=" if getattr(e, "strict", False) else ""), *every(e.a, e.b)])
        if k == "in":
            return self.pk_new(ty, ["in", *every(e.a, e.b)], vals, ln, ("bool",), "bool")
        if k in ("neg", "inv"):
            return new(["un", "-" if k == "neg" else "~", *every(e.a)])
        if k in ("list", "tuple", "dict"):
            return new(self.pk_part(e, ty, vals))
        if k == "abs" and py:
            return calls("abs", e.a)
        if k == "minmax" and py:
            return calls(e.op, e.a, e.b)
        if k == "text" and e.fn == "chars" and py:
            return calls("list", *e.args)
        if k == "len":
            return self.pk_to(self.expr(e.a, None), ("len",), "i64", ln) if py else new(["a", *every(e.a), e.f])
        if k == "cast" and e.ty in ("i64", "f64"):
            return self.pk_to(self.expr(e.a, None), ("int",) if e.ty == "i64" else ("float",), e.ty, ln)
        if k == "tostr":
            return self.pk_text(self.expr(e.a, None), getattr(e, "spec", None), ln)
        if k == "logic" and want != "bool":
            self.no(f"'{'and' if e.op == '&&' else 'or'}' with a package value as a value (it works in a condition; or write bool(...) around each side)" if py else "&& or || with a package value as a value (it works in a condition)", ln)
        if k in ("orelse", "chain", "must", "cast", "text", "math", "abs", "minmax"):
            self.no("this with a package value (give it a plain type first, like " + ("x: float = ...)" if py else "const x: number = ...)"), ln)
        return None

    def pk_text(self, x, spec, line, log=False):
        return self.pk_to(x, ("log",) if log and self.lang == "js" else ("str",) if spec is None else ("fmt", spec), "str", line)

    def pk_stmt(self, s):
        """A statement that changes something inside a package value, or None."""
        ln, k = s.line, s.k
        if k == "setidx" and s.name:
            to, i = N("var", ln, name=s.name), s.idx
        elif k in ("set", "del"):
            t = s.target
            if t.k not in ("idx", "field"):
                return None
            to, i = t.obj, t.i if t.k == "idx" else None
        elif k == "append":
            to, i = N("var", ln, name=s.name) if s.name else s.obj, None
        elif k == "assign" and getattr(s, "inplace", False):
            to, i = N("var", ln, name=s.name), None
        else:
            return None
        ty = self.pk_type(to)
        if not ty or s.k == "assign" and s.value.k != "bin":
            return None
        vals, inplace = [], getattr(s, "inplace", False)
        every = lambda *es: self.pk_all(es, ty, vals)
        if k == "append":
            return self.s_expr(N("expr", ln, e=N("push", ln, name=s.name, obj=to, value=s.value)))
        if k == "assign":
            return None if ty == JS else [self.pk_store(s, self.pk_new(ty, ["iop", s.value.op, *every(to, s.value.b)], vals, ln))]
        if k == "del":
            tree = ["del", *every(to, i)] if i is not None else self.no("deleting this", ln)
        elif inplace:
            got = every(to, s.value.b) if i is None else every(to, i, s.value.b)
            tree = ["iseta", got[0], s.target.f, s.value.op, got[1]] if i is None else ["iset", got[0], got[1], s.value.op, got[2]]
        elif i is None:
            o, v = every(to, s.value) if ty == JS else every(s.value, to)[::-1]
            tree = ["seta", o, s.target.f, v]
        elif ty == JS:
            tree = ["set", *every(to, i, s.value)]
        else:
            v, o, j = every(s.value, to, i)
            tree = ["set", o, j, v]
        from .lower import S
        return [S("expr", ln, x=self.pk_new(ty, tree, vals, ln, ("void",), "void"))]

    def pk_store(self, s, x):
        from .lower import S
        self.set_type(s.name, x.ty, s.line)
        self.ready.add(s.name)
        return S("assign", s.line, name=s.name, x=x)

    def s_unpack(self, s):
        """r, c = a.shape"""
        ty = self.pk_type(s.value)
        if not ty:
            self.no("several names on the left side (it works for values of a package), which", s.line)
        vals = []
        tree = ["unpack", *self.pk_all([s.value], ty, vals), str(len(s.names))]
        tmp = f"all__h{8000 + s.line}"
        out = [self.pk_store(N("assign", s.line, name=tmp), self.pk_new(ty, tree, vals, s.line))]
        for i, n in enumerate(s.names):
            out += self.s_assign(N("assign", s.line, name=n, ty=None, decl=False, value=N("idx", s.line, name=tmp, obj=N("var", s.line, name=tmp), i=N("int", s.line, v=i, ty="i64"))))
        return out

    def pk_each(self, s, source, ty, first):
        """for row in a: the items as they are when the loop starts"""
        ln = s.line
        if first and not getattr(s, "numbered", False):
            self.no("this loop over a package value (loop over one name, or use enumerate)", ln)
        xs, at = self.hide("items", ty), first or f"at__h{8500 + ln}"
        vals = []
        t = self.pk_all([source], ty, vals)[0]
        before = self.pk_store(N("assign", ln, name=xs), self.pk_new(ty, ["call", ["b", "list"], [t], {}] if ty == PY else ["each", t], vals, ln))
        xs = N("var", ln, name=xs)
        size = self.hide("size")
        count = self.pk_to(self.expr(xs, None), ("len",), "i64", ln)
        from .lower import S
        self.ready.add(size)
        item = N("assign", ln, name=s.name, ty=None, decl=False, value=N("idx", ln, name=xs.name, obj=xs, i=N("var", ln, name=at)))
        return [before, S("assign", ln, name=size, x=count)] + self.s_range(N("range", ln, name=at, lo=N("int", ln, v=0, ty="i64"), hi=N("var", ln, name=size), step=1, body=[item] + s.body, rules=s.rules))

    def s_pkgload(self, s):
        """import: like the real language, a package is loaded before the program does anything else."""
        from .lower import S
        self.packs = True
        return [S("expr", s.line, x=self.pk_new(OF[s.lang], ["m", s.mod, s.part], [], s.line, ("void",), "void"))]

    def e_pack(self, e, want): self.no("this use of a package", e.line)
    def e_pcall(self, e, want): self.no("calling the result of this", e.line)
    def e_pnew(self, e, want): self.no("'new' with this", e.line)
    def e_tuple(self, e, want): self.no("a tuple here (it works for values that go to a package)", e.line)
    def e_slicer(self, e, want): self.no("this slice (it works for values of a package)", e.line)
    def e_spread(self, e, want): self.no("[...xs] here (it works for a list that goes to a package)", e.line)
    def e_dots(self, e, want): self.no("... here", e.line)

    def e_pwait(self, e, want):
        self.no("'await' here (it works for requests, their answers, calls of async functions, and packages)", e.line)


# For every kind of expression: the parts that can make it work of a package.
PIECES = {
    "field": lambda e: [e.obj], "method": lambda e: [e.obj] + e.args, "push": lambda e: [e.obj], "pcall": lambda e: [e.f], "pnew": lambda e: [e.f],
    "call": lambda e: e.args, "pwait": lambda e: [e.a], "idx": lambda e: [e.obj], "slice": lambda e: [e.obj], "bin": lambda e: [e.a, e.b], "cmp": lambda e: [e.a, e.b], "in": lambda e: [e.a, e.b],
    "neg": lambda e: [e.a], "inv": lambda e: [e.a], "list": lambda e: e.items, "tuple": lambda e: e.items, "dict": lambda e: e.items, "abs": lambda e: [e.a], "minmax": lambda e: [e.a, e.b],
    "text": lambda e: e.args, "len": lambda e: [e.a], "cast": lambda e: [e.a], "tostr": lambda e: [e.a], "logic": lambda e: [e.a, e.b], "orelse": lambda e: [e.a], "chain": lambda e: [e.obj],
    "must": lambda e: [e.a], "math": lambda e: [e.a]}


# ---- the program's side

BLOOD_PKG = r'''
extern service UlfPkg {
    fn begin(host: i64) = "ulf_pkg_begin"
    fn part(kind: i64, data: [u8]) = "ulf_pkg_part"
    fn num(kind: i64, v: i64) = "ulf_pkg_num"
    fn ref(v: i64) = "ulf_pkg_ref"
    fn flt(v: f64) = "ulf_pkg_flt"
    fn flts(xs: [f64]) = "ulf_pkg_flts"
    fn nums(xs: [i64]) = "ulf_pkg_nums"
    fn go(keep: i64) -> i64 = "ulf_pkg_go"
    fn made() -> i64 = "ulf_pkg_new"
    fn int() -> i64 = "ulf_pkg_int"
    fn float() -> f64 = "ulf_pkg_float"
    fn size(what: i64) -> i64 = "ulf_pkg_size"
    fn copy(what: i64, mut out: [u8]) = "ulf_pkg_copy"
    fn copyf(mut out: [f64]) = "ulf_pkg_copyf"
    fn copyi(mut out: [i64]) = "ulf_pkg_copyi"
    fn dup(v: i64) -> i64 = "ulf_pkg_dup"
    fn mark() -> i64 = "ulf_pkg_mark"
    fn put(old: i64, new: i64) -> i64 = "ulf_pkg_put"
    fn sweep(mark: i64, keep: i64) -> i64 = "ulf_pkg_sweep"
    fn end() = "ulf_pkg_end"
}
fn ulf_pkg_str(what: i64) -> str needs { UlfPkg } {
    let out: Vec<u8> = []
    let i: i64 = 0i64
    let n: i64 = UlfPkg.size(what)
    while i < n { out.push(0u8)
        i = i + 1i64 }
    if n > 0i64 { UlfPkg.copy(what, mut out) }
    std.text.from_utf8(out) ?? "?"
}
fn ulf_pkg_flist() -> Vec<f64> needs { UlfPkg } {
    let out: Vec<f64> = []
    let i: i64 = 0i64
    let n: i64 = UlfPkg.size(0i64) / 8i64
    while i < n { out.push(0.0f64)
        i = i + 1i64 }
    if n > 0i64 { UlfPkg.copyf(mut out) }
    out
}
fn ulf_pkg_ilist() -> Vec<i64> needs { UlfPkg } {
    let out: Vec<i64> = []
    let i: i64 = 0i64
    let n: i64 = UlfPkg.size(0i64) / 8i64
    while i < n { out.push(0i64)
        i = i + 1i64 }
    if n > 0i64 { UlfPkg.copyi(mut out) }
    out
}
fn ulf_pkg_text(s: str) needs { UlfPkg } { UlfPkg.part(4i64, std.bytes.of_str(s).view_of()) }
fn ulf_pkg_json(kind: i64, s: str) needs { UlfPkg } { UlfPkg.part(kind, std.bytes.of_str(s).view_of()) }
fn ulf_pkg_go(keep: i64, host: i64, line: i64) needs { std.sys.Stdio, UlfPkg } {
    let k: i64 = UlfPkg.go(keep)
    if k == 0i64 { return }
    let why: str = ulf_pkg_str(3i64)
    if k > 1i64 { ulf_stop(line, why) }
    let kind: str = ulf_pkg_str(1i64)
    let msg: str = ulf_pkg_str(2i64)
RAISES
    ulf_stop(line, why)
}
'''
BLOOD_PKG = BLOOD_PKG.replace("RAISES", "\n".join(f'    if host == {i}i64 && kind == "{k}" {{ ulf_raise(line, K({lang}.{k}), msg, why) }}' for i, lang in enumerate(("python", "js")) for k in KNOWN[lang]))


class Calls:
    """One Blood function for every kind of message: which types go in, and what comes back."""
    def __init__(self, emit, blood_type, zero, text):
        self.e, self.blood_type, self.zero, self.text, self.ids, self.out = emit, blood_type, zero, text, {}, []

    def name(self, x):
        from .lower import X
        key = (x.host, tuple(a.ty for a in x.a), x.ty, x.how[0] == "keep", x.lang)
        if key in self.ids:
            return self.ids[key]
        n = self.ids[key] = f"ulf_in_pkg{len(self.ids)}"
        sig = "".join(f", a{i}: {self.blood_type(a.ty)}" for i, a in enumerate(x.a))
        ret = "" if x.ty == "void" else f" -> {self.blood_type(x.ty)}"
        body = f"    UlfPkg.begin({x.host}i64)\n    ulf_pkg_json(0i64, spec)\n"
        for i, a in enumerate(x.a):
            t = a.ty
            if t in PKGS:
                body += f"    UlfPkg.ref(a{i}.f_id__h0)\n"
            elif t in ("i64", "bool"):
                body += f"    UlfPkg.num({2 if t == 'i64' else 3}i64, " + (f"a{i})\n" if t == "i64" else f"if a{i} {{ 1i64 }} else {{ 0i64 }})\n")
            elif t == "f64":
                body += f"    UlfPkg.flt(a{i})\n"
            elif t == "str":
                body += f"    ulf_pkg_text(a{i})\n"
            elif t in ("list[f64]", "list[i64]"):
                body += f"    UlfPkg.{'flts' if t == 'list[f64]' else 'nums'}(a{i})\n"
            else:  # written the way Python does it, because that keeps every number exact, and NaN too
                w = self.e.json.writer(X("input", "str", a, lang=0, shape=("val", 0, t), ascii=False, indent=None))
                body += f"    ulf_pkg_json({9 if x.host and t.startswith('dict') else 5}i64, {w}(a{i}, line))\n"
        body += f"    ulf_pkg_go({1 if x.how[0] == 'keep' else 0}i64, {x.host}i64, line)\n"
        t = x.ty
        if t in PKGS:
            body += f"    S_{t[4:]} {{ f_id__h0: UlfPkg.made() }}\n"
        elif t in ("i64", "f64", "bool", "str"):
            body += {"i64": "    UlfPkg.int()\n", "f64": "    UlfPkg.float()\n", "bool": "    UlfPkg.int() != 0i64\n", "str": "    ulf_pkg_str(0i64)\n"}[t]
        elif t in ("list[f64]", "list[i64]"):
            body += f"    ulf_pkg_{'f' if t == 'list[f64]' else 'i'}list()\n"
        elif t != "void":
            inner = held(t) if is_opt(t) else t
            if is_opt(t):
                body += f'    let got: str = ulf_pkg_str(0i64)\n    if got == "null" {{ return {self.zero(t, self.e.types)} }}\n'
            r = self.e.json.reader(X("input", inner, lang=0, strict=False, floats=False, fill={}, must={}))
            got = f"{r}({'got' if is_opt(t) else 'ulf_pkg_str(0i64)'}, 0i64, line, false)"
            body += f"    S_{t[4:]} {{ f_{HAS}: true, f_{VALUE}: {got} }}\n" if is_opt(t) else f"    {got}\n"
        self.out.append(f"fn {n}(spec: str{sig}, line: i64, mut f: UlfIn){ret} needs {{ std.sys.Stdio, UlfPkg }} {{\n{body}}}")
        return n

    def spec(self, x):
        from .lower import is_place
        return '"' + self.text(json.dumps([x.how, x.tree, [i for i, a in enumerate(x.a) if is_place(a) and a.ty not in PKGS]], ensure_ascii=False, separators=(",", ":"))) + '"'
