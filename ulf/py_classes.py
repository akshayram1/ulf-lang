"""Lower simple Python classes and literal patterns to the existing checked language.

There is no second implementation in the emitter. The verifier sees the same
field initializers, methods, branches and try/finally as the native program.
"""
import ast
from copy import deepcopy

from .tree import UlfError


def refuse(node, why):
    raise UlfError("Python feature not supported yet: " + why, node.lineno, "unsupported")


def name(n):
    return n.id if isinstance(n, ast.Name) else None


def plain_args(f, count=None):
    a = f.args
    if (not a.args or a.args[0].arg != "self" or count and len(a.args) != count
            or a.posonlyargs or a.vararg or a.kwonlyargs or a.kwarg or a.defaults):
        refuse(f, f"this signature for '{f.name}' (use self and plain positional parameters)")
    if len({p.arg for p in a.args}) != len(a.args):
        refuse(f, "duplicate parameters")
    return a.args


def initializer(init, base):
    """The parameters become the fields in the same order. No code gets reordered."""
    args = plain_args(init)[1:]
    if init.decorator_list or any(a.annotation is None for a in args):
        refuse(init, "__init__ needs typed parameters and no decorators")
    body = list(init.body)
    fields = []
    if base is not None:
        call = body.pop(0)
        v = call.value if isinstance(call, ast.Expr) else None
        if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "__init__"
                and isinstance(v.func.value, ast.Call) and name(v.func.value.func) == "super"
                and not (v.func.value.args or v.func.value.keywords or v.keywords)
                and [name(x) for x in v.args] == [p.arg for p in args[:len(base)]]
                and len(v.args) == len(base)):
            refuse(call, "a subclass initializer must first forward the base parameters to super().__init__ in order")
        for param, field in zip(args, base):
            if ast.dump(param.annotation) != ast.dump(field.annotation):
                refuse(param, "changing the type of an inherited field")
        fields = deepcopy(base)
        args = args[len(fields):]
    if not args and len(body) == 1 and isinstance(body[0], ast.Pass):
        body = []
    if len(args) != len(body):
        refuse(init, "__init__ must assign each parameter once to a field in order")
    for p, stmt in zip(args, body):
        t = stmt.targets[0] if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 else None
        if not (isinstance(t, ast.Attribute) and name(t.value) == "self" and name(stmt.value) == p.arg):
            refuse(stmt, "__init__ supports direct assignments such as self.x = x, in parameter order")
        fields.append(ast.copy_location(ast.AnnAssign(ast.Name(t.attr, ast.Store()), p.annotation, None, 1), stmt))
    return fields, [a.arg for a in init.args.args[1:]]


def patterns_39(src, error):
    """Python 3.9 can parse the expressions, indentation and suites itself.
    Mark single-line headers as if-statements. Validate their nesting before
    lowering, and never touch a string, comment or continuation line.
    """
    import io
    import tokenize

    lines, heads, row = src.split("\n"), {}, []
    try:
        for t in tokenize.generate_tokens(io.StringIO(src).readline):
            if t.type in (tokenize.INDENT, tokenize.DEDENT, tokenize.NL, tokenize.COMMENT):
                continue
            if t.type != tokenize.NEWLINE:
                row.append(t)
                continue
            tokens, row = row, []
            if not tokens or tokens[0].string not in ("match", "case"):
                continue
            word = tokens[0]
            i, start = word.start
            colon = next((tok for tok in tokens if tok.string == ":"), None)
            if not colon or i != t.start[0] or len(tokens) < 3 or tokens[1].string in ("=", ":"):
                continue
            text = lines[i - 1]
            if text[:start].strip() or not text[word.end[1]].isspace():
                continue
            pos = colon.start[1]
            guard = next((tok for tok in tokens if tok.string == "if" and tok.start[1] < pos), None) if word.string == "case" else None
            if guard:
                text = text[:word.end[1]] + " (" + text[word.end[1]:guard.start[1]] + "," + text[guard.end[1]:pos] + ")" + text[pos:]
            lines[i - 1] = text[:start] + "if" + text[word.end[1]:]
            heads[i] = "guard" if guard else word.string
    except (tokenize.TokenError, SyntaxError):
        raise error
    if "match" not in heads.values():
        raise error
    tree = ast.parse("\n".join(lines))
    for n in ast.walk(tree):
        if isinstance(n, ast.If) and n.lineno in heads:
            n.pattern_header = heads.pop(n.lineno)
    if heads:
        raise error
    return tree


