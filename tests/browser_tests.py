"""ulf build --lib --target browser, called from JavaScript. Needs wasm-ld, and Node to run the module.
Usage: browser_tests.py [folder with finished libraries]   (to build on one computer and run on another: browser_tests.py --build FOLDER)"""
import json, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]
sys.dont_write_bytecode = True
from lib_tests import SRC, ulf

JS = r"""
import http from "http"; import fs from "fs"
const s = http.createServer((q, r) => r.end(fs.readFileSync(process.argv[1] + q.url))).listen(0, "127.0.0.1", async () => {
  const at = `http://127.0.0.1:${s.address().port}/`, text = fs.readFileSync(process.argv[1] + "/calc.js", "utf8").replace("import.meta.url", JSON.stringify(at))
  const c = await import("data:text/javascript," + encodeURIComponent(text))
  const t = (f, ...a) => { try { return String(c[f](...a)) } catch (e) { return e.code || e.name } }
  console.log(JSON.stringify([t("total", 5), t("total", -1), t("total", 5n), t("pick", 1), t("pick", 9), t("pick", 2), t("half", 5, true), t("half", 5, false), t("half", 5, 1),
    t("is_even", 4), t("is_even", 7), t("add", 2, 3), t("add", 2147483647, 1), t("add", 2147483648, 1), t("add", 1.5, 1), t("add", "1", 1), t("add", 1),
    t("big", 18446744073709551615n), t("big", -1), t("tiny", -128, 65535), t("tiny", 128, 0), t("thin", 5), t("total", 2 ** 60), t("total", NaN), t("total", 1000000)]))
  s.close()
})
"""
# In C, overflow of int stops in ulf. The last answer shows that the module still works after stops.
WANT = ["10", "ULF_REFUSED", "10", "20", "ULF_STOPPED", "30", "2.5", "5", "TypeError", "true", "false", "5", "ULF_STOPPED", "RangeError", "RangeError", "TypeError", "TypeError",
        "18446744073709551615", "RangeError", "-128", "RangeError", "2.5", "RangeError", "RangeError", "499999500000"]


