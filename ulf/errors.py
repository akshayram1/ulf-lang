"""Errors that code can raise and catch.

try/catch catches what the real language would raise at that place: an error the code raises itself, a missing file, broken JSON, a text that is
not a number. Where the real language would go on, or raise something ulf cannot copy (a list position, a missing key, an overflow), the program
still stops, also inside a try. So a handler never runs in ulf when it would not run in the real language.

A program without try or throw is compiled as before: an error stops it at once.
"""
import copy
import re

from .tree import N, UlfError, walk

# Every error a program can catch by name, with the error it is a kind of.
KINDS = {
    "python": {"Exception": None, "OSError": "Exception", "FileNotFoundError": "OSError", "PermissionError": "OSError", "IsADirectoryError": "OSError",
               "NotADirectoryError": "OSError", "ValueError": "Exception", "UnicodeDecodeError": "ValueError", "JSONDecodeError": "ValueError",
               "URLError": "OSError", "HTTPError": "URLError", "TimeoutError": "OSError", "ConnectionError": "OSError", "ConnectionResetError": "ConnectionError",
               "RemoteDisconnected": "ConnectionResetError", "HTTPException": "Exception", "IncompleteRead": "HTTPException", "BadStatusLine": "HTTPException",
               "InvalidURL": "HTTPException", "RuntimeError": "Exception", "NotImplementedError": "RuntimeError", "TypeError": "Exception"},
    "js": {"Error": None, "TypeError": "Error", "RangeError": "Error", "SyntaxError": "Error", "TimeoutError": "Error"},
    "csharp": {"Exception": None, "SystemException": "Exception", "IOException": "SystemException", "FileNotFoundException": "IOException",
               "DirectoryNotFoundException": "IOException", "UnauthorizedAccessException": "SystemException", "ArgumentException": "SystemException",
               "FormatException": "SystemException", "ArithmeticException": "SystemException", "OverflowException": "ArithmeticException",
               "InvalidOperationException": "SystemException", "NotSupportedException": "SystemException", "NotImplementedException": "SystemException",
               "JsonException": "Exception", "HttpRequestException": "Exception", "OperationCanceledException": "SystemException",
               "TaskCanceledException": "OperationCanceledException"},
    "java": {"Exception": None, "RuntimeException": "Exception", "IllegalArgumentException": "RuntimeException", "NumberFormatException": "IllegalArgumentException",
             "IllegalStateException": "RuntimeException", "UnsupportedOperationException": "RuntimeException", "IOException": "Exception", "FileNotFoundException": "IOException",
             "FileSystemException": "IOException", "NoSuchFileException": "FileSystemException", "AccessDeniedException": "FileSystemException"},
}
ALSO = {"python.RemoteDisconnected": "python.BadStatusLine"}  # a kind of two errors at the same time
SAME = {"urllib.error.URLError": "URLError", "urllib.error.HTTPError": "HTTPError", "socket.timeout": "TimeoutError", "http.client.HTTPException": "HTTPException",
        "http.client.RemoteDisconnected": "RemoteDisconnected", "http.client.IncompleteRead": "IncompleteRead", "http.client.BadStatusLine": "BadStatusLine", "http.client.InvalidURL": "InvalidURL",
        "IOError": "OSError", "EnvironmentError": "OSError", "BaseException": "Exception", "json.JSONDecodeError": "JSONDecodeError", "json.decoder.JSONDecodeError": "JSONDecodeError"}
