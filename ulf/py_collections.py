"""Specialize Python collections to ordinary typed functions and records before lowering.

Temporary names are unique in a section. No generated code is executed by Python.
The emitted program and the prover both read the same loops, calls and field accesses.
"""
import ast
from copy import deepcopy

from .tree import UlfError


def fail(node, text):
    raise UlfError("Python feature not supported yet: " + text, node.lineno, "unsupported")


def at(node, source):
    for part in ast.walk(node):
        if "lineno" in part._attributes:
            ast.copy_location(part, source)
    return node


def expression(text, source):
    return at(ast.parse(text, mode="eval").body, source)


def word(node):
    return getattr(node, "id", "")


def annotation(t):
    if isinstance(t, ast.Subscript) and word(t.value) in ("List", "list", "Tuple", "tuple", "Set", "set", "dict", "Dict"):
        inner = t.slice.elts if isinstance(t.slice, ast.Tuple) else [t.slice]
        return word(t.value).lower() + "[" + ",".join(map(annotation, inner)) + "]"
    return word(t)


def item(t):
    return t[t.find("[") + 1:-1] if "[" in t else ""


def element(t):
    if t == "str":
        return t
    return item(t).split(",", 1)[0] if t.startswith("dict[") else item(t)


def attribute(obj, name):
    return ast.copy_location(ast.Attribute(obj, name, ast.Load()), obj)


def call(fn, args, node):
    return ast.copy_location(ast.Call(expression(fn, node), args, []), node)


