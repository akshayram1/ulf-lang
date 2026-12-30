// Made by ulf from fractal.ulf. Do not edit. Needs fractal.wasm in the same folder.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).
const _ulf = await (async () => {  // so no name in here can get in the way of a function
const got = await fetch(new URL("./fractal.wasm", import.meta.url))
if (!got.ok) throw new Error(`fractal.wasm could not be loaded (${got.status})`)
const program = await WebAssembly.compile(await got.arrayBuffer())
let app, place
function start() {
  app = new WebAssembly.Instance(program, {}).exports
  place = app.blood_alloc(8, 16) >>> 0
  if (!place) throw new Error("not enough memory")
}
start()
if (app.fractal_id_() !== 654519473855434n) throw new Error("fractal.js and fractal.wasm come from different builds")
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
  if (rules && !works(app["fractal_rule_" + name], values)) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
  if (!works((...v) => app["fractal_call_" + name](...v, place, 1), values)) throw Object.assign(new Error(`${name}: division by zero, a number that does not fit, an overflow, or a failed assert`), { code: "ULF_STOPPED" })
  const out = new DataView(app.memory.buffer)[READ[answer]](place, true)
  return answer === "bool" ? out !== 0 : out
}

return [
  (...v) => call("escape", v, [["cx", "float"], ["cy", "float"]], "i64", "")
]
})()
const _0 = _ulf[0]
export { _0 as escape }