# The real language has its own words for these, often with a position or a full path. ulf says the same thing in its own words.
OWN_WORDS = ("python.JSONDecodeError", "python.UnicodeDecodeError", "python.URLError", "python.IncompleteRead", "python.BadStatusLine", "python.InvalidURL", "csharp.HttpRequestException", "js.SyntaxError", "csharp.JsonException", "csharp.UnauthorizedAccessException", "csharp.FileNotFoundException", "csharp.DirectoryNotFoundException")
ROOT = {"python": "Exception", "js": "Error", "csharp": "Exception", "java": "Exception"}
MADE_ELSEWHERE = ("UnicodeDecodeError", "JSONDecodeError", "URLError", "HTTPError", "IncompleteRead", "BadStatusLine", "InvalidURL", "RemoteDisconnected", "TimeoutError")  # these need more than a message
# Here ulf stops the program, so a handler would never run.
STOPS = {"KeyError": "check it first: if key in d", "IndexError": "check the length first", "LookupError": "check first", "ZeroDivisionError": "check for 0 first", "AttributeError": "check first",
         "AssertionError": "use an if", "KeyNotFoundException": "check ContainsKey first", "IndexOutOfRangeException": "check the length first", "ArgumentOutOfRangeException": "use ArgumentException",
         "DivideByZeroException": "check for 0 first", "NullReferenceException": "check for null first", "ArgumentNullException": "use ArgumentException",
         "OverflowError": "ulf stops when a number gets too big", "ArithmeticError": "check first", "ReferenceError": "it cannot happen in ulf", "EOFError": "ulf stops when input() finds nothing", "KeyboardInterrupt": "ulf cannot catch it", "SystemExit": "ulf cannot catch it"}

# What the real language can raise when one of these goes wrong. C has no errors: 0 is a kind that never really comes.
FILE = {"python": ("FileNotFoundError", "PermissionError", "IsADirectoryError", "NotADirectoryError", "UnicodeDecodeError"), "js": ("Error",),
        "csharp": ("ArgumentException", "UnauthorizedAccessException", "FileNotFoundException", "DirectoryNotFoundException"),
        "java": ("NoSuchFileException", "AccessDeniedException", "FileSystemException", "IOException")}
RAISES = {"json": {"python": ("JSONDecodeError", "TypeError"), "js": ("SyntaxError",), "csharp": ("JsonException",)}, "jput": {"csharp": ("ArgumentException",)},
          "toint": {"python": ("ValueError",), "csharp": ("FormatException", "OverflowException"), "java": ("NumberFormatException",)}, "tofloat": {"python": ("ValueError",), "csharp": ("FormatException",), "java": ("NumberFormatException",)}}
RAISES.update({
    "http": {"python": ("ValueError", "InvalidURL", "URLError", "HTTPError", "TimeoutError", "RemoteDisconnected", "BadStatusLine", "ConnectionResetError"), "js": ("TypeError", "TimeoutError"),
             "csharp": ("InvalidOperationException", "FormatException", "TaskCanceledException", "HttpRequestException")},
    "httptext": {"csharp": ("InvalidOperationException", "FormatException", "TaskCanceledException", "HttpRequestException")},
    "body": {"python": ("IncompleteRead", "TimeoutError", "UnicodeDecodeError"), "js": ("TypeError", "TimeoutError")}, "nok": {"csharp": ("HttpRequestException",)}})
RAISES.update({f"m_{n}": {"python": ("ValueError",)} for n in ("sin", "cos", "tan", "atan", "exp", "log", "log2", "log10", "logb", "pow")})
RAISES.update({"now": {}, "tick": {}})
RAISES.update(httpask=RAISES["http"], httpgot=RAISES["http"], httptextgot=RAISES["httptext"])
RAISES.update({fn: FILE for fn in ("ftext", "flines", "fwrite", "fappend", "fputlines", "fremove", "fremoved", "fopen", "hread", "hline", "hlines")})


class Kinds:
    """Gives every kind of error a number. Kinds are named python.ValueError, or by the core name of a type the program makes."""
    def __init__(self, types):
        self.up = {f"{lang}.{n}": f"{lang}.{p}" if p else None for lang, kinds in KINDS.items() for n, p in kinds.items()}
        self.own = {n: s for n, s in types.items() if s.error}
        for n, s in self.own.items():
            self.up[n] = s.error[4:] if s.error.startswith("rec:") else f"{s.lang}.{s.error}"
        self.ids = {n: i for i, n in enumerate(self.up, 1)}

    def key(self, name, lang): return name[4:] if name.startswith("rec:") else f"{lang}.{name}"

    def raised(self, fn, lang): return {0} if lang == "c" else {self.ids[f"{lang}.{n}"] for n in RAISES[fn].get(lang, ())}

    def covers(self, key):
        """The numbers of this kind and everything below it."""
        def under(k):
            while k and k != key:
                if k in ALSO and under(ALSO[k]):
                    return True
                k = self.up[k]
            return k == key
        if key in (f"{lang}.{r}" for lang, r in ROOT.items()):
            return None  # everything, also an error of another language
        return [i for k, i in self.ids.items() if under(k)]

    def names(self):
        """{number: what the program sees as its name}"""
        out = {}
        for k, i in self.ids.items():
            s = self.own.get(k)
            if s and s.lang == "js" and not s.label:  # a class that extends Error keeps the name of what it extends
                while k in self.own:
                    k = self.up[k]
                s = None
            out[i] = (s.label or re.sub(r"__m\d+$", "", k)) if s else k.split(".")[-1]
        return out


