"""Writes Blood source from the typed core."""
import math
import re

from . import errors
from .argslib import BLOOD_ARGS
from .netlib import BLOOD_NET, HEADS, NETS
from .syslib import BLOOD_SYS, SYS, WHY as SYS_WHY, pure_code
from .uilib import BLOOD_UI, UIS
from .pkglib import BLOOD_PKG, PKGS, Calls
from .iolib import BLOOD_FILES, BLOOD_JSON, FILES, STOP, Json
from .fits import exact
from .lower import PLACES, expressions, is_place, walk
from .together import Writer, split
from .textlib import BLOOD_TEXT, CODE, PLAIN_FAST
from .tree import BITS, FLOATS, HAS, INTS, RANGE, VALUE, UlfError, bare, composite, held, is_fit, is_opt, parts

BLOOD = dict({t: t for t in INTS}, f64="f64", f32="f32", bool="bool", str="str", big="i64", char="u16", file="i64", err="UlfErr")


def blood_type(ty):
    if ty.startswith("dict"):
        return "UlfDict<" + ", ".join(map(blood_type, parts(ty))) + ">"
    return f"Vec<{blood_type(ty[5:-1])}>" if ty.startswith("list") else "S_" + ty[4:] if ty.startswith("rec:") else BLOOD[ty]


def zero(ty, types=None):
    if ty.startswith("list"):
        return f"Vec.new<{blood_type(ty[5:-1])}>()"
    if ty.startswith("dict"):
        return "ulf_d_new<" + ", ".join(map(blood_type, parts(ty))) + ">()"
    if ty.startswith("rec:"):
        return f"S_{ty[4:]} {{ " + ", ".join(f"f_{f}: {zero(t, types)}" for f, t in types[ty[4:]]) + " }"
    return {"bool": "false", "str": '""', "f64": "0.0f64", "f32": "0.0f32", "err": 'UlfErr { kind: 0i64, msg: "", why: "", line: 0i64, id: 0i64 }'}.get(ty) or f"0{BLOOD[ty]}"


def text(s):
    out = ""
    for ch in s:
        out += {"\n": "\\n", "\t": "\\t", "\r": "\\r", '"': '\\"', "\\": "\\\\", "$": "$$", "\0": "\\0"}.get(ch, ch)
    return out


def number(v, ty):
    if ty == "bool":
        return "true" if v else "false"
    if ty in FLOATS:
        if v != v or math.isinf(v):
            raise ValueError("not a plain number")
        s = repr(abs(v)).replace("e+", "e")
        s = (s if "." in s else s.replace("e", ".0e")) + ty
        return f"(-{s})" if math.copysign(1, v) < 0 else s
    return f"({v}{BLOOD[ty]})" if v < 0 else f"{v}{BLOOD[ty]}"


DIGITS = r'''/// Zero width selects comma grouping. The sign is not a digit.
fn ulf_digits(raw: str, width: u64) -> str {
    let out: str = ""
    let n: u64 = raw.len()
    let i: u64 = n
    while i < width {
        out.push(" ")
        i = i + 1u64
    }
    i = 0u64
    let start: u64 = if raw.starts_with("-") { 1u64 } else { 0u64 }
    while i < n {
        if width == 0u64 && i > start && (n - i) % 3u64 == 0u64 { out.push(",") }
        out.push(ulf_chr(raw.byte(i).to_u32()))
        i = i + 1u64
    }
    out
}
'''

