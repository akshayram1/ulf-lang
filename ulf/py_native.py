"""Resolve static Python constructs before the normal type and proof passes."""
import ast
import copy
from contextvars import ContextVar
from .tree import UlfError


# The original Python subset remains available for migration checks.
legacy = ContextVar("legacy_python", default=False)


def expand(tree, front, line):
    if legacy.get():
        return
    from . import py_classes, py_collections, py_functions, py_infer, py_stdlib
    if not line:
        py_stdlib.expand(tree)
        py_classes.expand(tree)
        py_functions.expand(tree, front.contracts)
        defaults(tree)
        ast.fix_missing_locations(tree)
        py_infer.expand(tree, front.contracts)
    py_collections.expand(tree, front, line)
    ast.fix_missing_locations(tree)


def simple(n):
    return isinstance(n, ast.Constant) or (isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)) and
                                          isinstance(n.operand, ast.Constant) and type(n.operand.value) in (int, float))


def defaults(tree):
    """Bind direct calls. Never swap expressions that may have effects or raise."""
    functions = {}
    for f in tree.body:
        if not isinstance(f, ast.FunctionDef):
            continue
        a = f.args
        if a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs or f.decorator_list:
            continue
        for d in a.defaults:
            if not simple(d):
                raise UlfError("default/star arguments: use only immutable literal defaults (a mutable default is shared between calls)", d.lineno, "unsupported")
        functions[f.name] = ([p.arg for p in a.args], a.defaults)
        a.defaults = []
    for c in ast.walk(tree):
        if not isinstance(c, ast.Call) or not isinstance(c.func, ast.Name) or c.func.id not in functions:
            continue
        names, ds = functions[c.func.id]
        if not c.keywords and (not ds or len(c.args) >= len(names)):
            continue
        if len(c.args) > len(names) or any(isinstance(x, ast.Starred) for x in c.args):
            raise UlfError("expected positional arguments followed by named arguments", c.lineno)
        bound = dict(zip(names, c.args))
        order = []
        for kw in c.keywords:
            if kw.arg not in names or kw.arg in bound:
                raise UlfError(f"{c.func.id}: unknown or repeated argument '{kw.arg}'", c.lineno)
            bound[kw.arg] = kw.value
            if not simple(kw.value) and not isinstance(kw.value, ast.Name):
                order.append(names.index(kw.arg))
        if order != sorted(order):
            raise UlfError("write these keyword arguments in parameter order to preserve evaluation order", c.lineno, "unsupported")
        for k, val in zip(names[len(names)-len(ds):], ds):
            if k not in bound:
                bound[k] = ast.copy_location(copy.deepcopy(val), c)
        for k in names:
            if k not in bound:
                raise UlfError(f"{c.func.id}: missing argument '{k}'", c.lineno)
        c.args, c.keywords = [bound[k] for k in names], []