def used(bodies):
    """Does this program raise or catch anything itself?"""
    return any(n.k == "raise" or n.k == "try" and (n.handlers or n.user) for n in walk(bodies))


class Settle:
    """Turns 'finally' and 'with' into plain code: their last part is written at every place where the block can be left."""
    def __init__(self, on): self.on, self.n = on, 0

    def name(self, what):
        self.n += 1
        return f"{what}__h{7000 + self.n}"

    def again(self, finals):
        return [s for f in reversed(finals) for s in copy.deepcopy(f[0])]

    def body(self, stmts, ret, finals=(), depth=0):
        return [x for s in stmts for x in self.stmt(s, ret, list(finals), depth)]

    def stmt(self, s, ret, finals, depth):
        ln = s.line
        if s.k == "return" and finals:
            v = s.value
            if v is None or v.k in ("int", "float", "bool", "str", "null") or v.k == "var" and not any(user for _, _, user in finals):
                return self.again(finals) + [s]
            t = self.name("out")  # work out the value first, then the last part
            return [N("assign", ln, name=t, value=v, ty=ret, decl=False)] + self.again(finals) + [N("return", ln, value=N("var", ln, name=t))]
        if s.k in ("break", "continue"):
            return self.again([f for f in finals if f[1] >= depth]) + [s]
        if s.k == "if":
            s.t, s.f = self.body(s.t, ret, finals, depth), self.body(s.f, ret, finals, depth)
        elif s.k in ("while", "each", "range"):
            s.body = self.body(s.body, ret, finals, depth + 1)
        elif s.k == "try":
            final = self.body(s.final, ret)
            inner = finals + [(final, depth, s.user)] if final else finals
            s.body = self.body(s.body, ret, inner, depth)
            s.other = self.body(s.other, ret, inner, depth)
            for h in s.handlers:
                if h.name and "__u" not in h.name:  # Python: the name is gone behind the handler
                    self.n += 1
                    old, h.name = h.name, f"{h.name}__u{7000 + self.n}"
                    for n in walk(h.body):
                        if n.k in ("var", "raise") and n.name == old:
                            n.name = h.name
                h.body, h.name = self.body(h.body, ret, inner, depth), h.name or self.name("err")
                for n in walk(h.body):
                    if n.k == "raise" and n.again and not n.name:
                        n.name = h.name
            out = [s] if s.handlers else s.body + s.other
            if final:
                gone = out and out[-1].k in ("return", "break", "continue", "raise")
                if self.on:
                    e = self.name("err")
                    out = [N("try", ln, body=out, handlers=[N("handler", ln, kinds=None, name=e, last=s.user, body=copy.deepcopy(final) + [N("raise", ln, again=True, name=e, what=None, value=None)])],
                             other=[], final=[], user=s.user)]
                out = out + ([] if gone else copy.deepcopy(final))
            return out
        return [s]


def leaves(body):
    """Does this typed code always end with a return, an error, or by leaving the loop? A handler that no error reaches does not count."""
    for s in body:
        if s.k in ("return", "raise", "exit", "halt", "break", "continue") or s.k == "if" and s.f and leaves(s.t) and leaves(s.f):
            return True
        if s.k == "try" and (leaves(s.body) or leaves(s.other)) and all(leaves(h.body) for h in s.handlers if h.hit):
            return True
    return False


