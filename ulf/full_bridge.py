"""Compile mixed Python callers to native control flow in the Python helper.

The helper loads a small library with PyDLL, keeping the GIL. Values are strong
references to the original objects. Calling a global resolves it at the call
site, so a nested callback needs neither another helper nor an IPC round trip.
No code on this path supplies a proof. Contracts belong to the Blood backend.
"""
import ast
import math
from pathlib import Path
import subprocess
import sys

from .tree import UlfError


# Stable ABI declarations, no dependency on development headers or on the
# particular CPython version used to run the compiler.
C = r'''
#include <stddef.h>
typedef struct _object Obj;
extern Obj *PyTuple_GetItem(Obj *, ptrdiff_t);
extern Obj *PyTuple_Pack(ptrdiff_t, ...);
extern Obj *PyDict_New(void);
extern int PyDict_SetItem(Obj *, Obj *, Obj *);
extern Obj *PyObject_Call(Obj *, Obj *, Obj *);
extern Obj *PyObject_CallFunctionObjArgs(Obj *, ...);
extern int PyObject_IsTrue(Obj *);
extern Obj *PyObject_Type(Obj *);
extern long long PyLong_AsLongLong(Obj *);
extern Obj *PyErr_Occurred(void);
extern int PyErr_CheckSignals(void);
extern void PyErr_SetString(Obj *, const char *);
extern void Py_IncRef(Obj *);
extern void Py_DecRef(Obj *);

static Obj *hold(Obj *v) { if (v) Py_IncRef(v); return v; }
static void drop(Obj **v) {
    Obj *old = *v;
    *v = NULL;
    if (old) Py_DecRef(old);
}
#define ENV(i) PyTuple_GetItem(env, (i))
static int fits(Obj *v, Obj *env) {
    if (!v) return 0;
    Obj *type = PyObject_Type(v);
    if (!type) return 0;
    int number = type == ENV(0);
    Py_DecRef(type);
    if (number && PyLong_AsLongLong(v) == -1 && PyErr_Occurred()) {
        PyErr_SetString(ENV(1), "integer outside signed 64-bit range in native code");
        return 0;
    }
    return 1;
}
'''

HOST = r'''
def bridge(path, namespace):
    import ast, builtins, ctypes, operator, sys, types

    def resolve(name):
        if name in namespace:
            return namespace[name]
        if name in vars(builtins):
            return vars(builtins)[name]
        raise NameError("name %r is not defined" % name)

    def throw(error):
        raise error

    special = {"global": resolve, "raise": throw, "attr": getattr, "slice": slice,
               "list": list, "format": format, "str": str, "repr": repr, "ascii": ascii}
    lib = ctypes.PyDLL(str(path))
    lib.ulf_mixed_spec.restype = ctypes.c_char_p
    names, specs = ast.literal_eval(lib.ulf_mixed_spec().decode("ascii"))
    env = (int, OverflowError, UnboundLocalError) + tuple(
        getattr(operator, value) if kind == "op" else special[value] if kind == "special" else value
        for kind, value in specs)
    call = lib.ulf_mixed
    call.argtypes = [ctypes.c_int, ctypes.py_object, ctypes.py_object, ctypes.POINTER(ctypes.c_int)]
    call.restype = ctypes.py_object

    def frame():
        return sys._getframe()

    filename = str(namespace.get("__file__", "<ulf>"))
    frames = [types.FunctionType(frame.__code__.replace(co_filename=filename, co_name=name),
                                 {}, name, None, frame.__closure__) for name in names]

    def dispatch(index, args):
        line = ctypes.c_int()
        try:
            return call(index, args, env, ctypes.byref(line))
        except BaseException as error:
            tb = error.__traceback__.tb_next
            if tb and tb.tb_frame.f_code in (throw.__code__, resolve.__code__):
                tb = tb.tb_next
            tb = types.TracebackType(tb, frames[index](), -1, line.value)
            raise error.with_traceback(tb)
    return dispatch
'''

OPS = {
    ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.Div: "truediv", ast.FloorDiv: "floordiv",
    ast.Mod: "mod", ast.Pow: "pow", ast.MatMult: "matmul", ast.BitAnd: "and_", ast.BitOr: "or_",
    ast.BitXor: "xor", ast.LShift: "lshift", ast.RShift: "rshift", ast.UAdd: "pos", ast.USub: "neg",
    ast.Invert: "invert", ast.Not: "not_", ast.Eq: "eq", ast.NotEq: "ne", ast.Lt: "lt",
    ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Is: "is_", ast.IsNot: "is_not",
}


