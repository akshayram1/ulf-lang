// Made by ulf from snake.ulf. Do not edit. Needs snake.wasm in the same folder.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).
const _ulf = await (async () => {  // so no name in here can get in the way of a function
const got = await fetch(new URL("./snake.wasm", import.meta.url))
if (!got.ok) throw new Error(`snake.wasm could not be loaded (${got.status})`)
const program = await WebAssembly.compile(await got.arrayBuffer())
let app, place, held = 0, size = 0
function start() {
  held = size = 0
  app = new WebAssembly.Instance(program, {}).exports
  place = app.blood_alloc(8, 16) >>> 0
  if (!place) throw new Error("not enough memory")
}
start()
if (app.snake_id_() !== 3954561581440839n) throw new Error("snake.js and snake.wasm come from different builds")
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
  if (rules && !works(app["snake_rule_" + name], values)) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
  if (!works((...v) => app["snake_call_" + name](...v, place, 1), values)) throw Object.assign(new Error(`${name}: division by zero, a number that does not fit, an overflow, or a failed assert`), { code: "ULF_STOPPED" })
  const out = new DataView(app.memory.buffer)[READ[answer]](place, true)
  return answer === "bool" ? out !== 0 : out
}


const LIMIT = 67108864, TYPES = {"Game": [["body", ["list", "i64"]], ["direction", "str"], ["food", "i64"], ["status", "str"]]}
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
    if (rules && !turn && !works(app["snake_rule_" + name], [at, bytes.length])) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
    try { state = app["snake_call_" + name](at, bytes.length, at + first, want) } catch { state = 0 }
    if (state !== 1 && state !== 2) { start(); throw Object.assign(new Error(`${name}: division by zero, a number that does not fit, an overflow, or a failed assert`), { code: "ULF_STOPPED" }) }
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

return [
  (...v) => send("start", v, [], ["rec", "Game"], ""),
  (...v) => send("next_food", v, [["body", ["list", "i64"]], ["seed", "i64"]], "i64", "requires: seed >= 0 and seed < 392"),
  (...v) => send("step", v, [["game", ["rec", "Game"]], ["turn", "str"], ["seed", "i64"]], ["rec", "Game"], "requires: len(game.body) > 0 and len(game.body) <= 392; requires: game.body[0] >= 0 and game.body[0] < 392; requires: seed >= 0 and seed < 392")
]
})()
const _0 = _ulf[0]
export { _0 as start }
const _1 = _ulf[1]
export { _1 as next_food }
const _2 = _ulf[2]
export { _2 as step }
