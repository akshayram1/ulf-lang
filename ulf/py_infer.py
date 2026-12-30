"""Specialize missing annotations at direct calls. Lower checks every inferred type.

No union at a join. A conflicting assignment, an unresolved argument or a
missing return still goes through the normal diagnostics. Templates are local
to a Python section. Each specialization keeps the original rule lines.
"""
import ast
import re
from collections import Counter
from copy import deepcopy

from .tree import UlfError


def word(n):
    return n.id if isinstance(n, ast.Name) else ""


def text(n):
    return ast.unparse(n) if n else ""


def annotation(t, n):
    return ast.copy_location(ast.parse(t, mode="eval").body, n)


def inner(t):
    return t[5:-1] if t.startswith("list[") else "str" if t == "str" else ""


def one(types):
    unique = set(types)
    return unique.pop() if len(unique) == 1 else ""


def plain(f):
    a = f.args
    return not (f.decorator_list or a.defaults or a.kwonlyargs or a.posonlyargs or a.vararg or a.kwarg)


class Infer:
    def __init__(self, tree):
        self.tree = tree
        self.names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        self.functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        self.names.update(self.functions)
        self.names.update(self.classes)
        self.names_defined = set(self.functions) | set(self.classes)
        self.templates = {k: f for k, f in self.functions.items() if plain(f) and
                          any(p.annotation is None for p in f.args.args)}
        self.instances = {name: {} for name in self.templates}
        self.work = [f for k, f in self.functions.items() if k not in self.templates]
        self.top = [s for s in tree.body if not isinstance(s, (ast.FunctionDef, ast.ClassDef))]
        self.changed = False

    def specialize(self, c, types):
        f = self.templates[c.func.id]
        if c.keywords or len(types) != len(f.args.args):
            return ""
        key = tuple(text(p.annotation) or t for p, t in zip(f.args.args, types))
        if not all(key):
            return ""
        variants = self.instances[f.name]
        if key not in variants:
            if len(variants) >= 8:
                raise UlfError(f"'{f.name}' needs more than 8 native versions. Write one parameter type and convert the other calls explicitly.", c.lineno, "unsupported")
            made = deepcopy(f)
            if variants:
                made.name += "_version_" + str(len(variants) + 1)
                while made.name in self.names:
                    made.name += "_"
                self.names.add(made.name)
            for p, t in zip(made.args.args, key):
                if not p.annotation:
                    p.annotation = annotation(t, p)
            variants[key] = self.functions[made.name] = made
            self.work.append(made)
            self.changed = True
        made = variants[key]
        c.func.id = made.name
        return text(made.returns)

    def expr(self, x, env):
        see = lambda v: self.expr(v, env)
        if isinstance(x, ast.Constant):
            return "None" if x.value is None else type(x.value).__name__
        if isinstance(x, ast.Name):
            return env.get(x.id, "")
        if isinstance(x, (ast.Compare, ast.BoolOp)):
            return "bool"
        if isinstance(x, ast.UnaryOp):
            return "bool" if isinstance(x.op, ast.Not) else see(x.operand)
        if isinstance(x, ast.JoinedStr):
            return "str"
        if isinstance(x, ast.ListComp) and len(x.generators) == 1:
            g = x.generators[0]
            var = word(g.target)
            elem = "int" if isinstance(g.iter, ast.Call) and word(g.iter.func) == "range" else inner(see(g.iter))
            ty = self.expr(x.elt, dict(env, **{var: elem})) if var else ""
            return f"list[{ty}]" if ty else ""
        if isinstance(x, ast.Tuple):
            ts = list(map(see,x.elts))
            return "tuple[" + ", ".join(ts) + "]" if ts and all(ts) else ""
        if isinstance(x, ast.List):
            ty = one(map(see, x.elts))
            return f"list[{ty}]" if ty else ""
        if isinstance(x, ast.Dict):
            k, v = one(map(see, x.keys)), one(map(see, x.values))
            return f"dict[{k}, {v}]" if k and v else ""
        if isinstance(x, ast.Subscript):
            t = see(x.value)
            if isinstance(x.slice, ast.Slice):
                return t
            return t.split(",", 1)[1][:-1].strip() if t.startswith("dict[") and "," in t else inner(t)
        if isinstance(x, ast.IfExp):
            return one([see(x.body), see(x.orelse)])
        if isinstance(x, ast.BinOp):
            a, b = see(x.left), see(x.right)
            if a in ("int", "float") and b in ("int", "float"):
                return "float" if "float" in (a,b) or isinstance(x.op, ast.Div) else "int"
            if isinstance(x.op, ast.Mult) and "int" in (a,b):
                return b if a == "int" else a
            return a if a == b else ""
        if isinstance(x, ast.Attribute):
            cls = self.classes.get(see(x.value))
            if cls:
                return next((text(s.annotation) for s in cls.body if isinstance(s, ast.AnnAssign) and word(s.target)==x.attr), "")
        if isinstance(x, ast.Call):
            key = word(x.func)
            if key in self.templates:
                return self.specialize(x, list(map(see, x.args)))
            if key in self.functions:
                return text(self.functions[key].returns)
            if key in self.classes or key in ("str", "int", "float", "bool"):
                return key
            if key in ("len", "ord"):
                return "int"
            if key in ("min", "max", "abs") and x.args:
                return one(map(see, x.args))
            if key in ("sorted", "list", "set") and x.args:
                source = see(x.args[0])
                elem = source[4:-1] if source.startswith("set[") else inner(source)
                kind = "set" if key == "set" else "list"
                return f"{kind}[{elem}]" if elem else ""
            if isinstance(x.func, ast.Attribute):
                ty, attr = see(x.func.value), x.func.attr
                if ty == "str":
                    if attr in ("strip", "upper", "lower", "replace", "join"):
                        return "str"
                    if attr == "split":
                        return "list[str]"
                    if attr in ("startswith", "endswith", "isdigit"):
                        return "bool"
                if attr == "pop":
                    return inner(ty)
                if ty in self.classes:
                    return next((text(f.returns) for f in self.classes[ty].body if isinstance(f, ast.FunctionDef) and f.name == attr), "")
        return ""

    def scan(self, body, env):
        for s in body:
            if isinstance(s, (ast.ClassDef, ast.FunctionDef)):
                continue
            for field in ast.iter_child_nodes(s):
                if isinstance(field, ast.expr):
                    for n in ast.walk(field):
                        if isinstance(n, ast.Call) and word(n.func) in self.templates:
                            self.expr(n, env)
            if isinstance(s, ast.Assign):
                for target in s.targets:
                    if word(target):
                        env[target.id] = self.expr(s.value, env)
            if isinstance(s, ast.AnnAssign) and word(s.target):
                env[s.target.id] = text(s.annotation)
            if isinstance(s, ast.For) and word(s.target):
                env[s.target.id] = "int" if isinstance(s.iter, ast.Call) and word(s.iter.func) == "range" else inner(self.expr(s.iter, env))
            if isinstance(s, ast.Return):
                yield self.expr(s.value, env) if s.value else "None"
            for field in ("body", "orelse", "finalbody", "handlers"):
                yield from self.scan(getattr(s, field, ()), env)

    def from_body(self, f):
        """Only requirements that impose one type on a parameter.
        For example a bare addition cannot decide between int, float and str.
        """
        facts = {p.arg: set() for p in f.args.args if not p.annotation}
        def need(n, t):
            if word(n) in facts and t:
                facts[n.id].add(t)
        for n in ast.walk(f):
            if isinstance(n, ast.Call):
                key = word(n.func)
                if key == "range" and key not in self.names_defined:
                    for a in n.args:
                        need(a, "int")
                if key in self.functions and key not in self.templates:
                    for p, a in zip(self.functions[key].args.args, n.args):
                        need(a, text(p.annotation))
                if isinstance(n.func, ast.Attribute) and n.func.attr in ("upper", "lower", "strip", "startswith", "endswith"):
                    if not any(any(getattr(m, "name", "") == n.func.attr for m in c.body) for c in self.classes.values()):
                        need(n.func.value, "str")
            if isinstance(n, ast.Return):
                need(n.value, text(f.returns))
            if isinstance(n, ast.AnnAssign):
                need(n.value, text(n.annotation))
        return {k: one(v) for k, v in facts.items()}

    def run(self):
        # Newly resolved results can supply an argument to another call.
        while True:
            self.changed = False
            list(self.scan(self.top, {}))
            for f in self.work:
                env = {p.arg: text(p.annotation) for p in f.args.args}
                result = one(self.scan(f.body, env))
                if result and not f.returns and plain(f):
                    f.returns = annotation(result, f)
                    self.changed = True
            if not self.changed:
                break
        unused = [f for k,f in self.templates.items() if not self.instances[k]]
        for f in unused:
            facts = self.from_body(f)
            if all(facts.values()):
                for p in f.args.args:
                    if p.arg in facts:
                        p.annotation = annotation(facts[p.arg], p)
                self.work.append(f)
                del self.templates[f.name]
        if len(unused) > sum(not self.instances[k] for k in self.templates):
            return self.run()
        out = []
        for s in self.tree.body:
            if isinstance(s, ast.FunctionDef) and s.name in self.templates and self.instances[s.name]:
                out.extend(self.instances[s.name].values())
            else:
                out.append(s)
        self.tree.body = out