def literal(pattern, subject):
    kind = type(pattern).__name__
    if kind == "MatchAs" and pattern.name is None and pattern.pattern is None or name(pattern) == "_":
        return None  # wildcard
    if kind == "MatchOr" or isinstance(pattern, ast.BinOp) and isinstance(pattern.op, ast.BitOr):
        parts = pattern.patterns if kind == "MatchOr" else [pattern.left, pattern.right]
        tests = [literal(p, subject) for p in parts]
        if any(t is None for t in tests):
            refuse(pattern, "a wildcard in an alternative (use case _ last)")
        return ast.copy_location(ast.BoolOp(ast.Or(), tests), pattern)
    v = pattern.value if kind == "MatchValue" else pattern
    if kind == "MatchSingleton":
        v = ast.copy_location(ast.Constant(pattern.value), pattern)
    if not (isinstance(v, ast.Constant) and (v.value is None or type(v.value) in (str, int, bool, float)) or
            isinstance(v, ast.UnaryOp) and isinstance(v.op, ast.USub)
            and isinstance(v.operand, ast.Constant) and type(v.operand.value) in (int, float)):
        refuse(pattern, "this match pattern (use literal values, | alternatives or _)")
    op = ast.Is() if isinstance(v, ast.Constant) and v.value is None else ast.Eq()
    return ast.copy_location(ast.Compare(ast.Name(subject, ast.Load()), [op], [v]), pattern)


