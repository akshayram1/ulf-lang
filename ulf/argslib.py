"""The arguments of a program (sys.argv, process.argv, argv, args), and ending it early (sys.exit, process.exit, exit, Environment.Exit).

A function that uses the arguments reads them once, into a hidden variable, before anything else. So inside one function they stay the same: after
'if len(sys.argv) < 2: return', the prover knows that there is a sys.argv[1]. It knows nothing else, except that the name of the program is always there.
Nothing may change them, because every function has its own copy.
"""
from .tree import N, UlfError, walk

PY_ARGS, JS_ARGS, CS_ARGS = "argv__h0", "argv__h0", "args__h0"
ARGS_WHY = "an argument of the program may not be UTF-8 text"
LEAST = {0: 1, 1: 2, 2: 1, 3: 0, 4: 0}  # entries that are always there: the name of the program, in JavaScript two times, in C# and Java never
MOST = 2147483647  # the runtime stops above this
END = (1 << 63) - 1


def var(name, line): return N("var", line, name=name)


def cut(name, lo, hi, line):
    """sys.argv[lo:hi] and process.argv.slice(lo, hi)"""
    whole = lambda v: N("int", line, v=v, ty="i64")
    return N("input", line, fn="argcut", args=[var(name, line), lo or whole(0), hi or whole(END)])


def spots(body, name):
    """The lines where this variable is used."""
    return [n.line for n in walk(body) if any(isinstance(v, str) and v == name for v in n.__dict__.values())]


def give(body, name, count=None):
    """Puts the reading of the arguments in front of code that uses them. count: the variable for argc."""
    used = spots(body, name) + (spots(body, count) if count else [])
    if not used:
        return body
    comments = {r[2] for n in walk(body) for r in getattr(n, "rules", ())}  # a problem with the arguments is not a problem with a rule
    ln = min(set(used) - comments or used)
    out = [N("assign", ln, name=name, value=N("input", ln, fn="args", args=[]), ty="list[str]", decl=False)]
    if count:
        out.append(N("assign", ln, name=count, value=N("cast", ln, a=N("len", ln, a=var(name, ln)), ty="i32"), ty="i32"))
    return out + body


def no_rule(rules, *names):
    """A rule about the arguments would be a promise about what somebody types."""
    for _, e, ln in rules:
        if any(spots([e], n) for n in names if n):
            raise UlfError("a rule cannot use the arguments of the program, because they can be anything. Give them to a function, and write the rule there", ln, "contract")


def reads(body):
    """The names of the variables that hold the arguments here."""
    return {n.name for n in walk(body) if n.k == "assign" and n.value.k == "input" and n.value.fn == "args"}


def untouched(f, changed, moved):
    """Every function has its own copy of the arguments, so a change would not be seen in the others."""
    for name in reads(f.body):
        back = next((n.line for n in walk(f.body) if n.k == "return" and n.value is not None and n.value.k == "var" and n.value.name == name), 0)
        again = [n.line for n in walk(f.body) if n.k in ("assign", "range", "each") and n.name == name][1:]
        if name in changed or name in moved or back or again:
            copy = {"python": "args = sys.argv[1:]", "js": "const args = process.argv.slice(2)"}.get(f.lang, "a new list with the ones you need")
            raise UlfError(f"changing the arguments of the program, or storing them in a place that can change, is not supported yet (use a copy: {copy})",
                           back or (again or spots(f.body, name))[0], "unsupported")


def no_handler(funcs, top):
    """In Python, sys.exit is an error of its own kind: 'finally' and a plain 'except:' see it. In ulf the program just ends, so the two cannot be together."""
    ends = {f.name for f in funcs if any(n.k == "exit" for n in walk(f.body))}
    if not ends and not any(n.k == "exit" for _, b in top if b for n in walk(b)):
        return

    def leads(body):
        for n in walk(body):
            if n.k == "exit" or n.k == "call" and n.name in ends or n.k == "method" and any(e.endswith("__dot_" + n.name) for e in ends):
                return True
        return False
    more = True
    while more:
        new = {f.name for f in funcs if f.name not in ends and leads(f.body)}
        ends |= new
        more = bool(new)
    for lang, body in [(f.lang, f.body) for f in funcs] + [t for t in top if t[1]]:
        for t in walk(body):
            if lang == "python" and t.k == "try":
                plain = any(h.kinds is None or getattr(h, "every", False) for h in t.handlers)
                if (plain or t.user) and leads(t.body) or t.user and leads([t.other] + [h.body for h in t.handlers]):
                    raise UlfError("sys.exit inside a 'try' with 'finally' or a plain 'except:' is not supported yet, because Python runs those first "
                                   "(write 'except Exception:', or call sys.exit behind the try)", t.line, "unsupported")


def lengths(x, vals, n):
    """What the prover may know about the number of arguments."""
    if x.fn == "args":
        return f"(<= {LEAST[x.lang]} {n} {MOST})"
    (_, size), lo, hi = vals
    at = lambda i: f"(ite (< {i} 0) (ite (< (+ {i} {size}) 0) 0 (+ {i} {size})) (ite (> {i} {size}) {size} {i}))"
    return f"(= {n} (ite (< {at(lo)} {at(hi)}) (- {at(hi)} {at(lo)}) 0))"


BLOOD_ARGS = r'''
fn ulf_arg_text(d: std.bytes.Bytes, i: u64, line: i64) -> str needs { std.sys.Stdio } {
    let good: bool = true
    let s: str = std.text.from_utf8_slice(d.view_of()) ?? ulf_bad(mut good)
    if !good { ulf_stop(line, if i == 0u64 { "the name of this program is not UTF-8 text" } else { "argument $i of the program is not UTF-8 text" }) }
    s
}
/// u is the language: in Python and C the name of the program comes first, in JavaScript it is there two times (Node has its own name and the script).
fn ulf_in_args(u: i64, line: i64) -> Vec<str> needs { std.sys.Stdio, std.sys.Env } {
    let out: Vec<str> = []
    if u < 3i64 {
        let name: std.bytes.Bytes = std.sys.Env.arg0_bytes() ?? std.bytes.Bytes.new()
        out.push(ulf_arg_text(name, 0u64, line))
        if u == 1i64 { out.push(ulf_arg_text(name, 0u64, line)) }
    }
    let i: u64 = 0u64
    while true {
        match std.sys.Env.arg_bytes(i) {
            .Some(d) => out.push(ulf_arg_text(d, i + 1u64, line))
            .None => break
        }
        i = i + 1u64
        if i > 2147483640u64 { ulf_stop(line, "this program got too many arguments") }
    }
    out
}
/// A part of the arguments. Positions below 0 count from the end, and those outside are moved to the nearest end.
fn ulf_in_argcut(xs: Vec<str>, lo: i64, hi: i64) -> Vec<str> {
    let n: i64 = xs.len().to_i64()
    let a: i64 = if lo < 0i64 { std.num.max(lo + n, 0i64) } else { std.num.min(lo, n) }
    let b: i64 = if hi < 0i64 { std.num.max(hi + n, 0i64) } else { std.num.min(hi, n) }
    let out: Vec<str> = []
    while a < b {
        out.push(xs[a.to_u64()].clone())
        a = a + 1i64
    }
    out
}
'''