class Flow:
    """Which errors can leave each function. Works on the typed core, and marks every place that raises, so that emit.py and verify.py agree."""
    def __init__(self, funcs, tops):
        self.funcs, every = funcs, list(funcs.values()) + [t for t in tops if t]
        for f in every:
            f.throws = set()
        again = True
        while again:
            again = False
            for f in every:
                got = self.out(f.body, {})
                if got != f.throws:
                    f.throws, again = got, True
        for f in every:
            self.cut(f.body)

    def cut(self, body):
        """Takes away what can never run, because Blood does not accept every kind of code there."""
        for i, s in enumerate(body):
            for part in [getattr(s, k, None) for k in ("t", "f", "body", "other", "update")] + [h.body for h in getattr(s, "handlers", ())]:
                if isinstance(part, list):
                    self.cut(part)
            if leaves([s]):
                del body[i + 1:]
                return

    def values(self, v):
        """Errors from the expressions of one statement, without the statements inside it."""
        out, todo = set(), [v]
        while todo:
            v = todo.pop()
            if isinstance(v, (list, tuple)):
                todo += v
            elif hasattr(v, "op"):
                if v.op == "call":
                    v.throws = self.funcs[v.fn].throws
                out |= getattr(v, "throws", set())
                todo += v.a
        return out

    def out(self, body, now):
        r = set()
        for s in body:
            if s.k == "try":
                r |= self.tried(s, now)
                if leaves([s]):
                    break
                continue
            if s.k == "raise":
                r |= now[s.name] if s.again else {s.what}
            up = self.out(s.update, now) if s.k == "while" else set()
            if up and any(n.k == "continue" for t in walk(s.body) if t.k == "try" for n in walk(t)):
                raise UlfError("'continue' inside a try, in a loop whose last part can raise an error, is not supported yet", s.line, "unsupported")
            for k, v in s.__dict__.items():
                if k in ("t", "f", "body"):
                    r |= self.out(v, now)
                elif k != "update":
                    r |= self.values(v)
            r |= up
            if leaves([s]):
                break
        return r

    def tried(self, s, now):
        left, r = self.out(s.body, now), self.out(s.other, now)
        s.can = bool(left)  # nothing in here can raise an error, so the handlers never run
        for h in s.handlers:
            h.hit = set(left) if h.ids is None else left & set(h.ids)
            if not h.hit:
                continue
            if h.last and self.out(h.body[:-1], {**now, h.name: h.hit}):
                raise UlfError("an error that is raised inside 'finally' is not supported yet", s.line, "unsupported")
            r |= self.out(h.body, {**now, h.name: h.hit})
            left -= h.hit
        s.left = left
        return r | left


# ---- the runtime