def aliases(tree, contracts):
    """Unify one stable binding with its owner, never two independent slots."""
    classes = {s.name for s in tree.body if isinstance(s, ast.ClassDef)}
    class Rename(ast.NodeTransformer):
        def visit_Name(self, n):
            if isinstance(n.ctx, ast.Load) and n.id in names:
                n.id = names[n.id]
            return n
        def visit_FunctionDef(self, n): return n
        def visit_ClassDef(self, n): return n

    for f in [tree] + [n for n in tree.body if isinstance(n, ast.FunctionDef)]:
        if not any(isinstance(s, ast.Assign) and word(s.value) for s in f.body):
            continue
        nodes = [n for s in f.body if not isinstance(s, (ast.ClassDef, ast.FunctionDef)) for n in ast.walk(s)]
        if any(isinstance(n, (ast.comprehension, ast.NamedExpr, ast.Global, ast.Nonlocal, ast.ExceptHandler)) for n in nodes):
            continue
        counts = Counter(n.id for n in nodes if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load))
        owners, names, out = set(), {}, []
        def mutable(t):
            return t in classes or t.startswith(("list[", "dict["))
        if f is not tree:
            counts.update(p.arg for p in f.args.args)
            owners.update(p.arg for p in f.args.args if mutable(text(p.annotation)))
        for s in f.body:
            Rename().visit(s)
            if isinstance(s, ast.AnnAssign) and mutable(text(s.annotation)):
                owners.add(word(s.target))
            if isinstance(s, ast.Assign) and len(s.targets)==1 and word(s.targets[0]):
                v, k = s.value, s.targets[0].id
                if isinstance(v, (ast.List, ast.Dict)) or isinstance(v, ast.Call) and word(v.func) in classes:
                    owners.add(k)
                if (word(v) in owners and counts[k] == counts[word(v)] == 1 and k != word(v)
                        and not any(isinstance(n, ast.Name) and n.id == k and n.lineno <= s.lineno and isinstance(n.ctx, ast.Load) for n in nodes)
                        and not any(re.search(r"\b" + re.escape(k) + r"\b", expr) for rs in contracts.at.values() for _,expr,_ in rs)):
                    names[k] = word(v)
                    continue
            out.append(s)
        f.body = out


def expand(tree, contracts):
    fs = [f for f in tree.body if isinstance(f, ast.FunctionDef)]
    if len({f.name for f in fs}) == len(fs) and any(plain(f) and
           (any(not a.annotation for a in f.args.args) or not f.returns and
            any(isinstance(n, ast.Return) and n.value for n in ast.walk(f))) for f in fs):
        Infer(tree).run()
    aliases(tree, contracts)
