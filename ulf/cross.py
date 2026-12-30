"""Text, lists and types with fields on their way into a library and back.

Numbers and true/false go straight through (see library.py). Everything else is written into one row of bytes: the caller's side checks and writes all
inputs before anything runs, and the library reads them, checks the rules, and writes the answer the same way.
  numbers: their own size, lowest byte first. true/false: one byte. Text: its length in bytes (4 bytes), then UTF-8.
  a list: how many (4 bytes), then the items. A type with fields: its fields in order. 'T or nothing': one byte, then the value if there is one
The library frees all it used before it returns. An answer that has no room is not written: the call returns 2 and says how much room it needs.
"""
import json
import re

from .tree import BITS, FLOATS, HAS, RANGE, VALUE, held, is_opt, shown, tname

LIMIT = 64 << 20  # bytes, for all inputs of one call together, and for its answer
SIMPLE = {"bool", "f64", "f32", "i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "big"}  # these need no bytes


def stuck(ty, types, lang):
    """Why a value of this type cannot cross, or None."""
    if ty in SIMPLE or ty == "str":
        return None
    if is_opt(ty):
        return stuck(held(ty), types, lang)
    if ty.startswith("list["):
        return stuck(ty[5:-1], types, lang)
    if ty.startswith("rec:") and ty[4:] in types:
        for f, t in types[ty[4:]]:
            if "__h" in f or f == "__proto__":
                return f"it uses {tname(ty, lang)}, which has a part that JavaScript or Python would not see"
            why = stuck(t, types, lang)
            if why:
                return why
        return None
    return f"it uses {tname(ty, lang)}; only numbers, true/false, text, lists and types with such fields can cross over so far"


def kind(ty, types, lang, seen):
    """The type for the caller's side, as plain data. seen: collects the types with fields, {name: fields}."""
    if ty == "str":
        return "cstr" if lang == "c" else "str"  # text in C ends at the first \0, so C cannot be given one
    if ty in SIMPLE:
        return ty
    if is_opt(ty):
        return ["opt", kind(held(ty), types, lang, seen), ty[10] == "1"]
    if ty.startswith("list["):
        return ["list", kind(ty[5:-1], types, lang, seen)]
    name = ty[4:] + ("/c" if lang == "c" else "")
    if name not in seen:
        seen[name] = []
        seen[name] += [[shown(f), kind(t, types, lang, seen)] for f, t in types[ty[4:]]]
    return ["rec", name]


# ---- the library's side, in Blood

READ = r'''
fn ulf_x8(b: [u8], mut at: u64) -> u8 {
    let v: u8 = b[at]
    at = at + 1u64
    v
}
fn ulf_x16(b: [u8], mut at: u64) -> u16 {
    let r: std.bytes.Reader = std.bytes.Reader.new(b[at..at + 2u64])
    at = at + 2u64
    r.u16_le() ?? 0u16
}
fn ulf_x32(b: [u8], mut at: u64) -> u32 {
    let r: std.bytes.Reader = std.bytes.Reader.new(b[at..at + 4u64])
    at = at + 4u64
    r.u32_le() ?? 0u32
}
fn ulf_x64(b: [u8], mut at: u64) -> u64 {
    let r: std.bytes.Reader = std.bytes.Reader.new(b[at..at + 8u64])
    at = at + 8u64
    r.u64_le() ?? 0u64
}
fn ulf_xmany(b: [u8], mut at: u64) -> u64 {
    let n: u64 = ulf_x32(b, mut at).to_u64()
    assert n <= b.len() - at
    n
}
fn ulf_xtext(b: [u8], mut at: u64) -> str {
    let n: u64 = ulf_xmany(b, mut at)
    let from: u64 = at
    at = at + n
    try { std.text.from_utf8_slice(b[from..at])? } catch { std.Malformed { .. } => { assert false
        "" } }
}
fn ulf_xdone(out: std.bytes.Bytes, mut to: [u8]) -> i32 {
    if out.len() <= to.len() {
        let _ = std.slice.copy_bytes(mut to, out.view_of())
        return 1i32
    }
    let n: std.bytes.Bytes = std.bytes.Bytes.new()
    n.push_u64_le(out.len())
    let _ = std.slice.copy_bytes(mut to, n.view_of())
    2i32
}
'''


class Doors:
    """Writes the Blood functions that read and write each type, and one door for each function."""
    def __init__(self, emit):
        self.emit, self.names = emit, {}
        emit.w(READ, -1)

    def read(self, ty):
        """Blood code that reads one value."""
        if ty in RANGE:
            word = f"ulf_x{BITS[ty]}(b, mut at)"
            return word if ty == f"u{BITS[ty]}" else f"{word}.to_{'i64' if ty == 'big' else ty}()"
        if ty in FLOATS:
            return f"std.{ty}.from_bits(ulf_x{ty[1:]}(b, mut at))"
        return "ulf_x8(b, mut at) != 0u8" if ty == "bool" else "ulf_xtext(b, mut at)" if ty == "str" else f"ulf_xr{self.made(ty)}(b, mut at)"

    def write(self, ty, v):
        if ty in RANGE:
            u = f"u{BITS[ty]}"
            v = v if ty == u else f"{v}.to_{u}()"
            return f"out.push_byte({v})" if u == "u8" else f"out.push_{u}_le({v})"
        if ty in FLOATS:
            return f"out.push_u{ty[1:]}_le({v}.to_bits())"
        if ty == "bool":
            return f"out.push_byte(if {v} {{ 1u8 }} else {{ 0u8 }})"
        if ty == "str":
            return f"out.push_u32_le({v}.len().to_u32())\n    out.push_str({v})"
        return f"ulf_xw{self.made(ty)}(mut out, {v})"

    def made(self, ty):
        """The number of the two functions for this type."""
        from .emit import blood_type, zero
        if ty in self.names:
            return self.names[ty]
        types, b = self.emit.types, blood_type(ty)
        if ty.startswith("list["):
            item = ty[5:-1]
            get = [f"let v: {b} = Vec.with_capacity<{blood_type(item)}>(n)", "let i: u64 = 0u64", f"while i < n {{ v.push({self.read(item)})", "    i = i + 1u64 }", "v"]
            get = ["let n: u64 = ulf_xmany(b, mut at)"] + get
            put = ["out.push_u32_le(v.len().to_u32())", "let i: u64 = 0u64", f"while i < v.len() {{ {self.write(item, 'v[i]')}", "    i = i + 1u64 }"]
        elif is_opt(ty):
            t = held(ty)
            get = [f"if ulf_x8(b, mut at) == 0u8 {{ return {zero(ty, types)} }}", f"let v: {blood_type(t)} = {self.read(t)}", f"{b} {{ f_{HAS}: true, f_{VALUE}: v }}"]
            put = [f"if !v.f_{HAS} {{ out.push_byte(0u8)", "    return }", "out.push_byte(1u8)", self.write(t, f"v.f_{VALUE}")]
        else:
            fields = types[ty[4:]]
            get = [f"let x_{f}: {blood_type(t)} = {self.read(t)}" for f, t in fields] + [f"{b} {{ {', '.join(f'f_{f}: x_{f}' for f, _ in fields)} }}"]
            put = [self.write(t, f"v.f_{f}") for f, t in fields]
        k = self.names[ty] = len(self.names)
        self.emit.w(f"fn ulf_xr{k}(b: [u8], mut at: u64) -> {b} {{\n    " + "\n    ".join(get) + "\n}", -1)
        self.emit.w(f"fn ulf_xw{k}(mut out: std.bytes.Bytes, v: {b}) {{\n    " + "\n    ".join(put) + "\n}", -1)
        return k

    def door(self, f, symbol, rules):
        """Like Emit.outside, for a function with values that need bytes."""
        from .emit import blood_type
        e = self.emit
        e.f = type("Door", (), {"copied": [], "vars": {}, "params": f.params, "ret": f.ret, "lang": f.lang})
        read = [f"    let v_{p}: {blood_type(t)} = {self.read(t)}" for p, t in f.params]
        write = self.write(f.ret, "ulf_answer")
        start = ["    let at: u64 = 0u64", *read, "    assert at == b.len()"]
        deep = [(p, e.whole(t)) for p, t in f.given_types if not t.startswith("fit:")]
        checks = [(f"    assert {w}(v_{p})", f.line) for p, w in deep if w]
        checks += [(f"    assert {e.x(r)}", r.src_line) for r in rules]
        for name, end in ((symbol, None), (symbol.replace("_call_", "_rule_", 1), "    1i32\n}")):
            if end and not checks:
                break
            e.w(f'@export("{name}")\npub fn ulf_{"rule" if end else "door"}_{f.name}(b: [u8]{"" if end else ", mut to: [u8]"}) -> i32 {{', f.line)
            e.w("\n".join(start), f.line)
            for code, line in checks:
                e.w(code, line)
            e.w(end or f"    let ulf_answer: {blood_type(f.ret)} = f_{f.name}({', '.join('v_' + p for p, _ in f.params)})\n"
                       f"    let out: std.bytes.Bytes = std.bytes.Bytes.new()\n    {write}\n    ulf_xdone(out, mut to)\n}}", f.line)


# ---- the caller's side, in JavaScript. A web page and Node use the same code.

JS = r"""
const LIMIT = @LIMIT, TYPES = @TYPES
const LOW = { i8: -128, i16: -32768, i32: -2147483648, u8: 0, u16: 0, u32: 0 }, HIGH = { i8: 127, i16: 32767, i32: 2147483647, u8: 255, u16: 65535, u32: 4294967295 }
const STORE = { i8: "Int8", u8: "Uint8", i16: "Int16", u16: "Uint16", i32: "Int32", u32: "Uint32" }, SIZE = { i8: 1, u8: 1, i16: 2, u16: 2, i32: 4, u32: 4 }
const utf8 = new TextEncoder(), text = new TextDecoder("utf-8", { ignoreBOM: true, fatal: true })
class Wrong { constructor(type, must) { this.type = type; this.must = must; this.path = "" } }
const wrong = (type, must) => { throw new Wrong(type, must) }
function room(o, n) {
  if (o.at + n > LIMIT) throw new RangeError(`${o.name}: these values are too big (at most ${LIMIT / 1048576} MB together)`)
  if (o.at + n > o.bytes.length) {
    const more = new Uint8Array(Math.max(2 * o.bytes.length, o.at + n))
    more.set(o.bytes)
    o.bytes = more
    o.view = new DataView(more.buffer)
  }
  o.at += n
  return o.at - n
}
function put(o, v, kind) {
  if (kind === "str" || kind === "cstr") {
    if (typeof v !== "string") wrong(TypeError, "a string")
    if (/[\ud800-\udfff]/u.test(v)) wrong(RangeError, "text without half characters (a lone surrogate)")
    if (kind === "cstr" && v.includes("\0")) wrong(RangeError, "text without \\0, because text in C ends there")
    if (v.length > LIMIT) room(o, v.length)
    const b = utf8.encode(v), at = room(o, 4 + b.length)
    o.view.setUint32(at, b.length, true)
    o.bytes.set(b, at + 4)
  } else if (kind === "bool") {
    if (typeof v !== "boolean") wrong(TypeError, "true or false")
    const at = room(o, 1)
    o.view.setUint8(at, v ? 1 : 0)
  } else if (kind === "f64" || kind === "f32") {
    if (typeof v !== "number") wrong(TypeError, "a number")
    const at = room(o, kind === "f64" ? 8 : 4)
    if (kind === "f64") o.view.setFloat64(at, v, true); else o.view.setFloat32(at, v, true)
  } else if (kind in LOW) {
    if (typeof v !== "number") wrong(TypeError, "a number")
    if (!Number.isInteger(v)) wrong(RangeError, "a whole number")
    if (v < LOW[kind] || v > HIGH[kind]) wrong(RangeError, "inside the limits of its type")
    const at = room(o, SIZE[kind])
    o.view["set" + STORE[kind]](at, v, true)
  } else if (typeof kind === "string") {
    if (typeof v !== "number" && typeof v !== "bigint") wrong(TypeError, "a number")
    if (typeof v === "number" && !Number.isInteger(v)) wrong(RangeError, "a whole number")
    if (Number.isSafeInteger(v) && (v >= 0 || kind !== "u64")) {  // the usual case, without making a bigint
      const at = room(o, 8)
      o.view.setUint32(at, v >>> 0, true)
      o.view.setInt32(at + 4, Math.floor(v / 4294967296), true)
      return
    }
    const n = typeof v === "bigint" ? v : wrong(RangeError, "inside the limits of its type")
    if ((kind === "u64" ? BigInt.asUintN(64, n) : BigInt.asIntN(64, n)) !== n) wrong(RangeError, "inside the limits of its type")
    const at = room(o, 8)
    o.view.setBigUint64(at, BigInt.asUintN(64, n), true)
  } else if (kind[0] === "list") {
    if (!Array.isArray(v)) wrong(TypeError, "an array")
    const n = v.length
    if (n > LIMIT) room(o, n)
    const at = room(o, 4)
    o.view.setUint32(at, n, true)
    let i = 0
    try { for (; i < n; i++) put(o, v[i], kind[1]) } catch (e) { if (e instanceof Wrong) e.path = `[${i}]` + e.path; throw e }
  } else if (kind[0] === "opt") {
    const none = kind[2] ? undefined : null
    const at = room(o, 1)
    o.view.setUint8(at, v === none ? 0 : 1)
    if (v === none) return
    if (v === null || v === undefined) wrong(TypeError, `a value or ${none}`)
    put(o, v, kind[1])
  } else {
    if (typeof v !== "object" || v === null || Array.isArray(v)) wrong(TypeError, "an object")
    for (const [name, type] of TYPES[kind[1]]) {
      try {
        const x = v[name]
        if (x === undefined && !(type[0] === "opt" && type[2])) wrong(TypeError, "there (this field is missing)")
        put(o, x, type)
      } catch (e) { if (e instanceof Wrong) e.path = "." + name + e.path; throw e }
    }
  }
}
function pack(name, given, kinds) {
  if (given.length !== kinds.length) throw new TypeError(`${name} takes ${kinds.length} value(s)`)
  const o = { name, at: 0, bytes: new Uint8Array(256) }
  o.view = new DataView(o.bytes.buffer)
  kinds.forEach(([label, kind], i) => {
    try { put(o, given[i], kind) } catch (e) { throw e instanceof Wrong ? new e.type(`${label}${e.path} must be ${e.must}`) : e }
  })
  return o.bytes.subarray(0, o.at)
}
function take(o, kind) {
  const at = o.at
  if (kind === "str" || kind === "cstr") {
    const n = o.view.getUint32(at, true)
    o.at += 4 + n
    return text.decode(o.bytes.subarray(at + 4, at + 4 + n))
  }
  if (kind === "bool") { o.at += 1; return o.view.getUint8(at) !== 0 }
  if (kind === "f64") { o.at += 8; return o.view.getFloat64(at, true) }
  if (kind === "f32") { o.at += 4; return o.view.getFloat32(at, true) }
  if (kind in LOW) { o.at += SIZE[kind]; return o.view["get" + STORE[kind]](at, true) }
  if (typeof kind === "string") { o.at += 8; return kind === "u64" ? o.view.getBigUint64(at, true) : o.view.getBigInt64(at, true) }
  if (kind[0] === "list") {
    const n = o.view.getUint32(at, true), out = []
    o.at += 4
    for (let i = 0; i < n; i++) out.push(take(o, kind[1]))
    return out
  }
  if (kind[0] === "opt") { o.at += 1; return o.view.getUint8(at) ? take(o, kind[1]) : kind[2] ? undefined : null }
  const out = {}
  for (const [name, type] of TYPES[kind[1]]) {
    const x = take(o, type)
    if (x !== undefined) out[name] = x
  }
  return out
}
const unpack = (bytes, kind) => take({ at: 0, bytes, view: new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength) }, kind)
const wants = {}  // how much room the last answer of each function needed
const tooBig = name => Object.assign(new Error(`${name}: the answer is too big (at most ${LIMIT / 1048576} MB)`), { code: "ULF_STOPPED" })
"""

# The page's own part: where the bytes go. A stop throws the whole memory away, so nothing of it is left over.
WEB_JS = r"""
function space(n) {
  if (n <= size) return held
  if (size) app.blood_free(held, size)
  size = 0
  try { held = app.blood_alloc(n, 16) >>> 0 } catch { held = 0 }
  if (!held) { start(); throw Object.assign(new Error("not enough memory"), { code: "ULF_STOPPED" }) }
  size = n
  return held
}
function send(name, given, kinds, answer, rules) {
  const bytes = pack(name, given, kinds), first = bytes.length + 15 & ~15
  let want = wants[name] || 1024, state = 2
  for (let turn = 0; state === 2; turn++) {
    const at = space(first + want)
    new Uint8Array(app.memory.buffer, at, bytes.length).set(bytes)
    if (rules && !turn && !works(app["@LIB_rule_" + name], [at, bytes.length])) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
    try { state = app["@LIB_call_" + name](at, bytes.length, at + first, want) } catch { state = 0 }
    if (state !== 1 && state !== 2) { start(); throw Object.assign(new Error(`${name}: @OTHER`), { code: "ULF_STOPPED" }) }
    const out = new Uint8Array(app.memory.buffer, at + first, want)
    if (state === 1) {
      const got = unpack(out, answer)
      if (app.memory.buffer.byteLength > 33554432) start()  // the memory of a page never gets smaller, so after very big values take a new one
      return got
    }
    const need = Number(new DataView(out.buffer, out.byteOffset, 8).getBigUint64(0, true))
    if (need > LIMIT) { start(); throw tooBig(name) }
    want = need
    wants[name] = Math.min(need + (need >> 2), 1048576)
  }
}
"""

# Node: the add-on has one C function for this, raw(which function, only its rules?, input bytes, room for the answer).
NODE_JS = r"""
function send(which, name, given, kinds, answer) {
  const bytes = pack(name, given, kinds)
  let out = new Uint8Array(wants[name] || 1024)
  if (raw(which, bytes, out) === 2) {
    const need = Number(new DataView(out.buffer).getBigUint64(0, true))
    if (need > LIMIT) throw tooBig(name)
    wants[name] = Math.min(need + (need >> 2), 1048576)
    out = new Uint8Array(need)
    raw(which, bytes, out)
  }
  return unpack(out, answer)
}
"""


def js(code, seen): return code.replace("@LIMIT", str(LIMIT)).replace("@TYPES", json.dumps(seen))


# ---- TypeScript

TS = {"bool": "boolean", "str": "string", "cstr": "string", "i64": "bigint", "u64": "bigint", "big": "bigint"}


def interfaces(kinds_in, kinds_out, seen, taken):
    """(function kind -> TypeScript type, the interfaces). A whole number of 64 bits can go in as number or bigint and comes back as bigint, so a type that has one
    gets two interfaces: NAME for what comes back, and NAMEInput for what can go in."""
    names, taken = {}, set(taken)
    for n in sorted(seen):  # NAME comes before NAME/c, the same type used by C
        name = shown(n.split("/")[0])
        if n.split("/")[0] in names:
            names[n] = names[n.split("/")[0]]
            continue
        while name in taken:
            name += "_"
        taken |= {name, name + "Input"}
        names[n] = name

    def wide(k):
        return k in ("i64", "u64", "big") or not isinstance(k, str) and (any(wide(t) for _, t in seen[k[1]]) if k[0] == "rec" else wide(k[1]))

    def ts(k, back):
        if isinstance(k, str):
            return "number | bigint" if wide(k) and not back else TS.get(k, "number")
        if k[0] == "rec":
            return names[k[1]] + ("" if back or not wide(k) else "Input")
        inner = ts(k[1], back)
        if k[0] == "list":
            return (f"({inner})" if "|" in inner else inner) + "[]"
        return f"{inner} | {'undefined' if k[2] else 'null'}"
    out, todo = {}, [(k, False) for k in kinds_in] + [(k, True) for k in kinds_out]
    while todo:
        k, back = todo.pop(0)
        if isinstance(k, str):
            continue
        if k[0] != "rec":
            todo.append((k[1], back))
        elif ts(k, back) not in out:
            out[ts(k, back)] = "{ " + "; ".join(f"{f}{'?' if t[0] == 'opt' and t[2] else ''}: {ts(t, back)}" for f, t in seen[k[1]]) + " }"
            todo += [(t, back) for _, t in seen[k[1]]]
    return ts, [f"export interface {n} {b}" for n, b in sorted(out.items())]


# ---- Python

PY = r'''
_LIMIT, _FORM = @LIMIT, {'i8': 'b', 'u8': 'B', 'i16': 'h', 'u16': 'H', 'i32': 'i', 'u32': 'I', 'i64': 'q', 'u64': 'Q', 'big': 'q', 'f64': 'd', 'f32': 'f', 'bool': '?'}
_RANGE = @RANGE
_wants = {}  # how much room the last answer of each function needed


def _simple(v, kind, name):
    if kind == 'bool':
        return _truth(v, name)
    if kind == 'f32':
        return _c.c_float(_decimal(v, name)).value  # rounded as C does it, also when it is too big
    return _decimal(v, name) if kind == 'f64' else _whole(v, *_RANGE[kind], name)


def _put(out, v, kind, name):
    if _b.len(out) > _LIMIT:
        raise _b.OverflowError(f'{name}: the values are too big here (at most {_LIMIT >> 20} MB together)')
    if kind in ('str', 'cstr'):
        if not _b.isinstance(v, _b.str):
            raise _b.TypeError(f'{name} must be text, not {_b.type(v).__name__}')
        try:
            b = v.encode('utf-8')
        except _b.UnicodeEncodeError:
            raise _b.ValueError(f'{name} must be text without half characters (a lone surrogate)') from None
        if kind == 'cstr' and '\0' in v:
            raise _b.ValueError(f'{name} must be text without \\0, because text in C ends there')
        if _b.len(b) > _LIMIT:
            raise _b.OverflowError(f'{name} is too big (at most {_LIMIT >> 20} MB)')
        out += _struct.pack('<I', _b.len(b)) + b
    elif _b.isinstance(kind, _b.str):
        out += _struct.pack('<' + _FORM[kind], _simple(v, kind, name))
    elif kind[0] == 'list':
        if not _b.isinstance(v, (_b.list, _b.tuple)):
            raise _b.TypeError(f'{name} must be a list, not {_b.type(v).__name__}')
        v = _b.list(v)
        if _b.len(v) > _LIMIT:
            raise _b.OverflowError(f'{name} is too big (at most {_LIMIT >> 20} MB)')
        out += _struct.pack('<I', _b.len(v))
        if _b.isinstance(kind[1], _b.str) and kind[1] in _FORM:
            out += _struct.pack(f'<{_b.len(v)}{_FORM[kind[1]]}', *[_simple(x, kind[1], f'{name}[{i}]') for i, x in _b.enumerate(v)])
        else:
            for i, x in _b.enumerate(v):
                _put(out, x, kind[1], f'{name}[{i}]')
    elif kind[0] == 'opt':
        out += b'\0' if v is None else b'\1'
        if v is not None:
            _put(out, v, kind[1], name)
    else:
        cls, fields = _TYPES[kind[1]]
        if not _b.isinstance(v, cls):
            raise _b.TypeError(f'{name} must be {cls.__name__}, not {_b.type(v).__name__}')
        for f, k in fields:
            _put(out, _b.getattr(v, f), k, f'{name}.{f}')


def _take(b, at, kind):
    if kind in ('str', 'cstr'):
        n = at + 4 + _struct.unpack_from('<I', b, at)[0]
        return b[at + 4:n].decode('utf-8'), n
    if _b.isinstance(kind, _b.str):
        return _struct.unpack_from('<' + _FORM[kind], b, at)[0], at + _struct.calcsize('<' + _FORM[kind])
    if kind[0] == 'opt':
        return _take(b, at + 1, kind[1]) if b[at] else (None, at + 1)
    if kind[0] == 'list':
        n, out = _struct.unpack_from('<I', b, at)[0], []
        at += 4
        if _b.isinstance(kind[1], _b.str) and kind[1] in _FORM:
            form = f'<{n}{_FORM[kind[1]]}'
            return _b.list(_struct.unpack_from(form, b, at)), at + _struct.calcsize(form)
        for _ in _b.range(n):
            x, at = _take(b, at, kind[1])
            out.append(x)
        return out, at
    cls, fields = _TYPES[kind[1]]
    got = []
    for _, k in fields:
        x, at = _take(b, at, k)
        got.append(x)
    return cls(*got), at


def _send(name, call, rule, rules, kinds, answer, values):
    data = _b.bytearray()
    for (label, kind), v in _b.zip(kinds, values):
        _put(data, v, kind, label)
    if _b.len(data) > _LIMIT:
        raise _b.OverflowError(f'{name}: these values are too big (at most {_LIMIT >> 20} MB together)')
    data, want = _b.bytes(data), _wants.get(name, 1024)
    while True:
        out = (_c.c_char * want)()
        state = call(data, _b.len(data), out, want)
        if state == 1:
            return _take(out.raw, 0, answer)[0]
        if state != 2:
            message = _message()
            _fail(name, message, rule is not None and rule(data, _b.len(data)) != 1, rules)
        want = _struct.unpack_from('<Q', out.raw)[0]
        if want > _LIMIT:
            raise Stopped(f'{name}: the answer is too big (at most {_LIMIT >> 20} MB)')
        _wants[name] = _b.min(want + want // 4, 1 << 20)
'''


def py_code():
    return PY.replace("@LIMIT", str(LIMIT)).replace("@RANGE", repr({t: RANGE[t] for t in SIMPLE if t in RANGE}))