BLOOD_ERRORS = r'''
struct UlfErr { kind: i64, msg: str, why: str, line: i64, id: i64 }
fn ulf_raise(line: i64, kind: i64, msg: str, why: str) needs { std.sys.Stdio } fails { UlfErr } {
    fail UlfErr { kind: kind, msg: msg.clone(), why: why.clone(), line: line, id: 0i64 }
}
/// id: the answer that a caught HTTPError still has
fn ulf_raise_net(line: i64, kind: i64, msg: str, why: str, id: i64) needs { std.sys.Stdio } fails { UlfErr } {
    fail UlfErr { kind: kind, msg: msg.clone(), why: why.clone(), line: line, id: id }
}
/// Nothing caught this error, so the program stops.
fn ulf_uncaught(e: UlfErr) needs { std.sys.Stdio } {
    std.sys.Stdio.eprintln("stopped on line ${e.line}: ${if e.why.len() > 0u64 { e.why.clone() } else { if e.msg.len() > 0u64 { "${ulf_err_name(e.kind)}: ${e.msg}" } else { ulf_err_name(e.kind) } }}")
    assert false
}
fn ulf_err_js(e: UlfErr) -> str { if e.msg.len() == 0u64 { ulf_err_name(e.kind) } else { "${ulf_err_name(e.kind)}: ${e.msg}" } }
fn ulf_t_ascii(s: str) -> bool {
    let i: u64 = 0u64
    while i < s.len() { if s.byte(i) == 0u8 || s.byte(i) > 127u8 { return false }
        i = i + 1u64 }
    true
}
/// Python's int(text) and C#'s int.Parse(text): a text that is surely no number raises an error. What ulf is not sure about still stops.
fn ulf_t_int(text: str, u: i64, low: i64, high: i64, line: i64) -> i64 needs { std.sys.Stdio } fails { UlfErr } {
    if !ulf_t_ascii(text) { return ulf_s_toint(text, u) }
    let s: str = if u == 4i64 { text.clone() } else { if u == 3i64 { ulf_s_strip(text, 9i64) } else { ulf_s_strip(text, u) } }
    let from: u64 = if s.len() > 0u64 && (s.byte(0u64) == 45u8 || s.byte(0u64) == 43u8) { 1u64 } else { 0u64 }
    let good: bool = s.len() > from
    let i: u64 = from
    while i < s.len() {
        let b: u8 = s.byte(i)
        let gap: bool = u == 0i64 && b == 95u8 && i > from && i + 1u64 < s.len() && ulf_digit(s.byte(i - 1u64)) && ulf_digit(s.byte(i + 1u64))
        if !ulf_digit(b) && !gap { good = false }
        i = i + 1u64
    }
    if !good {
        if u == 0i64 { ulf_raise(line, K(python.ValueError), "invalid literal for int() with base 10: ${ulf_repr(text)}", "this text is not a whole number")? }
        if u == 4i64 { ulf_raise(line, K(java.NumberFormatException), ulf_t_java(text), "this text is not a whole number")? }
        ulf_raise(line, K(csharp.FormatException), "The input string '$text' was not in a correct format.", "this text is not a whole number")?
    }
    if u == 0i64 { return ulf_s_toint(text, u) }
    let v: i64 = std.text.parse_i64(if from == 1u64 && s.byte(0u64) == 43u8 { ulf_part(s, 1u64, s.len()) } else { s.clone() }) ?? ulf_t_none(mut good)
    if high == 0i64 { return ulf_s_toint(text, u) }  // ulong: what does not fit in a long stops
    if u == 4i64 && (!good || v < low || v > high) {
        let small: bool = good && high < 40000i64 && v >= -2147483648i64 && v <= 2147483647i64
        ulf_raise(line, K(java.NumberFormatException), if small { "Value out of range. Value:\"$text\" Radix:10" } else { ulf_t_java(text) }, "this whole number is too big or too small here")?
    }
    if !good || v < low || v > high { ulf_raise(line, K(csharp.OverflowException), "Value was either too large or too small for ${ulf_t_name(low, high)}.", "this whole number is too big or too small here")? }
    v
}
fn ulf_t_java(text: str) -> str { "For input string: \"$text\"" }
fn ulf_t_none(mut good: bool) -> i64 { good = false
    0i64 }
fn ulf_t_name(low: i64, high: i64) -> str {
    if high == 127i64 { return "a signed byte" }
    if high == 255i64 { return "an unsigned byte" }
    let size: str = if high <= 65535i64 { "16" } else { if high <= 4294967295i64 { "32" } else { "64" } }
    if low == 0i64 { "a UInt$size" } else { "an Int$size" }
}
/// Digits from i, also with single _ between them in Python. Returns where they end.
fn ulf_t_digits(s: str, i: u64, u: i64) -> u64 {
    let k: u64 = i
    while k < s.len() && (ulf_digit(s.byte(k)) || (u == 0i64 && s.byte(k) == 95u8 && k > i && ulf_digit(s.byte(k - 1u64)) && k + 1u64 < s.len() && ulf_digit(s.byte(k + 1u64)))) { k = k + 1u64 }
    k
}
fn ulf_t_float(text: str, u: i64, line: i64) -> f64 needs { std.sys.Stdio } fails { UlfErr } {
    if !ulf_t_ascii(text) || (u == 3i64 && text.contains(",")) { return ulf_s_tofloat(text, u) }
    let s: str = ulf_case(if u == 4i64 { ulf_java_number(text) } else { ulf_s_strip(text, if u == 3i64 { 9i64 } else { u }) }, 65u8, true)
    let from: u64 = if s.len() > 0u64 && (s.byte(0u64) == 45u8 || s.byte(0u64) == 43u8) { 1u64 } else { 0u64 }
    let word: str = ulf_part(s, from, s.len())
    if u == 4i64 && (word == "infinity" || word == "nan") && (text.contains("Infinity") || text.contains("NaN")) { return ulf_s_tofloat(text, u) }
    if u != 4i64 && ((word == "inf" && u == 0i64) || word == "infinity" || word == "nan") { return ulf_s_tofloat(text, u) }
    let i: u64 = ulf_t_digits(s, from, u)
    let good: bool = i > from
    if i < s.len() && s.byte(i) == 46u8 {
        let k: u64 = ulf_t_digits(s, i + 1u64, u)
        good = good || k > i + 1u64
        i = k
    }
    if good && i < s.len() && s.byte(i) == 101u8 {
        let e: u64 = if i + 1u64 < s.len() && (s.byte(i + 1u64) == 45u8 || s.byte(i + 1u64) == 43u8) { i + 2u64 } else { i + 1u64 }
        i = ulf_t_digits(s, e, u)
        good = i > e
    }
    if !good || i < s.len() {
        if u == 0i64 { ulf_raise(line, K(python.ValueError), "could not convert string to float: ${ulf_repr(text)}", "this text is not a number")? }
        if u == 4i64 { ulf_raise(line, K(java.NumberFormatException), if s.len() == 0u64 { "empty String" } else { ulf_t_java(ulf_s_trim(text, u)) }, "this text is not a number")? }
        ulf_raise(line, K(csharp.FormatException), "The input string '$text' was not in a correct format.", "this text is not a number")?
    }
    ulf_s_tofloat(text, u)
}
'''
# Without try or throw in the program, every error stops it at once.
BLOOD_PLAIN = r'''
fn ulf_raise(line: i64, kind: i64, msg: str, why: str) needs { std.sys.Stdio } { ulf_stop(line, why) }
fn ulf_raise_net(line: i64, kind: i64, msg: str, why: str, id: i64) needs { std.sys.Stdio } { ulf_stop(line, why) }
'''