class Collections(ast.NodeTransformer):
    def __init__(self, tree):
        self.names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.names.update(n.name for n in ast.walk(tree) if isinstance(n, (ast.ClassDef, ast.FunctionDef)))
        self.names.update(n.arg for n in ast.walk(tree) if isinstance(n, ast.arg))
        self.fns = {f.name: annotation(f.returns) for f in tree.body if isinstance(f, ast.FunctionDef)}
        self.prefix = "ulf_collection_" + str(tree.body[0].lineno) + "_"
        while any(n.startswith(self.prefix) for n in self.names):
            self.prefix += "z"
        self.fields = self.prefix + "field"
        self.types, self.helpers, self.env = {}, [], {}
        self.count = 0

    def fresh(self):
        self.count += 1
        return self.prefix + str(self.count)

    def helper(self, code, node):
        name = self.fresh()
        func = at(ast.parse(code.replace("FUNC", name)).body[0], node)
        func.collection_helper = True
        self.helpers.append(func)
        return name

    def infer(self, x):
        if isinstance(x, ast.Name):
            return self.env.get(x.id, "")
        if isinstance(x, ast.Constant):
            return type(x.value).__name__
        if isinstance(x, ast.UnaryOp) and not isinstance(x.op, ast.Not):
            return self.infer(x.operand)
        if isinstance(x, ast.BinOp):
            return self.infer(x.left) if not isinstance(x.op, ast.Div) else "float"
        if isinstance(x, ast.ListComp) and len(x.generators) == 1:
            g = x.generators[0]
            if isinstance(g.target, ast.Name):
                src = self.infer(g.iter)
                kind = "int" if isinstance(g.iter, ast.Call) and word(g.iter.func) == "range" else item(src)
                saved, self.env = self.env, {**self.env, g.target.id: kind}
                result = self.infer(x.elt)
                self.env = saved
                return "list[" + result + "]" if result else ""
        if isinstance(x, ast.Subscript):
            source = self.infer(x.value)
            if source.startswith("list["):
                return source if isinstance(x.slice, ast.Slice) else item(source)
        if isinstance(x, ast.Dict) and x.keys:
            return "dict[" + self.infer(x.keys[0]) + "," + self.infer(x.values[0]) + "]"
        if isinstance(x, (ast.List, ast.Set)) and x.elts:
            return ("list[" if isinstance(x, ast.List) else "set[") + self.infer(x.elts[0]) + "]"
        if isinstance(x, ast.Tuple):
            return "tuple[" + ",".join(map(self.infer, x.elts)) + "]"
        if isinstance(x, ast.Call):
            fn = word(x.func)
            if fn in self.fns:
                return self.fns[fn]
            if fn in ("list", "sorted", "set") and x.args:
                t = self.infer(x.args[0])
                elem = element(t)
                return ("set[" if fn == "set" else "list[") + elem + "]"
            if fn in ("len", "ord"):
                return "int"
            if fn in ("int", "str", "bool", "float"):
                return fn
            if isinstance(x.func, ast.Attribute) and x.func.attr == "split" and self.infer(x.func.value) == "str":
                return "list[str]"
            if isinstance(x.func, ast.Attribute) and x.func.attr == "keys":
                d = self.infer(x.func.value)
                if d.startswith("dict["):
                    return "list[" + item(d).split(",")[0] + "]"
            if isinstance(x.func, ast.Attribute) and x.func.attr in SET_OPS:
                return self.infer(x.func.value) if x.func.attr in BIN.values() else "bool"
        return ""

    def sort(self, x, xs, inplace):
        t = self.infer(xs)
        if not t.startswith(("list[", "set[", "dict[")) and t != "str":
            return self.generic_visit(x)  # e.g. sorted on a value from a package
        opts = {k.arg: k.value for k in x.keywords}
        if len(x.args) != (0 if inplace else 1) or len(opts) != len(x.keywords) or opts.keys() - {"key", "reverse"}:
            fail(x, "this sort call (use key= and reverse=)")
        elem = element(t)
        if elem not in ("int", "str", "bool", "float"):
            fail(x, "sorting these values (use a typed list of numbers or strings)")
        key = opts.get("key")
        if isinstance(key, ast.Constant) and key.value is None:
            key = None
        if key and t.startswith("set["):
            fail(x, "a set sort key that can leave ties in unspecified order")
        if key is None:
            by = "(1 if value else 0)" if elem == "bool" else "value"
        elif isinstance(key, ast.Name) and key.id in ("abs", "len"):
            by = key.id + "(value)"
        elif isinstance(key, ast.Attribute) and word(key.value) == "str" and key.attr in ("lower", "upper"):
            by = "value." + key.attr + "()"
        elif isinstance(key, ast.Lambda):
            a = key.args
            if a.defaults or a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or len(a.args) != 1:
                fail(x, "this sort key (use a lambda with one argument)")
            body = deepcopy(key.body)
            for n in ast.walk(body):
                if isinstance(n, ast.Name):
                    if n.id == a.args[0].arg:
                        n.id = "value"
                    elif n.id not in ("abs", "len"):
                        fail(x, "a sort key that captures another name")
                if isinstance(n, ast.Call) and word(n.func) not in ("abs", "len") and getattr(n.func, "attr", "") not in ("lower", "upper"):
                    fail(x, "a call in this sort key")
            by = ast.unparse(body)
        else:
            fail(x, "this sort key (use len, abs or a simple lambda)")
        arg = self.visit(xs)
        if isinstance(xs, ast.Call) and isinstance(xs.func, ast.Attribute) and xs.func.attr == "keys" and not xs.args and not xs.keywords:
            arg = call("list", [xs.func.value], x)
        if not t.startswith("list["):
            arg = call("list", [attribute(arg, self.fields) if t.startswith("set[") else arg], x)
        # Stable bottom-up merge sort. Each pass merges runs of size width.
        # Cap each addition by the remaining length, even the last doubling.
        sig = f"xs: list[{elem}], reverse: bool) -> None:" if inplace else f"src: list[{elem}], reverse: bool) -> list[{elem}]:\n    xs = list(src)"
        code = f"""def FUNC({sig}
    keys = [{by} for value in xs]
"""
        if elem == "float" or key and any(isinstance(n, ast.Div) or isinstance(n, ast.Constant) and type(n.value) is float for n in ast.walk(key)):
            code += '    for y in keys:\n        assert y == y, "NaN cannot be sorted natively"\n'
        code += """    size = len(xs)
    values = list(xs)
    work = list(keys)
    width = 1
    while width < size:
        start = 0
        while start < size:
            mid = start + min(width, size-start)
            end = mid + min(width, size-mid)
            left = start
            right = mid
            for dst in range(start, end):
                if right < end and (left == mid or ((keys[right] > keys[left]) if reverse else (keys[right] < keys[left]))):
                    values[dst] = xs[right]
                    work[dst] = keys[right]
                    right += 1
                else:
                    values[dst] = xs[left]
                    work[dst] = keys[left]
                    left += 1
            start = end
        for dst in range(size):
            xs[dst] = values[dst]
            keys[dst] = work[dst]
        width += min(width, size-width)
"""
        if not inplace:
            code += "    return xs\n"
        reverse = self.visit(opts["reverse"]) if "reverse" in opts else expression("False", x)
        return call(self.helper(code, x), [arg, reverse], x)

    def record(self, t, node):
        if t not in self.types:
            if t.startswith("set["):
                if item(t) not in ("str", "int"):
                    fail(node, "this set (use set[int] or set[str])")
                fields = f"{self.fields}: dict[{item(t)}, bool]"
            else:
                parts = item(t).split(",")
                if any(p not in ("int", "float", "str", "bool") for p in parts):
                    fail(node, "this tuple (use a fixed number of scalar fields)")
                fields = "\n    ".join(f"{self.fields}{i}: {p}" for i, p in enumerate(parts))
            name = self.fresh()
            code = f"@dataclass(frozen=True)\nclass {name}:\n    {fields}"
            self.types[t] = name
            record = at(ast.parse(code).body[0], node)
            record.collection_helper = True
            self.helpers.append(record)
        return self.types[t]

    def declared(self, node):
        t = annotation(node)
        return expression(self.record(t, node), node) if t.startswith(("tuple[", "set[")) else node

    def visit_FunctionDef(self, f):
        saved = self.env
        self.env = {"result": annotation(f.returns)}
        f.returns = self.declared(f.returns)
        for p in f.args.args:
            self.env[p.arg] = annotation(p.annotation)
            p.annotation = self.declared(p.annotation)
        self.generic_visit(f)
        f.collection_env = self.env
        self.env = saved
        return f

    def value(self, node, want):
        if isinstance(node, ast.Tuple) and want.startswith("tuple["):
            return call(self.record(want, node), [self.visit(v) for v in node.elts], node)
        if isinstance(node, ast.Call) and word(node.func) == "set" and not node.args and not node.keywords and want.startswith("set["):
            return call(self.record(want, node), [expression("{}", node)], node)
        return self.visit(node)

    def visit_Return(self, node):
        node.value = self.value(node.value, self.env.get("result", "")) if node.value else None
        return node

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name):
            t = self.env[node.target.id] = annotation(node.annotation)
            node.annotation = self.declared(node.annotation)
            if node.value:
                node.value = self.value(node.value, t)
            return node
        return self.generic_visit(node)

    def visit_Assign(self, node):
        if len(node.targets) != 1:
            return self.generic_visit(node)
        target, v = node.targets[0], node.value
        t = self.infer(v)
        if isinstance(target, ast.Name):
            t = self.env[target.id] = self.env.get(target.id) or t
            node.value = self.value(v, t)
            return node
        if isinstance(target, ast.Tuple) and t.startswith("tuple["):
            names, kinds = target.elts, item(t).split(",")
            if len(names) != len(kinds) or not all(isinstance(n, ast.Name) for n in names):
                fail(node, "tuple unpacking (use one name per field)")
            for name, kind in zip(names, kinds):
                self.env[name.id] = kind
            # Capture the RHS once before any target changes, including swaps.
            tmp = self.fresh()
            out = [ast.Assign([ast.Name(tmp, ast.Store())], self.value(v, t))]
            out += [ast.Assign([n], expression(f"{tmp}.{self.fields}{i}", node)) for i, n in enumerate(names)]
            return [ast.fix_missing_locations(ast.copy_location(s, node)) for s in out]
        return self.generic_visit(node)

    def visit_Subscript(self, node):
        t = self.infer(node.value)
        if t.startswith("tuple["):
            try:
                i = ast.literal_eval(node.slice)
            except (ValueError, TypeError):
                i = None
            count = len(item(t).split(","))
            if type(i) != int or not -count <= i < count or not isinstance(node.ctx, ast.Load):
                fail(node, "a tuple index must be a constant in range, and tuples are immutable")
            return attribute(self.visit(node.value), self.fields + str(i % count))
        return self.generic_visit(node)

    def visit_Set(self, node):
        name = self.record(self.infer(node), node)
        d = ast.Dict([self.visit(v) for v in node.elts], [expression("True", node) for _ in node.elts])
        return call(name, [ast.copy_location(d, node)], node)

    def make_set(self, node):
        t = self.infer(node)
        if len(node.args) != 1 or node.keywords:
            fail(node, "set() without an item type (write s: set[int] = set())")
        typ, elem = self.record(t, node), item(t)
        xs = self.visit(node.args[0])
        name = self.helper(f"""def FUNC(xs: list[{elem}]) -> {typ}:
    result_set: dict[{elem}, bool] = {{}}
    for v in xs:
        result_set[v] = True
    return {typ}(result_set)
""", node)
        return call(name, [xs], node)

    def combine(self, x, a, b, op):
        t = self.infer(a)
        if not t.startswith("set[") or self.infer(b) != t:
            fail(x, "this set operation (use two sets of the same type)")
        typ, field = self.record(t, x), self.fields
        text = f"def FUNC(a: {typ}, b: {typ}) -> "
        if op in ("union", "intersection", "difference", "symmetric_difference"):
            text += f"{typ}:\n    out: dict[{item(t)}, bool] = {{}}\n"
            for left, right in [("a", "b"), ("b", "a")]:
                condition = "in" if op == "intersection" else "not in"
                text += f"    for v in {left}.{field}:\n"
                if op == "union":
                    text += "        out[v] = True\n"
                else:
                    text += f"        if v {condition} {right}.{field}:\n            out[v] = True\n"
                if op in ("intersection", "difference"):
                    break
            text += f"    return {typ}(out)\n"
        else:
            left, right = ("b", "a") if op in ("issuperset", ">") else ("a", "b")
            condition = "in" if op == "isdisjoint" else "not in"
            text += f"bool:\n    for v in {left}.{field}:\n        if v {condition} {right}.{field}:\n            return False\n"
            rel = "<" if op in ("<", ">") else "=="
            text += f"    return len({left}.{field}) {rel} len({right}.{field})" if op in ("<", ">", "==") else "    return True"
        return call(self.helper(text, x), [self.visit(a), self.visit(b)], x)

    def visit_BinOp(self, x):
        if self.infer(x.left).startswith("set[") and type(x.op) in BIN:
            return self.combine(x, x.left, x.right, BIN[type(x.op)])
        return self.generic_visit(x)

    def visit_Compare(self, x):
        if len(x.ops) == 1:
            a, op, b = x.left, x.ops[0], x.comparators[0]
            if isinstance(op, (ast.In, ast.NotIn)) and self.infer(b).startswith("set["):
                x.left = self.visit(a)
                x.comparators = [attribute(self.visit(b), self.fields)]
                return x
            if self.infer(a).startswith("set[") and type(op) in CMP:
                val = self.combine(x, a, b, CMP[type(op)])
                return ast.copy_location(ast.UnaryOp(ast.Not(), val), x) if isinstance(op, ast.NotEq) else val
        return self.generic_visit(x)

    def visit_Expr(self, stmt):
        x = stmt.value
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute):
            obj, method = x.func.value, x.func.attr
            if self.infer(obj).startswith("set[") and method in ("add", "discard", "remove", "clear"):
                if len(x.args) != (0 if method == "clear" else 1) or x.keywords or not isinstance(obj, ast.Name):
                    fail(x, "this set change (use a variable and a single value)")
                d = attribute(obj, self.fields)
                if method == "clear":
                    x.func = attribute(d, "clear")
                else:
                    val = self.visit(x.args[0])
                    key = ast.copy_location(ast.Subscript(d, val, ast.Store()), x)
                    if method == "add":
                        return ast.copy_location(ast.Assign([key], expression("True", x)), stmt)
                    if method == "remove":
                        key.ctx = ast.Del()
                        return ast.copy_location(ast.Delete([key]), stmt)
                    x.func, x.args = attribute(d, "pop"), [val, expression("False", x)]
                return stmt
        return self.generic_visit(stmt)

    def visit_For(self, node):
        if self.infer(node.iter).startswith("set["):
            fail(node, "set iteration order is unspecified (use sorted(s))")
        return self.generic_visit(node)

    def printed(self, x):
        t = self.infer(x)
        if t.startswith("set["):
            fail(x, "set printing order is unspecified (use sorted(s))")
        if not t.startswith(("list[", "tuple[")) or any(p not in ("str", "int", "float", "bool") for p in item(t).split(",")):
            return self.visit(x)
        quote = None
        if "str" in t:
            quote = self.helper(REPR, x)
        if t.startswith("list["):
            convert = quote if quote else "str"
            code = f"""def FUNC(xs: {t}) -> str:
    out = "["
    for i in range(len(xs)):
        if i > 0:
            out += ", "
        out += {convert}(xs[i])
    return out + "]"
"""
        else:
            parts = item(t).split(",")
            args = [f"{quote if p == 'str' else 'str'}(v.{self.fields}{i})" for i, p in enumerate(parts)]
            code = f"def FUNC(v: {self.record(t, x)}) -> str:\n    return '(' + " + " + ', ' + ".join(args) + (" + ',)'" if len(args) == 1 else " + ')'")
        return call(self.helper(code, x), [self.value(x, t)], x)

    def visit_Call(self, x):
        fn = word(x.func)
        if fn in self.fns:
            return self.generic_visit(x)
        if fn == "print":
            x.args = [self.printed(a) for a in x.args]
            return x
        if fn == "sorted" and x.args:
            return self.sort(x, x.args[0], False)
        if fn == "len" and len(x.args) == 1 and not x.keywords and self.infer(x.args[0]).startswith("set["):
            x.args = [attribute(self.visit(x.args[0]), self.fields)]
            return x
        if fn == "set" and fn not in self.fns:
            return self.make_set(x)
        if isinstance(x.func, ast.Attribute):
            obj, method = x.func.value, x.func.attr
            if method == "sort" and self.infer(obj).startswith("list["):
                return self.sort(x, obj, True)
            if method in SET_OPS and self.infer(obj).startswith("set[") and len(x.args) == 1 and not x.keywords:
                return self.combine(x, obj, x.args[0], method)
        return self.generic_visit(x)


