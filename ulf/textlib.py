"""Text, the way each language counts and cuts it. Text is stored as UTF-8.

Every function gets the language as its last value: 0 Python, 1 JavaScript, 2 C, 3 C#, 4 Java.
Python counts whole characters, JavaScript, C# and Java count UTF-16 units (an emoji is 2), and C counts bytes.
Where a language would give half a character, or something ulf has no value for (undefined, NaN, null), the program stops.
"""
from .argslib import ARGS_WHY
from .iolib import FILES, JSON_WHY
from .uilib import UIS

# name: (types of the values it takes, type of the result, how it can stop: None means never)
TEXT = {
    "len": (["str"], "i64", None), "at": (["str", "i64"], "str", "position"), "unit": (["str", "i64"], "char", "position"), "byte": (["str", "i64"], "i8", "position"),
    "cut": (["str", "i64", "i64"], "str", None), "sub": (["str", "i64", "i64"], "str", "this part can be outside the text"),
    "find": (["str", "str"], "i64", None), "has": (["str", "str"], "bool", None), "starts": (["str", "str"], "bool", None), "ends": (["str", "str"], "bool", None),
    "replace": (["str", "str", "str"], "str", "the text to replace can be empty"), "count": (["str", "str"], "i64", "the text to count can be empty"),
    "strip": (["str"], "str", None), "upper": (["str"], "str", "only the letters A to Z work here, and this text can have others"),
    "lower": (["str"], "str", "only the letters A to Z work here, and this text can have others"),
    "split": (["str", "str"], "list[str]", "the separator can be empty"), "words": (["str"], "list[str]", None), "chars": (["str"], "list[str]", None),
    "units": (["str"], "list[char]", None), "glue": (["str", "list[str]"], "str", None), "times": (["str", "i64"], "str", None), "rev": (["str"], "str", None),
    "toint": (["str"], "i64", "this text may not be a whole number that fits"), "tofloat": (["str"], "f64", "this text may not be a number"),
    "ord": (["str"], "i64", "this text may not be exactly one character"), "chr": (["i64"], "str", "this number may not be a character"),
    "cmp": (["str", "str"], "i64", None), "isdigit": (["str"], "bool", "only plain characters work here, and this text can have others"),
    "isalpha": (["str"], "bool", "only plain characters work here, and this text can have others"), "isspace": (["str"], "bool", None),
    "ctype": (["i64", "i64"], "i64", "only plain characters work here, and this one can be another"),
    "jssub": (["str", "i64", "i64"], "str", None), "jsat": (["str", "i64"], "str", None), "jschars": (["str"], "list[str]", None),
    "replace1": (["str", "str", "str"], "str", None), "fromunits": (["list[char]"], "str", "these may not be whole characters"),
    "jpart": (["str", "i64", "i64"], "str", "this part can be outside the text"), "trim": (["str"], "str", None), "jpath": (["str"], "str", None), "jsplit": (["str", "str"], "list[str]", None), "jwords": (["str"], "list[str]", None),
    "pad": (["str", "i64", "i64"], "str", None), "jfix": (["f64", "i64"], "str", None), "group": (["str"], "str", None), "jround": (["f64"], "i64", None),
}
INPUT = {"line": ("str", "there may be no more input"), "ask": ("str", "there may be no more input"), "all": ("str", "the input may not be UTF-8 text"),
         "byte": ("i64", None), "args": ("list[str]", ARGS_WHY), "argcut": ("list[str]", None), "more": ("bool", None), "json": (None, JSON_WHY), "jput": ("str", None), **{k: v[1:] for k, v in (*FILES.items(), *UIS.items())}}
CODE = {"python": 0, "js": 1, "c": 2, "csharp": 3, "java": 4}
PLAIN_FAST = {"len", "at", "unit", "cut", "sub", "jssub", "jsat", "jpart"}  # these remember places in a text that is read in a loop

# What to say when a runtime function stops the program.
WHY = {"ulf_w_jpart": "this part is outside the text, or cuts a character in two", "ulf_in_scan": "there is no more input, or this line has an unusual line end inside it",
       "ulf_s_toint": "this text is not a whole number that fits", "ulf_s_tofloat": "this text is not a number", 
       "ulf_byte_of": "this text position is outside the text, or cuts a character in two",
       "ulf_w_at": "this text position is outside the text, or cuts a character in two", "ulf_near": "this text position is outside the text", "ulf_w_unit": "this text position is outside the text",
       "ulf_s_byte": "this text position is outside the text", "ulf_w_sub": "this part is outside the text", "ulf_s_split": "the text to look for is empty",
       "ulf_s_replace": "a $ in the new text has a special meaning in JavaScript, which ulf does not have", "ulf_s_replace1": "a $ in the new text has a special meaning in JavaScript, which ulf does not have",
       "ulf_s_times": "text cannot be repeated a negative number of times", "ulf_case": "changing case works only for the letters A to Z, and this text has others",
       "ulf_all": "this works only for plain characters, and this text has others", "ulf_s_ord": "this is not exactly one character", "ulf_s_chr": "this number is not a character",
       "ulf_char": "this is half a character, which cannot be text", "ulf_s_ctype": "this works only for plain characters", "ulf_s_jschars": "splitting would cut a character in two", "ulf_s_fromunits": "these are not whole characters",
       "ulf_in_line": "there is no more input", "ulf_utf8": "the input is not UTF-8 text", "ulf_pow": "** got too big, or the power is negative", "ulf_shl": "<< got too big, or the amount is negative",
       "ulf_shr": "the shift amount is negative", "ulf_pysqrt": "square root of a negative number", "ulf_pyfmod": "division by zero",
       "ulf_py_factorial": "math.factorial needs a number from 0 to 20 here", "ulf_py_isqrt": "math.isqrt of a negative number"}

