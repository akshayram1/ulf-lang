"""ulf build --lib: ulf functions as a library that Python, Node, C# and C programs can call.

Callers can pass anything, so nothing from outside is believed:
  - 'requires' rules are checked inside the library, on every call, with sums that stop instead of wrapping around
  - a call returns 1 only when it worked, and the answer goes to a separate place. A stop can never look like an answer
  - the small files for each language turn a failed call into an exception with the .ulf line, and check types and sizes
"""
import json
import keyword
import os
import re
import subprocess
import sys

from .cache import own_code, sha
from . import cross
from .fits import exact
from .tree import BITS, FLOATS, INTS, RANGE, UlfError, shown, tname
from .lower import RULE_TEXT, X, walk

EXT = "dylib" if sys.platform == "darwin" else "so"
C_TYPE = {"f64": "double", "f32": "float", "bool": "bool", "big": "int64_t", **{t: f"{'u' if t[0] == 'u' else ''}int{t[1:]}_t" for t in INTS}}
CS_TYPE = {"f64": "double", "f32": "float", "bool": "bool", "big": "long", "i8": "sbyte", "u8": "byte", "i16": "short", "u16": "ushort",
           "i32": "int", "u32": "uint", "i64": "long", "u64": "ulong"}
PY_TYPE = {"f64": "c_double", "f32": "c_float", "bool": "c_bool", "big": "c_int64", **{t: f"c_{'u' if t[0] == 'u' else ''}int{t[1:]}" for t in INTS}}
# The page's side of a browser library. After a stop the program is started afresh, because a stop leaves it in the middle of something.
WEB = """// Made by ulf from @FILE. Do not edit. Needs @LIB.wasm in the same folder.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).
const _ulf = await (async () => {  // so no name in here can get in the way of a function
const got = await fetch(new URL("./@LIB.wasm", import.meta.url))
if (!got.ok) throw new Error(`@LIB.wasm could not be loaded (${got.status})`)
const program = await WebAssembly.compile(await got.arrayBuffer())
let app, place@HELD
function start() {
@RESET  app = new WebAssembly.Instance(program, {}).exports
  place = app.blood_alloc(8, 16) >>> 0
  if (!place) throw new Error("not enough memory")
}
start()
if (app.@LIB_id_() !== @IDn) throw new Error("@LIB.js and @LIB.wasm come from different builds")
const bad = (type, name, must) => { throw new type(`${name} must be ${must}`) }
function input(v, [name, kind, low, high, big]) {
  if (kind === "bool") return typeof v === "boolean" ? Number(v) : bad(TypeError, name, "true or false")
  if (kind === "float") return typeof v === "number" ? v : bad(TypeError, name, "a number")
  if (typeof v !== "number" && !(big && typeof v === "bigint")) bad(TypeError, name, "a number")
  if (typeof v === "number" && !Number.isInteger(v)) bad(RangeError, name, "a whole number")
  if (typeof v === "number" && !Number.isSafeInteger(v) || v < BigInt(low) || v > BigInt(high)) bad(RangeError, name, "inside the limits of its type")
  return big ? BigInt(v) : v
}
const READ = { bool: "getUint8", f64: "getFloat64", f32: "getFloat32", i8: "getInt8", u8: "getUint8", i16: "getInt16", u16: "getUint16",
  i32: "getInt32", u32: "getUint32", i64: "getBigInt64", big: "getBigInt64", u64: "getBigUint64" }
function works(f, values) {
  try { return f(...values) === 1 } catch { start(); return false }
}
function call(name, given, kinds, answer, rules) {
  if (given.length !== kinds.length) throw new TypeError(`${name} takes ${kinds.length} value(s)`)
  const values = given.map((v, i) => input(v, kinds[i]))
  if (rules && !works(app["@LIB_rule_" + name], values)) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
  if (!works((...v) => app["@LIB_call_" + name](...v, place, 1), values)) throw Object.assign(new Error(`${name}: @OTHER`), { code: "ULF_STOPPED" })
  const out = new DataView(app.memory.buffer)[READ[answer]](place, true)
  return answer === "bool" ? out !== 0 : out
}
"""
# Names that mean something in C, C#, JavaScript or Python.
WORDS = set(keyword.kwlist) | set("""auto break case char const continue default do double else enum extern float for goto if inline int long register
restrict return short signed sizeof static struct switch typedef union unsigned void volatile while bool true false abstract as base byte
catch checked class decimal delegate event explicit finally fixed foreach implicit in interface internal is lock namespace new null object operator
out override params private protected public readonly ref sbyte sealed stackalloc string this throw try typeof uint ulong unchecked unsafe ushort
using virtual function let var export import delete typeof instanceof with yield await arguments eval super debugger package implements
int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t size_t NULL asm typeof_unspec nullptr constexpr thread_local alignas alignof
Equals GetHashCode GetType ToString MemberwiseClone Finalize ReferenceEquals Refused Stopped""".split())
TS_WORDS = ["any", "unknown", "never", "object", "string", "number", "boolean", "bigint", "symbol", "undefined"]  # no interface can have these names
SAFE_IN_RULES = {"const", "var", "cmp", "and", "or", "not", "cond", "arith", "bits", "shift", "conv", "floordiv", "floormod", "pow", "pyshl",
                 "pyshr", "abs", "minmax", "farith", "fneg", "nonzero", "math", "pyfmod", "len", "size", "listref", "idx", "pick", "field"}


