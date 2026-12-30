// Made by ulf from arcade.ulf. Do not edit. Needs arcade.wasm in the same folder.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).
const _ulf = await (async () => {  // so no name in here can get in the way of a function
const got = await fetch(new URL("./arcade.wasm", import.meta.url))
if (!got.ok) throw new Error(`arcade.wasm could not be loaded (${got.status})`)
const program = await WebAssembly.compile(await got.arrayBuffer())
let app, place
function start() {
  app = new WebAssembly.Instance(program, {}).exports
  place = app.blood_alloc(8, 16) >>> 0
  if (!place) throw new Error("not enough memory")
}
start()
if (app.arcade_id_() !== 3524723025387533n) throw new Error("arcade.js and arcade.wasm come from different builds")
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
  if (rules && !works(app["arcade_rule_" + name], values)) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
  if (!works((...v) => app["arcade_call_" + name](...v, place, 1), values)) throw Object.assign(new Error(`${name}: division by zero, a number that does not fit, an overflow, or a failed assert`), { code: "ULF_STOPPED" })
  const out = new DataView(app.memory.buffer)[READ[answer]](place, true)
  return answer === "bool" ? out !== 0 : out
}

return [
  (...v) => call("points", v, [["gems", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: gems >= 0 && gems <= 99"),
  (...v) => call("DoubleScore", v, [["score", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: score >= 0 && score <= 2475"),
  (...v) => call("collect", v, [["gems", "whole", "-9223372036854775808", "9223372036854775807", true], ["bonus", "bool"]], "i64", "requires: gems >= 0 and gems <= 99"),
  (...v) => call("play", v, [["gems", "whole", "-9223372036854775808", "9223372036854775807", true], ["bonus", "bool"]], "i64", "requires: gems >= 0 && gems <= 99")
]
})()
const _0 = _ulf[0]
export { _0 as points }
const _1 = _ulf[1]
export { _1 as DoubleScore }
const _2 = _ulf[2]
export { _2 as collect }
const _3 = _ulf[3]
export { _3 as play }