def names(shown):
    out = "fn ulf_err_name(kind: i64) -> str {\n"
    for i, n in shown.items():
        out += f'    if kind == {i}i64 {{ return "{n}" }}\n'
    return out + '    "error"\n}\n'


def numbered(code, ids):
    return re.sub(r"\bK\(([\w.]+)\)", lambda m: f"{ids[m.group(1)]}i64", code)


FN = re.compile(r"^(?:pub )?fn (ulf_\w+)[^\n]*", re.M)


def reach(code):
    """The runtime functions that can raise: those that call ulf_raise, or something that does."""
    starts = [(m.start(), m.group(1)) for m in FN.finditer(code)] + [(len(code), None)]
    calls = {}
    for (a, name), (b, _) in zip(starts, starts[1:]):
        calls[name] = set(re.findall(r"\b(ulf_\w+)\(", code[a:b])) - {name}
    out, more = {"ulf_raise", "ulf_raise_net"}, True
    while more:
        new = {n for n, c in calls.items() if n not in out and c & out}
        out |= new
        more = bool(new)
    return out


def spread(code, raising):
    """Adds 'fails' to those functions, and '?' behind every call to one of them."""
    out, i = [], 0
    call = re.compile(r"\b(" + "|".join(sorted(raising, key=len, reverse=True)) + r")\(")
    lines = []
    for line in code.split("\n"):
        m = re.match(r"((?:pub )?fn (ulf_\w+)\([^)]*\)(?: -> [^{]+?)?(?: needs \{[^}]*\})?) \{", line)
        if m and m.group(2) in raising:
            head, rest = m.group(1) + " fails { UlfErr } {", line[m.end():]
            lines.append(head + "\x00" + rest)
        else:
            lines.append(line)
    code = "\n".join(lines)
    stack = []  # for every open bracket: does a ? belong behind it?
    while i < len(code):
        ch = code[i]
        if ch == '"':
            j = i + 1
            while code[j] != '"':
                j += 2 if code[j] == "\\" else 1
            out.append(code[i:j + 1])
            i = j + 1
            continue
        if ch == "/" and code.startswith("//", i):
            j = code.find("\n", i)
            out.append(code[i:j])
            i = j
            continue
        m = call.match(code, i) if ch == "u" and (i == 0 or not (code[i - 1].isalnum() or code[i - 1] == "_")) else None
        if m:
            stack.append(not code[:i].endswith("fn "))
            out.append(m.group())
            i = m.end()
            continue
        if ch == "(":
            stack.append(False)
        out.append(ch)
        i += 1
        if ch == ")" and stack.pop() and not code.startswith("?", i):
            out.append("?")
    return "".join(out).replace("\x00", "")
