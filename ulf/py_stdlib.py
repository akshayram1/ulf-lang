"""Rewrite a few standard-library habits into plain Python before anything else looks at the code.

Every rewrite keeps the order of what happens. Where that cannot be promised, it refuses, and ulf runs the program in real Python."""
import ast
from copy import deepcopy

from .tree import UlfError

FROM = {"math": ("sin", "cos", "tan", "atan", "exp", "log", "log2", "log10", "pow", "sqrt", "floor", "ceil", "trunc", "fabs", "gcd", "factorial", "isqrt", "pi", "e", "tau"),
        "hashlib": ("md5", "sha1", "sha256"), "asyncio": ("run", "sleep", "gather"), "functools": ("reduce",)}


def no(node, text):
    raise UlfError("Python feature not supported yet: " + text, getattr(node, "lineno", 0), "unsupported")


def dotted(e):
    if isinstance(e, ast.Name):
        return e.id
    if isinstance(e, ast.Attribute):
        return dotted(e.value) + "." + e.attr
    return ""


def put(new, old):
    for n in ast.walk(new):
        if "lineno" in n._attributes and not hasattr(n, "lineno"):
            ast.copy_location(n, old)
    return ast.copy_location(new, old)


def name(key, old, store=False):
    return ast.copy_location(ast.Name(key, ast.Store() if store else ast.Load()), old)


def assign(key, value, old):
    return ast.copy_location(ast.Assign([name(key, old, True)], value), old)


