"""Resolve statically known Python callables before typing and proving the resulting first-order code."""
import ast
from copy import deepcopy

from .tree import UlfError


def refuse(node, text):
    raise UlfError("Python feature not supported yet: " + text, node.lineno, "unsupported")


def name(node):
    return node.id if isinstance(node, ast.Name) else None


def simple(f):
    a = f.args
    if len(set(p.arg for p in a.args)) != len(a.args):
        raise UlfError("a repeated parameter name", f.lineno, "syntax")
    if a.posonlyargs or a.defaults or a.vararg or a.kwarg or a.kwonlyargs:
        refuse(f, "defaults, keyword-only or variable parameters on a static callback")
    return a.args


def var(key, node):
    return ast.copy_location(ast.Name(key, ast.Load()), node)


def writes(body):
    return {n.id for s in body for n in ast.walk(s) if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)}


def references(body):
    return {n.id for s in body for n in ast.walk(s) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def as_function(key, expr):
    f = ast.FunctionDef(name=key, args=expr.args, body=[ast.copy_location(ast.Return(expr.body), expr)],
                        decorator_list=[], returns=None, type_comment=None)
    return ast.copy_location(f, expr)


def binding(key, value, annotation, node):
    target = ast.copy_location(ast.Name(key, ast.Store()), node)
    s = ast.AnnAssign(target, deepcopy(annotation), value, 1) if annotation else ast.Assign([target], value)
    return ast.copy_location(s, node)


def static_wrapper(f):
    """A decorator or factory whose only work is making a function and returning it."""
    if len(f.body) == 2:
        inner, out = f.body
        if isinstance(inner, ast.FunctionDef) and isinstance(out, ast.Return) and name(out.value) == inner.name:
            return inner
    if len(f.body) == 1 and isinstance(f.body[0], ast.Return) and isinstance(f.body[0].value, ast.Lambda):
        return as_function("", f.body[0].value)


class Expand(ast.NodeTransformer):
    def __init__(self, tree, contracts):
        self.used = {s for x in ast.walk(tree) for s in [name(x), getattr(x, "name", ""), getattr(x, "arg", "")]}
        self.rules = getattr(contracts, 'at', {})
        self.start = tree.body[0].lineno
        self.i, self.helpers = 0, []
        self.defs = {}
        for s in tree.body:
            if isinstance(s, ast.FunctionDef):
                if s.name in self.defs:
                    refuse(s, "redefining a function used by a callback")
                self.defs[s.name] = s
        self.globals = writes([s for s in tree.body if not isinstance(s, (ast.FunctionDef, ast.ClassDef))])
        self.globals.update(a.asname or a.name.split(".")[0] for s in tree.body if isinstance(s, (ast.Import, ast.ImportFrom)) for a in s.names)
        self.locals, self.aliases, self.annotations = self.globals, {}, {}
        self.templates, self.generators, self.factories, self.seen = {}, {}, {}, set()
        self.outer = None

    def fresh(self):
        while True:
            self.i += 1
            key = f"ulf_fn_{self.start}_{self.i}"
            if key not in self.used:
                self.used.add(key)
                return key

    def guard(self, node):
        if node.id in self.locals or node.id in self.globals or (not self.outer and node.lineno <= self.defs[node.id].lineno):
            refuse(node, "a callback that is shadowed or used before its definition")

    def block(self, body):
        result = []
        for s in body:
            x = self.visit(s)
            if isinstance(x, list):
                result.extend(x)
            elif x:
                result.append(x)
        return result

    def decorate(self, tree):
        removed = set()
        for f in tree.body:
            if not isinstance(f, ast.FunctionDef) or not f.decorator_list:
                continue
            deco = f.decorator_list[0]
            template = self.defs.get(name(deco))
            if len(f.decorator_list) != 1 or not template or template.decorator_list or not static_wrapper(template):
                continue  # leave other decorators to the ordinary front end
            self.guard(deco)
            if len(simple(template)) != 1:
                refuse(template, "expected one wrapped function")
            inner = deepcopy(static_wrapper(template))
            param = template.args.args[0].arg
            if param in writes(inner.body) or param in {p.arg for p in simple(inner)} or inner.decorator_list:
                refuse(inner, "a wrapper rebinding its callback")
            if len(simple(f)) != len(inner.args.args):
                refuse(inner, "a wrapper that changes the parameter count")
            if inner.name in references(inner.body) or inner.name == param:
                refuse(inner, "a recursive decorator wrapper")
            if self.rules.get(f.lineno):
                refuse(f, "put a decorated function's rules above the decorator")
            original = deepcopy(f)
            original.name, original.decorator_list = self.fresh(), []
            self.helpers.append(original)
            self.rewrite(inner, param, original.name, [])
            # Contracts above @wrap describe the public result. The raw body lives at its own line.
            f.decorator_list, f.body, f.lineno = [], inner.body, deco.lineno
            for target, source in zip(inner.args.args, f.args.args):
                target.annotation = target.annotation or source.annotation
            f.args, f.returns = inner.args, inner.returns or f.returns
            removed.add(template.name)
        return removed

    def rewrite(self, f, param, target, extras):
        if target in writes(f.body) or target in {p.arg for p in f.args.args}:
            refuse(f, "the callback name is shadowed inside the function")
        for n in ast.walk(f):
            if isinstance(n, (ast.Lambda, ast.comprehension)) or n is not f and isinstance(n, ast.FunctionDef):
                refuse(n, "nested scopes in a wrapper or higher-order function")
            if isinstance(n, ast.Call) and name(n.func) == param:
                n.func.id = target
                n.args.extend(var(p, n) for p in extras)
        if param in references(f.body) or param in writes(f.body):
            refuse(f, "a function parameter can only be called directly")

    def run(self, tree):
        removed = self.decorate(tree)
        for f in self.defs.values():
            if f.name in removed or f.decorator_list:
                continue
            if static_wrapper(f):
                self.factories[f.name] = f
                continue
            if any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(f)):
                self.generators[f.name] = f
                continue
            called = {name(n.func) for n in ast.walk(f) if isinstance(n, ast.Call)}
            for i, p in enumerate(f.args.args):
                t = p.annotation.value if isinstance(p.annotation, ast.Subscript) else p.annotation
                if p.arg in called and (not t or name(t) == "Callable" or getattr(t, "attr", "") == "Callable"):
                    if f.name in self.templates:
                        refuse(f, "more than one callback parameter")
                    self.templates[f.name] = i
        removed.update(self.generators)
        removed.update(self.templates)
        removed.update(self.factories)
        tree.body = self.scope([s for s in tree.body if not isinstance(s, ast.FunctionDef) or s.name not in removed])
        for key in [*self.templates, *self.factories, *self.generators]:
            if key not in self.seen:
                refuse(self.defs[key], "no statically known use of " + key)
        tree.body += self.helpers
        # A removed declaration must never leave an accidental call to a same-named builtin.
        for n in ast.walk(tree):
            if isinstance(n, ast.Name) and n.id in removed:
                refuse(n, "a dynamic use of " + n.id)
        ast.fix_missing_locations(tree)

    def visit_For(self, loop):
        call = loop.iter
        if isinstance(call, ast.GeneratorExp):
            if len(call.generators) != 1 or loop.orelse or not name(loop.target) or self.rules.get(loop.lineno):
                refuse(loop, "a generator expression needs a plain consumer loop")
            g = call.generators[0]
            if g.is_async or not name(g.target) or any(isinstance(n, (ast.Lambda, ast.NamedExpr, ast.comprehension))
                                                     for expr in [call.elt, *g.ifs] for n in ast.walk(expr)):
                refuse(loop, "use one simple loop in a generator expression")
            hidden = self.fresh()
            rename = {g.target.id: var(hidden, loop)}
            value = self.visit(replace_names(call.elt, rename))
            body = [binding(loop.target.id, value, None, call)] + self.block(loop.body)
            for cond in reversed(g.ifs):
                body = [ast.copy_location(ast.If(self.visit(replace_names(cond, rename)), body, []), cond)]
            loop.target, loop.iter, loop.body = g.target, self.visit(g.iter), body
            loop.target.id = hidden
            return loop
        f = self.generators.get(name(call.func)) if isinstance(call, ast.Call) else None
        if not f:
            return self.generic_visit(loop)
        self.guard(call.func)
        self.seen.add(f.name)
        if self.rules.get(loop.lineno) or any(f.lineno <= line <= f.end_lineno for line in self.rules):
            refuse(loop, 'rules on a generator or its consumer loop')
        params = simple(f)
        if call.keywords or len(call.args) != len(params) or any(isinstance(x, ast.Starred) for x in call.args):
            refuse(call, "use one positional argument for each generator parameter")
        if loop.orelse or not isinstance(loop.target, ast.Name):
            refuse(loop, "use a single loop variable and no else when iterating a generator")
        if len(f.body) != 1 or not isinstance(f.body[0], ast.For):
            refuse(f, "a generator needs one for loop with a single yield")
        source = deepcopy(f.body[0])
        if source.orelse or not isinstance(source.target, ast.Name) or len(source.body) != 1:
            refuse(source, "a generator needs one for loop with a single yield")
        y = source.body[0]
        test = None
        if isinstance(y, ast.If) and len(y.body) == 1 and not y.orelse:
            test, y = y.test, y.body[0]
        if not isinstance(y, ast.Expr) or not isinstance(y.value, ast.Yield) or y.value.value is None:
            refuse(y, "expected yield in the generator loop")
        values, setup = {}, []
        for param, arg in zip(params, call.args):
            key = values[param.arg] = self.fresh()
            setup.append(binding(key, self.visit(arg), param.annotation, call))
        if source.target.id in values:
            refuse(source.target, "a generator loop reusing an argument as the loop variable")
        values[source.target.id] = self.fresh()
        for n in ast.walk(source):
            if isinstance(n, ast.Name):
                if n.id in values:
                    n.id = values[n.id]
                elif n.id not in ("range", "len", "abs", "min", "max") or n.id in self.locals:
                    refuse(n, "a generator using a name from outside its loop")
            elif isinstance(n, (ast.comprehension, ast.Lambda, ast.NamedExpr)):
                refuse(n, "nested scopes in a generator")
        annotation = None
        if f.returns:
            t = f.returns
            if not isinstance(t, ast.Subscript) or name(t.value) not in ("Iterator", "Iterable"):
                refuse(t, "use Iterator[T] for a generator result")
            annotation = t.slice
        body = [binding(loop.target.id, y.value.value, annotation, y)] + self.block(loop.body)
        source.body = [ast.copy_location(ast.If(test, body, []), test)] if test else body
        # Preserve the consumer's loop invariant, never interpret it as a precondition of a helper.
        return setup + [ast.copy_location(source, loop)]

    def visit_FunctionDef(self, f):
        if self.outer:
            refuse(f, "a nested function must be defined outside branches and loops")
        state = self.outer, self.locals, self.aliases, self.annotations
        self.outer = f
        self.locals = writes(f.body) | {p.arg for p in f.args.args}
        self.annotations = {p.arg: p.annotation for p in f.args.args}
        self.annotations.update({name(s.target): s.annotation for s in f.body if isinstance(s, ast.AnnAssign)})
        self.aliases = {}
        self.locals.update(s.name for s in f.body if isinstance(s, ast.FunctionDef))
        f.body = self.scope(f.body)
        self.outer, self.locals, self.aliases, self.annotations = state
        return f

    def visit_ClassDef(self, node):
        return node

    def scope(self, body):
        out = []
        for s in body:
            lam = isinstance(s, ast.Assign) and len(s.targets) == 1 and name(s.targets[0]) and isinstance(s.value, ast.Lambda)
            factory = (self.factories.get(name(s.value.func)) if isinstance(s, ast.Assign) and len(s.targets) == 1
                       and name(s.targets[0]) and isinstance(s.value, ast.Call) else None)
            if factory or lam or self.outer and isinstance(s, ast.FunctionDef):
                key = name(s.targets[0]) if lam or factory else s.name
                if key in self.aliases or key in references(out) or key in self.annotations or key in writes(out):
                    refuse(s, "a callback that is rebound or used before its definition")
                if not self.outer and key in self.defs:
                    refuse(s, "a callback that shadows a function")
                self.aliases[key] = self.factory(factory, s.value, out) if factory else s.value if lam else s
                self.locals.add(key)
                continue
            out.extend(self.block([s]))
        if self.aliases.keys() & (references(out) | writes(out)):
            refuse(next(iter(self.aliases.values())), "a closure that is reassigned or used as a value")
        for alias in self.aliases.values():
            if not getattr(alias, "_used", False):
                refuse(alias, "a closure without a statically known call")
        return out

    def factory(self, f, call, out):
        """Save factory arguments once. Only the returned body's code runs at each use."""
        self.guard(call.func)
        self.seen.add(f.name)
        if call.keywords or len(call.args) != len(simple(f)) or any(isinstance(x, ast.Starred) for x in call.args):
            refuse(call, "use positional arguments for a closure factory")
        if f.returns or any(f.lineno <= ln <= f.end_lineno for ln in self.rules):
            refuse(f, "rules or a result annotation on a closure factory")
        inner = deepcopy(static_wrapper(f))
        if inner.decorator_list or any(isinstance(n, (ast.Lambda, ast.Nonlocal, ast.Global, ast.comprehension)) or
                                       n is not inner and isinstance(n, ast.FunctionDef) for n in ast.walk(inner)):
            refuse(inner, "only a simple closure can leave its factory")
        local = {p.arg for p in simple(inner)} | writes(inner.body)
        params = {p.arg for p in f.args.args}
        if (references(inner.body) - params - local) & (self.locals | {inner.name}):
            refuse(inner, "a closure factory referring to a caller variable or itself")
        saved = {}
        for param, arg in zip(f.args.args, call.args):
            if param.arg in local or name(param.annotation) not in ("int", "str", "float", "bool"):
                refuse(f, "use distinct scalar parameters with types in a closure factory")
            key = self.fresh()
            out.append(binding(key, self.visit(arg), param.annotation, call))
            self.locals.add(key)
            self.annotations[key] = param.annotation
            saved[param.arg] = var(key, call)
        return replace_names(inner, saved)

    def lift(self, expr):
        """Turn a local function into a top-level function with explicit captured parameters."""
        if name(expr) in self.defs:
            self.guard(expr)
            return expr.id, []
        local = self.aliases.get(name(expr), expr)
        if not isinstance(local, (ast.FunctionDef, ast.Lambda)):
            refuse(expr, "a callback that is not known at compile time")
        if isinstance(local, ast.Lambda) and self.rules.get(local.lineno):
            refuse(local, "a rule on a lambda")
        local._used = True
        if hasattr(local, "_lifted"):
            return local._lifted
        key = self.fresh()
        f = as_function(key, deepcopy(local)) if isinstance(local, ast.Lambda) else deepcopy(local)
        f.name = key
        if f.decorator_list or any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Lambda, ast.comprehension)) for n in ast.walk(f)):
            refuse(f, "a decorated, stateful or nested callback")
        ps = simple(f)
        free = references(f.body) - {p.arg for p in ps} - writes(f.body)
        if free & self.aliases.keys():
            refuse(f, "a callback that calls another local callback or itself")
        captures = sorted(self.locals & free)
        for cap in captures:
            ty = self.annotations.get(cap)
            if ty and name(ty) not in ("int", "float", "str", "bool"):
                refuse(f, "a closure capturing a mutable value")
            ps.append(ast.copy_location(ast.arg(cap, deepcopy(ty)), f))
        self.helpers.append(f)
        local._lifted = key, captures
        return local._lifted

    def specialize(self, call, f, i):
        self.guard(call.func)
        self.seen.add(f.name)
        if call.keywords or len(call.args) != len(simple(f)) or any(isinstance(a, ast.Starred) for a in call.args):
            refuse(call, "use plain positional arguments for a function taking a callback")
        copy = deepcopy(f)
        copy.name = self.fresh()
        p = copy.args.args.pop(i)
        target, captures = self.lift(call.args.pop(i))
        if isinstance(p.annotation, ast.Subscript):
            parts = p.annotation.slice
            if not isinstance(parts, ast.Tuple) or len(parts.elts) != 2 or not isinstance(parts.elts[0], ast.List):
                refuse(p, "use Callable[[...], T] for the callback type")
            signature, ret = parts.elts
            actual = self.defs.get(target) or next(h for h in self.helpers if h.name == target)
            if len(signature.elts) != len(simple(actual)) - len(captures):
                refuse(p, "the callback takes a different number of arguments")
            for arg, ty in zip(actual.args.args, signature.elts):
                if arg.annotation and ast.dump(arg.annotation) != ast.dump(ty):
                    raise UlfError("wrong parameter type for this callback", call.lineno)
                arg.annotation = arg.annotation or ty
            if actual.returns and ast.dump(actual.returns) != ast.dump(ret):
                raise UlfError("wrong return type for this callback", call.lineno)
            actual.returns = actual.returns or ret
        extras = []
        for cap in captures:
            extras.append(self.fresh())
            copy.args.args.append(ast.copy_location(ast.arg(extras[-1], deepcopy(self.annotations.get(cap))), call))
            call.args.append(var(cap, call))
        self.rewrite(copy, p.arg, target, extras)
        self.helpers.append(copy)
        call.func.id = copy.name

    def visit_Call(self, call):
        key = name(call.func)
        if key == "list" and len(call.args) == 1 and not call.keywords and isinstance(call.args[0], ast.Call):
            inner = call.args[0]
            if name(inner.func) == "map" and len(inner.args) == 2 and not inner.keywords and isinstance(inner.args[0], ast.Lambda):
                fn, xs = inner.args
                if {"list", "map"} & (self.locals | self.globals | self.defs.keys()) or len(simple(fn)) != 1:
                    refuse(call, "use the built-in map with one argument")
                if any(isinstance(n, (ast.Lambda, ast.NamedExpr, ast.comprehension)) for n in ast.walk(fn.body)):
                    refuse(fn, "nested scopes in map")
                key = self.fresh()
                target = ast.copy_location(ast.Name(key, ast.Store()), fn)
                gen = ast.comprehension(target, self.visit(xs), [], 0)
                value = replace_names(fn.body, {fn.args.args[0].arg: var(key, fn)})
                return ast.copy_location(ast.ListComp(self.visit(value), [gen]), call)
        if key in self.templates:
            self.specialize(call, self.defs[key], self.templates[key])
        elif key in self.aliases or isinstance(call.func, ast.Lambda):
            local = self.aliases.get(key, call.func)
            if call.keywords or len(call.args) != len(simple(local)):
                refuse(call, "use plain positional arguments for this callback")
            local._used = True
            plain = {p.arg for p in self.outer.args.args} if self.outer else set()
            if isinstance(local, ast.Lambda) and all(name(x) in plain or isinstance(x, ast.Constant) for x in call.args):
                # A direct call with plain arguments needs no extra function or type inference.
                values = {p.arg: v for p, v in zip(local.args.args, call.args)}
                if not any(isinstance(n, (ast.comprehension, ast.Lambda, ast.NamedExpr)) for n in ast.walk(local.body)):
                    return replace_names(deepcopy(local.body), values)
            target, captures = self.lift(call.func)
            call.func = var(target, call)
            call.args.extend(var(c, call) for c in captures)
        return self.generic_visit(call)


def replace_names(expr, values):
    class Replace(ast.NodeTransformer):
        def visit_Name(self, n):
            return deepcopy(values.get(n.id, n))
    return Replace().visit(expr)


def expand(tree, contracts):
    """Expand only the statically known cases, leaving ordinary sections alone."""
    if any(isinstance(n, (ast.Lambda, ast.Yield, ast.YieldFrom, ast.GeneratorExp)) or
           isinstance(n, ast.FunctionDef) and (n.decorator_list or n not in tree.body or
               any(isinstance(c, ast.Call) and name(c.func) in {p.arg for p in n.args.args} for c in ast.walk(n)))
           for n in ast.walk(tree)):
        Expand(tree, contracts).run(tree)
