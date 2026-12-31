"""What each function can reach outside its own calculation: files, the network, the keyboard and so on, also through the functions it calls.

This reads the lowered program, the same one that emit.py turns into Blood, so there is no second opinion about what a line does.
Every kind of statement, expression and outside call must be listed here. One that is not listed is an error in ulf, never "nothing".
A function that calls a package can do anything, because nobody can look into a package: that is the word 'packages'.

What is not listed as a word: stopping because of a mistake (an overflow, a failed assert, an error that nobody catches), using time and memory.
"""
from .pkglib import PKGS
from .together import Group
from .tree import TOUCHES, N, UlfError, shown
from .uilib import UIS

DOES = {"read files": "reads files", "write files": "writes files", "network": "uses the network", "environment": "reads the environment", "packages": "uses a package, which can do anything",
        "input": "reads the input", "arguments": "reads the arguments of the program", "clock": "waits", "print": "prints", "window": "uses the window", "exit": "can end the program", "parameters": "changes its parameters"}
READ, WRITE = ("read files",), ("write files",)
NET = ("network",)
# Everything that is not a calculation. 'fopen' and 'hclose' are looked at more closely in outside().
INPUTS = {"line": ("input",), "ask": ("input", "print"), "all": ("input",), "byte": ("input",), "more": ("input",), "args": ("arguments",), "argcut": (), "json": (), "jput": (),
          "ftext": READ, "flines": READ, "fexists": READ, "fisfile": READ, "hread": READ, "hline": READ, "hlines": READ, "hbyte": READ,
          "fwrite": WRITE, "fappend": WRITE, "fputlines": WRITE, "fremove": WRITE, "fremoved": WRITE, "hput": WRITE, "hputb": WRITE, "fopen": None, "hclose": None,
          "http": NET, "httptext": NET, "body": NET, "content": NET, "nclose": NET, "nhead": NET, "nhas": NET, "nok": NET, "ecode": NET, "ereason": NET,
          "httpask": NET, "httpgot": NET, "httptextgot": NET, "env": ("environment",), "henv": ("environment",), "quote": (), "urlenc": (), "nap": ("clock",), "now": ("clock",), "tick": ("clock",), **{f"m_{n}": () for n in ("sin", "cos", "tan", "atan", "exp", "log", "log2", "log10", "logb", "pow")}, "pkg": ("packages",), **dict.fromkeys(UIS, ("window",))}
STATEMENTS = {"assign": (), "put": (), "setidx": (), "append": (), "expr": (), "if": (), "while": (), "return": (), "break": (), "continue": (), "raise": (), "halt": (), "try": (),
              "handler": (), "print": ("print",), "exit": ("exit",)}
PURE = set("""const var entry result listref ref len idx pick field size arith farith fneg bits shift cmp and or not nonzero pyfmod floordiv floormod pow pyshl pyshr cond conv math abs minmax pyfn
list fill copy show hex chr fixed digits join text none must always make dict dget dgetor dhas dslots dkeys dvals dkey dval dsame lhas errname errid errtext erris input call""".split())


def unknown(what, line):
    raise UlfError(f"ulf does not know what {what} can reach. This is a bug in ulf, please report it", line, "internal")


def pieces(body):
    """Every statement and expression, whatever it hangs on: [(node, line of the statement or expression)]."""
    out, seen, todo = [], set(), [(body, 0)]
    while todo:
        v, line = todo.pop()
        if v is None or isinstance(v, (str, int, float, bytes, frozenset, set)):
            continue
        if isinstance(v, (list, tuple)):
            todo += [(i, line) for i in reversed(v)]
        elif isinstance(v, dict):
            todo += [(i, line) for i in v.values()]
        elif isinstance(v, Group):
            todo.append((v.items, line))
        elif isinstance(v, N) or hasattr(v, "op"):
            if id(v) not in seen:
                seen.add(id(v))
                line = v.line or line
                out.append((v, line))
                todo += [(i, line) for i in v.__dict__.values()]
        else:
            unknown(f"a part of this line ({type(v).__name__})", line)
    return out


def opened_here(x, f, nodes):
    """Is this file one that this function opened itself, or got from a function it called? Then opening it already said what it is for."""
    while x.op in ("must", "conv", "copy") and x.a:
        x = x.a[0]
    if x.op != "var":
        return x.op == "call" or x.op == "input" and x.fn == "fopen"
    if any(p == x.a_name for p, _ in f.params):
        return False
    came = [n.x for n, _ in nodes if isinstance(n, N) and n.k == "assign" and n.name == x.a_name]
    return bool(came) and all(c.op == "none" or c.op != "var" and opened_here(c, f, nodes) for c in came)


def outside(x, f, nodes, line):
    """What this one expression reaches."""
    if x.fn not in INPUTS:
        unknown(f"'{x.fn}'", line)
    if x.fn == "fopen":
        how = x.a[1]
        return READ + WRITE if how.op != "const" else READ if how.v == 1 else WRITE
    if x.fn == "hclose":  # what was written may reach the disk only now
        return () if opened_here(x.a[0], f, nodes) else WRITE
    return INPUTS[x.fn]