RUNTIME = r'''
fn ulf_out(s: str) needs { std.sys.Stdio } {
    try { std.sys.Stdio.write_out(s)? } catch { std.sys.IoError { .. } => () }
}
fn ulf_out_err(s: str) needs { std.sys.Stdio } {
    try { std.sys.Stdio.write_err_bytes(s)? } catch { std.sys.IoError { .. } => () }
}
/// A failed assert. The sentence must stay on one line.
fn ulf_halt(line: i64, text: str) needs { std.sys.Stdio } {
    std.sys.Stdio.eprintln("stopped on line $line: this assert failed${if text.len() > 0u64 { ": ${text.replace("\n", " ")}" } else { "" }}")
}
fn ulf_shl(a: i64, n: i64) -> i64 {
    assert n >= 0i64
    if a == 0i64 { return 0i64 }
    assert n < 63i64
    let r: i64 = a << n
    assert (r >> n) == a
    r
}
fn ulf_shr(a: i64, n: i64) -> i64 { assert n >= 0i64
    a >> (if n > 63i64 { 63i64 } else { n }) }
fn ulf_pow(a: i64, n: i64) -> i64 {
    assert n >= 0i64
    let r: i64 = 1i64
    let b: i64 = a
    let k: i64 = n
    while k > 0i64 {
        if (k & 1i64) == 1i64 { r = r * b }
        k = k >> 1i64
        if k > 0i64 { b = b * b }
    }
    r
}
fn ulf_pyfmod(a: f64, b: f64) -> f64 {
    assert b != 0.0f64
    let r: f64 = a % b
    if r == 0.0f64 { std.f64.copysign(0.0f64, b) } else { if (r < 0.0f64) != (b < 0.0f64) { r + b } else { r } }
}
fn ulf_pysqrt(x: f64) -> f64 { assert !(x < 0.0f64)
    std.f64.sqrt(x) }
@inline
fn ulf_at(i: i64, n: u64) -> u64 { if i < 0i64 { (i + n.to_i64()).to_u64() } else { i.to_u64() } }
fn ulf_cap(x: bool) -> str { if x { "True" } else { "False" } }
fn ulf_low(x: bool) -> str { if x { "true" } else { "false" } }
fn ulf_chr(c: u32) -> str {
    let v: Vec<u8> = []
    v.push_scalar(c)
    std.text.from_utf8(v) ?? "?"
}
/// A C# char. Half of a character, like half an emoji, cannot be kept as text.
fn ulf_char(c: u16) -> str {
    assert c < 55296u16 || c >= 57344u16
    ulf_chr(c.to_u32())
}
fn ulf_byte(c: u8) needs { std.sys.Stdio } {
    let b: [u8; 1] = [c]
    try { std.sys.Stdio.write_out(b)? } catch { std.sys.IoError { .. } => () }
}
fn ulf_hex(x: u64) -> str {
    if x == 0u64 { return "0" }
    let ds: Vec<u64> = []
    let k: u64 = x
    while k > 0u64 { ds.push(k & 15u64)
        k = k >> 4u64 }
    let out: str = ""
    let i: u64 = ds.len()
    while i > 0u64 {
        i = i - 1u64
        let d: u64 = ds[i]
        out.push(ulf_chr((if d < 10u64 { d + 48u64 } else { d + 87u64 }).to_u32()))
    }
    out
}
/// C's %.Nf: the exact decimal value, rounded half to even.
fn ulf_fixed(x: f64, places: u64) -> str {
    if x != x { return "nan" }
    let bits: u64 = x.to_bits()
    let out: str = if (bits >> 63u64) == 1u64 { "-" } else { "" }
    if std.f64.is_infinite(x) { out.push("inf")
        return out }
    let e: u64 = (bits >> 52u64) & 2047u64
    let m: u64 = bits & 4503599627370495u64
    if e > 0u64 { m = m | 4503599627370496u64 } else { e = 1u64 }
    let big: Vec<u64> = [m % 1000000000u64, (m / 1000000000u64) % 1000000000u64, m / 1000000000000000000u64]
    let k: u64 = 0u64
    while k < places { ulf_times(mut big, 10u64)
        k = k + 1u64 }
    k = 1075u64
    while k < e { ulf_times(mut big, 2u64)
        k = k + 1u64 }
    // Divide by 2 for every bit after the point, remembering the last bit and whether any earlier bit was set.
    let left: u64 = if e < 1075u64 { 1075u64 - e } else { 0u64 }
    let sticky: bool = false
    let half: bool = false
    while left > 0u64 {
        let step: u64 = if left > 1u64 { if left - 1u64 > 29u64 { 29u64 } else { left - 1u64 } } else { 1u64 }
        let d: u64 = 1u64 << step
        let rem: u64 = 0u64
        let i: u64 = big.len()
        while i > 0u64 {
            i = i - 1u64
            let cur: u64 = rem * 1000000000u64 + big[i]
            big[i] = cur / d
            rem = cur % d
        }
        while big.len() > 1u64 && big[big.len() - 1u64] == 0u64 { big.truncate(big.len() - 1u64) }
        if left == 1u64 { half = rem == 1u64 } else { if rem != 0u64 { sticky = true } }
        left = left - step
    }
    if half && (sticky || (big[0u64] & 1u64) == 1u64) {
        let i: u64 = 0u64
        let carry: bool = true
        while carry {
            if i == big.len() { big.push(0u64) }
            big[i] = big[i] + 1u64
            carry = big[i] == 1000000000u64
            if carry { big[i] = 0u64 }
            i = i + 1u64
        }
    }
    let ds: Vec<u8> = []
    let i: u64 = 0u64
    while i < big.len() {
        let g: u64 = big[i]
        let j: u64 = 0u64
        while j < 9u64 { ds.push((g % 10u64).to_u8())
            g = g / 10u64
            j = j + 1u64 }
        i = i + 1u64
    }
    while ds.len() <= places { ds.push(0u8) }
    let n: u64 = ds.len()
    while n > places + 1u64 && ds[n - 1u64] == 0u8 { n = n - 1u64 }
    while n > 0u64 {
        if n == places { out.push(".") }
        n = n - 1u64
        out.push("${ds[n]}")
    }
    out
}
fn ulf_times(mut v: Vec<u64>, by: u64) {
    let carry: u64 = 0u64
    let i: u64 = 0u64
    while i < v.len() {
        let cur: u64 = v[i] * by + carry
        v[i] = cur % 1000000000u64
        carry = cur / 1000000000u64
        i = i + 1u64
    }
    if carry > 0u64 { v.push(carry) }
}
/// Java writes two digits at least, and for the very smallest numbers the second one is not always 0.
fn ulf_tiny(d: i64, e: i64) -> str {
    if d == 5i64 && e == -324i64 { return "4.9E-324" }
    if d == 1i64 && e == -323i64 { return "9.9E-324" }
    if d == 5i64 && e == -323i64 { return "4.9E-323" }
    if d == 6i64 && e == -323i64 { return "5.9E-323" }
    if d == 7i64 && e == -323i64 { return "6.9E-323" }
    if d == 8i64 && e == -323i64 { return "7.9E-323" }
    if d == 9i64 && e == -323i64 { return "8.9E-323" }
    if d == 1i64 && e == -322i64 { return "9.9E-323" }
    if d == 1i64 && e == -45i64 { return "1.4E-45" }
    if d == 3i64 && e == -45i64 { return "2.8E-45" }
    if d == 4i64 && e == -45i64 { return "4.2E-45" }
    if d == 6i64 && e == -45i64 { return "5.6E-45" }
    if d == 8i64 && e == -45i64 { return "8.4E-45" }
    if d == 1i64 && e == -44i64 { return "9.8E-45" }
    if d == 3i64 && e == -44i64 { return "2.9E-44" }
    if d == 4i64 && e == -44i64 { return "4.1E-44" }
    if d == 1i64 && e == -43i64 { return "9.9E-44" }
    ""
}
/// Rewrites Blood's shortest decimal text the way each language prints it.
/// mode 0: Python, 1: JS text, 2: JS console.log, 3: C# double, 4: C# float, 5: Java double, 6: Java float (their digits are the same, so both work alike).
fn ulf_float(raw: str, mode: i64) -> str {
    let java: bool = mode >= 5i64
    let py: bool = mode == 0i64
    let cs: bool = mode == 3i64 || mode == 4i64
    if raw.contains("NaN") { return if py { "nan" } else { "NaN" } }
    let neg: bool = raw.starts_with("-")
    let out: str = if neg { "-" } else { "" }
    if raw.contains("inf") {
        out.push(if py { "inf" } else { if cs { "∞" } else { "Infinity" } })
        return out
    }
    let ds: Vec<u8> = []
    let point: i64 = 0i64
    let dot: bool = false
    let ex: i64 = 0i64
    let exneg: bool = false
    let inex: bool = false
    let i: u64 = 0u64
    while i < raw.len() {
        let c: u8 = raw.byte(i)
        i = i + 1u64
        if c == 101u8 { inex = true }
        if c == 46u8 { dot = true }
        if c == 45u8 && inex { exneg = true }
        if c >= 48u8 && c <= 57u8 {
            if inex { ex = ex * 10i64 + (c - 48u8).to_i64() } else {
                if ds.len() > 0u64 || c != 48u8 {
                    ds.push(c)
                    if !dot { point = point + 1i64 }
                } else { if dot { point = point - 1i64 } }
            }
        }
    }
    let k: u64 = ds.len()
    if k == 0u64 {
        if mode == 1i64 { return "0" }
        out.push(if py || java { "0.0" } else { "0" })
        return out
    }
    while k > 1u64 && ds[k - 1u64] == 48u8 { k = k - 1u64 }
    point = if exneg { point - ex } else { point + ex }
    let nd: i64 = k.to_i64()
    let top: i64 = if java { 7i64 } else { if py { 16i64 } else { if mode == 3i64 { 17i64 } else { if mode == 4i64 { 9i64 } else { 21i64 } } } }
    let low: i64 = if java { -2i64 } else { if py || cs { -3i64 } else { -5i64 } }
    let sci: bool = point < low || point > top
    if java && nd == 1i64 && point < -41i64 {
        let odd: str = ulf_tiny((ds[0u64] - 48u8).to_i64(), point - 1i64)
        if odd.len() > 0u64 { return "$out$odd" }
    }
    let at: i64 = if sci { 1i64 } else { point }
    let j: i64 = 0i64
    if at <= 0i64 {
        out.push("0.")
        while j < -at { out.push("0")
            j = j + 1i64 }
        j = 0i64
    }
    while j < nd || j < at {
        if j == at && at > 0i64 { out.push(".") }
        if j < nd { out.push("${(ds[j.to_u64()] - 48u8).to_i64()}") } else { out.push("0") }
        j = j + 1i64
    }
    if sci {
        let e: i64 = point - 1i64
        if java && nd == 1i64 { out.push(".0") }
        out.push(if cs || java { "E" } else { "e" })
        out.push(if e < 0i64 { "-" } else { if java { "" } else { "+" } })
        let m: i64 = if e < 0i64 { -e } else { e }
        if (py || cs) && m < 10i64 { out.push("0") }
        out.push("$m")
    } else { if (py || java) && nd <= at { out.push(".0") } }
    out
}
'''