def from_imports(tree):
    """from math import sin: the same as writing math.sin."""
    names, modules, body = {}, set(), []
    for s in tree.body:
        if isinstance(s, ast.ImportFrom) and s.module in FROM and not s.level and all(a.name in FROM[s.module] for a in s.names):
            names.update({a.asname or a.name: (s.module, a.name) for a in s.names})
            modules.add(s.module)
            body.append(put(ast.Import([ast.alias(s.module, None)]), s))
        else:
            body.append(s)
    tree.body = body
    if not names:
        return
    own = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    own.update(n.arg for n in ast.walk(tree) if isinstance(n, ast.arg))
    own.update(n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
    if own & set(names):
        no(tree.body[0], "a name of your own that is also imported from a module: " + ", ".join(sorted(own & set(names))))

    class Full(ast.NodeTransformer):
        def visit_Name(self, n):
            if n.id not in names:
                return n
            module, attr = names[n.id]
            return put(ast.Attribute(ast.Name(module, ast.Load()), attr, ast.Load()), n)
    Full().visit(tree)


class Asyncio:
    """async and await, run one after another. That is what asyncio does too, as long as no two tasks wait at the same time."""

    def __init__(self, tree):
        self.tree = tree
        self.funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.AsyncFunctionDef)}
        self.sleeps = {k for k, f in self.funcs.items() if any(isinstance(n, ast.Call) and dotted(n.func) == "asyncio.sleep" for n in ast.walk(f))}
        while True:
            more = {k for k, f in self.funcs.items() if k not in self.sleeps and
                    any(isinstance(n, ast.Call) and dotted(n.func) in self.sleeps for n in ast.walk(f))}
            if not more:
                break
            self.sleeps |= more
        self.used_sleep, self.i = False, 0

    def fresh(self):
        self.i += 1
        return f"ulf_task_{self.i}"

    def call(self, e):
        """A call of an async function: the plain call."""
        if not isinstance(e, ast.Call) or dotted(e.func) not in self.funcs:
            no(e, "await or gather on something that is not one of your async functions")
        e.args = [self.value(a) for a in e.args]
        for k in e.keywords:
            k.value = self.value(k.value)
        return e

    def gather(self, e):
        if e.keywords:
            no(e, "options of asyncio.gather")
        if len(e.args) == 1 and isinstance(e.args[0], ast.Starred):
            comp = e.args[0].value
            if not isinstance(comp, (ast.ListComp, ast.GeneratorExp)) or len(comp.generators) != 1:
                no(e, "this gather (write gather(*[work(x) for x in values]))")
            if dotted(getattr(comp.elt, "func", comp.elt)) in self.sleeps:
                no(e, "gather of functions that sleep: they would wait one after another here")
            g = comp.generators[0]
            g.iter = self.value(g.iter)
            g.ifs = [self.value(x) for x in g.ifs]
            return None, put(ast.ListComp(self.call(comp.elt), [g]), comp)
        calls = []
        for a in e.args:
            if len(e.args) > 1 and dotted(getattr(a, "func", a)) in self.sleeps:
                no(e, "gather of functions that sleep: they would wait one after another here")
            a = self.call(a)
            if len(e.args) > 1 and any(not isinstance(x, (ast.Name, ast.Constant)) for x in a.args + [k.value for k in a.keywords]):
                no(e, "a calculation inside gather (put it in a variable first)")
            calls.append(a)
        return calls, None

    def value(self, e):
        """An expression with its awaits taken out."""
        outer = self

        class Values(ast.NodeTransformer):
            def visit_Await(self, n):
                x = n.value
                if isinstance(x, ast.Call) and dotted(x.func) == "asyncio.gather":
                    calls, comp = outer.gather(x)
                    return comp or put(ast.List(calls, ast.Load()), n)
                if isinstance(x, ast.Call) and dotted(x.func) == "asyncio.sleep":
                    no(n, "the value of asyncio.sleep (write it on its own line)")
                return outer.call(x)

            def visit_Call(self, n):
                if dotted(n.func) == "asyncio.run" and len(n.args) == 1 and not n.keywords:
                    return outer.call(n.args[0])
                if dotted(n.func) in outer.funcs:
                    no(n, f"'{dotted(n.func)}' is async, so write await before it")
                if dotted(n.func).startswith("asyncio."):
                    no(n, dotted(n.func) + " (ulf has async def, await, asyncio.run, asyncio.sleep and asyncio.gather)")
                return self.generic_visit(n)

            def visit_Lambda(self, n):
                if any(isinstance(x, ast.Await) for x in ast.walk(n)):
                    no(n, "await inside lambda")
                return self.generic_visit(n)
        return Values().visit(e)

    def statement(self, s):
        v = getattr(s, "value", None)
        x = v.value if isinstance(v, ast.Await) else None
        if isinstance(s, ast.Expr) and isinstance(x, ast.Call) and dotted(x.func) == "asyncio.sleep":
            if len(x.args) != 1 or x.keywords:
                no(x, "this asyncio.sleep (write asyncio.sleep(seconds))")
            self.used_sleep = True
            return [put(ast.Expr(put(ast.Call(put(ast.Attribute(ast.Name("time", ast.Load()), "sleep", ast.Load()), x), [self.value(x.args[0])], []), x)), s)]
        if isinstance(x, ast.Call) and dotted(x.func) == "asyncio.gather" and not any(isinstance(a, ast.Starred) for a in x.args):
            if isinstance(s, ast.Expr):
                return [put(ast.Expr(c), s) for c in self.gather(x)[0]]
            if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Tuple):
                into = s.targets[0].elts
                calls = self.gather(x)[0]
                if len(into) != len(calls) or not all(isinstance(t, ast.Name) for t in into):
                    no(s, "this unpacking of gather")
                temps = [self.fresh() for _ in calls]
                return [assign(t, c, s) for t, c in zip(temps, calls)] + [put(ast.Assign([t], name(k, s)), s) for t, k in zip(into, temps)]
        for field, old in ast.iter_fields(s):
            if isinstance(old, ast.expr):
                setattr(s, field, self.value(old))
            elif old and isinstance(old, list):
                if isinstance(old[0], ast.stmt):
                    setattr(s, field, self.block(old))
                elif isinstance(old[0], ast.expr):
                    setattr(s, field, [self.value(a) for a in old])
                else:
                    for part in old:
                        if isinstance(part, ast.excepthandler):
                            part.body = self.block(part.body)
        return [s]

    def block(self, body):
        out = []
        for s in body:
            if isinstance(s, (ast.AsyncFor, ast.AsyncWith)):
                no(s, "async for and async with")
            if isinstance(s, ast.AsyncFunctionDef):
                s = put(ast.FunctionDef(name=s.name, args=s.args, body=self.block(s.body), decorator_list=s.decorator_list, returns=s.returns, type_comment=None), s)
                out.append(s)
            elif isinstance(s, ast.ClassDef):
                if any(isinstance(n, (ast.AsyncFunctionDef, ast.Await)) for n in ast.walk(s)):
                    no(s, "async inside a class")
                out.append(s)
            else:
                out += self.statement(s)
        return out

    def run(self):
        if any(isinstance(n, ast.AsyncFunctionDef) and n not in self.tree.body for n in ast.walk(self.tree)):
            no(self.tree.body[0], "an async function inside another function or a class")
        self.tree.body = self.block(self.tree.body)
        if self.used_sleep and not any(isinstance(s, ast.Import) and any(a.name == "time" for a in s.names) for s in self.tree.body):
            self.tree.body.insert(0, put(ast.Import([ast.alias("time", None)]), self.tree.body[0]))


