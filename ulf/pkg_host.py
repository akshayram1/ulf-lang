# The helper of a program that uses Python packages. pkg.c starts it; it does what each message says, and answers.
import sys
if sys.path and sys.path[0] == "":
    del sys.path[0]
import array, builtins, importlib, json, numbers, operator, os, struct

KNOWN, STOPS = "@KNOWN@", "@STOPS@"
OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv, "//": operator.floordiv, "%": operator.mod, "**": operator.pow, "@": operator.matmul,
       "&": operator.and_, "|": operator.or_, "^": operator.xor, "<<": operator.lshift, ">>": operator.rshift, "==": operator.eq, "!=": operator.ne, "<": operator.lt,
       "<=": operator.le, ">": operator.gt, ">=": operator.ge}
INTO = {"+": operator.iadd, "-": operator.isub, "*": operator.imul, "/": operator.itruediv, "//": operator.ifloordiv, "%": operator.imod, "**": operator.ipow,
        "@": operator.imatmul, "&": operator.iand, "|": operator.ior, "^": operator.ixor, "<<": operator.ilshift, ">>": operator.irshift}
objects = {}


class Stop(BaseException):
    pass


def load(name, part):
    try:
        m = importlib.import_module(name)
        if part is None:
            return m
        if not hasattr(m, part):
            try:
                return importlib.import_module(name + "." + part)
            except ModuleNotFoundError:
                raise ImportError("cannot import name '%s' from '%s'" % (part, name))
        return getattr(m, part)
    except ImportError as e:
        raise Stop("%s (this is %s)" % (e, sys.executable))


def value(kind, data):
    if kind == 1:
        return objects[struct.unpack("=q", data)[0]]
    if kind in (2, 3):
        v = struct.unpack("=q", data)[0]
        return v if kind == 2 else bool(v)
    if kind == 4:
        return data.decode()
    if kind == 5:
        return json.loads(data)
    if kind == 6:
        return struct.unpack("=d", data)[0]
    a = array.array("d" if kind == 7 else "q")
    a.frombytes(data)
    return a.tolist()


def same(a, b):
    return a is b or type(a) is type(b) and (
        len(a) == len(b) and all(map(same, a, b)) if type(a) is list else
        list(a) == list(b) and all(same(a[k], b[k]) for k in a) if type(a) is dict else a == b or a != a and b != b)


def work(t, vals):
    if type(t) is int:
        return vals[t]
    k, a = t[0], t[1:]
    ev = lambda x: work(x, vals)
    if k == "c":
        return a[0]
    if k == "m":
        return load(*a)
    if k == "b":
        return getattr(builtins, a[0])
    if k == "a":
        return getattr(ev(a[0]), a[1])
    if k == "call":
        f = ev(a[0])
        args = [ev(x) for x in a[1]]
        return f(*args, **{n: ev(x) for n, x in a[2].items()})
    if k == "x":
        o = ev(a[0])
        return o[ev(a[1])]
    if k in ("op", "iop"):
        x = ev(a[1])
        return (OPS if k == "op" else INTO)[a[0]](x, ev(a[2]))
    if k == "un":
        return {"-": operator.neg, "~": operator.invert}[a[0]](ev(a[1]))
    if k in ("list", "tuple"):
        got = [ev(x) for x in a[0]]
        return got if k == "list" else tuple(got)
    if k == "dict":
        return {ev(x): ev(y) for x, y in a[0]}
    if k == "slice":
        return slice(*[ev(x) for x in a])
    if k == "dots":
        return Ellipsis
    if k == "in":
        x = ev(a[0])
        return x in ev(a[1])
    if k == "is":
        return ev(a[0]) is None
    if k == "set":  # like Python, the new value is worked out before the place
        v = ev(a[2])
        o = ev(a[0])
        o[ev(a[1])] = v
    elif k == "iset":
        o = ev(a[0])
        i = ev(a[1])
        o[i] = INTO[a[2]](o[i], ev(a[3]))
    elif k == "seta":
        v = ev(a[2])
        setattr(ev(a[0]), a[1], v)
    elif k == "iseta":
        o = ev(a[0])
        setattr(o, a[1], INTO[a[2]](getattr(o, a[1]), ev(a[3])))
    elif k == "del":
        o = ev(a[0])
        del o[ev(a[1])]
    elif k == "unpack":
        got = list(ev(a[0]))
        n = int(a[1])
        if len(got) != n:
            raise ValueError("not enough values to unpack (expected %d, got %d)" % (n, len(got)) if len(got) < n else "too many values to unpack (expected %d)" % n)
        return got


def named(v):
    t = type(v)
    return t.__name__ if t.__module__ == "builtins" else t.__module__.split(".")[0] + "." + t.__name__