BIN = {ast.BitOr: "union", ast.BitAnd: "intersection", ast.BitXor: "symmetric_difference", ast.Sub: "difference"}
CMP = {ast.LtE: "issubset", ast.GtE: "issuperset", ast.Lt: "<", ast.Gt: ">", ast.Eq: "==", ast.NotEq: "=="}
SET_OPS = set(BIN.values()) | {"issubset", "issuperset", "isdisjoint"}

REPR = r'''def FUNC(s: str) -> str:
    q = '"' if "'" in s and '"' not in s else "'"
    out = q
    for ch in s:
        n = ord(ch)
        if ch == q or ch == "\\":
            out += "\\" + ch
        elif ch == "\n":
            out += "\\n"
        elif ch == "\r":
            out += "\\r"
        elif ch == "\t":
            out += "\\t"
        elif n < 32 or n == 127:
            hexes = "0123456789abcdef"
            out += "\\x" + hexes[n // 16] + hexes[n % 16]
        else:
            assert n < 128, "printing a list or tuple of strings requires ASCII"
            out += ch
    return out + q
'''


def scope(front, f):
    if getattr(front, "collections", None):
        front.collections.env = getattr(f, "collection_env", {})


def expand(tree, front, line):
    if line:
        reader = getattr(front, "collections", None)
        if reader:
            reader.visit(tree)
        return
    if not tree.body or not any(isinstance(n, (ast.Set, ast.ListComp)) or
                                isinstance(n, ast.Tuple) and isinstance(n.ctx, ast.Store) or
                                isinstance(n, ast.Attribute) and n.attr == "sort" or
                                word(n) in ("sorted", "tuple", "Tuple", "set", "Set")
                                for n in ast.walk(tree)):
        return
    reader = front.collections = Collections(tree)
    reader.visit(tree)
    tree.body += reader.helpers