# Text, lists and types with fields. lib_tests.py asks the same of the Python and Node files.
SHOP = """use python
from dataclasses import dataclass

# always: value >= 1 and value <= 12
Month = int

@dataclass
class Item:
    name: str
    price: int
    tags: list[str]
    note: str | None

# always: low <= high
@dataclass
class Span:
    low: int
    high: int

@dataclass
class Shop:
    items: list[Item]
    month: Month
    open: bool
    span: Span

# requires: len(name) > 0 and len(name) <= 5
def hello(name: str) -> str:
    return "hi " + name

def size(s: str) -> int:
    return len(s)

# requires: len(xs) >= 1
def biggest(xs: list[int]) -> int:
    b = xs[0]
    for x in xs:
        if x > b:
            b = x
    return b

def evens(n: int) -> list[int]:
    out: list[int] = []
    for i in range(n):
        out.append(i * 2)
    return out

def back(s: Shop) -> Shop:
    out: list[Item] = []
    for x in s.items:
        out.append(Item(x.name, x.price, [t for t in x.tags], x.note))
    return Shop(out, s.month, s.open, Span(s.span.low, s.span.high))

def items(names: list[str]) -> list[Item]:
    return [Item(n, len(n), [n, n], None) for n in names]

def total(items: list[Item]) -> int:
    t = 0
    for x in items:
        t += x.price
    return t

def months(ms: list[Month]) -> int:
    return len(ms)

def halves(xs: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for x in xs:
        out.append([y / 2 for y in x])
    return out

def flip(xs: list[bool]) -> list[bool]:
    return [not x for x in xs]

def maybe(s: str | None) -> str | None:
    return s

def at(xs: list[str], i: int) -> str:
    return xs[i]

def fetch(a: int) -> int:
    return a + 1

def fill(xs: list[int]) -> int:
    xs[0] = 1
    return 1

def lookup(d: dict[str, int]) -> int:
    return len(d)

use js
function length(s: string): int { return s.length }
type Opt = { a: number; b?: string }
function opt(o: Opt): Opt { return { a: o.a + 1, b: o.b } }

use csharp
static int Start(string s) { return s.Length; }

use c
#include <string.h>
int bytes(const char *s) { return (int)strlen(s); }
// requires: n >= 1 && xs[0] > 0
float half(float *xs, int n) { return xs[0] / 2; }
typedef struct { signed char a; unsigned long b; float c; unsigned short d; } P;
P twist(P p) { p.d = p.a < 0; return p; }
"""
TYPES = """export interface Item { name: string; price: bigint; tags: string[]; note: string | null }
export interface ItemInput { name: string; price: number | bigint; tags: string[]; note: string | null }
export interface Opt { a: number; b?: string | undefined }
export interface P { a: number; b: bigint; c: number; d: number }
export interface PInput { a: number; b: number | bigint; c: number; d: number }
export interface Shop { items: Item[]; month: bigint; open: boolean; span: Span }
export interface ShopInput { items: ItemInput[]; month: number | bigint; open: boolean; span: SpanInput }
export interface Span { low: bigint; high: bigint }
export interface SpanInput { low: number | bigint; high: number | bigint }
export function hello(name: string): string;
export function size(s: string): bigint;
export function biggest(xs: (number | bigint)[]): bigint;
export function evens(n: number | bigint): bigint[];
export function back(s: ShopInput): Shop;
export function items(names: string[]): Item[];
export function total(items: ItemInput[]): bigint;
export function months(ms: (number | bigint)[]): bigint;
export function halves(xs: number[][]): number[][];
export function flip(xs: boolean[]): boolean[];
export function maybe(s: string | null): string | null;
export function at(xs: string[], i: number | bigint): string;
export function fetch(a: number | bigint): bigint;
export function length(s: string): bigint;
export function opt(o: Opt): Opt;
export function Start(s: string): number;
export function bytes(s: string): number;
export function half(xs: number[], n: number): number;
export function twist(p: PInput): P;
"""
# Needs c (the module). Leaves the list of everything that is wrong in `wrong`.
CALLS = r"""
const show = v => JSON.stringify(v, (k, x) => typeof x === "bigint" ? x + "n" : x === undefined ? "undefined" : Object.is(x, -0) ? "-0" : typeof x === "number" && !Number.isFinite(x) ? String(x) : x)
const t = (f, ...a) => { try { return show(c[f](...a)) } catch (e) { return (e.code || e.name) + ": " + e.message } }
const wrong = [], is = (got, want) => { count++; if (got !== want && !(want.endsWith("...") && got.startsWith(want.slice(0, -3)))) wrong.push([got, want]) }
let count = 0
const item = (o = {}) => ({ name: "a", price: 5, tags: ["x", "y"], note: null, ...o }), shop = (o = {}) => ({ items: [item(), item({ name: "\u00fc\ud83d\ude00", price: 7n, note: "n" })], month: 3, open: true, span: { low: 1, high: 2 }, ...o })
const S = "\ufeffa\u00f1\ud83d\ude00"  // the first character is one that decoders like to swallow
is(t("hello", "bob"), '"hi bob"')
is(t("hello", ""), "ULF_REFUSED: hello: requires: len(name) > 0 and len(name) <= 5")
is(t("hello", "\ud83d\ude00".repeat(5)), show("hi " + "\ud83d\ude00".repeat(5)))
is(t("hello", "a\ud800"), "RangeError: name must be text without half characters (a lone surrogate)")
is(t("hello", "\ude00\ud83d"), "RangeError: name must be text without half...")
is(t("hello", 5), "TypeError: name must be a string"); is(t("hello", null), "TypeError: name must be a string"); is(t("hello", new String("a")), "TypeError: name must be a string")
is(t("hello"), "TypeError: hello takes 1 value(s)"); is(t("hello", "a", "b"), "TypeError: hello takes 1 value(s)")
// how long a text is depends on the language: characters, UTF-16 units, or bytes
is(t("size", S), '"4n"'); is(t("length", S), '"5n"'); is(t("Start", S), "5"); is(t("bytes", S), "10"); is(t("bytes", "a\0b"), "RangeError: s must be text without \\0, because text in C ends there")
is(t("size", "a\0b"), '"3n"'); is(t("at", [S, "b"], 0), show(S)); is(t("at", ["a", "b"], -1), '"b"'); is(t("at", ["a"], 5), "ULF_STOPPED: at: ..."); is(t("at", [], 0), "ULF_STOPPED: at: ...")
is(t("biggest", [1, 5n, -3]), '"5n"'); is(t("biggest", []), "ULF_REFUSED: biggest: requires: len(xs) >= 1")
for (const x of [0, -1, 2 ** 31, -(2 ** 31), 2 ** 32, -(2 ** 32) - 1, 2 ** 53 - 1, 1 - 2 ** 53, 2n ** 63n - 1n, -(2n ** 63n)]) is(t("biggest", [x]), show(BigInt(x)))
is(t("biggest", [1, 2n ** 63n]), "RangeError: xs[1] must be inside the limits of its type"); is(t("biggest", [2 ** 60]), "RangeError: xs[0] must be inside the limits of its type")
is(t("biggest", [1, , 2]), "TypeError: xs[1] must be a number"); is(t("biggest", [1.5]), "RangeError: xs[0] must be a whole number"); is(t("biggest", [NaN]), "RangeError: xs[0] must be a whole number")
is(t("biggest", "12"), "TypeError: xs must be an array"); is(t("biggest", { length: 1, 0: 1 }), "TypeError: xs must be an array"); is(t("biggest", new Int32Array(2)), "TypeError: xs must be an array"); is(t("biggest", [true]), "TypeError: xs[0] must be a number")
is(t("evens", 3), '["0n","2n","4n"]'); is(t("evens", 0), "[]"); is(String(c.evens(200000).length), "200000")
is(t("back", shop()), show(shop({ items: [item({ price: 5n }), item({ name: "\u00fc\ud83d\ude00", price: 7n, note: "n" })], month: 3n, span: { low: 1n, high: 2n } })))
is(t("back", shop({ month: 13 })), "ULF_REFUSED: back: always: ..."); is(t("back", shop({ span: { low: 3, high: 2 } })), "ULF_REFUSED: back: always: ...")
is(t("back", shop({ span: { low: 3 } })), "TypeError: s.span.high must be there (this field is missing)"); is(t("back", shop({ items: [item(), item({ tags: ["", 5] })] })), "TypeError: s.items[1].tags[1] must be a string")
is(t("back", null), "TypeError: s must be an object"); is(t("back", []), "TypeError: s must be an object"); is(t("back", shop({ open: 1 })), "TypeError: s.open must be true or false")
is(t("back", shop({ items: [item({ note: undefined })] })), "TypeError: s.items[0].note must be there..."); is(t("back", { ...shop(), more: 1 }), t("back", shop()))
is(t("items", ["ab", ""]), '[{"name":"ab","price":"2n","tags":["ab","ab"],"note":null},{"name":"","price":"0n","tags":["",""],"note":null}]')
is(t("total", [item(), item({ price: -7 })]), '"-2n"'); is(t("total", []), '"0n"'); is(t("total", [item({ price: 2n ** 63n - 1n }), item()]), "ULF_STOPPED: total: ..."); is(t("total", [item()]), '"5n"')
is(t("months", [1, 12]), '"2n"'); is(t("months", [1, 13]), "ULF_REFUSED: months: always: value >= 1 and value <= 12"); is(t("months", []), '"0n"')
is(t("halves", [[1, -0], [], [Infinity, NaN]]), '[[0.5,"-0"],[],["Infinity","NaN"]]'); is(t("halves", [1]), "TypeError: xs[0] must be an array"); is(t("flip", [true, false]), "[false,true]")
is(t("maybe", null), "null"); is(t("maybe", ""), '""'); is(t("maybe", undefined), "TypeError: s must be a value or null"); is(t("fetch", 1), '"2n"')
is(t("opt", { a: 1 }), '{"a":2}'); is(t("opt", { a: 1, b: "x" }), '{"a":2,"b":"x"}'); is(t("opt", { a: 1, b: undefined }), '{"a":2}'); is(t("opt", { a: 1, b: null }), "TypeError: o.b must be a value or undefined"); is(t("opt", { b: "x" }), "TypeError: o.a must be there...")
is(t("half", [3, 1], 2), "1.5"); is(t("half", [1e300], 1), '"Infinity"'); is(t("half", [], 1), "ULF_REFUSED: half: ..."); is(t("half", [0], 1), "ULF_REFUSED: half: requires: n >= 1 && xs[0] > 0")
is(t("twist", { a: -5, b: 2n ** 64n - 1n, c: 0.1, d: 9 }), '{"a":-5,"b":"18446744073709551615n","c":0.10000000149011612,"d":1}'); is(t("twist", { a: 1, b: -1, c: 0, d: 0 }), "RangeError: p.b must be inside the limits of its type")
is(t("twist", { a: 300, b: 1, c: 0, d: 0 }), "RangeError: p.a must be inside the limits of its type"); is(t("twist", { a: 1, b: 1, c: 0, d: 65536 }), "RangeError: p.d must be inside the limits of its type")
is(String(c.fill) + c.lookup, "undefinedundefined")
is(t("size", "x".repeat(70e6)), "RangeError: size: these values are too big (at most 64 MB together)"); is(t("evens", 9e6), "ULF_STOPPED: evens: the answer is too big (at most 64 MB)"); is(t("size", "x".repeat(60e6)), '"60000000n"')
const odd = []; odd.length = 4e9; is(t("biggest", odd), "RangeError: biggest: these values are too big...")
// an input that calls the library itself while it is read
is(t("total", [{ ...item(), get price() { return Number(c.size("abc")) } }]), '"3n"')
// random values, there and back
let seed = 7
const rnd = n => (seed = (seed * 1103515245 + 12345) % 2147483648) % n, word = () => Array.from({ length: rnd(40) }, () => String.fromCodePoint([65 + rnd(26), rnd(128), 0x100 + rnd(0x500), 0x4e00 + rnd(999), 0x1f600 + rnd(50)][rnd(5)])).join("")
for (let i = 0; i < 300; i++) {
  const s = { items: Array.from({ length: rnd(9) }, () => ({ name: word(), price: BigInt.asIntN(64, BigInt(rnd(2 ** 31)) * BigInt(rnd(2 ** 31)) * 5n - 9n), tags: Array.from({ length: rnd(5) }, word), note: rnd(2) ? null : word() })), month: BigInt(1 + rnd(12)), open: !rnd(2), span: { low: BigInt(-rnd(99)), high: BigInt(rnd(99)) } }
  is(t("back", s), show(s))
}
"""
PAGE = r"""
import http from "http"; import fs from "fs"
let last
const Real = WebAssembly.Instance
WebAssembly.Instance = class extends Real { constructor(...a) { super(...a); last = this } }
const s = http.createServer((q, r) => r.end(fs.readFileSync(process.argv[1] + q.url))).listen(0, "127.0.0.1", async () => {
  const at = `http://127.0.0.1:${s.address().port}/`, code = fs.readFileSync(process.argv[1] + "/shop.js", "utf8").replace("import.meta.url", JSON.stringify(at))
  const c = await import("data:text/javascript," + encodeURIComponent(code))
""" + CALLS + r"""
  // no memory may be lost: the same calls 100,000 times, all in one memory
  const memory = () => last.exports.memory.buffer.byteLength, big = shop({ items: Array.from({ length: 20 }, () => item({ name: "a long name that needs memory of its own" })) })
  const round = n => { for (let i = 0; i < n; i++) { c.back(big); c.items(["one", "a long name that needs memory of its own"]) } }
  t("at", [], 0)  // a stop: from here on with new, small memory, where a loss cannot hide
  round(500)
  const first = last, before = memory(), from = Date.now()
  round(50000)
  is(String(first === last && memory() === before), "true")
  const each = (Date.now() - from) / 100
  // stops: every one starts with new memory
  for (let i = 0; i < 2000; i++) { t("at", ["a long name that needs memory of its own"], 9); t("hello", "too long to be fine") }
  is(String(memory() <= before), "true"); is(t("hello", "bob"), '"hi bob"')
  console.log(JSON.stringify([count, wrong, `memory ${before / 1024} KB before and after 100,000 calls, ${each.toFixed(1)} microseconds for each`]))
  s.close()
})
"""