def root(x):
    while x.op in ("ref", "pick", "field", "dget", "idx", "must") and x.a:
        x = x.a[0]
    return getattr(x, "a_name", None)


def change(f, funcs, nodes):
    """Where this function changes one of its parameters for its caller: (line, called function or None), or None."""
    names = {f.params[i][0] for i in f.changes}
    if not names:
        return None
    for n, line in nodes:
        if isinstance(n, N) and n.k in ("put", "setidx", "append") and n.name in names:
            return line, None
        if not isinstance(n, N) and n.op == "call" and n.fn != f.name and any(i < len(n.a) and root(n.a[i]) in names for i in funcs[n.fn].changes):
            return line, n.fn
    return f.line, None


def reach(funcs, tops):
    """{function: {word: (line in this function, called function or None)}}, and the same for each part of the main code, by its name."""
    every = {**funcs, **{t.name: t for t in tops if t}}
    out, callers = {n: {} for n in every}, {n: [] for n in every}
    for name, f in every.items():
        nodes = pieces(f.body)
        for p, ty in list(f.params) + [("", f.ret)] + list(f.vars.items()):
            if ty in PKGS:
                out[name].setdefault("packages", (f.line, None))
        for n, line in nodes:
            if isinstance(n, N):
                if n.k not in STATEMENTS and n.k != "pkgload":
                    unknown(f"'{n.k}'", line)
                does = STATEMENTS.get(n.k, ("packages",))
            else:
                if n.op not in PURE:
                    unknown(f"'{n.op}'", line)
                does = outside(n, f, nodes, line) if n.op == "input" else ()
                if n.ty in PKGS:
                    does = tuple(does) + ("packages",)
                if n.op == "call":
                    if n.fn not in funcs:
                        unknown(f"'{n.fn}'", line)
                    callers[n.fn].append((name, line))
            for word in does:
                out[name].setdefault(word, (line, None))
        if change(f, funcs, nodes):
            out[name]["parameters"] = change(f, funcs, nodes)
    for word in TOUCHES:
        todo = [n for n in every if word in out[n]] if word != "parameters" else []  # a changed parameter is a matter of each function
        while todo:  # the nearest callers first, so every chain is a short one and never runs in a circle
            now, todo = todo, []
            for n in now:
                for who, line in callers[n]:
                    if word not in out[who]:
                        out[who][word] = (line, n)
                        todo.append(who)
    return out


def chain(got, name, word):
    """[(function, line)] from this function down to the one that does it itself."""
    out = []
    while name and word in got.get(name, ()) and all(n != name for n, _ in out):
        line, after = got[name][word]
        out.append((name, line))
        name = after
    return out


def broken(funcs, got):
    """An error for everything that a 'touches' rule does not allow."""
    out = []
    for name, f in funcs.items():
        if f.may is None:
            continue
        words, line = f.may
        for word in TOUCHES:
            if word in got[name] and word not in words:
                way = chain(got, name, word)
                how = [f"{shown(a)} calls {shown(b)} on line {n}" for (a, n), (b, _) in zip(way, way[1:])]
                how = f". How: {', '.join(how)}, and line {way[-1][1]} does it" if how else ""
                out.append(UlfError(f"'{shown(name)}' {DOES[word]}, but its rule on line {line} allows: {said(words)}{how}", way[0][1], "touches"))
    return out


def said(words):
    """The words in their fixed order, as one would write the rule."""
    return ", ".join(w for w in TOUCHES if w in words) or "nothing"


def settle(funcs, tops):
    """Called at the end of lower.py: checks the rules, so nothing can be built, run or proved past them."""
    got = reach(funcs, tops)
    for f in list(funcs.values()) + [t for t in tops if t]:
        f.reach = got[f.name]
    return broken(funcs, got)


def listed(funcs, tops, src):
    """For people and tools: one entry for each function, then one for all main code."""
    from .front import where
    got = {n: f.reach for n, f in funcs.items()}
    got.update({t.name: t.reach for t in tops if t})
    out = []

    def entry(name, line, words, may, ways):
        file, near = where(src, line)
        why = {w: [{**({"file": where(src, n)[0]} if where(src, n)[0] else {}), "line": where(src, n)[1], "in": label} for label, n in ways[w]] for w in words}
        out.append({"name": name, **({"file": file} if file else {}), "line": near, "touches": words, "allowed": None if may is None else [w for w in TOUCHES if w in may[0]], "why": why})
    for n, f in funcs.items():
        entry(shown(n), f.line, [w for w in TOUCHES if w in f.reach], f.may, {w: [(shown(a), line) for a, line in chain(got, n, w)] for w in f.reach})
    mine = [t for t in tops if t]
    if mine:
        first = {w: next(t for t in mine if w in t.reach) for w in TOUCHES if any(w in t.reach for t in mine)}
        entry("main code", mine[0].line, list(first), None, {w: [("main code" if a == t.name else shown(a), line) for a, line in chain(got, t.name, w)] for w, t in first.items()})
    return out