class Mixed:
    """One local slot per name. An expression owns its result until the parent
    consumes it. One exit path cleans up every live reference, also on error."""

    def __init__(self, f, specs):
        self.specs, self.code, self.count = specs, [], 0
        if not isinstance(f, ast.FunctionDef) or f.decorator_list or f.args.vararg or f.args.kwarg:
            self.no(f)
        args = f.args
        params = [p.arg for p in args.posonlyargs + args.args + args.kwonlyargs]
        self.local = {p: self.slot() for p in params}
        for n in ast.walk(f):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id not in self.local:
                self.local[n.id] = self.slot()
        self.line(f)
        for i, p in enumerate(params):
            self.emit(f"{self.local[p]} = hold(PyTuple_GetItem(args, {i}));")
            self.emit(f"if (!fits({self.local[p]}, env)) goto done;")
        self.block(f.body)
        if self.count > 512:
            self.no(f)  # bound native stack space per callback
        self.emit(f"answer = hold({self.data(None)});")

    def no(self, n):
        raise UlfError(f"{type(n).__name__} on line {n.lineno} needs Python", n.lineno, "unsupported")

    def slot(self):
        self.count += 1
        return f"s[{self.count-1}]"

    def data(self, value, kind="const"):
        self.specs.append((kind, value))
        return f"ENV({len(self.specs)+2})"

    def emit(self, text):
        self.code.append(text)

    def line(self, n):
        self.emit(f"*line = {n.lineno};")

    def drop(self, *slots):
        for s in slots:
            self.emit(f"drop(&{s});")

    def new(self, n, expr, release=()):
        v = self.slot()
        self.line(n)
        self.emit(f"{v} = {expr}; if (!fits({v}, env)) goto done;")
        self.drop(*release)
        return v

    def invoke(self, n, fn, *args):
        joined = ", ".join([fn, *args, "(Obj *)NULL"])
        return self.new(n, f"PyObject_CallFunctionObjArgs({joined})", [a for a in args if a.startswith("s[")])

    def op(self, n, op, *args):
        return self.invoke(n, self.data(op, "op"), *args)

    def special(self, n, fn, *args):
        return self.invoke(n, self.data(fn, "special"), *args)

    def truth(self, node, v):
        self.line(node)
        self.emit(f"truth = PyObject_IsTrue({v}); if (truth < 0) goto done;")

    def assign(self, variable, value):
        self.drop(variable)
        self.emit(f"{variable} = {value}; {value} = NULL;")

    def constant(self, n, value):
        if type(value) not in (bool, int, float, bytes, str, type(None)) or (
                type(value) is float and not math.isfinite(value)) or (
                type(value) is int and not -(1 << 63) <= value < (1 << 63)):
            self.no(n)
        return self.new(n, f"hold({self.data(value)})")

    def packed(self, n, args):
        items = ", ".join([str(len(args)), *args])
        return self.new(n, f"PyTuple_Pack({items})", args)

    def dictionary(self, n, pairs):
        d = self.new(n, "PyDict_New()")
        for k, v in pairs:
            self.line(n)
            self.emit(f"if (PyDict_SetItem({d}, {k}, {v}) < 0) goto done;")
            self.drop(k, v)
        return d

    def expr(self, n):
        if isinstance(n, ast.Constant):
            return self.constant(n, n.value)
        if isinstance(n, ast.Name):
            if n.id not in self.local:
                return self.special(n, "global", self.data(n.id))
            v = self.local[n.id]
            self.line(n)
            self.emit(f'if (!{v}) {{ PyErr_SetString(ENV(2), "local variable used before assignment"); goto done; }}')
            return self.new(n, f"hold({v})")
        if isinstance(n, ast.Attribute):
            if n.attr in ("_getframe", "currentframe"):
                self.no(n)
            return self.special(n, "attr", self.expr(n.value), self.data(n.attr))
        if isinstance(n, ast.BinOp):
            return self.op(n, OPS[type(n.op)], self.expr(n.left), self.expr(n.right))
        if isinstance(n, ast.UnaryOp):
            if isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant) and type(n.operand.value) is int:
                return self.constant(n, -n.operand.value)
            return self.op(n, OPS[type(n.op)], self.expr(n.operand))
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            a, b = self.expr(n.left), self.expr(n.comparators[0])
            op = type(n.ops[0])
            if op in (ast.In, ast.NotIn):
                got = self.op(n, "contains", b, a)
                return got if op is ast.In else self.op(n, "not_", got)
            return self.op(n, OPS[op], a, b)
        if isinstance(n, ast.IfExp):
            v = self.slot()
            self.condition(n.test)
            self.assign(v, self.expr(n.body))
            self.emit("} else {")
            self.assign(v, self.expr(n.orelse))
            self.emit("}")
            return v
        if isinstance(n, ast.BoolOp):
            v = self.expr(n.values[0])
            for other in n.values[1:]:
                self.truth(n, v)
                self.emit("if (truth) {" if isinstance(n.op, ast.And) else "if (!truth) {")
                self.drop(v)
                self.assign(v, self.expr(other))
            self.emit("}" * (len(n.values) - 1))
            return v
        if isinstance(n, ast.Call):
            if getattr(n.func, "id", "") in ("eval", "exec", "locals", "globals", "vars", "super", "dir", "breakpoint"):
                self.no(n)
            fn = self.expr(n.func)
            args = [self.expr(a) for a in n.args]
            if not n.keywords:
                v = self.invoke(n, fn, *args)
                self.drop(fn)
                return v
            if any(k.arg is None for k in n.keywords):
                self.no(n)
            values = self.packed(n, args)
            kw = self.dictionary(n, [(self.constant(n, k.arg), self.expr(k.value)) for k in n.keywords])
            return self.new(n, f"PyObject_Call({fn}, {values}, {kw})", [fn, values, kw])
        if isinstance(n, ast.Subscript):
            obj, key = self.expr(n.value), n.slice
            if isinstance(key, ast.Slice):
                k = self.special(n, "slice", *[self.expr(e) if e else self.data(None) for e in (key.lower, key.upper, key.step)])
            else:
                k = self.expr(key)
            return self.op(n, "getitem", obj, k)
        if isinstance(n, (ast.List, ast.Tuple)):
            items = self.packed(n, [self.expr(x) for x in n.elts])
            return self.special(n, "list", items) if isinstance(n, ast.List) else items
        if isinstance(n, ast.Dict) and all(isinstance(k, ast.Constant) for k in n.keys):
            return self.dictionary(n, [(self.expr(k), self.expr(v)) for k, v in zip(n.keys, n.values)])
        if isinstance(n, ast.JoinedStr):
            text = self.constant(n, "")
            for part in n.values:
                if isinstance(part, ast.FormattedValue):
                    v = self.expr(part.value)
                    spec = self.expr(part.format_spec) if part.format_spec else self.constant(n, "")
                    if part.conversion >= 0:
                        v = self.special(n, {97: "ascii", 114: "repr", 115: "str"}[part.conversion], v)
                    v = self.special(n, "format", v, spec)
                else:
                    v = self.expr(part)
                text = self.op(n, "add", text, v)
            return text
        self.no(n)

    def test(self, node):
        if isinstance(node, ast.BoolOp):
            self.test(node.values[0])
            for other in node.values[1:]:
                self.emit("if (truth) {" if isinstance(node.op, ast.And) else "if (!truth) {")
                self.test(other)
                self.emit("}")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            self.test(node.operand)
            self.emit("truth = !truth;")
        else:
            v = self.expr(node)
            self.truth(node, v)
            self.drop(v)

    def condition(self, test):
        self.test(test)
        self.emit("if (truth) {")

    def block(self, statements):
        for s in statements:
            if isinstance(s, ast.Return):
                v = self.expr(s.value) if s.value else self.constant(s, None)
                self.emit(f"answer = {v}; {v} = NULL; goto done;")
            elif isinstance(s, ast.If):
                self.condition(s.test)
                self.block(s.body)
                self.emit("} else {")
                self.block(s.orelse)
                self.emit("}")
            elif isinstance(s, ast.While) and not s.orelse:
                self.emit("for (;;) { if (PyErr_CheckSignals() < 0) goto done;")
                self.condition(s.test)
                self.block(s.body)
                self.emit("} else { break; } }")
            elif isinstance(s, ast.Expr):
                self.drop(self.expr(s.value))
            elif (isinstance(s, ast.Assign) and len(s.targets) == 1) or isinstance(s, ast.AnnAssign):
                target = s.targets[0] if isinstance(s, ast.Assign) else s.target
                if not isinstance(target, ast.Name):
                    self.no(s)
                if s.value:
                    self.assign(self.local[target.id], self.expr(s.value))
            elif isinstance(s, ast.Raise) and s.exc and not s.cause:
                self.special(s, "raise", self.expr(s.exc))
            elif not isinstance(s, ast.Pass):
                self.no(s)

    def source(self, i):
        return f"""
static Obj *mixed_{i}(Obj *args, Obj *env, int *line) {{
    Obj *s[{max(1,self.count)}] = {{0}}, *answer = NULL;
    int truth;
    {chr(10).join(self.code)}
done:
    for (size_t i = 0; i < {self.count}; i++) drop(&s[i]);
    return answer;
}}
"""