def strict(x):
    """A rule for checking at run time. Rules mean exact numbers, so a sum that does not fit must stop, never wrap around."""
    if getattr(x, "by_type", False):
        return exact(x)
    if x.op not in SAFE_IN_RULES and not (x.op == "text" and x.fn in RULE_TEXT + ("cmp",)) or x.op == "shift" and x.sym == "<<":
        raise UlfError("this 'requires' cannot be checked while running, so the function cannot be in a library", x.line, "library")
    y = X(x.op, x.ty, *[strict(i) for i in x.a])
    y.__dict__.update({k: v for k, v in x.__dict__.items() if k != "a"})
    if y.op == "arith":
        y.mode = "trap"
    if y.op == "conv" and y.ty in RANGE and x.a[0].ty in RANGE:
        y.how = "fit"
    return y


def py_fields(fields):
    """The same fields with names that Python can use: C can have a field called 'from', and Python changes names that start with __."""
    out = []
    for f, k in fields:
        f = re.sub(r"^__+", "", f) or "field"
        while f in keyword.kwlist or any(f == g for g, _ in out):
            f += "_"
        out.append([f, k])
    return out


def py_type(k, names):
    if isinstance(k, str):
        return {"bool": "bool", "str": "str", "cstr": "str", "f64": "float", "f32": "float"}.get(k, "int")
    if k[0] == "opt":
        return f"{py_type(k[1], names)} | None"
    return names[k[1]] if k[0] == "rec" else f"list[{py_type(k[1], names)}]"


def calls(f):
    out, todo = set(), [v for n in walk(f.body) for v in n.__dict__.values()]
    while todo:
        v = todo.pop()
        if isinstance(v, (list, tuple)):
            todo += v
        elif isinstance(v, X):
            if v.op == "call":
                out.add(v.fn)
            todo += v.a
    return out


