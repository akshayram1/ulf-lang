// Made by ulf from checkout.ulf. Do not edit. Needs checkout.wasm in the same folder.
// Errors have a code: ULF_REFUSED (a 'requires' rule) or ULF_STOPPED (for example overflow).
const _ulf = await (async () => {  // so no name in here can get in the way of a function
const got = await fetch(new URL("./checkout.wasm", import.meta.url))
if (!got.ok) throw new Error(`checkout.wasm could not be loaded (${got.status})`)
const program = await WebAssembly.compile(await got.arrayBuffer())
let app, place
function start() {
  app = new WebAssembly.Instance(program, {}).exports
  place = app.blood_alloc(8, 16) >>> 0
  if (!place) throw new Error("not enough memory")
}
start()
if (app.checkout_id_() !== 866379962813293n) throw new Error("checkout.js and checkout.wasm come from different builds")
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
  if (rules && !works(app["checkout_rule_" + name], values)) throw Object.assign(new RangeError(`${name}: ${rules}`), { code: "ULF_REFUSED" })
  if (!works((...v) => app["checkout_call_" + name](...v, place, 1), values)) throw Object.assign(new Error(`${name}: division by zero, a number that does not fit, an overflow, or a failed assert`), { code: "ULF_STOPPED" })
  const out = new DataView(app.memory.buffer)[READ[answer]](place, true)
  return answer === "bool" ? out !== 0 : out
}

return [
  (...v) => call("line_total", v, [["price", "whole", "-9223372036854775808", "9223372036854775807", true], ["count", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: price >= 0 and price <= 100000000; requires: count >= 0 and count <= 1000"),
  (...v) => call("add_item", v, [["subtotal", "whole", "-9223372036854775808", "9223372036854775807", true], ["price", "whole", "-9223372036854775808", "9223372036854775807", true], ["count", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: subtotal >= 0 and subtotal <= 5000000000000; requires: price >= 0 and price <= 100000000; requires: count >= 1 and count <= 1000"),
  (...v) => call("after_coupon", v, [["subtotal", "whole", "-9223372036854775808", "9223372036854775807", true], ["coupon", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: subtotal >= 0 and subtotal <= 5000000000000; requires: coupon >= 0 and coupon <= 100000000"),
  (...v) => call("tax_on", v, [["amount", "whole", "-9223372036854775808", "9223372036854775807", true], ["percent", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: amount >= 0 and amount <= 5000000000000; requires: percent >= 0 and percent <= 100"),
  (...v) => call("delivery_for", v, [["amount", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: amount >= 0"),
  (...v) => call("to_pay", v, [["amount", "whole", "-9223372036854775808", "9223372036854775807", true], ["tax", "whole", "-9223372036854775808", "9223372036854775807", true], ["delivery", "whole", "-9223372036854775808", "9223372036854775807", true]], "i64", "requires: amount >= 0 and amount <= 5000000000000; requires: tax >= 0 and tax <= amount; requires: delivery >= 0 and delivery <= 4000")
]
})()
const _0 = _ulf[0]
export { _0 as line_total }
const _1 = _ulf[1]
export { _1 as add_item }
const _2 = _ulf[2]
export { _2 as after_coupon }
const _3 = _ulf[3]
export { _3 as tax_on }
const _4 = _ulf[4]
export { _4 as delivery_for }
const _5 = _ulf[5]
export { _5 as to_pay }