class Expand(ast.NodeTransformer):
    def __init__(self, tree):
        self.taken = {getattr(n, k) for n in ast.walk(tree) for k in ("id", "arg", "name", "attr") if hasattr(n, k)}
        self.managers, self.classes = {}, {}
        self.bases = {name(b) for c in tree.body if isinstance(c, ast.ClassDef) for b in c.bases}
        self.writes = []
        self.shadowed = {s.name for s in tree.body if isinstance(s, (ast.ClassDef, ast.FunctionDef))}
        self.shadowed.update(name(n) for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))
        self.shadowed.update(a.asname or a.name for a in ast.walk(tree) if isinstance(a, ast.alias))
        self.properties, self.scope = {}, {}

    def fresh(self, word):
        candidate = "ulf_" + word
        while candidate in self.taken:
            candidate += "_"
        self.taken.add(candidate)
        return candidate

    def prepare(self, c):
        dataclass = len(c.decorator_list) == 1 and name(c.decorator_list[0]) == "dataclass"
        base = self.classes.get(name(c.bases[0])) if len(c.bases) == 1 else None
        if c.keywords or c.bases and not base or c.decorator_list and not dataclass:
            return  # existing checks for exceptions, TypedDict, decorators and other bases
        methods = {f.name: f for f in c.body if isinstance(f, ast.FunctionDef)}
        if not base and c.name not in self.bases and not ({"__init__", "__enter__", "__exit__"} & methods.keys()) and not any(
                name(d) == "property" for f in methods.values() for d in f.decorator_list):
            return
        if len(methods) != sum(isinstance(f, ast.FunctionDef) for f in c.body):
            refuse(c, "a method defined twice or a property setter")
        if any(not isinstance(s, (ast.FunctionDef, ast.Pass)) and not (
                dataclass and isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name))
                and not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)) for s in c.body):
            refuse(c, "class attributes or executable class code")
        if base and getattr(base, "identity", False) == dataclass:
            refuse(c, "mixing dataclass and ordinary base classes")
        c.identity = not dataclass
        inherited = [s for s in base.body if isinstance(s, ast.AnnAssign)] if base else []
        init = methods.pop("__init__", None)
        if dataclass:
            if init:
                refuse(init, "overriding a dataclass initializer")
            fields = deepcopy(inherited) + [s for s in c.body if isinstance(s, ast.AnnAssign)]
        else:
            c.decorator_list = [ast.copy_location(ast.Name("dataclass", ast.Load()), c)]
            if init:
                if base and ("super" in self.shadowed or any(p.arg == "super" for p in init.args.args)):
                    refuse(init, "a shadowed super")
                fields, c.parameters = initializer(init, inherited[:len(base.parameters)] if base else None)
            elif base:
                fields, c.parameters = deepcopy(inherited), base.parameters
            else:
                fields, c.parameters = [], []
            if not fields:
                # Blood records cannot be empty. This field is never a constructor parameter.
                fields = [ast.copy_location(ast.AnnAssign(ast.Name(self.fresh("unused"), ast.Store()),
                                                         ast.Name("bool", ast.Load()), ast.Constant(False), 1), c)]
        if base and dataclass:
            default = False
            for field in fields:
                if default and field.value is None:
                    refuse(field, "a required field after a default in a dataclass subclass")
                default |= field.value is not None
        if base:
            for m in base.body:
                if isinstance(m, ast.FunctionDef):
                    methods.setdefault(m.name, deepcopy(m))
        names = {s.target.id for s in fields}
        if names & methods.keys() or any(x.startswith("__") for x in names):
            refuse(c, "a field hiding a method, or a private double-underscore field")
        c.bases = []
        c.body = fields + list(methods.values())
        self.classes[c.name] = c

    def methods(self, c):
        methods = {f.name: f for f in c.body if isinstance(f, ast.FunctionDef)}
        for f in methods.values():
            if len(f.decorator_list) == 1 and name(f.decorator_list[0]) == "property":
                if "property" in self.shadowed or "property" in methods:
                    refuse(f, "a shadowed property decorator")
                plain_args(f, 1)
                getter = self.fresh("get_" + f.name)
                self.properties[c.name, f.name] = getter
                f.name = getter
                f.lineno = f.decorator_list[0].lineno
                f.decorator_list = []
        if "__enter__" not in methods or "__exit__" not in methods:
            return
        enter, leave = methods["__enter__"], methods["__exit__"]
        plain_args(enter, 1)
        args = {a.arg for a in plain_args(leave, 4)[1:]}
        if enter.decorator_list or leave.decorator_list or any(isinstance(n, ast.Name) and n.id in args for n in ast.walk(leave)):
            refuse(leave, "__exit__ must ignore exception details and have no decorators")
        if isinstance(leave.body[-1], ast.Return):
            v = leave.body[-1].value
            if v is not None and not (isinstance(v, ast.Constant) and (v.value is None or v.value is False)):
                refuse(v, "an __exit__ that may suppress errors")
            leave.body.pop()
        if any(isinstance(n, ast.Return) for n in ast.walk(leave)):
            refuse(leave, "an early return in __exit__")
        leave.args.args = leave.args.args[:1]
        leave.returns = None
        itself = isinstance(enter.body[-1], ast.Return) and name(enter.body[-1].value) == "self"
        if itself:
            enter.body.pop()
            if any(isinstance(n, ast.Return) for n in ast.walk(enter)):
                refuse(enter, "an early return in __enter__")
            enter.returns = None
        enter.name, leave.name = self.fresh("enter"), self.fresh("exit")
        self.managers[c.name] = enter.name, leave.name, itself

    def visit_With(self, node):
        item = node.items[0]
        value, target = item.context_expr, item.optional_vars
        manager = self.managers.get(name(value.func)) if isinstance(value, ast.Call) else None
        if not manager:
            return self.generic_visit(node)
        if len(node.items) != 1 or target and not isinstance(target, ast.Name):
            refuse(node, "this with statement (use one manager and one name)")
        start, stop, itself = manager
        obj = target.id if itself and target else self.fresh("manager")
        if itself and target and (self.writes.count(obj) != 1 or obj in self.scope):
            refuse(node, "rebinding the manager inside with")
        if itself and target:
            self.scope[obj] = name(value.func)
        self.generic_visit(node)

        def call(method):
            return ast.Call(ast.Attribute(ast.Name(obj, ast.Load()), method, ast.Load()), [], [])
        bind = ast.Assign([ast.Name(obj, ast.Store())], value)
        begin = ast.Assign([target], call(start)) if target and not itself else ast.Expr(call(start))
        body = ast.Try(node.body, [], [], [ast.Expr(call(stop))])
        return [ast.copy_location(s, node) for s in (bind, begin, body)]

    def visit_If(self, node):
        header = getattr(node, "pattern_header", None)
        if not header:
            return self.generic_visit(node)
        if header != "match" or node.orelse:
            refuse(node, "expected a match statement")
        cases = []
        for case in node.body:
            shape = getattr(case, "pattern_header", None)
            if shape not in ("case", "guard") or case.orelse:
                refuse(case, "expected a case inside match")
            case.pattern_header = None
            self.generic_visit(case)
            if shape == "guard":
                if not isinstance(case.test, ast.Tuple) or len(case.test.elts) != 2:
                    refuse(case, "this case guard")
                pattern, guard = case.test.elts
            else:
                pattern, guard = case.test, None
            cases.append((pattern, guard, case.body))
        return self.match(node, self.visit(node.test), cases)

    def visit_Match(self, node):
        self.generic_visit(node)
        return self.match(node, node.subject, [(c.pattern, c.guard, c.body) for c in node.cases])

    def match(self, node, value, cases):
        subject, tail = self.fresh("subject"), []
        for pattern, guard, body in reversed(cases):
            test = literal(pattern, subject)
            if guard:
                test = ast.BoolOp(ast.And(), [test, guard]) if test else guard
            if test is None:
                if tail:
                    refuse(pattern, "cases after a wildcard")
                tail = body
            else:
                tail = [ast.copy_location(ast.If(test, body, tail), pattern)]
        return [ast.copy_location(ast.Assign([ast.Name(subject, ast.Store())], value), node)] + tail

    def bindings(self, body):
        out = {}
        # Resolve only obvious receivers. Ambiguous fields stay fields; the
        # type checker will refuse them when the class has no such field.
        for s in body:
            for n in ast.walk(s):
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                    self.writes.append(n.id)
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call):
                    for t in n.targets:
                        if name(t):
                            out[name(t)] = name(n.value.func)
                if isinstance(n, ast.AnnAssign) and name(n.target):
                    out[name(n.target)] = name(n.annotation)
        return out

    def visit_FunctionDef(self, f):
        old, writes, self.writes = self.scope, self.writes, []
        self.scope = self.bindings(f.body)
        self.scope.update({p.arg: name(p.annotation) for p in f.args.args})
        if hasattr(f, "owner"):
            self.scope["self"] = f.owner
        self.generic_visit(f)
        self.scope, self.writes = old, writes
        return f

    def visit_Attribute(self, attr):
        self.generic_visit(attr)
        owner = name(attr.value.func) if isinstance(attr.value, ast.Call) else self.scope.get(name(attr.value))
        getter = self.properties.get((owner, attr.attr))
        if not getter:
            return attr
        if not isinstance(attr.ctx, ast.Load):
            refuse(attr, "writing a read-only property")
        attr.attr = getter
        return ast.copy_location(ast.Call(attr, [], []), attr)


def expand(tree):
    """Called after line numbers have been moved to the .ulf source."""
    if not any(isinstance(s, ast.ClassDef) or type(s).__name__ == "Match" or hasattr(s, "pattern_header") for s in ast.walk(tree)):
        return
    visitor = Expand(tree)
    for s in tree.body:
        if isinstance(s, ast.ClassDef):
            visitor.prepare(s)
    for c in visitor.classes.values():
        visitor.methods(c)
        for f in c.body:
            if isinstance(f, ast.FunctionDef):
                f.owner = c.name
    visitor.scope = visitor.bindings([s for s in tree.body if not isinstance(s, (ast.ClassDef, ast.FunctionDef))])
    visitor.visit(tree)
    ast.fix_missing_locations(tree)