def build(d):
    for name, src in (("calc", SRC), ("shop", SHOP)):
        with open(os.path.join(d, name + ".ulf"), "w") as f:
            f.write(src)
        r = ulf("build", os.path.join(d, name + ".ulf"), "--lib", "--target", "browser", "-o", os.path.join(d, name + "_lib"))
        assert r[0] == 0, r[1]


def node(code, folder):
    r = subprocess.run(["node", "--input-type=module", "-e", code, folder], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else r.stderr[-3000:]


if __name__ == "__main__":
    if sys.argv[1:2] == ["--build"]:
        build(sys.argv[2])
        sys.exit()
    with tempfile.TemporaryDirectory() as d:
        if len(sys.argv) == 1:
            if not shutil.which("wasm-ld"):
                sys.exit("skipped: wasm-ld is not installed")
            build(d)
        folder = sys.argv[1] if len(sys.argv) > 1 else d
        got = node(JS, os.path.join(folder, "calc_lib"))
        bad = [got] if isinstance(got, str) else [(i, g, w) for i, (g, w) in enumerate(zip(got, WANT)) if g != w] + [()] * (len(got) != len(WANT))
        done = len(WANT)
        got = node(PAGE, os.path.join(folder, "shop_lib"))
        if isinstance(got, str):
            bad.append(got)
        else:
            done, bad = done + got[0], bad + got[1]
            print(got[2])
        with open(os.path.join(folder, "shop_lib", "shop.d.ts")) as f:
            types = f.read()
        done += 1
        if types.split("\n\n", 1)[1] != TYPES:
            bad.append(types)
        for b in bad[:20]:
            print("FAIL ", b)
        print(f"{done - len(bad)} of {done} browser checks passed")
        sys.exit(bool(bad))