def supports(node):
    try:
        Mixed(node, [])
    except UlfError as e:
        return e.msg
    return None


def build(nodes, directory):
    specs = []
    bodies = [Mixed(f, specs).source(i) for i, f in enumerate(nodes)]
    data = ascii(([f.name for f in nodes], specs))
    literal = "".join(f"\\{ord(c):03o}" for c in data)
    cases = "".join(f"case {i}: return mixed_{i}(args, env, line);\n" for i in range(len(nodes)))
    source = C + "".join(bodies) + f"""
const char *ulf_mixed_spec(void) {{ return "{literal}"; }}
Obj *ulf_mixed(int id, Obj *args, Obj *env, int *line) {{
    switch (id) {{ {cases} }}
    return NULL;
}}
"""
    c, lib = Path(directory) / "mixed.c", Path(directory) / "mixed.so"
    c.write_text(source)
    flags = ["-dynamiclib", "-undefined", "dynamic_lookup"] if sys.platform == "darwin" else ["-shared"]
    try:
        result = subprocess.run(["cc", "-fPIC", "-O2", *flags, str(c), "-o", str(lib)], capture_output=True, text=True)
    except OSError as e:
        raise UlfError(f"cannot build Python callbacks: {e}", 0, "setup")
    if result.returncode:
        raise UlfError("native callback build failed:\n" + result.stderr[:1000], 0, "internal")
    return lib.read_bytes()
