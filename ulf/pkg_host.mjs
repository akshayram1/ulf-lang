// The helper of a program that uses npm packages. pkg.c starts it; it does what each message says, and answers.
import fs from "node:fs"
import util from "node:util"
import { syncBuiltinESMExports } from "node:module"
import { Writable } from "node:stream"
import { Console } from "node:console"

const KNOWN = "@KNOWN@"
const objects = new Map(), modules = new Map()
class Stop { constructor(text) { this.text = text } }

// Node would make the output pipe non-blocking, and the program itself writes to the same pipe. So packages write right away, in order.
for (const [name, fd] of [["stdout", 1], ["stderr", 2]]) {
  const put = (data) => { for (let at = 0; at < data.length;) { try { at += fs.writeSync(fd, data, at) } catch (e) { if (e.code !== "EAGAIN") return } } }
  const s = new Writable({ decodeStrings: true, write(data, _, done) { put(data); done() } })
  s.fd = fd
  Object.defineProperty(process, name, { configurable: true, enumerable: true, get: () => s })
}
globalThis.console = new Console({ stdout: process.stdout, stderr: process.stderr })
const home = process.env.ULF_CWD
if (home) process.chdir(home)
delete process.env.ULF_CWD
delete process.env.ULF_PACKAGES
// pkg.c gives the name of the program and its arguments. Packages must not see that this code came with -e: they would count the arguments differently.
process.execArgv = []
const parseArgs = util.parseArgs
util.parseArgs = (config = {}) => parseArgs({ ...config, args: config?.args ?? process.argv.slice(2) })
syncBuiltinESMExports()

async function load(name, part) {
  let m = modules.get(name)
  try {
    if (!m) modules.set(name, m = await import(name))
  } catch (e) {
    if (e?.code === "ERR_MODULE_NOT_FOUND" || e?.code === "ERR_PACKAGE_PATH_NOT_EXPORTED") throw new Stop(`${String(e.message).split("\n")[0].replace(/ imported from .*/, "")} (this is Node ${process.version})`)
    throw e
  }
  if (part === null) return { v: m }
  if (!(part in m)) throw new Stop(`the package '${name}' has no export named '${part}' (if that is a type, write: import { type ${part} })`)
  return { v: m[part] }
}

function parse(text) {  // JSON, where a number can also be NaN or Infinity
  if (!/NaN|Infinity/.test(text)) return JSON.parse(text)
  const odd = { NaN, Infinity, "-Infinity": -Infinity }, mark = "\u0001number"
  return JSON.parse(text.replace(/"(?:[^"\\]|\\.)*"|-?Infinity|NaN/g, (m) => m[0] === '"' ? m : JSON.stringify({ [mark]: m })),
    (_, v) => v && typeof v === "object" && mark in v ? odd[v[mark]] : v)
}

function value(kind, data) {
  const whole = (n) => { if (!Number.isSafeInteger(Number(n))) throw new Stop("this whole number is too big for a JavaScript number"); return Number(n) }
  switch (kind) {
    case 1: return objects.get(Number(data.readBigInt64LE()))
    case 2: return whole(data.readBigInt64LE())
    case 3: return data.readBigInt64LE() !== 0n
    case 4: return data.toString("utf8")
    case 5: return parse(data.toString("utf8"))
    case 6: return data.readDoubleLE()
    case 9: return new Map(Object.entries(parse(data.toString("utf8"))))
  }
  const own = data.buffer.slice(data.byteOffset, data.byteOffset + data.length)
  return kind === 7 ? Array.from(new Float64Array(own)) : Array.from(new BigInt64Array(own), whole)
}

const OPS = {
  "+": (a, b) => a + b, "-": (a, b) => a - b, "*": (a, b) => a * b, "/": (a, b) => a / b, "%": (a, b) => a % b, "**": (a, b) => a ** b,
  "&": (a, b) => a & b, "|": (a, b) => a | b, "^": (a, b) => a ^ b, "<<": (a, b) => a << b, ">>": (a, b) => a >> b, ">>>": (a, b) => a >>> b,
  "==": (a, b) => a == b, "!=": (a, b) => a != b, "===": (a, b) => a === b, "!==": (a, b) => a !== b,
  "<": (a, b) => a < b, "<=": (a, b) => a <= b, ">": (a, b) => a > b, ">=": (a, b) => a >= b,
}