BLOOD_TEXT = r'''
fn ulf_wide(u: i64) -> bool { u == 1i64 || u >= 3i64 }
fn ulf_size(b: u8) -> u64 { if b < 128u8 { 1u64 } else { if b < 224u8 { 2u64 } else { if b < 240u8 { 3u64 } else { 4u64 } } } }
fn ulf_part(s: str, a: u64, b: u64) -> str { s[a..b].clone() }
fn ulf_s_len(s: str, u: i64) -> i64 {
    if u == 2i64 { return s.len().to_i64() }
    let n: i64 = 0i64
    let i: u64 = 0u64
    let wide: bool = ulf_wide(u)
    while i < s.len() {
        let b: u8 = s.byte(i)
        if b < 128u8 || b >= 192u8 { n = n + 1i64 }
        if wide && b >= 240u8 { n = n + 1i64 }
        i = i + 1u64
    }
    n
}
/// What is known about where characters are in one text. Reading s[i] again and again would be slow if every read counted from the start,
/// so two places are remembered, and the search starts at the nearer one. Each place is a unit number and its byte.
struct UlfPos {
    plain: bool
    n: i64
    au: i64
    ab: u64
    bu: i64
    bb: u64
}
fn ulf_pos(s: str, u: i64) -> UlfPos {
    let n: i64 = ulf_s_len(s, u)
    UlfPos { plain: n == s.len().to_i64(), n: n, au: 0i64, ab: 0u64, bu: n, bb: s.len() }
}
/// The same text with more added at its end.
fn ulf_pos_add(mut w: UlfPos, more: str, u: i64) {
    let n: i64 = ulf_s_len(more, u)
    w.plain = w.plain && n == more.len().to_i64()
    w.n = w.n + n
}
/// Moves a remembered place to the character that holds unit `at` (0 ..= length), and says whether it is the second one.
fn ulf_near(s: str, at: i64, u: i64, mut w: UlfPos) -> bool {
    assert at >= 0i64 && at <= w.n
    let da: i64 = if at > w.au { at - w.au } else { w.au - at }
    let db: i64 = if at > w.bu { at - w.bu } else { w.bu - at }
    let second: bool = db < da
    let k: i64 = if second { w.bu } else { w.au }
    let i: u64 = if second { w.bb } else { w.ab }
    if w.plain {
        k = at
        i = at.to_u64()
    }
    let wide: bool = ulf_wide(u)
    while k < at {
        let b: u8 = s.byte(i)
        let step: i64 = if wide && b >= 240u8 { 2i64 } else { 1i64 }
        if k + step > at { break }
        k = k + step
        i = i + ulf_size(b)
    }
    while k > at {
        i = i - 1u64
        while (s.byte(i) & 192u8) == 128u8 { i = i - 1u64 }
        k = k - (if wide && s.byte(i) >= 240u8 { 2i64 } else { 1i64 })
    }
    if second { w.bu = k
        w.bb = i } else { w.au = k
        w.ab = i }
    second
}
/// The byte where unit `at` starts. Stops in the middle of a character.
fn ulf_byte_of(s: str, at: i64, u: i64, mut w: UlfPos) -> u64 {
    let second: bool = ulf_near(s, at, u, mut w)
    assert (if second { w.bu } else { w.au }) == at
    if second { w.bb } else { w.ab }
}
fn ulf_w_len(s: str, u: i64, mut w: UlfPos) -> i64 { w.n }
fn ulf_w_at(s: str, i: i64, u: i64, mut w: UlfPos) -> str {
    let k: i64 = if u == 0i64 && i < 0i64 { i + w.n } else { i }
    let a: u64 = ulf_byte_of(s, k, u, mut w)
    assert a < s.len()
    let n: u64 = ulf_size(s.byte(a))
    assert !(ulf_wide(u) && n == 4u64)
    ulf_part(s, a, a + n)
}
fn ulf_w_unit(s: str, at: i64, u: i64, mut w: UlfPos) -> u16 {
    let second: bool = ulf_near(s, at, u, mut w)
    let i: u64 = if second { w.bb } else { w.ab }
    let k: i64 = if second { w.bu } else { w.au }
    assert i < s.len()
    let c: u32 = ulf_code(s, i)
    if c < 65536u32 { return c.to_u16() }
    if k == at { (55296u32 + ((c - 65536u32) >> 10u32)).to_u16() } else { (56320u32 + ((c - 65536u32) & 1023u32)).to_u16() }
}
fn ulf_code(s: str, i: u64) -> u32 {
    let b: u32 = s.byte(i).to_u32()
    if b < 128u32 { return b }
    let x: u32 = s.byte(i + 1u64).to_u32() & 63u32
    if b < 224u32 { return ((b & 31u32) << 6u32) | x }
    let y: u32 = s.byte(i + 2u64).to_u32() & 63u32
    if b < 240u32 { return ((b & 15u32) << 12u32) | (x << 6u32) | y }
    ((b & 7u32) << 18u32) | (x << 12u32) | (y << 6u32) | (s.byte(i + 3u64).to_u32() & 63u32)
}
fn ulf_s_byte(s: str, i: i64, u: i64) -> i8 {
    assert i >= 0i64 && i <= s.len().to_i64()
    if i == s.len().to_i64() { 0i8 } else { s.byte(i.to_u64()).to_i8() }
}
fn ulf_clip(i: i64, n: i64) -> i64 {
    let k: i64 = if i < 0i64 { i + n } else { i }
    if k < 0i64 { 0i64 } else { if k > n { n } else { k } }
}
fn ulf_w_cut(s: str, a: i64, b: i64, u: i64, mut w: UlfPos) -> str {
    let lo: i64 = ulf_clip(a, w.n)
    let hi: i64 = ulf_clip(b, w.n)
    if lo >= hi { return "" }
    let x: u64 = ulf_byte_of(s, lo, u, mut w)
    ulf_part(s, x, ulf_byte_of(s, hi, u, mut w))
}
fn ulf_w_sub(s: str, a: i64, count: i64, u: i64, mut w: UlfPos) -> str {
    let n: i64 = w.n
    let k: i64 = if count == 9223372036854775807i64 { n - a } else { count }
    assert a >= 0i64 && k >= 0i64 && a <= n && k <= n - a
    let x: u64 = ulf_byte_of(s, a, u, mut w)
    ulf_part(s, x, ulf_byte_of(s, a + k, u, mut w))
}
fn ulf_find_byte(s: str, t: str, start: u64) -> i64 {
    if t.len() == 0u64 { return start.to_i64() }
    try { s.find_from(t, start)?.to_i64() } catch { std.NotFound { .. } => -1i64 }
}
fn ulf_s_find(s: str, t: str, u: i64) -> i64 {
    let at: i64 = ulf_find_byte(s, t, 0u64)
    if at <= 0i64 { return at }
    ulf_s_len(ulf_part(s, 0u64, at.to_u64()), u)
}
fn ulf_s_has(s: str, t: str, u: i64) -> bool { ulf_find_byte(s, t, 0u64) >= 0i64 }
fn ulf_s_starts(s: str, t: str, u: i64) -> bool { t.len() == 0u64 || s.starts_with(t) }
fn ulf_s_ends(s: str, t: str, u: i64) -> bool { t.len() == 0u64 || s.ends_with(t) }
fn ulf_s_split(s: str, t: str, u: i64) -> Vec<str> {
    assert t.len() > 0u64
    let out: Vec<str> = []
    let i: u64 = 0u64
    while true {
        let at: i64 = ulf_find_byte(s, t, i)
        if at < 0i64 { break }
        out.push(ulf_part(s, i, at.to_u64()))
        i = at.to_u64() + t.len()
    }
    out.push(ulf_part(s, i, s.len()))
    out
}
fn ulf_s_count(s: str, t: str, u: i64) -> i64 { ulf_s_split(s, t, u).len().to_i64() - 1i64 }
fn ulf_s_glue(sep: str, xs: Vec<str>, u: i64) -> str {
    let out: str = ""
    let i: u64 = 0u64
    while i < xs.len() {
        if i > 0u64 { out.push(sep) }
        out.push(xs[i])
        i = i + 1u64
    }
    out
}
fn ulf_s_replace(s: str, t: str, r: str, u: i64) -> str {
    // In JavaScript, "$" in the new text has a special meaning, which ulf does not have.
    assert !(u == 1i64 && r.contains("$$"))
    ulf_s_glue(r, ulf_s_split(s, t, u), u)
}
fn ulf_s_replace1(s: str, t: str, r: str, u: i64) -> str {
    assert !r.contains("$$")
    let at: i64 = ulf_find_byte(s, t, 0u64)
    if at < 0i64 { return s.clone() }
    "${ulf_part(s, 0u64, at.to_u64())}$r${ulf_part(s, at.to_u64() + t.len(), s.len())}"
}
/// Java's substring(a, b)
fn ulf_w_jpart(s: str, a: i64, b: i64, u: i64, mut w: UlfPos) -> str {
    let n: i64 = w.n
    let k: i64 = if b == 9223372036854775807i64 { n } else { b }
    assert a >= 0i64 && a <= k && k <= n
    let x: u64 = ulf_byte_of(s, a, u, mut w)
    ulf_part(s, x, ulf_byte_of(s, k, u, mut w))
}
fn ulf_s_jpart(s: str, a: i64, b: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_jpart(s, a, b, u, mut w) }
/// Java's trim: everything up to the plain space goes.
fn ulf_s_trim(s: str, u: i64) -> str {
    let a: u64 = 0u64
    let b: u64 = s.len()
    while a < b && s.byte(a) <= 32u8 { a = a + 1u64 }
    while b > a && s.byte(b - 1u64) <= 32u8 { b = b - 1u64 }
    ulf_part(s, a, b)
}
/// Path.of: one / where there were more, and none at the end.
fn ulf_s_jpath(s: str, u: i64) -> str {
    let out: str = ""
    let i: u64 = 0u64
    while i < s.len() {
        let a: u64 = i
        while i < s.len() && s.byte(i) != 47u8 { i = i + 1u64 }
        out.push(ulf_part(s, a, i))
        while i < s.len() && s.byte(i) == 47u8 { i = i + 1u64 }
        if i > a && s.byte(i - 1u64) == 47u8 && (i < s.len() || out.len() == 0u64) { out.push("/") }
    }
    out
}
/// The text Java's parseDouble reads: without spaces around it, and without the f or d behind it.
fn ulf_java_number(text: str) -> str {
    let s: str = ulf_s_trim(text, 4i64)
    if s.len() < 2u64 { return s }
    let c: u8 = s.byte(s.len() - 1u64) | 32u8
    if (c == 102u8 || c == 100u8) && (ulf_digit(s.byte(s.len() - 2u64)) || s.byte(s.len() - 2u64) == 46u8) { ulf_part(s, 0u64, s.len() - 1u64) } else { s }
}
/// Java drops the empty texts at the end. A text without the separator stays whole, also an empty one.
fn ulf_s_jsplit(s: str, t: str, u: i64) -> Vec<str> { ulf_j_tail(ulf_s_split(s, t, u)) }
fn ulf_j_tail(all: Vec<str>) -> Vec<str> {
    let n: u64 = all.len()
    if n > 1u64 { while n > 0u64 && all[n - 1u64].len() == 0u64 { n = n - 1u64 } }
    let out: Vec<str> = []
    let i: u64 = 0u64
    while i < n { out.push(all[i].clone())
        i = i + 1u64 }
    out
}
/// split("\\s+"): a gap at the start gives an empty text first.
fn ulf_s_jwords(s: str, u: i64) -> Vec<str> {
    let out: Vec<str> = []
    let a: u64 = 0u64
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        if b == 32u8 || (b >= 9u8 && b <= 13u8) {
            out.push(ulf_part(s, a, i))
            while i < s.len() && (s.byte(i) == 32u8 || (s.byte(i) >= 9u8 && s.byte(i) <= 13u8)) { i = i + 1u64 }
            a = i
        } else { i = i + 1u64 }
    }
    out.push(ulf_part(s, a, s.len()))
    ulf_j_tail(out)
}
/// A width in a format. how: 0 spaces in front, 1 spaces behind, 2 zeros behind the sign.
fn ulf_s_pad(s: str, n: i64, how: i64, u: i64) -> str {
    let gap: i64 = n - ulf_s_len(s, u)
    if gap <= 0i64 { return s.clone() }
    let fill: str = ulf_s_times(if how == 2i64 { "0" } else { " " }, gap, u)
    if how == 1i64 { return "$s$fill" }
    if how == 2i64 && s.len() > 0u64 && (s.byte(0u64) == 45u8 || s.byte(0u64) == 43u8) { return "${ulf_part(s, 0u64, 1u64)}$fill${ulf_part(s, 1u64, s.len())}" }
    "$fill$s"
}
/// 1234567.5 as 1,234,567.5
fn ulf_s_group(s: str, u: i64) -> str {
    let from: u64 = if s.len() > 0u64 && !ulf_digit(s.byte(0u64)) { 1u64 } else { 0u64 }
    let end: u64 = from
    while end < s.len() && ulf_digit(s.byte(end)) { end = end + 1u64 }
    let out: str = ulf_part(s, 0u64, from)
    let i: u64 = from
    while i < end {
        if i > from && (end - i) % 3u64 == 0u64 { out.push(",") }
        out.push(ulf_part(s, i, i + 1u64))
        i = i + 1u64
    }
    out.push(ulf_part(s, end, s.len()))
    out
}
/// Java's %.Nf: the shortest decimal digits of the number, rounded half up.
fn ulf_s_jfix(x: f64, places: i64, u: i64) -> str {
    if x != x { return "NaN" }
    let raw: str = "$x"
    let out: str = if raw.starts_with("-") { "-" } else { "" }
    if raw.contains("inf") { out.push("Infinity")
        return out }
    let ds: Vec<u8> = []
    let point: i64 = 0i64
    let ex: i64 = 0i64
    let part: i64 = 0i64
    let exneg: bool = false
    let i: u64 = 0u64
    while i < raw.len() {
        let c: u8 = raw.byte(i)
        i = i + 1u64
        if c == 46u8 { part = 1i64 }
        if c == 101u8 { part = 2i64 }
        if c == 45u8 && part == 2i64 { exneg = true }
        if ulf_digit(c) {
            if part == 2i64 { ex = ex * 10i64 + (c - 48u8).to_i64() } else {
                ds.push(c - 48u8)
                if part == 0i64 { point = point + 1i64 }
            }
        }
    }
    point = if exneg { point - ex } else { point + ex }
    if point < 1i64 {
        let more: Vec<u8> = []
        while point < 1i64 { more.push(0u8)
            point = point + 1i64 }
        for d in ds { more.push(d) }
        ds = more
    }
    let keep: i64 = point + places
    while ds.len().to_i64() < keep + 1i64 { ds.push(0u8) }
    let up: bool = ds[keep.to_u64()] >= 5u8
    let k: u64 = keep.to_u64()
    while up && k > 0u64 {
        k = k - 1u64
        if ds[k] == 9u8 { ds[k] = 0u8 } else { ds[k] = ds[k] + 1u8
            up = false }
    }
    if up { out.push("1") }
    let j: i64 = 0i64
    while j < point - 1i64 && !up && ds[j.to_u64()] == 0u8 { j = j + 1i64 }
    while j < keep {
        if j == point { out.push(".") }
        out.push("${ds[j.to_u64()].to_i64()}")
        j = j + 1i64
    }
    out
}
fn ulf_s_jround(x: f64, u: i64) -> i64 {
    if x != x { return 0i64 }
    let r: f64 = std.f64.floor(x)
    (if x - r >= 0.5f64 { r + 1.0f64 } else { r }).to_i64()
}
fn ulf_w_jssub(s: str, a: i64, b: i64, u: i64, mut w: UlfPos) -> str {
    let x: i64 = if a < 0i64 { 0i64 } else { a }
    let y: i64 = if b < 0i64 { 0i64 } else { b }
    if x < y { ulf_w_cut(s, x, y, u, mut w) } else { ulf_w_cut(s, y, x, u, mut w) }
}
fn ulf_w_jsat(s: str, i: i64, u: i64, mut w: UlfPos) -> str { if i < 0i64 || i == 9223372036854775807i64 { "" } else { ulf_w_cut(s, i, i + 1i64, u, mut w) } }
fn ulf_s_jschars(s: str, u: i64) -> Vec<str> {
    let i: u64 = 0u64
    while i < s.len() { assert s.byte(i) < 240u8
        i = i + 1u64 }
    ulf_s_chars(s, u)
}
fn ulf_s_fromunits(v: Vec<u16>, u: i64) -> str {
    let out: str = ""
    let i: u64 = 0u64
    while i < v.len() {
        let c: u32 = v[i].to_u32()
        i = i + 1u64
        if c >= 55296u32 && c < 57344u32 {
            assert c < 56320u32 && i < v.len()
            let d: u32 = v[i].to_u32()
            assert d >= 56320u32 && d < 57344u32
            c = 65536u32 + ((c - 55296u32) << 10u32) + (d - 56320u32)
            i = i + 1u64
        }
        out.push(ulf_chr(c))
    }
    out
}
fn ulf_s_at(s: str, i: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_at(s, i, u, mut w) }
fn ulf_s_unit(s: str, i: i64, u: i64) -> u16 { let w: UlfPos = ulf_pos(s, u)
    ulf_w_unit(s, i, u, mut w) }
fn ulf_s_cut(s: str, a: i64, b: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_cut(s, a, b, u, mut w) }
fn ulf_s_sub(s: str, a: i64, b: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_sub(s, a, b, u, mut w) }
fn ulf_s_jssub(s: str, a: i64, b: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_jssub(s, a, b, u, mut w) }
fn ulf_s_jsat(s: str, a: i64, u: i64) -> str { let w: UlfPos = ulf_pos(s, u)
    ulf_w_jsat(s, a, u, mut w) }
fn ulf_space(c: u32, u: i64) -> bool {
    if c <= 32u32 { return c == 32u32 || (c >= 9u32 && c <= 13u32) || ((u == 0i64 || u == 4i64) && c >= 28u32) }
    if u == 9i64 { return false }
    if u == 4i64 && (c == 160u32 || c == 8199u32 || c == 8239u32) { return false }
    if c == 133u32 { return u == 0i64 || u == 3i64 }
    if c == 65279u32 { return u == 1i64 }
    c == 160u32 || c == 5760u32 || (c >= 8192u32 && c <= 8202u32) || c == 8232u32 || c == 8233u32 || c == 8239u32 || c == 8287u32 || c == 12288u32
}
fn ulf_s_strip(s: str, u: i64) -> str {
    let a: u64 = s.len()
    let b: u64 = 0u64
    let i: u64 = 0u64
    while i < s.len() {
        let next: u64 = i + ulf_size(s.byte(i))
        if !ulf_space(ulf_code(s, i), u) {
            if a == s.len() { a = i }
            b = next
        }
        i = next
    }
    if b == 0u64 { "" } else { ulf_part(s, a, b) }
}
fn ulf_s_words(s: str, u: i64) -> Vec<str> {
    let out: Vec<str> = []
    let a: u64 = 0u64
    let i: u64 = 0u64
    while i < s.len() {
        let next: u64 = i + ulf_size(s.byte(i))
        if ulf_space(ulf_code(s, i), u) {
            if i > a { out.push(ulf_part(s, a, i)) }
            a = next
        }
        i = next
    }
    if s.len() > a { out.push(ulf_part(s, a, s.len())) }
    out
}
fn ulf_s_chars(s: str, u: i64) -> Vec<str> {
    let out: Vec<str> = []
    let i: u64 = 0u64
    while i < s.len() {
        let next: u64 = i + ulf_size(s.byte(i))
        out.push(ulf_part(s, i, next))
        i = next
    }
    out
}
fn ulf_s_units(s: str, u: i64) -> Vec<u16> {
    let out: Vec<u16> = []
    let i: u64 = 0u64
    while i < s.len() {
        let c: u32 = ulf_code(s, i)
        if c < 65536u32 { out.push(c.to_u16()) } else {
            out.push((55296u32 + ((c - 65536u32) >> 10u32)).to_u16())
            out.push((56320u32 + ((c - 65536u32) & 1023u32)).to_u16())
        }
        i = i + ulf_size(s.byte(i))
    }
    out
}
fn ulf_s_rev(s: str, u: i64) -> str {
    let all: Vec<str> = ulf_s_chars(s, u)
    let out: str = ""
    let i: u64 = all.len()
    while i > 0u64 { i = i - 1u64
        out.push(all[i]) }
    out
}
fn ulf_s_times(s: str, n: i64, u: i64) -> str {
    assert n >= 0i64 || u == 0i64
    let out: str = ""
    let i: i64 = 0i64
    while i < n { out.push(s)
        i = i + 1i64 }
    out
}
fn ulf_case(s: str, first: u8, change: bool) -> str {
    let out: Vec<u8> = []
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        assert b < 128u8
        out.push(if b >= first && b < first + 26u8 { b ^ 32u8 } else { b })
        i = i + 1u64
    }
    std.text.from_utf8(out) ?? ""
}
fn ulf_s_upper(s: str, u: i64) -> str { ulf_case(s, 97u8, true) }
fn ulf_s_lower(s: str, u: i64) -> str { ulf_case(s, 65u8, true) }
/// Text between quotes, as Python shows it in its messages.
fn ulf_repr(s: str) -> str {
    let q: str = if s.contains("'") && !s.contains("\"") { "\"" } else { "'" }
    let out: str = q.clone()
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        let n: u64 = ulf_size(b)
        if b == 10u8 { out.push("\\n") } else { if b == 13u8 { out.push("\\r") } else { if b == 9u8 { out.push("\\t") } else { if b == 92u8 { out.push("\\\\") } else {
        if b == 39u8 && q == "'" { out.push("\\'") } else { if b < 32u8 || b == 127u8 { out.push(if b < 16u8 { "\\x0${ulf_hex(b.to_u64())}" } else { "\\x${ulf_hex(b.to_u64())}" }) } else { out.push(s[i..i + n]) } } } } } }
        i = i + n
    }
    out.push(q)
    out
}
fn ulf_digit(b: u8) -> bool { b >= 48u8 && b <= 57u8 }
/// Python int(), JavaScript parseInt(), C atoi() and C# Parse(). They differ in what may stand around the digits.
fn ulf_s_toint(text: str, u: i64) -> i64 {
    let s: str = if u == 4i64 { text.clone() } else { if u == 3i64 { ulf_s_strip(text, 9i64) } else { ulf_s_strip(text, u) } }
    let i: u64 = 0u64
    let neg: bool = false
    if s.len() > 0u64 && (s.byte(0u64) == 45u8 || s.byte(0u64) == 43u8) {
        neg = s.byte(0u64) == 45u8
        i = 1u64
    }
    let start: u64 = i
    let v: i64 = 0i64
    while i < s.len() {
        let b: u8 = s.byte(i)
        if ulf_digit(b) { v = v * 10i64 - (b - 48u8).to_i64() } else {
            let gap: bool = u == 0i64 && b == 95u8 && i > start && i + 1u64 < s.len() && ulf_digit(s.byte(i - 1u64)) && ulf_digit(s.byte(i + 1u64))
            if !gap {
                assert u == 1i64 || u == 2i64
                assert !(u == 1i64 && (b == 120u8 || b == 88u8) && i == start + 1u64 && v == 0i64)
                break
            }
        }
        i = i + 1u64
    }
    assert i > start || u == 2i64
    assert u != 1i64 || v >= -9007199254740991i64
    assert !(u == 1i64 && neg && v == 0i64)  // JavaScript gives -0 here
    if neg { v } else { -v }
}
fn ulf_s_tofloat(text: str, u: i64) -> f64 {
    let s: str = if u == 4i64 { ulf_java_number(text) } else { ulf_s_strip(text, u) }
    if u == 1i64 && s.len() == 0u64 { return 0.0f64 }
    let i: u64 = 0u64
    let neg: bool = false
    let clean: str = ""
    if s.len() > 0u64 && (s.byte(0u64) == 45u8 || s.byte(0u64) == 43u8) {
        neg = s.byte(0u64) == 45u8
        i = 1u64
    }
    let rest: str = ulf_part(s, i, s.len())
    let sign: f64 = if neg { -1.0f64 } else { 1.0f64 }
    if u == 1i64 {
        if rest == "Infinity" { return sign * (1.0f64 / ulf_zero()) }
        assert !(rest.len() > 1u64 && rest.byte(0u64) == 48u8 && !ulf_digit(rest.byte(1u64)) && rest.byte(1u64) != 46u8 && rest.byte(1u64) != 101u8 && rest.byte(1u64) != 69u8)
    } else {
        let plain: bool = rest.len() == 3u64 || rest.len() == 8u64
        if plain && !ulf_digit(rest.byte(0u64)) && rest.byte(0u64) != 46u8 {
            let low: str = ulf_case(rest, 65u8, true)
            if (low == "inf" && u < 3i64) || low == "infinity" { return sign * (1.0f64 / ulf_zero()) }
            assert u != 4i64 || rest == "Infinity" || rest == "NaN"
            if low == "nan" { return ulf_zero() / ulf_zero() }
        }
    }
    // digits [. digits] [e [sign] digits], with at least one digit before the e
    let k: u64 = 0u64
    let part: i64 = 0i64
    let digits: u64 = 0u64
    let ok: bool = true
    while k < rest.len() {
        let b: u8 = rest.byte(k)
        if ulf_digit(b) {
            digits = digits + 1u64
            clean.push(ulf_part(rest, k, k + 1u64))
        } else { if b == 46u8 && part == 0i64 {
            if digits == 0u64 { clean.push("0") }
            clean.push(".")
            if k + 1u64 >= rest.len() || !ulf_digit(rest.byte(k + 1u64)) { clean.push("0") }
            part = 1i64
        } else { if (b == 101u8 || b == 69u8) && part < 2i64 && digits > 0u64 {
            clean.push("e")
            part = 2i64
            digits = 0u64
            if k + 1u64 < rest.len() && (rest.byte(k + 1u64) == 45u8 || rest.byte(k + 1u64) == 43u8) {
                if rest.byte(k + 1u64) == 45u8 { clean.push("-") }
                k = k + 1u64
            }
        } else { if !(u == 0i64 && b == 95u8 && k > 0u64 && k + 1u64 < rest.len() && ulf_digit(rest.byte(k - 1u64)) && ulf_digit(rest.byte(k + 1u64))) {
            ok = false
            break
        } } } }
        k = k + 1u64
    }
    if !ok || digits == 0u64 {
        assert u == 1i64
        return ulf_zero() / ulf_zero()
    }
    let v: f64 = std.num.parse_f64(clean) ?? (ulf_zero() / ulf_zero())
    assert v == v
    if neg { -v } else { v }
}
fn ulf_zero() -> f64 { 0.0f64 }
fn ulf_s_ord(s: str, u: i64) -> i64 {
    assert s.len() > 0u64 && ulf_size(s.byte(0u64)) == s.len()
    ulf_code(s, 0u64).to_i64()
}
fn ulf_s_chr(n: i64, u: i64) -> str {
    let c: i64 = if u == 1i64 { n & 65535i64 } else { n }
    assert c >= 0i64 && c < 1114112i64 && !(c >= 55296i64 && c < 57344i64)
    ulf_chr(c.to_u32())
}
/// -1, 0 or 1. JavaScript orders by UTF-16 units, so characters past 65535 come before some smaller ones.
fn ulf_s_cmp(a: str, b: str, u: i64) -> i64 {
    let i: u64 = 0u64
    while i < a.len() && i < b.len() {
        let x: u32 = a.byte(i).to_u32()
        let y: u32 = b.byte(i).to_u32()
        if x != y {
            if ulf_wide(u) {
                if x >= 240u32 && y >= 238u32 && y < 240u32 { return -1i64 }
                if y >= 240u32 && x >= 238u32 && x < 240u32 { return 1i64 }
            }
            return if x < y { -1i64 } else { 1i64 }
        }
        i = i + 1u64
    }
    if a.len() == b.len() { 0i64 } else { if a.len() < b.len() { -1i64 } else { 1i64 } }
}
fn ulf_all(s: str, letters: bool) -> bool {
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        assert b < 128u8
        if !(if letters { (b | 32u8) >= 97u8 && (b | 32u8) <= 122u8 } else { ulf_digit(b) }) { return false }
        i = i + 1u64
    }
    s.len() > 0u64
}
fn ulf_s_isdigit(s: str, u: i64) -> bool { ulf_all(s, false) }
fn ulf_s_isalpha(s: str, u: i64) -> bool { ulf_all(s, true) }
fn ulf_s_isspace(s: str, u: i64) -> bool {
    let i: u64 = 0u64
    while i < s.len() {
        if !ulf_space(ulf_code(s, i), u) { return false }
        i = i + ulf_size(s.byte(i))
    }
    s.len() > 0u64
}
/// C's isdigit, isalpha, isspace, toupper and tolower, for numbers from -1 to 255.
fn ulf_s_ctype(c: i64, what: i64, u: i64) -> i64 {
    assert u < 3i64 || (c >= 0i64 && c < 128i64)
    let up: bool = c >= 65i64 && c <= 90i64
    let low: bool = c >= 97i64 && c <= 122i64
    let digit: bool = c >= 48i64 && c <= 57i64
    if what == 3i64 { return if low { c - 32i64 } else { c } }
    if what == 4i64 { return if up { c + 32i64 } else { c } }
    let yes: bool = if what == 0i64 { digit } else { if what == 1i64 { up || low } else { if what == 5i64 { up || low || digit } else { c == 32i64 || (c >= 9i64 && c <= 13i64) || (u == 4i64 && c >= 28i64 && c <= 31i64) } } }
    if yes { 1i64 } else { 0i64 }
}
fn ulf_fill_str(x: str, n: i64, clip: bool) -> Vec<str> {
    assert clip || n >= 0i64
    let v: Vec<str> = []
    let i: i64 = 0i64
    while i < n { v.push(x.clone())
        i = i + 1i64 }
    v
}
/// Input that was read but not used yet.
/// mode: 0 closed, 1 reading, 2 writing. data: the whole file, or what still has to be written.
struct UlfFile { path: str, data: std.bytes.Bytes, at: u64, mode: i64, inode: u64, dev: u64 }
struct UlfIn {
    buf: std.bytes.Bytes
    at: u64
    over: bool
    files: Vec<UlfFile>
}
fn ulf_in_new() -> UlfIn { UlfIn { buf: std.bytes.Bytes.new(), at: 0u64, over: false, files: Vec.new<UlfFile>() } }
/// The next byte, or -1 at the end.
fn ulf_in_peek(mut f: UlfIn) -> i64 needs { std.sys.Stdio } {
    if f.at >= f.buf.len() {
        if f.over { return -1i64 }
        f.buf.clear()
        f.at = 0u64
        let n: u64 = try { std.sys.Stdio.read_in(mut f.buf)? } catch { std.sys.IoError { .. } => 0u64 }
        if n == 0u64 { f.over = true
            return -1i64 }
    }
    f.buf.view_of()[f.at].to_i64()
}
fn ulf_in_byte(mut f: UlfIn) -> i64 needs { std.sys.Stdio } {
    let b: i64 = ulf_in_peek(mut f)
    if b >= 0i64 { f.at = f.at + 1u64 }
    b
}
/// One line without its end. Stops when there is no more input. In C#, \r and \r\n end a line too.
fn ulf_in_line(cs: bool, mut f: UlfIn) -> str needs { std.sys.Stdio } {
    let out: Vec<u8> = []
    let b: i64 = ulf_in_byte(mut f)
    assert b >= 0i64
    while b >= 0i64 && b != 10i64 && !(cs && b == 13i64) {
        out.push(b.to_u8())
        b = ulf_in_byte(mut f)
    }
    if cs && b == 13i64 && ulf_in_peek(mut f) == 10i64 { f.at = f.at + 1u64 }
    ulf_utf8(move out)
}
/// Java's Scanner also ends a line at three rare characters. ulf stops there.
fn ulf_in_scan(mut f: UlfIn) -> str needs { std.sys.Stdio } {
    let s: str = ulf_in_line(true, mut f)
    assert !(s.contains("\u{85}") || s.contains("\u{2028}") || s.contains("\u{2029}"))
    s
}
fn ulf_utf8(move v: Vec<u8>) -> str {
    let good: bool = true
    let s: str = std.text.from_utf8(v) ?? ulf_bad(mut good)
    assert good
    s
}
fn ulf_bad(mut good: bool) -> str { good = false
    "" }
fn ulf_in_ask(q: str, mut f: UlfIn) -> str needs { std.sys.Stdio } {
    ulf_out(q)
    ulf_in_line(false, mut f)
}
/// Is there another line?
fn ulf_in_more(mut f: UlfIn) -> bool needs { std.sys.Stdio } { ulf_in_peek(mut f) >= 0i64 }
/// Everything that is left.
fn ulf_in_all(mut f: UlfIn) -> str needs { std.sys.Stdio } {
    let out: Vec<u8> = []
    let b: i64 = ulf_in_byte(mut f)
    while b >= 0i64 {
        out.push(b.to_u8())
        b = ulf_in_byte(mut f)
    }
    ulf_utf8(move out)
}
'''


def lists():
    """Taking one item from a list that has no name, and looking for an item."""
    out = ""
    for t in ("str", "bool", "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "f64", "f32"):
        out += f"fn ulf_pick_{t}(xs: Vec<{t}>, i: i64, py: bool) -> {t} {{ xs[(if py && i < 0i64 {{ i + xs.len().to_i64() }} else {{ i }}).to_u64()]{'.clone()' if t == 'str' else ''} }}\n"
        out += (f"fn ulf_has_{t}(xs: Vec<{t}>, x: {t}) -> bool {{\n    let i: u64 = 0u64\n    while i < xs.len() {{ if xs[i] == x {{ return true }}\n"
                f"        i = i + 1u64 }}\n    false\n}}\n")
    return out


BLOOD_TEXT += lists()