class Reduce:
    """total = reduce(lambda a, b: a + b, xs, 0) becomes the loop it stands for."""

    def __init__(self):
        self.i = 0

    def fresh(self, what):
        self.i += 1
        return f"ulf_reduce_{what}{self.i}"

    def is_reduce(self, e):
        return isinstance(e, ast.Call) and dotted(e.func) == "functools.reduce"

    def loop(self, e):
        if e.keywords or len(e.args) not in (2, 3):
            no(e, "this reduce (write reduce(function, values) or reduce(function, values, start))")
        fn, xs = e.args[0], e.args[1]
        total, item, before = self.fresh("total"), self.fresh("item"), []
        if len(e.args) == 3:
            start, each = e.args[2], xs
        else:
            if not isinstance(xs, ast.Name):
                no(e, "reduce without a start value on a calculation (put it in a variable first)")
            start = put(ast.Subscript(name(xs.id, e), ast.Constant(0), ast.Load()), e)
            at = self.fresh("at")
            each = put(ast.Call(ast.Name("range", ast.Load()), [ast.Constant(1), ast.Call(ast.Name("len", ast.Load()), [ast.Name(xs.id, ast.Load())], [])], []), e)
        if isinstance(fn, ast.Lambda):
            a = fn.args
            if len(a.args) != 2 or a.defaults or a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or \
                    any(isinstance(n, (ast.Lambda, ast.NamedExpr, ast.ListComp, ast.GeneratorExp, ast.DictComp, ast.SetComp)) for n in ast.walk(fn.body)):
                no(fn, "this lambda in reduce (it takes two values, and has no loop or lambda inside)")
            values = {a.args[0].arg: name(total, fn), a.args[1].arg: name(item, fn)}

            class Put(ast.NodeTransformer):
                def visit_Name(self, n):
                    return deepcopy(values.get(n.id, n))
            step = Put().visit(deepcopy(fn.body))
        elif isinstance(fn, ast.Name):
            step = put(ast.Call(name(fn.id, fn), [name(total, fn), name(item, fn)], []), fn)
        else:
            no(e, "this function in reduce (use a lambda or the name of a function)")
        before.append(assign(total, start, e))
        body = [assign(total, step, e)]
        if len(e.args) == 2:
            body.insert(0, assign(item, put(ast.Subscript(name(xs.id, e), ast.Name(at, ast.Load()), ast.Load()), e), e))
            before.append(put(ast.For(name(at, e, True), each, body, []), e))
        else:
            before.append(put(ast.For(name(item, e, True), each, body, []), e))
        return before, name(total, e)

    def statement(self, s):
        before = []
        v = getattr(s, "value", None)
        if isinstance(s, (ast.Assign, ast.AnnAssign, ast.Return, ast.AugAssign)) and v is not None and self.is_reduce(v):
            if not isinstance(s, ast.AugAssign) or isinstance(s.target, ast.Name):
                before, s.value = self.loop(v)
        elif isinstance(s, ast.Expr) and isinstance(v, ast.Call) and dotted(v.func) == "print" and len(v.args) == 1 and self.is_reduce(v.args[0]):
            before, v.args[0] = self.loop(v.args[0])
        for field in ("body", "orelse", "finalbody"):
            if getattr(s, field, None) and isinstance(getattr(s, field), list):
                setattr(s, field, self.block(getattr(s, field)))
        for h in getattr(s, "handlers", []):
            h.body = self.block(h.body)
        return before + [s]

    def block(self, body):
        return [x for s in body for x in self.statement(s)]

    def run(self, tree):
        tree.body = self.block(tree.body)
        for n in ast.walk(tree):
            if self.is_reduce(n):
                no(n, "reduce in the middle of a calculation (give it its own line: total = reduce(...))")


def no_caught(tree):
    """math.factorial and math.isqrt stop the program on a bad number, so it cannot be caught."""
    for t in ast.walk(tree):
        if isinstance(t, ast.Try):
            for n in (x for s in t.body for x in ast.walk(s)):
                if isinstance(n, ast.Call) and dotted(n.func) in ("math.factorial", "math.isqrt"):
                    no(n, dotted(n.func) + " inside try (a bad number stops the program here, it cannot be caught)")


def expand(tree):
    if not tree.body:
        return
    from_imports(tree)
    if any(isinstance(n, (ast.AsyncFunctionDef, ast.Await, ast.AsyncFor, ast.AsyncWith)) or
           isinstance(n, ast.Call) and dotted(n.func).startswith("asyncio.") for n in ast.walk(tree)):
        Asyncio(tree).run()
    if any(isinstance(n, ast.Call) and dotted(n.func) == "functools.reduce" for n in ast.walk(tree)):
        Reduce().run(tree)
    no_caught(tree)
    ast.fix_missing_locations(tree)