async function work(t, vals) {
  if (typeof t === "number") return { v: vals[t] }
  const [k, a, b, c, d] = t, ev = (x) => work(x, vals)
  const all = async (xs) => { const out = []; for (const x of xs) out.push((await ev(x)).v); return out }
  const box = (v) => ({ v })  // an answer inside a box: 'await' must not touch a promise that the program did not await
  switch (k) {
    case "each": return box([...(await ev(a)).v])
    case "c": return box(a)
    case "undef": return box(undefined)
    case "m": return load(a, b)
    case "a": return box((await ev(a)).v[b])
    case "x": { const o = (await ev(a)).v; return box(o[(await ev(b)).v]) }
    case "call": { const f = (await ev(a)).v, args = await all(b); return box(callable(f, "this value")(...args)) }
    case "meth": { const o = (await ev(a)).v, f = o[b], args = await all(c); callable(f, `.${b}`); return box(Reflect.apply(f, o, args)) }
    case "new": { const f = (await ev(a)).v, args = await all(b); return box(new (callable(f, "this value"))(...args)) }
    case "wait": return box(await (await ev(a)).v)
    case "op": { const x = (await ev(b)).v; return box(OPS[a](x, (await ev(c)).v)) }
    case "un": { const x = (await ev(b)).v; return box(a === "-" ? -x : ~x) }
    case "list": return box(await all(a))
    case "obj": { const o = {}; for (const [n, x] of Object.entries(a)) Object.defineProperty(o, n, { value: (await ev(x)).v, enumerable: true, configurable: true, writable: true }); return box(o) }
    case "set": { const o = (await ev(a)).v, i = (await ev(b)).v; o[i] = (await ev(c)).v; return box() }
    case "seta": { const o = (await ev(a)).v; o[b] = (await ev(c)).v; return box() }
    case "iset": { const o = (await ev(a)).v, i = (await ev(b)).v, old = o[i]; o[i] = OPS[c](old, (await ev(d)).v); return box() }
    case "iseta": { const o = (await ev(a)).v, old = o[b]; o[b] = OPS[c](old, (await ev(d)).v); return box() }
  }
  throw new Stop(`internal: ${k}`)
}
function callable(f, what) {
  if (typeof f !== "function") throw new Stop(`${what} is not a function in this package`)
  return f
}

const named = (v) => v === null ? "null" : Array.isArray(v) ? "a list" : typeof v === "object" ? (v.constructor?.name === "Object" ? "an object" : v.constructor?.name ?? "an object") : v === undefined ? "undefined" : `a ${typeof v}`
function fit(v, want, shown) {  // nothing is changed on the way: what is not exactly this type stops the program
  const wrong = (tip = "") => { throw new Stop(`the package gave ${v instanceof Promise ? "a Promise" : named(v)} here, not ${shown}${v instanceof Promise ? " (write 'await' before it)" : tip}`) }
  if (want === "f64") return typeof v === "number" ? v : wrong()
  if (want === "i64") return typeof v !== "number" ? wrong() : Number.isSafeInteger(v) && !Object.is(v, -0) ? v : wrong(`: it is ${Object.is(v, -0) ? "-0" : v}`)
  if (want === "bool") return typeof v === "boolean" ? v : wrong()
  if (want === "str") return typeof v === "string" ? clean(v) : wrong()
  if (want[0] === "opt") return v === (want[2] ? undefined : null) ? null : fit(v, want[1], shown)
  if (want[0] === "list") return Array.isArray(v) ? Array.from(v, (x) => fit(x, want[1], `${want[2]} in ${shown}`)) : wrong()
  if (!(v instanceof Map)) wrong()
  return new Map(Array.from(v, ([k, x]) => [fit(k, "str", `string as a key of ${shown}`), fit(x, want[1], `${want[2]} in ${shown}`)]))
}
function clean(s) {
  if (/[\uD800-\uDFFF]/.test(s) && Buffer.from(s, "utf8").toString("utf8") !== s) throw new Stop("the package gave a text with half a character in it")
  return s
}
function json(v, want) {  // a float always has a point, so it is read as one
  if (v === null) return "null"
  if (want === "f64") return Object.is(v, -0) ? "-0.0" : Number.isInteger(v) && Math.abs(v) < 1e21 ? `${v}.0` : String(v)
  if (want[0] === "opt") return json(v, want[1])
  if (want[0] === "list") return `[${v.map((x) => json(x, want[1])).join(",")}]`
  if (want[0] === "dict") return `{${Array.from(v, ([k, x]) => `${JSON.stringify(k)}:${json(x, want[1])}`).join(",")}}`
  return JSON.stringify(v)
}
const num = (v) => { const b = Buffer.alloc(8); b.writeBigInt64LE(BigInt(v)); return b }
const flt = (v) => { const b = Buffer.alloc(8); b.writeDoubleLE(v); return b }