# A dictionary keeps its keys and values in the order in which they were added. index says at which place a key is.
# cs: C# puts a new key at the place of the key that was removed last; Python and JavaScript always add at the end.
NONE = "18446744069414584321"
DICTS = r'''
pub struct UlfDict<K, V> { index: Map<K, u64>, keys: Vec<K>, vals: Vec<V>, live: Vec<bool>, free: Vec<u64> }
fn ulf_d_new<K: Eq + Hash + std.Clone, V>() -> UlfDict<K, V> {
    UlfDict { index: Map.new<K, u64>(), keys: Vec.new<K>(), vals: Vec.new<V>(), live: Vec.new<bool>(), free: Vec.new<u64>() }
}
@inline
fn ulf_d_find<K: Eq + Hash + std.Clone, V>(d: UlfDict<K, V>, k: K) -> u64 { d.index.get_cloned(k) ?? NONEu64 }
fn ulf_d_set<K: Eq + Hash + std.Clone, V>(mut d: UlfDict<K, V>, move k: K, move v: V, cs: bool) {
    let s: u64 = ulf_d_find(d, k)
    if s != NONEu64 { d.vals[s] = v
        return }
    if cs && d.free.len() > 0u64 {
        let f: u64 = d.free[d.free.len() - 1u64]
        d.free.truncate(d.free.len() - 1u64)
        d.index.insert(k.clone(), f)
        d.keys[f] = k
        d.vals[f] = v
        d.live[f] = true
        return
    }
    d.index.insert(k.clone(), d.keys.len())
    d.keys.push(k)
    d.vals.push(v)
    d.live.push(true)
}
fn ulf_d_add<K: Eq + Hash + std.Clone, V>(mut d: UlfDict<K, V>, move k: K, move v: V, cs: bool) {
    let _: bool = [true][if ulf_d_find(d, k) == NONEu64 { 0u64 } else { 18446744069414584320u64 }]
    ulf_d_set(mut d, k, v, cs)
}
fn ulf_d_with<K: Eq + Hash + std.Clone, V>(move d: UlfDict<K, V>, move k: K, move v: V, cs: bool, add: bool) -> UlfDict<K, V> {
    let e: UlfDict<K, V> = d
    if add { ulf_d_add(mut e, k, v, cs) } else { ulf_d_set(mut e, k, v, cs) }
    e
}
fn ulf_d_or<K: Eq + Hash + std.Clone, V: std.Clone>(d: UlfDict<K, V>, k: K, move v: V) -> V {
    let s: u64 = ulf_d_find(d, k)
    if s == NONEu64 { return v }
    d.vals[s].clone()
}
fn ulf_d_get<K: Eq + Hash + std.Clone, V: std.Clone>(d: UlfDict<K, V>, k: K) -> V { d.vals[ulf_d_find(d, k)].clone() }
fn ulf_d_del<K: Eq + Hash + std.Clone, V: std.Clone>(mut d: UlfDict<K, V>, k: K, must: bool, cs: bool) {
    let s: u64 = ulf_d_find(d, k)
    if s == NONEu64 {
        if must { d.live[s] = false }
        return
    }
    let _ = d.index.remove(k)
    d.live[s] = false
    if cs { d.free.push(s)
        return }
    if d.keys.len() > 32u64 && d.keys.len() / 2u64 > d.index.len() {  // more holes than keys: close them
        let to: u64 = 0u64
        let i: u64 = 0u64
        while i < d.keys.len() {
            if d.live[i] {
                if to != i {
                    d.keys[to] = d.keys[i].clone()
                    d.vals[to] = d.vals[i].clone()
                    d.live[to] = true
                    d.index.insert(d.keys[to].clone(), to)
                }
                to = to + 1u64
            }
            i = i + 1u64
        }
        d.keys.truncate(to)
        d.vals.truncate(to)
        d.live.truncate(to)
    }
}
fn ulf_d_clear<K: Eq + Hash + std.Clone, V>(mut d: UlfDict<K, V>) {
    d.index = Map.new<K, u64>()
    d.keys.truncate(0u64)
    d.vals.truncate(0u64)
    d.live.truncate(0u64)
    d.free.truncate(0u64)
}
fn ulf_d_len<K: Eq + Hash + std.Clone, V>(d: UlfDict<K, V>) -> i64 { d.index.len().to_i64() }
fn ulf_d_slots<K, V>(d: UlfDict<K, V>) -> Vec<i64> {
    let out: Vec<i64> = []
    let i: u64 = 0u64
    while i < d.live.len() { if d.live[i] { out.push(i.to_i64()) }
        i = i + 1u64 }
    out
}
fn ulf_d_keys<K: std.Clone, V>(d: UlfDict<K, V>) -> Vec<K> {
    let out: Vec<K> = []
    let i: u64 = 0u64
    while i < d.live.len() { if d.live[i] { out.push(d.keys[i].clone()) }
        i = i + 1u64 }
    out
}
fn ulf_d_vals<K, V: std.Clone>(d: UlfDict<K, V>) -> Vec<V> {
    let out: Vec<V> = []
    let i: u64 = 0u64
    while i < d.live.len() { if d.live[i] { out.push(d.vals[i].clone()) }
        i = i + 1u64 }
    out
}
'''.replace("NONE", NONE)
ITEMS = r'''
fn ulf_fill<T: std.Clone>(x: T, n: i64, clip: bool) -> Vec<T> {
    assert clip || n >= 0i64
    let v: Vec<T> = []
    let i: i64 = 0i64
    while i < n { v.push(x.clone())
        i = i + 1i64 }
    v
}
fn ulf_pick<T: std.Clone>(v: Vec<T>, i: i64, py: bool) -> T { v[if py { ulf_at(i, v.len()) } else { i.to_u64() }].clone() }
'''


def make_typed_helpers():
    out = ""
    for t in ("i32", "i64", "u32", "u64"):
        z = f"0{t}"
        out += f"fn ulf_min_{t}(a: {t}, b: {t}) -> {t} {{ if b < a {{ b }} else {{ a }} }}\n"
        out += f"fn ulf_max_{t}(a: {t}, b: {t}) -> {t} {{ if b > a {{ b }} else {{ a }} }}\n"
        if t[0] == "i":
            out += f"fn ulf_abs_{t}(x: {t}) -> {t} {{ if x < {z} {{ -x }} else {{ x }} }}\n"
            same = f"r != {z} && ((r ^ b) < {z})"
            out += f"@inline\nfn ulf_mod_{t}(a: {t}, b: {t}) -> {t} {{\n    let r: {t} = a % b\n    if {same} {{ r + b }} else {{ r }}\n}}\n"
            out += (f"@inline\nfn ulf_div_{t}(a: {t}, b: {t}) -> {t} {{\n    let q: {t} = a / b\n    let r: {t} = a % b\n"
                    f"    if {same} {{ q - 1{t} }} else {{ q }}\n}}\n")
    for t in FLOATS:
        out += f"fn ulf_nonzero_{t}(x: {t}) -> {t} {{ assert x != 0.0{t}\n    x }}\n"
        for fn, sym in (("min", "<"), ("max", ">")):
            out += f"fn ulf_py{fn}_{t}(a: {t}, b: {t}) -> {t} {{ if b {sym} a {{ b }} else {{ a }} }}\n"
            out += (f"fn ulf_{fn}_{t}(a: {t}, b: {t}) -> {t} {{ if a != a {{ a }} else {{ if b != b {{ b }} else "
                    f"{{ std.{t}.{fn}imum(a, b) }} }} }}\n")
    for t in INTS:
        lo, hi = INTS[t]
        # From a float: the whole part must fit.
        low = f"x >= -9.223372036854775808e18f64" if t == "i64" else f"x > {number(float(lo - 1), 'f64')}"
        out += f"fn ulf_f2{t}(x: f64) -> {t} {{ assert {low} && x < {number(float(hi + 1), 'f64')}\n    x.to_{t}() }}\n"
        for s in ("i64", "u64"):
            checks = []
            if s == "i64" and lo > INTS[s][0]:
                checks.append(f"x >= {number(lo, 'i64')}")
            if hi < INTS[s][1]:
                checks.append(f"x <= {hi}{s}")
            if checks:
                out += f"fn ulf_fit_{s}_{t}(x: {s}) -> {t} {{ assert {' && '.join(checks)}\n    x.to_{t}() }}\n"
    for t in ("bool",) + tuple(INTS) + FLOATS:
        out += (f"fn ulf_fill_{t}(x: {t}, n: i64, clip: bool) -> Vec<{t}> {{\n    assert clip || n >= 0i64\n"
                f"    let size: i64 = if n < 0i64 {{ 0i64 }} else {{ n }}\n"
                f"    let v: Vec<{t}> = Vec.with_capacity<{t}>(size.to_u64())\n    let i: i64 = 0i64\n"
                f"    while i < size {{ v.push(x)\n        i = i + 1i64 }}\n    v\n}}\n")
    return out


RUNTIME += make_typed_helpers()