class Library:
    def __init__(self, src, funcs, name, wanted=None, recursion=False):
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", name) or name in WORDS or name in sys.builtin_module_names or "__" in name:
            raise UlfError(f"'{name}' cannot be a library name. Use small letters, digits and _, for example: -o mylib", 0, "library")
        self.src, self.name, self.left_out, self.funcs = src, name, [], []
        reach = {n: calls(f) for n, f in funcs.items()}
        for n in wanted or ():
            if n not in funcs:
                raise UlfError(f"there is no function '{n}' in this file", 0, "library")
        for n, f in funcs.items():
            if shown(n) != n:
                continue  # it belongs to a file that this one uses
            why = self.unfit(f)
            if not why and not recursion:
                seen, todo = set(), [n]
                while todo:
                    m = todo.pop()
                    if m not in seen:
                        seen.add(m)
                        todo += reach[m]
                if any(m in self.reached(reach, m) for m in seen):
                    why = "it calls itself, and very deep calls crash the whole app (add --allow-recursion if the depth is always small)"
            if wanted and n not in wanted:
                continue
            if why and wanted:
                raise UlfError(f"'{n}' cannot be in a library: {why}", f.line, "library")
            (self.left_out.append((n, why)) if why else self.funcs.append(f))
        if not self.funcs:
            raise UlfError("no function here can be in a library:\n" + "\n".join(f"  {n}: {w}" for n, w in self.left_out), 0, "library")
        self.rules = {f.name: [strict(r) for r in f.requires] for f in self.funcs}
        for f in self.funcs:
            for r, s in zip(f.requires, self.rules[f.name]):
                s.src_line = r.src_line
        if any(f.ruled for f in funcs.values()):
            self.OTHER = "division by zero, a number that does not fit, an overflow, or a value that breaks the 'always' rule of its type"
        self.id = int(sha(json.dumps([src, name, own_code(), [f.name for f in self.funcs]]).encode())[:13], 16)

    def reached(self, reach, start):
        seen, todo = set(), list(reach[start])
        while todo:
            m = todo.pop()
            if m not in seen:
                seen.add(m)
                todo += reach[m]
        return seen

    def unfit(self, f):
        if f.throws:
            return "an error can leave it (catch it inside, and return a number for it)"
        if f.says:
            return "it prints"
        if f.reads:
            return "it reads input"
        for t in [t for _, t in f.params] + [f.ret]:
            if t == "void":
                return "it returns nothing"
            why = cross.stuck(t, f.types, f.lang)
            if why:
                return why
        if f.changes:
            what = [p for i, (p, _) in enumerate(f.params) if i in f.changes]
            return f"it changes '{shown(what[0])}', and the caller would not see that (return the new value instead)"
        if f.name == "main":
            return "it is the main program"
        if f.name in WORDS or f.name.startswith(("_", "rt_", "call_", "rule_", "id_")) or "__" in f.name or f.name.lower() == (self.name + "Lib").lower():
            return "its name has a special meaning in Python, Node, C# or C"
        for r in f.requires:
            try:
                strict(r)
            except UlfError:
                return "one of its 'requires' cannot be checked while running"
        return None

    # ---- the Blood side

    def wrap(self, emit):
        """Adds one outside door per function to the Blood code."""
        emit.w(f'@export("{self.name}_id_")\npub fn ulf_library_id() -> i64 {{ {self.id}i64 }}')
        doors = cross.Doors(emit) if any(map(self.packed, self.funcs)) else None
        for f in self.funcs:
            (doors.door if self.packed(f) else emit.outside)(f, f"{self.name}_call_{f.name}", self.rules[f.name])

    # ---- the files for each language

    def packed(self, f):
        """Does this function have values that cross as bytes?"""
        return any(t not in C_TYPE for t in [t for _, t in f.params] + [f.ret])

    def describe(self):
        """(types with fields, {function: [[name, type]...]}, {function: type of the answer}), for the functions whose values cross as bytes."""
        seen = {}
        kind = lambda f, t: cross.kind(t, f.types, f.lang, seen)
        ins = {f.name: [[p, kind(f, t)] for p, t in self.params(f)] for f in self.funcs if self.packed(f)}
        return seen, ins, {f.name: kind(f, f.ret) for f in self.funcs if self.packed(f)}

    def params(self, f):
        used, out = set(), []
        for p, t in f.params:
            p = re.sub(r"__u\d+$", "", p)
            while p in WORDS or p in used or p.startswith("_") or p == f.name:
                p = p.lstrip("_") + "_"
            used.add(p)
            out.append((p, t))
        return out

    def tables(self, lines):
        """(Blood line -> .ulf line, .ulf line -> text of the 'requires' there)."""
        rules = {}
        text = self.src.split("\n")
        for f in self.funcs:
            for r in f.requires + [r for _, _, rs in (f.border if self.packed(f) else []) for r in rs]:
                rules[r.src_line] = re.sub(r"^\s*(#|//)\s*", "", text[r.src_line - 1]).strip()
        return {k: v for k, v in sorted(lines.items()) if v}, rules

    def files(self, lines, file, lib_path, d):
        """{file name: bytes}. The Node file is compiled, so it needs the finished library."""
        file = re.sub(r"[^\w.\- ]", "_", file, flags=re.ASCII)  # it goes into comments and texts of four languages
        at, rules = self.tables(lines)
        out = {f"{self.name}.py": self.python(at, rules, file), f"{self.name}.h": self.header(file),
               f"{self.name.capitalize()}Lib.cs": self.csharp(at, rules, file), f"{self.name}.d.ts": self.types(file)}
        out = {k: v.encode() for k, v in out.items()}
        out[f"{self.name}.node"] = self.node(at, rules, file, lib_path, d)
        return out

    def all_rules(self, f):
        rules = self.tables({})[1]
        lines = [r.src_line for r in f.requires] + [r.src_line for _, _, rs in (f.border if self.packed(f) else []) for r in rs]
        return "; ".join(rules[n] for n in dict.fromkeys(lines))

    def checked(self, f): return bool(self.all_rules(f))

    WHY = [("integer_overflow", "a whole number got too big or too small for its type"), ("division_by_zero", "division by zero"),
           ("bounds_check", "a list position is outside the list"), ("arena_out_of_memory", "not enough memory"),
           ("shift_out_of_bounds", "the shift amount is out of range")]
    OTHER = "division by zero, a number that does not fit, an overflow, or a failed assert"

    def python(self, at, rules, file):
        out = [f'"""Made by ulf from {file}. Do not edit. Needs lib{self.name}.{EXT} in the same folder.', "",
               "Refused: a 'requires' rule does not allow these inputs.  Stopped: the function could not finish, for example on overflow.", '"""',
               "import builtins as _b", "import ctypes as _c", "import dataclasses as _d", "import operator as _o", "import os as _os", "import re as _re", "import struct as _struct", "",
               f"_lib = _c.CDLL(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'lib{self.name}.{EXT}'))",
               f"_lib.{self.name}_id_.restype = _c.c_int64", f"if _lib.{self.name}_id_() != {self.id}:",
               f"    raise ImportError('{self.name}.py and lib{self.name}.{EXT} come from different builds')",
               f"_message = _lib.{self.name}_rt_last_trap_msg", "_message.restype = _c.c_char_p", f"_LINES = {at!r}", f"_RULES = {rules!r}",
               f"_WHY = {dict(self.WHY)!r}", "", "", "class Refused(ValueError):", '    """The inputs break a \'requires\' rule."""', "", "",
               "class Stopped(RuntimeError):", '    """The function could not finish."""', "", "",
               "def _fail(name, message, refused=False, rules=''):", "    m = _re.search(r'trap: (\\w+) in .* at main\\.blood:(\\d+)', (message or b'').decode('utf-8', 'replace'))",
               "    line = _LINES.get(_b.int(m.group(2)), 0) if m else 0", "    if refused:", "        raise Refused(f'{name}: {_RULES.get(line, rules)}')",
               f"    why = _WHY.get(m.group(1), {self.OTHER!r}) if m else 'unknown reason'",
               f"    raise Stopped(f'{{name}}: {{why}}' + (f' ({file}:{{line}})' if line > 0 else ''))".replace(file, repr(file)[1:-1]), "", "",
               "def _whole(v, lo, hi, name):", "    if _b.isinstance(v, _b.bool):", "        raise TypeError(f'{name} must be a whole number, not bool')",
               "    try:", "        v = _o.index(v)", "    except TypeError:", "        raise TypeError(f'{name} must be a whole number, not {_b.type(v).__name__}') from None",
               "    if not lo <= v <= hi:", "        raise OverflowError(f'{name} must be from {lo} to {hi}')", "    return v", "", "",
               "def _decimal(v, name):", "    if _b.isinstance(v, (_b.bool, _b.str, _b.bytes)):", "        raise TypeError(f'{name} must be a number, not {_b.type(v).__name__}')",
               "    return _b.float(v)", "", "", "def _truth(v, name):", "    if not _b.isinstance(v, _b.bool):", "        raise TypeError(f'{name} must be True or False')", "    return v", ""]
        seen, ins, answers = self.describe()
        if ins:
            out += ["", cross.py_code()]
        names, classes, seen = {}, {}, {n: py_fields(fields) for n, fields in seen.items()}
        for n in sorted(seen):  # NAME comes before NAME/c, the same type used by C
            names[n] = names.get(n.split("/")[0]) or self.class_name(shown(n.split("/")[0]), names.values())
            classes.setdefault(names[n], seen[n])
        for n, fields in classes.items():
            out += ["", "@_d.dataclass", f"class {n}:", *(f"    {f}: {py_type(k, names)!r}" for f, k in fields), ""]
        if ins:
            out += ["", "_TYPES = {" + ", ".join(f"{n!r}: ({names[n]}, {fields!r})" for n, fields in seen.items()) + "}", ""]
        for f in self.funcs:
            if f.name in ins:
                rule, kinds = f"_rule_{f.name}" if self.checked(f) else "None", ins[f.name]
                out += ["", f"_call_{f.name} = _lib.{self.name}_call_{f.name}", f"_call_{f.name}.argtypes = [_c.c_char_p, _c.c_size_t, _c.c_void_p, _c.c_size_t]", f"_call_{f.name}.restype = _c.c_int32"]
                if self.checked(f):
                    out += [f"{rule} = _lib.{self.name}_rule_{f.name}", f"{rule}.argtypes = [_c.c_char_p, _c.c_size_t]", f"{rule}.restype = _c.c_int32"]
                out += ["", "", f"def {f.name}({', '.join(f'{p}: {py_type(k, names)!r}' for p, k in kinds)}) -> {py_type(answers[f.name], names)!r}:",
                        f"    return _send({f.name!r}, _call_{f.name}, {rule}, {self.all_rules(f)!r}, {kinds!r}, {answers[f.name]!r}, ({''.join(p + ', ' for p, _ in kinds)}))", ""]
                continue
            ps, raw = self.params(f), f"_call_{f.name}"
            word = lambda t: "bool" if t == "bool" else "float" if t in FLOATS else "int"
            args = []
            for p, t in ps:
                args.append(f"_truth({p}, {p!r})" if t == "bool" else f"_decimal({p}, {p!r})" if t in FLOATS else f"_whole({p}, {RANGE[t][0]}, {RANGE[t][1]}, {p!r})")
            kinds = "".join(f"_c.{PY_TYPE[t]}, " for _, t in ps)
            rule = f"_rule_{f.name}"
            if f.requires:
                out += ["", f"{rule} = _lib.{self.name}_rule_{f.name}", f"{rule}.argtypes = [{kinds}]", f"{rule}.restype = _c.c_int32"]
            fail = f"{f.name!r}, _message()" + (f", {rule}(*_a) != 1, {self.all_rules(f)!r}" if f.requires else "")
            out += ["", f"{raw} = _lib.{self.name}_call_{f.name}", f"{raw}.argtypes = [{kinds}_c.POINTER(_c.{PY_TYPE[f.ret]}), _c.c_size_t]", f"{raw}.restype = _c.c_int32", "", "",
                    f"def {f.name}({', '.join(f'{p}: _b.{word(t)}' for p, t in ps)}) -> _b.{word(f.ret)}:", f"    _r = _c.{PY_TYPE[f.ret]}()",
                    f"    _a = ({''.join(a + ', ' for a in args)})", f"    if {raw}(*_a, _c.byref(_r), 1) != 1:", f"        _fail({fail})", "    return _r.value", ""]
        return "\n".join(out)

    def class_name(self, name, taken):
        """A name for a type with fields in Python that means nothing else there."""
        name = re.sub(r"^_+", "", name) or "Type"
        while name in WORDS or name in taken or name in [f.name for f in self.funcs]:
            name += "_"
        return name

    def not_here(self):
        """The functions that C and C# do not get."""
        left = [f.name for f in self.funcs if self.packed(f)]
        return [f"Not here, because C and C# only get functions with numbers and true/false so far: {', '.join(left)}"] if left else []

    def header(self, file):
        up = self.name.upper()
        out = [f"/* Made by ulf from {file}. Do not edit. Link with lib{self.name}.{EXT}.", "",
               "   Every function returns true when it worked, and then *result holds the answer. On false, *result is not changed:",
               f"   {self.name}_why() says what happened (read it on the same thread, before the next call). */",
               f"#ifndef ULF_{up}_H", f"#define ULF_{up}_H", "#include <stdbool.h>", "#include <stddef.h>", "#include <stdint.h>",
               "#ifdef __cplusplus", 'extern "C" {', "#endif", f"extern const char *{self.name}_rt_last_trap_msg(void);", f"extern int64_t {self.name}_id_(void);",
               f"static inline const char *{self.name}_why(void) {{ return {self.name}_rt_last_trap_msg(); }}",
               f"/* Is this header from the same build as the library? */\nstatic inline bool {self.name}_fits(void) {{ return {self.name}_id_() == INT64_C({self.id}); }}", *(f"/* {t} */" for t in self.not_here()), ""]
        for f in self.funcs:
            if self.packed(f):
                continue
            ps = [(p + "_" if p == "result" else p, t) for p, t in self.params(f)]
            decl = "".join(f"{C_TYPE[t]} {p}, " for p, t in ps)
            out += [f"extern int32_t {self.name}_call_{f.name}({decl}{C_TYPE[f.ret]} *result, size_t one);", *([f"extern int32_t {self.name}_rule_{f.name}({decl[:-2]});  /* 1 if the 'requires' rules allow these inputs */"] if f.requires else []),
                    "__attribute__((warn_unused_result))",
                    f"static inline bool {self.name}_{f.name}({decl}{C_TYPE[f.ret]} *result) {{ return {self.name}_call_{f.name}({''.join(p + ', ' for p, _ in ps)}result, 1) == 1; }}", ""]
        return "\n".join(out + ["#ifdef __cplusplus", "}", "#endif", "#endif", ""])

    def csharp(self, at, rules, file):
        q = lambda s: json.dumps(s)
        cls = self.name.capitalize() + "Lib"
        out = [f"// Made by ulf from {file}. Do not edit. Put lib{self.name}.{EXT} next to your app.", "#nullable enable", "using System.Collections.Generic;",
               "using System.Runtime.InteropServices;", "", f"public static class {cls}", "{",
               "    /// <summary>The inputs break a 'requires' rule.</summary>", "    public sealed class Refused : System.ArgumentException { internal Refused(string m) : base(m) { } }",
               "    /// <summary>The function could not finish, for example on overflow.</summary>", "    public sealed class Stopped : System.Exception { internal Stopped(string m) : base(m) { } }", "",
               f"    [DllImport({q('lib' + self.name)}, EntryPoint = {q(self.name + '_id_')})] static extern long _id();",
               f"    [DllImport({q('lib' + self.name)}, EntryPoint = {q(self.name + '_rt_last_trap_msg')})] static extern System.IntPtr _message();",
               f"    static readonly Dictionary<int, int> _lines = new() {{ {', '.join(f'[{k}] = {v}' for k, v in at.items())} }};",
               f"    static readonly Dictionary<int, string> _rules = new() {{ {', '.join(f'[{k}] = {q(v)}' for k, v in rules.items())} }};",
               f"    static readonly Dictionary<string, string> _why = new() {{ {', '.join(f'[{q(k)}] = {q(v)}' for k, v in self.WHY)} }};", "",
               f"    static {cls}()", "    {", f"        if (_id() != {self.id}) throw new System.DllNotFoundException({q(f'{cls}.cs and lib{self.name}.{EXT} come from different builds')});", "    }", "",
               "    static string _text() => Marshal.PtrToStringUTF8(_message()) ?? \"\";",
               "    static System.Exception _fail(string name, string message, bool refused = false, string rules = \"\")", "    {",
               '        var m = System.Text.RegularExpressions.Regex.Match(message, @"trap: (\\w+) in .* at main\\.blood:(\\d+)");',
               '        int line = m.Success && _lines.TryGetValue(int.Parse(m.Groups[2].Value), out var n) ? n : 0;',
               '        if (refused) return new Refused(name + ": " + (_rules.TryGetValue(line, out var rule) ? rule : rules));',
               f'        string why = !m.Success ? "unknown reason" : _why.TryGetValue(m.Groups[1].Value, out var w) ? w : {q(self.OTHER)};',
               f'        return new Stopped(name + ": " + why + (line > 0 ? " (" + {q(file)} + ":" + line + ")" : ""));', "    }", *(f"    // {t}" for t in self.not_here())]
        for f in self.funcs:
            if self.packed(f):
                continue
            ps = self.params(f)
            raw = "".join(("[MarshalAs(UnmanagedType.I1)] " if t == "bool" else "") + f"{CS_TYPE[t]} {p}, " for p, t in ps)
            ret = "byte" if f.ret == "bool" else CS_TYPE[f.ret]
            fail = f"{q(f.name)}, _text()"
            if f.requires:
                fail += f", _rule_{f.name}({', '.join(p for p, _ in ps)}) != 1, {q(self.all_rules(f))}"
                out += ["", f"    [DllImport({q('lib' + self.name)}, EntryPoint = {q(self.name + '_rule_' + f.name)})] static extern int _rule_{f.name}({raw[:-2]});"]
            out += ["", f"    [DllImport({q('lib' + self.name)}, EntryPoint = {q(self.name + '_call_' + f.name)})] static extern int _call_{f.name}({raw}out {ret} _r, nuint _one);",
                    f"    public static {CS_TYPE[f.ret]} {f.name}({', '.join(f'{CS_TYPE[t]} {p}' for p, t in ps)})", "    {",
                    f"        if (_call_{f.name}({''.join(p + ', ' for p, _ in ps)}out var _r, 1) != 1) throw _fail({fail});",
                    f"        return _r{' != 0' if f.ret == 'bool' else ''};", "    }"]
        return "\n".join(out + ["}", ""])

    def types(self, file):
        def ts(t, result):
            return "boolean" if t == "bool" else ("bigint" if result else "number | bigint") if t in ("i64", "u64", "big") else "number"
        out = [f"// Made by ulf from {file}. Do not edit.", "// Whole numbers of 64 bits come back as bigint, because number cannot hold them all.",
               "// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).", ""]
        seen, ins, answers = self.describe()
        if seen:
            out[2:2] = ["// So a type with such numbers has two names: NAME for what comes back, and NAMEInput for what can go in."]
        back, faces = cross.interfaces([k for ks in ins.values() for _, k in ks], list(answers.values()), seen, [f.name for f in self.funcs] + list(WORDS) + TS_WORDS)
        both = lambda f: f"export function {f.name}({', '.join(f'{p}: {back(k, False)}' for p, k in ins[f.name])}): {back(answers[f.name], True)};"
        return "\n".join(out + faces + [both(f) if f.name in ins else f"export function {f.name}({', '.join(f'{p}: {ts(t, False)}' for p, t in self.params(f))}): {ts(f.ret, True)};" for f in self.funcs] + [""])

    def web(self, file):
        """The files for a web page: a JavaScript module that loads the .wasm file next to it."""
        file = re.sub(r"[^\w.\- ]", "_", file, flags=re.ASCII)
        out = [WEB.replace("@LIB", self.name).replace("@ID", str(self.id)).replace("@OTHER", self.OTHER).replace("@FILE", file)
               .replace("@HELD", ", held = 0, size = 0" if any(map(self.packed, self.funcs)) else "").replace("@RESET", "  held = size = 0\n" if any(map(self.packed, self.funcs)) else "")]
        (seen, ins, answers), calls = self.describe(), []
        if ins:
            out.append(cross.js(cross.JS, seen) + cross.WEB_JS.replace("@LIB", self.name).replace("@OTHER", self.OTHER))
        for f in self.funcs:
            if f.name in ins:
                calls.append(f"(...v) => send({json.dumps(f.name)}, v, {json.dumps(ins[f.name])}, {json.dumps(answers[f.name])}, {json.dumps(self.all_rules(f))})")
                continue
            kinds = [[p, "bool"] if t == "bool" else [p, "float"] if t in FLOATS else [p, "whole", str(RANGE[t][0]), str(RANGE[t][1]), BITS[t] == 64] for p, t in self.params(f)]
            calls.append(f"(...v) => call({json.dumps(f.name)}, v, {json.dumps(kinds)}, {json.dumps(f.ret)}, {json.dumps(self.all_rules(f))})")
        out.append("return [\n  " + ",\n  ".join(calls) + "\n]\n})()")
        out += [f"const _{k} = _ulf[{k}]\nexport {{ _{k} as {f.name} }}" for k, f in enumerate(self.funcs)]
        return {f"{self.name}.js": ("\n".join(out) + "\n").encode(), f"{self.name}.d.ts": self.types(file).encode()}

    def node(self, at, rules, file, lib_path, d):
        """A Node add-on, in plain C. Node's add-on functions never change, so no Node files are needed to build it."""
        q = lambda s: json.dumps(s, ensure_ascii=True).replace("\\u", "\\\\u")
        c = [self.header(file), "#include <stdio.h>", "#include <stdlib.h>", "#include <string.h>", "#include <math.h>",
             "typedef struct e_ *env; typedef struct v_ *val; typedef struct i_ *info; typedef val (*callback)(env, info);",
             "extern int napi_create_function(env, const char *, size_t, callback, void *, val *), napi_set_named_property(env, val, const char *, val),",
             "  napi_get_cb_info(env, info, size_t *, val *, val *, void **), napi_typeof(env, val, int *), napi_get_value_double(env, val, double *),",
             "  napi_get_value_bool(env, val, bool *), napi_get_value_bigint_int64(env, val, int64_t *, bool *), napi_get_value_bigint_uint64(env, val, uint64_t *, bool *),",
             "  napi_create_double(env, double, val *), napi_create_bigint_int64(env, int64_t, val *), napi_create_bigint_uint64(env, uint64_t, val *),",
             "  napi_get_boolean(env, bool, val *), napi_throw_error(env, const char *, const char *), napi_throw_type_error(env, const char *, const char *),",
             "  napi_throw_range_error(env, const char *, const char *);",
             "static const struct { int at, line; } LINES[] = {" + ", ".join(f"{{{k}, {v}}}" for k, v in at.items()) + "};",
             "static const struct { int line; const char *text; } RULES[] = {" + "".join(f"{{{k}, {q(v)}}}, " for k, v in rules.items()) + "{-9, \"\"}};",
             "static const struct { const char *kind, *text; } WHY[] = {" + ", ".join(f"{{{q(k)}, {q(v)}}}" for k, v in self.WHY) + "};",
             "static val fail(env e, const char *name, const char *m, bool refused, const char *rules) {",
             "  const char *p = m ? strstr(m, \"trap: \") : 0, *at = 0, *next = m; char kind[64] = \"\", text[2000]; int line = 0;",
             "  if (p) sscanf(p, \"trap: %63[a-z0-9_]\", kind);",
             "  while (next && (next = strstr(next, \" at main.blood:\"))) { at = next; next++; }",
             "  if (at) { int n = atoi(at + 15); for (size_t i = 0; i < sizeof LINES / sizeof *LINES; i++) if (LINES[i].at == n) line = LINES[i].line; }",
             "  if (refused) { for (size_t i = 0; i < sizeof RULES / sizeof *RULES; i++) if (RULES[i].line == line) rules = RULES[i].text;",
             "    snprintf(text, sizeof text, \"%s: %s\", name, rules); napi_throw_range_error(e, \"ULF_REFUSED\", text); return 0; }",
             f"  const char *why = at ? {q(self.OTHER)} : \"unknown reason\";",
             "  for (size_t i = 0; i < sizeof WHY / sizeof *WHY; i++) if (!strcmp(kind, WHY[i].kind)) why = WHY[i].text;",
             f"  if (line > 0) snprintf(text, sizeof text, \"%s: %s (%s:%d)\", name, why, {q(file)}, line); else snprintf(text, sizeof text, \"%s: %s\", name, why);",
             "  napi_throw_error(e, \"ULF_STOPPED\", text); return 0; }",
             "static bool wrong(env e, bool type, const char *name, const char *must) { char t[300]; snprintf(t, sizeof t, \"%s must be %s\", name, must);",
             "  if (type) napi_throw_type_error(e, 0, t); else napi_throw_range_error(e, 0, t); return false; }",
             "enum { BOOL = 2, NUMBER = 3, BIGINT = 9 };",
             "static bool number(env e, val v, const char *n, double *o) { int k; napi_typeof(e, v, &k); if (k != NUMBER) return wrong(e, true, n, \"a number\"); napi_get_value_double(e, v, o); return true; }",
             "static bool truth(env e, val v, const char *n, bool *o) { int k; napi_typeof(e, v, &k); if (k != BOOL) return wrong(e, true, n, \"true or false\"); napi_get_value_bool(e, v, o); return true; }",
             "static bool whole(env e, val v, const char *n, double lo, double hi, double *o) { if (!number(e, v, n, o)) return false;",
             "  if (!(floor(*o) == *o)) return wrong(e, false, n, \"a whole number\"); if (*o < lo || *o > hi) return wrong(e, false, n, \"inside the limits of its type\"); return true; }",
             "#define BIG(NAME, T, LOW) static bool NAME(env e, val v, const char *n, T *o) { int k; double d; bool ok; napi_typeof(e, v, &k); \\",
             "  if (k == BIGINT) { napi_get_value_bigint_##T(e, v, o, &ok); return ok || wrong(e, false, n, \"inside the limits of its type\"); } \\",
             "  if (!whole(e, v, n, LOW, 9007199254740991.0, &d)) return false; *o = (T)d; return true; }",
             "#define napi_get_value_bigint_int64_t napi_get_value_bigint_int64", "#define napi_get_value_bigint_uint64_t napi_get_value_bigint_uint64",
             "BIG(big_i, int64_t, -9007199254740991.0)", "BIG(big_u, uint64_t, 0.0)"]
        seen, ins, answers = self.describe()
        if ins:
            c += ["extern int napi_get_typedarray_info(env, val, int *, size_t *, void **, val *, size_t *), napi_get_value_uint32(env, val, uint32_t *), napi_create_uint32(env, uint32_t, val *),",
                  "  napi_create_string_utf8(env, const char *, size_t, val *), napi_run_script(env, val, val *), napi_call_function(env, val, val, size_t, const val *, val *);"]
            for f in [f for f in self.funcs if f.name in ins]:
                c += [f"extern int32_t {self.name}_call_{f.name}(const uint8_t *, size_t, uint8_t *, size_t);"] + ([f"extern int32_t {self.name}_rule_{f.name}(const uint8_t *, size_t);"] if self.checked(f) else [])
            c += ["/* The JavaScript in CODE checks all values and writes them as bytes. This calls the function. */",
                  "static val n_raw(env e, info i) { size_t n = 3, in = 0, room = 0; val a[3], out = 0; uint32_t which = 0; void *b = 0, *to = 0; int32_t r = 0; char m[1000]; const char *w;",
                  "  napi_get_cb_info(e, i, &n, a, 0, 0); napi_get_value_uint32(e, a[0], &which); napi_get_typedarray_info(e, a[1], 0, &in, &b, 0, 0); napi_get_typedarray_info(e, a[2], 0, &room, &to, 0, 0);",
                  "  switch (which) {"]
            for k, f in enumerate(self.funcs):
                if f.name in ins:
                    bad = f"{self.name}_rule_{f.name}(b, in) != 1, {q(self.all_rules(f))}" if self.checked(f) else 'false, ""'
                    c += [f"  case {k}: r = {self.name}_call_{f.name}(b, in, to, room); if (r != 1 && r != 2) {{ w = {self.name}_why(); snprintf(m, sizeof m, \"%s\", w ? w : \"\"); return fail(e, {q(f.name)}, m, {bad}); }} break;"]
            c += ["  }", "  napi_create_uint32(e, (uint32_t)r, &out); return out; }"]
            code = '(function (raw, exports) { "use strict"\n' + cross.js(cross.JS, seen) + cross.NODE_JS
            code += "".join(f"exports[{json.dumps(f.name)}] = (...v) => send({k}, {json.dumps(f.name)}, v, {json.dumps(ins[f.name])}, {json.dumps(answers[f.name])})\n" for k, f in enumerate(self.funcs) if f.name in ins)
            code = (code + "})").encode()
            c += ["static const char CODE[] = {" + ",".join(map(str, code)) + "};"]
        for f in self.funcs:
            if f.name in ins:
                continue
            ps, n = self.params(f), len(f.params)
            c += [f"static val n_{f.name}(env e, info i) {{", f"  size_t n = {n + 1}; val a[{n + 1}], out = 0; napi_get_cb_info(e, i, &n, a, 0, 0);",
                  f"  if (n != {n}) {{ napi_throw_type_error(e, 0, \"{f.name} takes {n} value(s)\"); return 0; }}"]
            for j, (p, t) in enumerate(ps):
                if t == "bool":
                    c.append(f"  bool p{j}; if (!truth(e, a[{j}], {q(p)}, &p{j})) return 0;")
                elif t in ("i64", "u64", "big"):
                    c.append(f"  {C_TYPE[t]} p{j}; if (!big_{'u' if t == 'u64' else 'i'}(e, a[{j}], {q(p)}, &p{j})) return 0;")
                elif t in FLOATS:
                    c.append(f"  double p{j}; if (!number(e, a[{j}], {q(p)}, &p{j})) return 0;")
                else:
                    c.append(f"  double p{j}; if (!whole(e, a[{j}], {q(p)}, {RANGE[t][0]}.0, {RANGE[t][1]}.0, &p{j})) return 0;")
            make = {"bool": "napi_get_boolean", "i64": "napi_create_bigint_int64", "big": "napi_create_bigint_int64", "u64": "napi_create_bigint_uint64"}.get(f.ret, "napi_create_double")
            args = [f"({C_TYPE[t]})p{j}" for j, (_, t) in enumerate(ps)]
            check = f"{self.name}_rule_{f.name}({', '.join(args)}) != 1, {q(self.all_rules(f))}" if f.requires else 'false, ""'
            c += [f"  {C_TYPE[f.ret]} r; if (!{self.name}_{f.name}({''.join(a + ', ' for a in args)}&r)) {{",
                  f"    char m[1000]; const char *w = {self.name}_why(); snprintf(m, sizeof m, \"%s\", w ? w : \"\"); return fail(e, {q(f.name)}, m, {check}); }}",
                  f"  {make}(e, r, &out); return out; }}"]
        c += ["__attribute__((visibility(\"default\"))) int32_t node_api_module_get_api_version_v1(void) { return 8; }",
              "__attribute__((visibility(\"default\"))) val napi_register_module_v1(env e, val exports) { val f;",
              f"  if (!{self.name}_fits()) {{ napi_throw_error(e, 0, \"{self.name}.node and lib{self.name}.{EXT} come from different builds\"); return 0; }}"]
        c += [f"  napi_create_function(e, \"{f.name}\", {len(f.name)}, n_{f.name}, 0, &f); napi_set_named_property(e, exports, \"{f.name}\", f);" for f in self.funcs if f.name not in ins]
        if ins:
            c += [f"  val args[2], js, out; napi_create_function(e, \"raw\", 3, n_raw, 0, &args[0]); args[1] = exports; napi_create_string_utf8(e, CODE, {len(code)}, &js);",
                  "  if (napi_run_script(e, js, &f) || napi_call_function(e, exports, f, 2, args, &out)) return 0;"]
        c += ["  return exports; }", ""]
        src, out = os.path.join(d, "node.c"), os.path.join(d, "out.node")
        with open(src, "w") as f:
            f.write("\n".join(c))
        flags = ["-undefined", "dynamic_lookup", "-Wl,-rpath,@loader_path"] if sys.platform == "darwin" else ["-Wl,-rpath,$ORIGIN", "-lm"]
        r = subprocess.run(["clang", "-O2", "-shared", "-fPIC", "-w", "-fvisibility=hidden", src, lib_path, "-o", out] + flags, capture_output=True, text=True)
        if r.returncode:
            raise UlfError("the Node file could not be built. This is a bug in ulf, please report it:\n" + r.stderr[:1500], 0, "internal")
        with open(out, "rb") as f:
            return f.read()