def fit(v, want, shown):
    """The value as ulf stores it. Nothing is changed on the way: what is not exactly this type stops the program."""
    def wrong(tip):
        raise Stop("the package gave %s here, not %s%s" % (named(v), shown, tip))
    if want == "f64":
        return float(v) if isinstance(v, float) else wrong(" (write float(...) around it)" if isinstance(v, numbers.Real) else "")
    if want == "i64":
        if isinstance(v, bool) or not isinstance(v, numbers.Integral):
            wrong(" (write int(...) around it)" if isinstance(v, numbers.Real) else "")
        if not -2 ** 63 <= int(v) < 2 ** 63:
            raise Stop("the package gave a whole number that is too big for ulf")
        return int(v)
    if want == "bool":
        return bool(v) if isinstance(v, bool) or type(v).__module__ == "numpy" and type(v).__name__ in ("bool", "bool_") else wrong("")
    if want == "str":
        return clean(str(v)) if isinstance(v, str) else wrong(" (write str(...) around it)")
    if want[0] == "opt":
        return None if v is None else fit(v, want[1], shown)
    if want[0] == "list":
        if not isinstance(v, list):
            wrong(" (write .tolist() behind it)" if hasattr(v, "tolist") else " (write list(...) around it)" if isinstance(v, tuple) else "")
        return [fit(x, want[1], "%s in %s" % (want[2], shown)) for x in v]
    if not isinstance(v, dict):
        wrong("")
    return {fit(k, "str", "str as a key of %s" % shown): fit(x, want[1], "%s in %s" % (want[2], shown)) for k, x in v.items()}


def clean(s):
    try:
        s.encode()
    except UnicodeEncodeError:
        raise Stop("the package gave a text with half a character in it")
    return s


def answer(r, how, spot):
    k = how[0]
    if k == "keep":
        objects[spot] = r
        return b""
    if k == "void":
        return b""
    if k == "as":
        want = how[1]
        v = fit(r, want, how[2])
        if want in ("i64", "bool"):
            return struct.pack("=q", v)
        if want == "f64":
            return struct.pack("=d", v)
        if want == "str":
            return v.encode()
        if want[0] == "list" and want[1] in ("i64", "f64"):
            return array.array("q" if want[1] == "i64" else "d", v).tobytes()
        return json.dumps(v, ensure_ascii=False).encode()
    if k == "bool":
        return struct.pack("=q", bool(r))
    if k == "len":
        return struct.pack("=q", len(r))
    if k == "int":
        return struct.pack("=q", fit(int(r), "i64", "int"))
    if k == "float":
        return struct.pack("=d", float(r))
    return clean(str(r) if k == "str" else format(r, how[1])).encode()


def one(data):
    spot, gone = struct.unpack_from("=qq", data)
    for i in struct.unpack_from("=%dq" % gone, data, 16):
        objects.pop(i, None)
    at, parts = 16 + 8 * gone, []
    while at < len(data):
        kind, n = struct.unpack_from("=Bq", data, at)
        parts.append((kind, data[at + 9:at + 9 + n]))
        at += 9 + n
    how, tree, watched = json.loads(parts[0][1])
    vals = [value(*p) for p in parts[1:]]
    try:
        r = work(tree, vals)
        for i in watched:
            kind, raw = parts[i + 1]
            if kind in (5, 7, 8) and not same(value(kind, raw), vals[i]):
                raise Stop("the package changed a list or dictionary that the program gave it. ulf gives packages a copy, so the program would not see that. Give it a copy yourself: list(xs)")
        return b"\0" + answer(r, how, spot)
    except Stop as e:
        return b"\2\0\0" + text(e)
    except BaseException as e:
        names = [c.__name__ for c in type(e).__mro__]
        kind = next((n for n in names if n in KNOWN or n in STOPS), "")
        said = "%s: %s" % (type(e).__name__, e) if str(e) else type(e).__name__
        if kind in STOPS or not kind:
            return b"\2\0\0" + text("the package raised " + said + (" (ulf cannot catch this kind)" if kind else ""))
        return b"\1" + kind.encode() + b"\0" + text(e, 1 << 20) + b"\0" + text("the package raised " + said)
    finally:
        for f in (sys.stdout, sys.stderr):
            try:
                f.flush()
            except (OSError, ValueError, AttributeError):
                pass


def text(e, most=600):
    s = str(e).replace("\0", "")
    return (" ".join(s.split()) if most == 600 else s)[:most].encode("utf-8", "replace")


def read(n):
    got = bytearray()
    while len(got) < n:
        more = os.read(3, min(n - len(got), 1 << 20))
        if not more:
            return None
        got += more
    return bytes(got)


def main():
    os.set_inheritable(3, False)
    sys.path[:0] = [os.environ.pop("ULF_PACKAGES", ".")] + [os.environ.pop(k) for k in ("ULF_OWN",) if k in os.environ]
    os.environ.pop("ULF_CWD", None)
    sys.argv = sys.argv[1:] or [""]  # pkg.c gives the name of the program and its arguments
    while True:
        size = read(8)
        data = size and read(struct.unpack("=q", size)[0])
        if not data:
            return
        back = one(data)
        back = memoryview(struct.pack("=q", len(back)) + back)
        while back:
            back = back[os.write(3, back[:1 << 20]):]


main()