class Emit(Writer):
    def __init__(self, funcs, tops, check=False, trace=False):
        self.funcs, self.tops, self.check, self.trace = funcs, tops, check, trace
        self.out, self.map, self.ind, self.extra = [], {}, 0, []

    def w(self, s, line=0):
        for part in s.split("\n"):
            self.out.append("    " * self.ind + part)
            self.map[len(self.out)] = line

    def generate(self, library=None, driver=None):
        self.w("namespace ulfapp")
        self.funcs, before = split(self.funcs, self.tops), self.funcs
        every = list(self.funcs.values()) + [t for t in self.tops if t]
        if self.funcs is not before and every[0].on:
            errors.Flow(self.funcs, self.tops)
        self.reads = {f.name for f in every if f.reads}
        self.on = every[0].on if every else False
        used = {x.fn: x for f in every for x in expressions(f.body) if x.op == "input"}
        self.files, self.json = any(fn in FILES for fn in used), None
        self.net = any(fn in NETS for fn in used)
        self.pkg = "pkg" in used
        self.sys = any(fn in SYS for fn in used)
        self.ui = any(fn in UIS for fn in used)
        self.exits = any(n.k == "exit" for f in every for n in walk(f.body))
        self.needs = " needs { std.sys.Stdio" + (", std.sys.Env" if "args" in used else "") + (", std.sys.Process" if self.exits else "") + (", std.sys.Fs" if self.files else "") + (", UlfNet" if self.net else "") + (", UlfSys" if self.sys else "") + (", UlfPkg" if self.pkg else "") + (", UlfUi" if self.ui else "") + " }"
        self.w(RUNTIME, -1)
        if any(x.op == 'digits' for f in every for x in expressions(f.body)):
            self.w(DIGITS, -1)
        made = {x.fn for f in every for x in expressions(f.body) if x.op == 'pyfn'}
        if made:
            self.w(pure_code(made), -1)
        self.types = every[0].types if every else {}
        self.labels = every[0].labels if every else {}
        kinds = [t for f in every for t in [t for _, t in f.params] + [f.ret] + list(f.vars.values())] + [t for s in self.types.values() for _, t in s]
        kinds += [x.ty for f in every for x in expressions(f.body)]
        if any("dict[" in t for t in kinds) or "json" in used or self.pkg:
            self.w(DICTS, -1)
        if any(composite(t) for t in kinds) or self.pkg:
            self.w(ITEMS, -1)
        for name, fields in self.types.items():
            self.w(f"pub struct S_{name} {{ " + ", ".join(f"f_{f}: {blood_type(t)}" for f, t in fields) + " }")
        for name in self.types:
            if is_opt("rec:" + name):
                t = held("rec:" + name)
                self.w(f"fn ulf_must_{name}(x: S_{name}) -> {blood_type(t)} {{ assert x.f_{HAS}\n    x.f_{VALUE}{'.clone()' if t == 'str' or composite(t) else ''} }}", -1)
        if self.on or driver or any("str" in t for t in kinds) or any("str" in t for f in every for t in [t for _, t in f.params] + [f.ret] + list(f.vars.values())) or \
                any(x.op in ("text", "input", "pick", "lhas") for f in every for x in expressions(f.body)):
            self.w(BLOOD_TEXT, -1)
        self.type_rules(every, library)
        code = BLOOD_FILES if self.files else ""
        if "json" in used or "jput" in used or self.pkg:
            code += ("" if self.files else STOP) + BLOOD_JSON
            self.json = Json(self, blood_type, zero, text)
            for f in every:
                self.f, self.held, self.plain = f, {}, set()
                for x in expressions(f.body):
                    if x.op == "input" and x.fn in ("json", "jput"):
                        x.made = self.json.reader(x) if x.fn == "json" else self.json.writer(x)
            if self.pkg:
                calls = Calls(self, blood_type, zero, text)
                for x in [x for f in every for x in expressions(f.body) if x.op == "input" and x.fn == "pkg"]:
                    x.made, x.spec = calls.name(x), calls.spec(x)
                code += BLOOD_PKG + "\n".join(calls.out) + "\n"
            code += "\n".join(self.json.out)
        if self.net:
            code = ("" if code else STOP) + code + BLOOD_NET
        if self.sys:
            code = ("" if code else STOP) + code + BLOOD_SYS
        if self.ui:
            code = ("" if code else STOP) + code + BLOOD_UI
        if "args" in used or "argcut" in used:
            code = ("" if code else STOP) + code + BLOOD_ARGS
        self.raising = set()
        if self.on:
            self.raising = errors.reach(code)
            code = errors.BLOOD_ERRORS + errors.names(every[0].kind_names) + ("" if code else STOP) + errors.spread(code, self.raising)
        elif code:
            code += errors.BLOOD_PLAIN
        self.w(errors.numbered(code, every[0].kind_ids) if code else "", -1)
        self.late, self.start = [], len(self.out)
        for f in self.funcs.values() if library else ():
            f.prints = f.says  # a library cannot print, so a failed assert only stops there
        trace = self.trace
        for f in self.funcs.values():
            self.trace = trace and not getattr(f, "silent", False)
            self.function(f, "f_" + f.name)
        self.trace = trace
        if library or driver:
            (library or driver).wrap(self)
            self.w("\n".join(self.late), -1)
            self.name_lines()
            return "\n".join(self.out) + "\n", self.map
        for i, t in enumerate(self.tops):
            if t:
                self.function(t, f"ulf_top{i}")
        outer = ["UlfNet"] * self.net + ["UlfSys"] * self.sys + ["UlfPkg"] * self.pkg + ["UlfUi"] * self.ui
        self.w(f"pub fn main() -> u8{self.needs.replace(', UlfNet', '').replace(', UlfSys', '').replace(', UlfPkg', '').replace(', UlfUi', '')} {{" + "".join(f" provide {{ {n} }} {{" for n in outer) + "\n    let code: u8 = 0u8")
        if self.reads:
            self.w("    let ulf_in: UlfIn = ulf_in_new()")
        for i, t in enumerate(self.tops):
            arg = "mut ulf_in" if (t.name if t else "main") in self.reads else ""
            f = t or self.funcs["main"]
            q = "?" if f.throws else ""
            call = f"ulf_top{i}({arg}){q}" if t else f"code = f_main({arg}){q}.to_u8()"
            if q:
                end = "        ulf_f_end(mut ulf_in)\n" if self.files and self.reads else ""
                call = f"try {{ {call} }} catch {{ ulf_e => {{\n{end}        ulf_uncaught(ulf_e)\n    }} }}"
            self.w("    " + call)
        self.w(("    UlfPkg.end()\n" if self.pkg else "") + ("    ulf_f_end(mut ulf_in)\n" if self.files else "") + "    code\n}" + " }" * len(outer))
        self.w("\n".join(self.late), -1)
        self.name_lines()
        return "\n".join(self.out) + "\n", self.map

    def type_rules(self, every, library=None):
        """A Blood function for every type with 'always' rules, that says if a value follows them."""
        self.f, self.held, self.plain = type("Rules", (), {"copied": []}), {}, set()
        ruled = {n: (base, rules) for f in every for n, base, rules in f.ruled + (f.border if library else [])}
        self.parts = {n: [f for f, _ in self.types[n]] for n, (base, _) in ruled.items() if base is None}
        for name, (base, rules) in ruled.items():
            vals = [("value", base)] if base else self.types[name]
            self.w(f"fn ulf_is_{name}({', '.join(f'v_{f}: {blood_type(t)}' for f, t in vals)}) -> bool {{", rules[0].src_line)
            for r in rules:
                self.w(f"    if !({self.x(exact(r))}) {{ return false }}", r.src_line)
            self.w("    true\n}", rules[-1].src_line)
        self.plan, self.sure = {n: fields for f in every for n, fields in f.plan}, {}

    def follows(self, name, v): return f"ulf_is_{name}({', '.join(f'{v}.f_{f}' for f in self.parts[name]) if name in self.parts else v})"

    def whole(self, ty):
        """The name of a Blood function that looks at every ruled value inside a value of this type, or None if there is none."""
        if is_fit(ty):
            return "ulf_is_" + ty[4:]
        if ty in self.sure or not composite(ty):
            return self.sure.get(ty)
        name, body, out = f"ulf_sure{len(self.sure)}", [], bare(ty)
        self.sure[ty] = name  # a type never contains itself, so this name is only used for the same type again
        if is_opt(ty):
            f = self.whole(held(ty))
            body = [f"if v.f_{HAS} && !{f}(v.f_{VALUE}) {{ return false }}"] if f else []
        elif ty[:4] == "rec:":
            body = [f"if !{self.follows(ty[4:], 'v')} {{ return false }}"] if ty[4:] in self.parts else []
            for field, t in self.plan.get(ty[4:], ()):
                f = self.whole(t)
                body += [f"if !{f}(v.f_{field}) {{ return false }}"] if f else []
        else:
            f = self.whole(ty[5:-1] if ty[:4] == "list" else parts(ty)[1])
            each = f"{{ if !{f}(XS[i]) {{ return false }}\n        i = i + 1u64 }}"
            body = [] if not f else ["let i: u64 = 0u64", "while i < v.len() " + each.replace("XS", "v")] if ty[:4] == "list" else \
                ["let i: u64 = 0u64", "while i < v.vals.len() " + each.replace("XS[i])", "v.vals[i])").replace("if !", "if v.live[i] && !")]
        if not body:
            self.sure[ty] = None
            return None
        self.late.append(f"fn {name}(v: {blood_type(out)}) -> bool {{\n    " + "\n    ".join(body) + "\n    true\n}")
        return name

    def name_lines(self):
        """A stop inside a runtime function belongs to the .ulf line that called it, when only one line can reach it."""
        uses, needs, owner, at = {}, {}, {}, None
        for n, line in enumerate(self.out, 1):
            called = re.findall(r"\b(ulf_\w+)\(", line)
            if n > self.start:
                for c in called:
                    uses.setdefault(c, set()).add(self.map[n])
                continue
            m = re.match(r"fn (ulf_\w+)\(", line)
            at = m.group(1) if m else at
            owner[n] = at
            for c in called[1:] if m else called:
                needs.setdefault(c, set()).add(at)
        for n, fn in owner.items():
            seen, todo, lines = set(), [fn], set()
            while todo:
                g = todo.pop()
                if g not in seen:
                    seen.add(g)
                    lines |= uses.get(g, set())
                    todo += needs.get(g, ())
            if len(lines) == 1 and self.map[n] == -1:
                self.map[n] = max(lines.pop(), 0) or -1

    def function(self, f, name):
        self.f, self.tmp, self.loops, self.held = f, 0, [], {}
        prints = f.prints or self.trace or f.reads
        looped = [x for s in walk(f.body) if s.k == "while" for x in expressions([s.c, *s.body, *s.update])]
        self.plain = {x.a[0].a_name for x in looped if x.op == "text" and x.fn in PLAIN_FAST and x.a[0].op == "var"}
        sig = []
        for i, (p, ty) in enumerate(f.params):
            mut = "mut " if composite(ty) and i in f.changes else ""
            sig.append(f"{mut}{'p' if p in f.copied else 'v'}_{p}: {blood_type(ty)}")
        if f.reads:
            sig.append("mut ulf_in: UlfIn")
        ret = f" -> {blood_type(f.ret)}" if f.ret != "void" else ""
        self.w(f"fn {name}({', '.join(sig)}){ret}" + ((self.needs if f.reads else " needs { std.sys.Stdio }") if prints else "") + (" fails { UlfErr }" if f.throws else "") + " {", f.line)
        self.ind = 1
        self.marks = self.pkg and not f.top and (any(t in PKGS for t in f.vars.values()) or any(x.ty in PKGS for x in expressions(f.body)))
        if self.marks:  # objects of packages that this function makes are free when it ends
            self.w("let ulf_pm: i64 = UlfPkg.mark()", f.line)
        for p, ty in f.params:
            if p in f.copied and ty in PKGS:
                self.w(f"let v_{p}: {blood_type(ty)} = {self.again(ty, 'p_' + p)}", f.line)
            elif p in f.copied:
                self.w(f"let v_{p}: {blood_type(ty)} = p_{p}" + (".clone()" if ty == "str" or composite(ty) else ""), f.line)
        for v, ty in f.vars.items():
            self.w(f"let v_{v}: {blood_type(ty)} = {zero(ty, self.types)}", f.line)
        for v in sorted(self.plain):
            self.w(f"let w_{v}: UlfPos = ulf_pos(v_{v}, {CODE[f.lang]}i64)", f.line)
        if self.check:
            for p in f.olds:
                self.w(f"let o_{p}: {blood_type(dict(f.params)[p])} = v_{p}.clone()", f.line)
        self.rules(f.requires)
        self.block(f.body)
        if self.marks and f.ret == "void" and (not f.body or f.body[-1].k != "return"):
            self.w("let ulf_gone: i64 = UlfPkg.sweep(ulf_pm, 0i64)", f.line)
        if f.ret == "void":
            if not f.body or f.body[-1].k != "return":
                self.rules(f.ensures)
        elif f.body[-1].k != "return":
            self.w(zero(f.ret, self.types), f.line)
        self.ind = 0
        self.w("}", f.line)

    def outside(self, f, symbol, rules):
        """A function for callers outside ulf: it checks the rules, and returns 1 only when the answer was written."""
        self.f = type("Door", (), {"copied": []})
        sig = "".join(f"v_{p}: {blood_type(t)}, " for p, t in f.params)
        self.w(f'@export("{symbol}")\npub fn ulf_door_{f.name}({sig}mut ulf_answer: [{blood_type(f.ret)}]) -> i32 {{', f.line)
        for r in rules:
            self.w(f"    assert {self.x(r)}", r.src_line)
        if rules:  # after a failed call, this says whether a rule was the reason
            self.w(f"    ulf_answer[0u64] = f_{f.name}({', '.join('v_' + p for p, _ in f.params)})\n    1i32\n}}", f.line)
            self.w(f'@export("{symbol.replace("_call_", "_rule_", 1)}")\npub fn ulf_rule_{f.name}({sig[:-2]}) -> i32 {{', f.line)
            for r in rules:
                self.w(f"    assert {self.x(r)}", r.src_line)
            return self.w("    1i32\n}", f.line)
        self.w(f"    ulf_answer[0u64] = f_{f.name}({', '.join('v_' + p for p, _ in f.params)})\n    1i32\n}}", f.line)

    def rules(self, rules):
        if self.check:
            for r in rules:
                self.w(f"assert {self.x(r)}", r.src_line)

    def temp(self):
        self.tmp += 1
        return f"t{self.tmp}"

    # ---- statements

    def block(self, body):
        for s in body:
            if hasattr(s, "group") and self.group(s):
                continue
            # Statements that use temporaries get their own { }, which keeps Blood's nesting shallow.
            scoped = s.k in ("print", "put", "setidx", "append", "expr", "try")
            if scoped:
                self.w("{", s.line)
                self.ind += 1
            getattr(self, "s_" + s.k)(s)
            if scoped:
                self.ind -= 1
                self.w("}", s.line)

    def again(self, ty, c): return f"S_{ty[4:]} {{ f_id__h0: UlfPkg.dup({c}.f_id__h0) }}"

    def temps(self, s, *xs):
        """Does this statement make objects of packages that no variable holds?"""
        return self.pkg and any(y.ty in PKGS and not is_place(y) and y.op not in ("ref", "listref") for x in xs for y in expressions([[x]]))

    def owned(self, x):
        if x.ty in PKGS and is_place(x):
            return self.again(x.ty, self.x(x))
        kept = is_place(x) and (x.op in PLACES[:4] or is_place(x.a[0])) or x.op in ("dkey", "dval")
        return self.x(x) + (".clone()" if kept and (x.ty == "str" or composite(x.ty)) else "")

    def note(self, s, name, shown):
        if self.trace and "__h" not in name:
            label = name.split("__u")[0]
            self.w(f'std.sys.Stdio.eprintln("  line {s.line}: {label} = {shown}")', s.line)

    def s_assign(self, s):
        x, name = s.x, s.name
        if x.ty in PKGS:
            swept = self.temps(s, *x.a)
            self.w("{", s.line)
            if swept:
                self.w("    let m: i64 = UlfPkg.mark()", s.line)
            self.w(f"    let t: {blood_type(x.ty)} = {self.owned(x)}", s.line)
            self.w(f"    v_{name} = {blood_type(x.ty)} {{ f_id__h0: UlfPkg.put(v_{name}.f_id__h0, " + ("UlfPkg.sweep(m, t.f_id__h0)" if swept else "t.f_id__h0") + ") }\n}", s.line)
            return
        if self.temps(s, x):
            self.w("{", s.line)
            self.w("    let m: i64 = UlfPkg.mark()", s.line)
            self.w(f"    v_{name} = {self.owned(x)}", s.line)
            self.w("    let gone: i64 = UlfPkg.sweep(m, 0i64)\n}", s.line)
            if name in self.plain:
                self.w(f"w_{name} = ulf_pos(v_{name}, {CODE[self.f.lang]}i64)", s.line)
        elif x.op == "join" and len(x.a) > 1 and x.a[0].op == "var" and x.a[0].a_name == name:
            # s = s + more: add at the end. Copying all of s every time would make long texts very slow.
            parts = [(self.temp(), p) for p in x.a[1:]]
            self.w("{", s.line)
            for t, p in parts:
                self.w(f"    let {t}: str = {self.owned(p)}", s.line)
            for t, p in parts:
                self.w(f"    v_{name}.push({t})", s.line)
                if name in self.plain:
                    self.w(f"    ulf_pos_add(mut w_{name}, {t}, {CODE[self.f.lang]}i64)", s.line)
            self.w("}", s.line)
        else:
            self.w(f"v_{name} = {self.owned(x)}", s.line)
            if name in self.plain:
                self.w(f"w_{name} = ulf_pos(v_{name}, {CODE[self.f.lang]}i64)", s.line)
        if not composite(s.x.ty):
            self.note(s, s.name, "${v_" + s.name + "}")

    def s_put(self, s):
        """A change inside a variable. First every key, position and the new value, in the order of the language; then the change itself."""
        chain, y = [], s.to
        while y.op in ("pick", "field", "dget"):
            if y.op != "field":
                chain.append(y.a[1])
            y = y.a[0]
        if y.op == "idx":
            chain.append(y.a[0])
        where, value = [], []
        for i in reversed(chain):
            if i.op != "const":
                t = self.temp()
                where.append(f"let {t}: {blood_type(i.ty)} = {self.owned(i)}")
                self.held[id(i)] = t
        if s.x is not None:
            v = self.temp()
            value = [f"let {v}: {blood_type(s.x.ty)} = {self.owned(s.x)}"]
        for line in value + where if s.value_first else where + value:
            self.w(line, s.line)
        cs = "true" if self.f.lang == "csharp" else "false"
        if s.how in ("append", "clear"):
            self.w(f"{self.x(s.to)}.push({v})" if s.how == "append" else f"ulf_d_clear(mut {self.x(s.to)})", s.line)
        elif s.to.op == "dget":
            d, k = self.x(s.to.a[0]), self.x(s.to.a[1])
            if s.how == "del":  # stops here, on the line of the user, when there is no such key
                self.w(f"let {self.temp()}: bool = {d}.live[ulf_d_find({d}, {k})]", s.line)
            if s.how == "add":
                self.w(f"let {self.temp()}: bool = [true][if ulf_d_find({d}, {k}) == {NONE}u64 {{ 0u64 }} else {{ 18446744069414584320u64 }}]", s.line)
            self.w(f"ulf_d_{s.how}(mut {d}, {k}, {v}, {cs})" if s.x is not None else f"ulf_d_del(mut {d}, {k}, {'true' if s.how == 'del' else 'false'}, {cs})", s.line)
        else:
            self.w(f"{self.x(s.to)} = {v}", s.line)
        if s.x is not None and not composite(s.x.ty):
            self.note(s, s.name, f"(changed inside) ${{{v}}}" if s.x.ty != "str" and s.how != "append" and s.to.op != "dget" else "(changed inside)")
        self.held = {}

    def s_setidx(self, s):
        el, t = s.x.ty, self.temp()
        a = f"let {t}: {blood_type(el)} = {self.owned(s.x)}"
        b = f"let {t}i: u64 = {self.at(s.name, s.i, s.py)}"
        self.w("\n".join([a, b] if s.value_first else [b, a]) + f"\nv_{s.name}[{t}i] = {t}", s.line)
        if not composite(el):
            self.note(s, s.name, f"(item ${{{t}i}}) ${{{t}}}")

    def s_append(self, s):
        t = self.temp()
        self.w(f"let {t}: {blood_type(s.x.ty)} = {self.owned(s.x)}"
               + (f'\nstd.sys.Stdio.eprintln("  line {s.line}: {s.name.split("__u")[0]} = (added) ${{{t}}}")' if self.trace and "__h" not in s.name and not composite(s.x.ty) else "")
               + f"\nv_{s.name}.push({t})", s.line)

    def s_if(self, s):
        self.w(f"if {self.x(s.c)} {{", s.line)
        self.inside(s.t)
        if s.f:
            self.w("} else {", s.line)
            self.inside(s.f)
        self.w("}", s.line)

    def inside(self, body):
        self.ind += 1
        self.block(body)
        self.ind -= 1

    def s_raise(self, s):
        if s.again:
            return self.w(f"fail v_{s.name}.clone()", s.line)  # in a loop this line can be reached twice
        t = self.temp()
        self.w(f'let {t}: str = {self.owned(s.x)}' if s.x else f'let {t}: str = ""', s.line)
        self.w(f'fail UlfErr {{ kind: {s.what}i64, msg: {t}, why: "", line: {s.line}i64, id: 0i64 }}', s.line)

    def s_exit(self, s):
        t = self.temp()
        self.w(f"let {t}: i64 = {self.x(s.x)}" + ("\nulf_f_end(mut ulf_in)" if self.files else "") + ("\nUlfPkg.end()" if self.pkg else "") + ("\nUlfUi.leave()" if self.ui else "")
               + f"\nstd.sys.Process.exit(({t} & 255i64).to_u8())", s.line)

    def s_halt(self, s):
        if self.f.prints:
            self.w(f"ulf_halt({s.line}i64, {self.x(s.x) if s.x else chr(34) * 2})", s.line)
        self.w("assert false", s.line)

    def s_try(self, s):
        hits = [h for h in s.handlers if h.hit]
        if not hits:  # nothing can go wrong here, or nothing that a handler wants
            self.block(s.body)
            return self.block(s.other)
        e, ok = "e" + self.temp(), "k" + self.temp()
        if s.other:
            self.w(f"let {ok}: bool = false", s.line)
        self.w("try {", s.line)
        self.inside(s.body)
        if s.other:
            self.w(f"    {ok} = true", s.line)
        self.w(f"}} catch {{ {e} => {{", s.line)
        rest = set().union(*(h.hit for h in hits)) | s.left
        depth = 0
        for h in hits:
            rest -= h.hit
            if rest:
                self.w("if " + " || ".join(f"{e}.kind == {i}i64" for i in sorted(h.hit)) + " {", h.line)
                depth += 1
            self.ind += 1
            self.w(f"v_{h.name} = {e}", h.line)
            self.block(h.body)
            self.ind -= 1
            if rest:
                self.w("} else {", h.line)
        if s.left:
            self.w(f"fail {e}", s.line)
        self.w("}" * depth + " } }", s.line)
        if s.other:
            self.w(f"if {ok} {{", s.line)
            self.inside(s.other)
            self.w("}", s.line)

    def s_while(self, s):
        self.w(f"while {self.x(s.c)} {{", s.line)
        self.loops.append(s)
        self.ind += 1
        self.rules(s.rules)
        self.ind -= 1
        self.inside(s.body)
        if not (s.body and s.body[-1].k in ("break", "continue", "return", "raise")):
            self.inside(s.update)
        self.loops.pop()
        self.w("}", s.line)

    def s_break(self, s): self.w("break", s.line)

    def s_continue(self, s):
        self.block(self.loops[-1].update)
        self.w("continue", s.line)

    def s_return(self, s):
        if s.x is None:
            if self.marks:
                self.w("{\n    let gone: i64 = UlfPkg.sweep(ulf_pm, 0i64)\n}", s.line)
            self.rules(self.f.ensures)
            return self.w("return", s.line)
        if self.marks:
            t = blood_type(s.x.ty)
            self.w("{", s.line)
            self.w(f"let r_out: {t} = {self.owned(s.x)}", s.line)
            if s.x.ty in PKGS:
                return self.w(f"return {t} {{ f_id__h0: UlfPkg.sweep(ulf_pm, r_out.f_id__h0) }}\n}}", s.line)
            self.w("let gone: i64 = UlfPkg.sweep(ulf_pm, 0i64)", s.line)
            if self.check and self.f.ensures or self.trace:
                self.w(f"let r_result: {t} = r_out", s.line)
                self.rules(self.f.ensures)
            return self.w("return r_out\n}", s.line)
        v = self.x(s.x) if s.x.op == "var" and composite(s.x.ty) and s.x.a_name not in dict(self.f.params) else self.owned(s.x)
        if self.check and self.f.ensures or self.trace:
            self.w("{", s.line)
            self.w(f"let r_result: {blood_type(s.x.ty)} = {v}", s.line)
            self.rules(self.f.ensures)
            if not composite(s.x.ty):
                self.note(s, f"{self.f.name}(...) result", "${r_result}")
            return self.w("return r_result\n}", s.line)
        self.w(f"return {v}", s.line)

    def s_print(self, s):
        # Work out every value first, so output printed by a called function keeps its order.
        out, chars = [], any(not isinstance(p, str) and p.op == "chr" for p in s.parts)
        pieces = []
        for p in s.parts:
            if isinstance(p, str):
                pieces.append(text(p))
                continue
            t = self.temp()
            if p.op == "chr":
                self.w(f"let {t}: u8 = ({self.x(p.a[0])}).to_u8()", s.line)
                pieces.append((t,))
            else:
                self.w(f"let {t}: str = {self.owned(p)}", s.line)
                pieces.append("${" + t + "}")
        for p in pieces + [None]:
            if isinstance(p, str):
                out.append(p)
                continue
            if "".join(out):
                self.w(f'ulf_out{"_err" if getattr(s, "err", False) else ""}("{"".join(out)}")', s.line)
            out = []
            if p:
                self.w(f"ulf_byte({p[0]})", s.line)

    def s_expr(self, s):
        if self.temps(s, s.x):
            self.w("let m: i64 = UlfPkg.mark()", s.line)
        c = self.x(s.x)
        if s.x.op == "dsame":
            return self.w(f"let {self.temp()}: bool = [true][if {c} {{ 0u64 }} else {{ 18446744069414584319u64 }}]", s.line)
        self.w(c if s.x.ty == "void" else f"let {self.temp()}: {blood_type(s.x.ty)} = {c}", s.line)
        if self.temps(s, s.x):
            self.w("let gone: i64 = UlfPkg.sweep(m, 0i64)", s.line)

    # ---- expressions

    def x(self, x):
        return self.held.get(id(x)) or getattr(self, "x_" + x.op)(x, *x.a)

    def x_always(self, x, a):
        """The value itself, after a check that is never left out: everything that reads the place it goes to relies on it."""
        t = self.temp()
        return f"(if true {{ let {t}: {blood_type(x.ty)} = {self.owned(a)}\n    assert {f'{self.whole(x.deep)}({t})' if x.deep else self.follows(x.fit, t)}\n    {t} }} else {{ {zero(x.ty, self.types)} }})"

    def x_const(self, x):
        return f'"{text(x.v)}"' if x.ty == "str" else number(x.v, x.ty)

    def x_var(self, x): return f"v_{x.a_name}"
    def x_entry(self, x): return f"{'p' if x.a_name in self.f.copied else 'o' if x.a_name in self.f.olds else 'v'}_{x.a_name}"
    def x_result(self, x): return "r_result"
    def x_listref(self, x): return ("mut " if x.mut else "") + f"v_{x.a_name}"
    def x_len(self, x):
        name = "r_result" if x.a_name == "result" else f"v_{x.a_name}"
        ty = self.f.ret if x.a_name == "result" else self.f.vars.get(x.a_name) or dict(self.f.params)[x.a_name]
        return f"ulf_d_len({name})" if ty.startswith("dict") else f"{name}.len().to_i64()"

    def at(self, name, i, py):
        if i.op == "const" and i.v >= 0:
            return f"{i.v}u64"
        c = self.x(i)
        if py:
            return f"ulf_at({c}, {'r' if name == 'result' else 'v'}_{name}.len())"
        return c if i.ty == "u64" else f"({c}).to_u64()"

    def x_idx(self, x, i): return f"{'r' if x.a_name == 'result' else 'v'}_{x.a_name}[{self.at(x.a_name, i, x.py)}]"

    def x_arith(self, x, a, b):
        a, b = self.x(a), self.x(b)
        # 'proved' is set only by 'ulf build --trust-proofs': this sum was proved to fit, so checking it is a waste of time.
        if (x.mode == "wrap" or getattr(x, "proved", False)) and x.sym in "+-*":
            return f"({a}).wrapping_{ {'+': 'add', '-': 'sub', '*': 'mul'}[x.sym] }({b})"
        return f"({a} {x.sym} {b})"

    def x_farith(self, x, a, b): return f"({self.x(a)} {x.sym} {self.x(b)})"
    def x_fneg(self, x, a): return f"(-{self.x(a)})"
    def x_bits(self, x, a, b): return f"({self.x(a)} {x.sym} {self.x(b)})"
    def x_shift(self, x, a, b): return f"({self.x(a)} {x.sym} {self.x(b)})"
    def x_cmp(self, x, a, b): return f"({self.x(a)} {x.rel} {self.x(b)})"
    def x_and(self, x, a, b): return f"({self.x(a)} && {self.x(b)})"
    def x_or(self, x, a, b): return f"({self.x(a)} || {self.x(b)})"
    def x_not(self, x, a): return f"(!{self.x(a)})"
    def x_nonzero(self, x, a): return f"ulf_nonzero_{x.ty}({self.x(a)})"
    def x_pyfmod(self, x, a, b): return f"ulf_pyfmod({self.x(a)}, {self.x(b)})"
    def x_floordiv(self, x, a, b): return f"ulf_div_i64({self.x(a)}, {self.x(b)})"
    def x_floormod(self, x, a, b): return f"ulf_mod_i64({self.x(a)}, {self.x(b)})"
    def x_pow(self, x, a, b): return f"ulf_pow({self.x(a)}, {self.x(b)})"
    def x_pyshl(self, x, a, b): return f"ulf_shl({self.x(a)}, {self.x(b)})"
    def x_pyshr(self, x, a, b): return f"ulf_shr({self.x(a)}, {self.x(b)})"

    def x_cond(self, x, c, t, f):
        return f"(if {self.x(c)} {{ {self.owned(t)} }} else {{ {self.owned(f)} }})"

    def x_conv(self, x, a):
        c, src, to = self.x(a), BLOOD[a.ty], BLOOD[x.ty]
        if src == to:
            return c
        if x.how == "fit" and to in INTS:
            if a.ty in FLOATS:
                return f"ulf_f2{to}({c if src == 'f64' else f'({c}).to_f64()'})"
            lo, hi = INTS[to]
            if not (lo <= INTS[src][0] and INTS[src][1] <= hi):
                wide = "u64" if src == "u64" else "i64"
                c = c if src == wide else f"({c}).to_{wide}()"
                return f"ulf_fit_{wide}_{to}({c})"
        return f"({c}).to_{to}()"

    def x_pyfn(self, x, *args):
        return f"ulf_py_{x.fn}({', '.join(self.x(a) for a in args)})"

    def x_math(self, x, a):
        return f"ulf_pysqrt({self.x(a)})" if x.py and x.fn == "sqrt" else f"std.f64.{x.fn}({self.x(a)})"

    def x_abs(self, x, a):
        if x.ty in FLOATS:
            return f"std.{x.ty}.abs({self.x(a)})"
        return self.x(a) if x.ty[0] == "u" else f"ulf_abs_{BLOOD[x.ty]}({self.x(a)})"

    def x_minmax(self, x, a, b):
        return f"ulf_{'py' if x.py and x.ty in FLOATS else ''}{x.fn}_{BLOOD[x.ty]}({self.x(a)}, {self.x(b)})"

    def x_list(self, x, *items):
        el = blood_type(x.ty[5:-1])
        return f"[{', '.join(self.owned(i) for i in items)}]" if items else f"Vec.new<{el}>()"

    def x_fill(self, x, v, n):
        if x.ty[5:-1] not in BLOOD or x.ty[5:-1] == "str":
            return f"ulf_fill({self.x(v)}, {self.x(n)}, {'true' if x.clip else 'false'})"
        return f"ulf_fill_{BLOOD[x.ty[5:-1]]}({self.x(v)}, {self.x(n)}, {'true' if x.clip else 'false'})"

    def x_show(self, x, a):
        c, ty, m = self.x(a), a.ty, x.mode
        if ty in FLOATS:
            code = {"python": 0, "js": 1, "jslog": 2, "csharp": 3 if ty == "f64" else 4, "java": 5 if ty == "f64" else 6}[m]
            return f'ulf_float("${{{c}}}", {code}i64)'
        if ty == "bool":
            return f"ulf_{'low' if m in ('js', 'jslog', 'java') else 'cap'}({c})"
        if ty == "char":
            return f"ulf_char({c})"
        return f'"${{{c}}}n"' if ty == "big" and m == "jslog" else f'"${{{c}}}"'

    def x_hex(self, x, a): return f"ulf_hex({self.x(a) if BLOOD[a.ty] == 'u64' else f'({self.x(a)}).to_u64()'})"
    def x_digits(self, x, a): return f'ulf_digits("${{{self.x(a)}}}", {x.width}u64)'
    def x_fixed(self, x, a): return f"ulf_fixed({self.x(a)}, {x.n}u64)"

    def x_join(self, x, *parts):
        return '"' + "".join(text(p.v) if p.op == "const" else "${" + self.x(p) + "}" for p in parts) + '"'

    def x_text(self, x, *args):
        code, kind = f"{x.lang}i64", "s"
        if x.fn == "toint" and getattr(x, "throws", None):
            lo, hi = INTS[x.fits] if x.fits in INTS else INTS["i64"]
            low = "(-9223372036854775807i64 - 1i64)" if lo == INTS["i64"][0] else f"({lo}i64)"
            return f"ulf_t_int({self.x(args[0])}, {code}, {low}, {0 if hi > INTS['i64'][1] else hi}i64, {x.line}i64)?"
        if x.fn == "tofloat" and getattr(x, "throws", None):
            return f"ulf_t_float({self.x(args[0])}, {code}, {x.line}i64)?"
        if x.fn in PLAIN_FAST and args[0].op == "var" and args[0].a_name in self.plain:
            code, kind = f"{code}, mut w_{args[0].a_name}", "w"
        return f"ulf_{kind}_{x.fn}({', '.join(self.x(a) for a in args)}, {code})"

    def x_none(self, x): return zero(x.ty, self.types)
    def x_must(self, x, a): return f"ulf_must_{a.ty[4:]}({self.x(a)})"
    def x_errname(self, x, a): return f"ulf_err_name({self.x(a)}.kind)"
    def x_errid(self, x, a): return f"{self.x(a)}.id"
    def x_errtext(self, x, a): return f"ulf_err_js({self.x(a)})" if x.js else f"{self.x(a)}.msg.clone()"
    def x_erris(self, x, a): return "(" + " || ".join(f"{self.x(a)}.kind == {i}i64" for i in x.ids) + ")"

    def x_input(self, x, *args):
        c = self.input(x, *args)
        raises = re.match(r"\w+", c).group() in self.raising
        if raises != bool(getattr(x, "throws", None)):
            raise UlfError(f"internal: it is not clear if '{x.fn}' can raise an error. Please report this", x.line, "internal")
        return c + "?" if raises else c

    def input(self, x, *args):
        if x.fn in FILES or x.fn in UIS:
            return f"ulf_in_{x.fn}({', '.join([self.x(a) for a in args] + [f'{x.lang}i64', f'{x.line}i64', 'mut ulf_in'])})"
        if x.fn in SYS:
            return f"ulf_in_{x.fn}({', '.join([self.x(a) for a in args] + [f'{x.lang}i64', f'{x.line}i64', 'mut ulf_in'])})"
        if x.fn in NETS:
            vals = [v for a in args for v in ([f"ulf_d_keys({self.x(a)})", f"ulf_d_vals({self.x(a)})"] if a.ty == HEADS else [self.x(a)])]
            return f"ulf_in_{x.fn}({', '.join(vals + [f'{x.lang}i64', f'{x.line}i64', 'mut ulf_in'])})"
        if x.fn == "pkg":
            return f"{x.made}({', '.join([x.spec] + [self.x(a) for a in args] + [f'{x.line}i64', 'mut ulf_in'])})"
        if x.fn == "json":
            return f"{x.made}({self.x(args[0])}, {x.lang}i64, {x.line}i64, {'true' if x.floats else 'false'})"
        if x.fn == "jput":
            return f"{x.made}({', '.join([self.x(a) for a in args] + [f'{x.line}i64'])})"
        if x.fn == "args":
            return f"ulf_in_args({x.lang}i64, {x.line}i64)"
        if x.fn == "argcut":
            return f"ulf_in_argcut({', '.join(self.x(a) for a in args)})"
        if getattr(x, "scan", False):
            return "ulf_in_scan(mut ulf_in)"
        first = ["true" if x.lang >= 3 else "false"] if x.fn == "line" else [self.x(a) for a in args]
        return f"ulf_in_{x.fn}({', '.join(first + ['mut ulf_in'])})"

    # ---- structs and dictionaries. A place inside a variable is written as that place, so nothing is copied just to look at it.

    def x_ref(self, x, a): return ("mut " if x.mut else "") + self.x(a)
    def x_field(self, x, a): return f"{self.x(a)}.f_{x.f}"
    def x_copy(self, x, a): return f"{self.x(a)}.clone()"

    def x_make(self, x, *vals):
        return f"S_{x.ty[4:]} {{ " + ", ".join(f"f_{f}: {self.owned(v)}" for (f, _), v in zip(self.types[x.ty[4:]], vals)) + " }"

    def x_dict(self, x, *items):
        out, cs = zero(x.ty), "true" if x.lang == 3 else "false"
        for k, v in zip(items[::2], items[1::2]):
            out = f"ulf_d_with({out}, {self.owned(k)}, {self.owned(v)}, {cs}, {'true' if x.adds else 'false'})"
        return out

    def x_dget(self, x, d, k):
        if not is_place(d):
            return f"ulf_d_get({self.x(d)}, {self.x(k)})"
        d = self.x(d)
        return f"{d}.vals[ulf_d_find({d}, {self.x(k)})]"

    def x_dgetor(self, x, d, k, v): return f"ulf_d_or({self.x(d)}, {self.x(k)}, {self.owned(v)})"
    def x_dhas(self, x, d, k): return f"(ulf_d_find({self.x(d)}, {self.x(k)}) != {NONE}u64)"
    def x_dslots(self, x, d): return f"ulf_d_slots({self.x(d)})"
    def x_dkeys(self, x, d): return f"ulf_d_keys({self.x(d)})"
    def x_dvals(self, x, d): return f"ulf_d_vals({self.x(d)})"
    def x_dkey(self, x, d, i): return f"{self.x(d)}.keys[({self.x(i)}).to_u64()]"
    def x_dval(self, x, d, i): return f"{self.x(d)}.vals[({self.x(i)}).to_u64()]"
    def x_dsame(self, x, a, b): return f"{self.x(a)} == {self.x(b)}"

    def x_pick(self, x, xs, i):
        if is_place(xs):
            v = self.x(xs)
            at = f"{i.v}u64" if i.op == "const" and i.v >= 0 else f"ulf_at({self.x(i)}, {v}.len())" if x.py else f"({self.x(i)}).to_u64()"
            return f"{v}[{at}]"
        if composite(x.ty):
            return f"ulf_pick({self.x(xs)}, {self.x(i)}, {'true' if x.py else 'false'})"
        return f"ulf_pick_{BLOOD[x.ty]}({self.x(xs)}, {self.x(i)}, {'true' if x.py else 'false'})"
    def x_lhas(self, x, xs, v): return f"ulf_has_{BLOOD[v.ty]}({self.x(xs)}, {self.x(v)})"
    def x_size(self, x, xs): return f"ulf_d_len({self.x(xs)})" if xs.ty.startswith("dict") else f"({self.x(xs)}).len().to_i64()"

    def x_call(self, x, *args):
        return f"f_{x.fn}({', '.join([self.x(a) for a in args] + (['mut ulf_in'] if x.fn in self.reads else []))})" + ("?" if self.funcs[x.fn].throws else "")