function answer(r, how, spot) {
  const [k, want, shown] = how
  switch (k) {
    case "keep": objects.set(spot, r)  // falls through
    case "void": return Buffer.alloc(0)
    case "bool": return num(r ? 1 : 0)
    case "len": return num(r.length)
    case "float": return flt(Number(r))
    case "str": return Buffer.from(clean(`${typeof r === "symbol" ? String(r) : r}`))
    case "log": return Buffer.from(clean(typeof r === "string" ? r : util.inspect(r)))
  }
  const v = fit(r, want, shown)
  if (want === "i64" || want === "bool") return num(v)
  if (want === "f64") return flt(v)
  if (want === "str") return Buffer.from(v)
  if (want[0] === "list" && want[1] === "f64") return Buffer.from(Float64Array.from(v).buffer)
  if (want[0] === "list" && want[1] === "i64") return Buffer.from(BigInt64Array.from(v, BigInt).buffer)
  return Buffer.from(json(v, want))
}

const line = (s) => Buffer.from(String(s).replaceAll("\0", "").replace(/\s+/g, " ").trim().slice(0, 600))
async function one(data) {
  const spot = Number(data.readBigInt64LE(0)), gone = Number(data.readBigInt64LE(8)), parts = []
  let at = 16
  for (let i = 0; i < gone; i++, at += 8) objects.delete(Number(data.readBigInt64LE(at)))
  while (at < data.length) {
    const n = Number(data.readBigInt64LE(at + 1))
    parts.push([data[at], data.subarray(at + 9, at + 9 + n)])
    at += 9 + n
  }
  try {
    const [how, tree, watched] = JSON.parse(parts.shift()[1].toString("utf8")), vals = parts.map((p) => value(...p))
    const r = (await work(tree, vals)).v
    watched.forEach((i) => {
      const [kind, raw] = parts[i]
      if ([5, 7, 8, 9].includes(kind) && !util.isDeepStrictEqual(value(kind, raw), vals[i]))
        throw new Stop("the package changed a list or object that the program gave it. ulf gives packages a copy, so the program would not see that. Give it a copy yourself: [...xs]")
    })
    return Buffer.concat([Buffer.from([0]), answer(r, how, spot)])
  } catch (e) {
    if (e instanceof Stop) return Buffer.concat([Buffer.from([2, 0, 0]), line(e.text)])
    if (!(e instanceof Error) && !util.types.isNativeError(e)) return Buffer.concat([Buffer.from([2, 0, 0]), line(`the package threw something that is not an Error: ${util.inspect(e)}`)])
    let kind = KNOWN.includes(e.name) ? e.name : "Error"
    for (let p = Object.getPrototypeOf(e); kind === "Error" && p; p = Object.getPrototypeOf(p)) if (KNOWN.includes(p.constructor?.name)) { kind = p.constructor.name; break }
    return Buffer.concat([Buffer.from([1]), Buffer.from(kind), Buffer.from([0]), Buffer.from(String(e.message).replaceAll("\0", "")), Buffer.from([0]), line(`the package threw ${e.name}: ${e.message}`)])
  }
}

function read(n) {
  const out = Buffer.alloc(n)
  for (let at = 0; at < n;) {
    const k = fs.readSync(3, out, at, Math.min(n - at, 1 << 20), null)
    if (!k) return null
    at += k
  }
  return out
}
for (;;) {
  const size = read(8), data = size && read(Number(size.readBigInt64LE()))
  if (!data) break
  const back = await one(data), first = num(back.length)
  for (const b of [first, back]) for (let at = 0; at < b.length;) at += fs.writeSync(3, b, at, Math.min(b.length - at, 1 << 20))
}
