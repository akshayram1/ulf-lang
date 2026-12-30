"""Several requests at the same time: Promise.all, Task.WhenAll and ThreadPoolExecutor().map.

net.c has many requests on their way in one thread, so the program itself still does one thing at a time. For

    await Promise.all([load(1), load(2)])

every function that sends a request is made two more times. The first copy works out the request and hands over its number instead of
sending it. When net.c has all the answers, the second copy runs from the start, and finds its answer where the original would send.
That is the same as the original only if nobody can see that the lines in front of the request run twice, and if there is just one
request. So Lower.whole() refuses everything else: printing, files, pauses, changing what the caller gave, and requests in a loop.

For the prover, the calls happen one after another. No function that is allowed here can notice the difference, and answers can be anything.
"""
import ast
import copy
import re

from .errors import leaves
from .netlib import REPLY
from .tree import N, UlfError, check_name, literal, shown, walk

SENDS = ("http", "httptext")
CALM = ("body", "content", "nclose", "nhead", "nhas", "nok", "ecode", "ereason", "env", "henv", "quote", "urlenc", "json", "jput")  # these may run twice
MOST = 32  # requests at the same time, as in net.c
CANCELED = ("csharp.TaskCanceledException", "csharp.OperationCanceledException")


class Group:
    """Belongs to a statement: the values in it that are asked for at the same time. items is None for a loop, which has one in its last line."""
    def __init__(self, items, lang, most, line):
        self.items, self.lang, self.most, self.line = items, lang, most, line


def asked(x):
    """The request or call inside this value, or None if it only reads an answer that is there already."""
    while x.op in ("conv", "make", "cond", "always") and x.a:
        x = x.a[-1]
    return x if x.op == "call" or x.op == "input" and x.fn in SENDS else None


def groups(body): return [(n, n.group) for n in walk(body) if hasattr(n, "group")]


# ---- reading JavaScript and C#

class Syntax:
    mapping = False  # inside Promise.all( ... ), where urls.map(u => fetch(u)) works

    def together(self, ln):
        """What follows 'await': Promise.all([...]), Promise.all(xs.map(x => ...)), Task.WhenAll(a, b), Task.WhenAll(xs.Select(x => ...))"""
        js = self.lang == "js"
        word = f"{self.next()[1]}.{self.eat('.') and self.name()}"
        if word not in ("Promise.all", "Task.WhenAll"):
            self.no(f"{word} (only {'Promise.all' if js else 'Task.WhenAll'} works for several things at the same time)", ln)
        self.mapping, was = True, self.mapping
        a = self.args()
        self.mapping, ty = was, self.type() if js and self.eat("as") else None
        way = "write them right here: " + ("await Promise.all([fetch(a), fetch(b)]), or await Promise.all(urls.map(url => fetch(url)))" if js else
                                          "await Task.WhenAll(http.GetStringAsync(a), http.GetStringAsync(b)), or await Task.WhenAll(urls.Select(url => http.GetStringAsync(url)))")
        if len(a) == 1 and a[0].k == "mapped":
            m = a[0]
            self.uid += 1
            tmp = f"all__h8{self.uid}"
            body = [N("append", m.line, name=tmp, value=self.starts(m.body, way))]
            loop = N("each", ln, name=m.name, first=m.first, numbered=bool(m.first), xs=m.xs.name if m.xs.k == "var" else m.xs, body=body, rules=[], decl=False)
            return N("together", ln, items=None, loop=loop, name=tmp, ty=ty, most=MOST)
        if len(a) == 1 and a[0].k == "list":
            a = a[0].items
        elif js:
            self.no(f"this Promise.all ({way})", ln)
        if not a:
            self.no("waiting for nothing", ln)
        return N("together", ln, items=[self.starts(e, way) for e in a], loop=None, ty=ty, most=MOST)

    def starts(self, e, way):
        """One of the things to wait for."""
        if getattr(e, "awaited", False) or e.k == "input" and getattr(e, "wait", None) is False:
            self.no("'await' inside this (leave it out: then the requests are on their way at the same time)", e.line)
        if e.k == "call" or e.k == "method" and e.name in self.recs_async:
            e.awaited = True
            return e
        if e.k == "input" and getattr(e, "wait", False) and e.fn != "nap":
            e.wait = False
            return e
        got = self.answer(e, e.line) if e.k == "method" else None
        return got or self.no(f"this at the same time as others (it works for requests, their answers, and calls of async functions; {way})", e.line)

    def mapped(self, xs, ln):
        """xs.map(x => load(x)), xs.map((x, i) => load(x, i)), xs.map(load)"""
        self.need("(")
        self.scopes.append({})
        self.mapping, was = False, self.late
        late, line, first = self.eat("async"), self.line(), None
        if self.at(")", 1) and self.kind() == "id":
            f = self.name()
            if f == "fetch":
                self.no("fetch without its address (write: urls.map(url => fetch(url)))", line)
            name = self.declare("item", True, line)
            body = N("call", line, name=f, args=[N("var", line, name=name)])
        else:
            names = []
            if self.eat("("):
                while not self.at(")"):
                    names.append(self.name())
                    if self.eat(":"):
                        self.type()
                    if not self.eat(","):
                        break
                self.need(")")
            else:
                names.append(self.name())
            if not (self.eat("=>") or self.eat("=") and self.eat(">")):
                self.no("this function as a value", line)
            if not 1 <= len(names) <= (2 if self.lang == "js" else 1):
                self.no("a function with these values here", line)
            if self.at("{"):
                self.no("a function without a name here (write an async function above, and call it: ids.map(id => load(id)))", line)
            name = self.declare(names[0], True, line)
            first = self.declare(names[1], True, line) if len(names) == 2 else None
            if late:
                self.late = True
                self.eat("await")  # async x => await load(x) is the same as x => load(x)
            body = self.expr()
        self.scopes.pop()
        self.late, self.mapping = was, True
        self.need(")")
        return N("mapped", ln, xs=xs, name=name, first=first, body=body)

    def alone(self, e, ln):
        """await Promise.all(...) on a line of its own"""
        if e.loop:
            e.loop.body = [N("expr", s.line, e=s.value) for s in e.loop.body]
        return [N("group", ln, parts=[N("expr", i.line, e=i) for i in e.items or ()], loop=e.loop, most=e.most)]

    def apart(self):
        """const [a, b] = await Promise.all([...])"""
        const, ln, names = self.next()[1] == "const", self.next()[2], []
        while not self.at("]"):
            names.append((self.name(), self.line()))
            if not self.eat(","):
                break
        self.need("]")
        self.need("=")
        e = self.expr()
        if e.k != "together" or e.loop or e.ty:
            self.no("taking a list apart here (it works for: const [a, b] = await Promise.all([fetch(x), fetch(y)]))", ln)
        if len(names) != len(e.items):
            self.no(f"{len(names)} names for {len(e.items)} results", ln)
        parts = [N("assign", i.line, name=self.declare(n, const, line), value=i, ty=None) for (n, line), i in zip(names, e.items)]
        return [N("group", ln, parts=parts, loop=None, most=e.most)]


# ---- reading Python

class Pools:
    """ThreadPoolExecutor().map(f, xs). It only works inside list( ... ): elsewhere Python would raise the error of an answer later than ulf."""
    pools = {}  # the names of the pools in the 'with' blocks around this line: {name: how many at the same time}
    POOL = "concurrent.futures.ThreadPoolExecutor"

    def is_pool(self, e): return isinstance(e, ast.Call) and self.full(e.func) == self.POOL

    def workers(self, e):
        n = [*e.args, *(k.value for k in e.keywords if k.arg == "max_workers")]
        if len(n) != len(e.args) + len(e.keywords) or len(n) > 1:
            self.no(e, "this ThreadPoolExecutor (only max_workers= works)")
        v = literal(self.expr(n[0])) if n else N("null", e.lineno)
        if v and v.k == "null":
            return MOST
        if not v or v.k != "int" or v.v < 1:
            self.no(e, "this max_workers (write a plain number above 0)")
        return v.v

    def with_pool(self, it, inside, ln):
        if not isinstance(it.optional_vars, ast.Name):
            raise UlfError("not supported yet: this 'with' (write: with ThreadPoolExecutor() as pool)", ln, "unsupported")
        was, self.pools = self.pools, {**self.pools, it.optional_vars.id: self.workers(it.context_expr)}
        out = inside()
        self.pools = was
        return out

    def pooled(self, e):
        """list(pool.map(f, xs)), or None"""
        f, ln = e.func, e.lineno
        of = lambda x: isinstance(x, ast.Attribute) and (self.is_pool(x.value) or isinstance(x.value, ast.Name) and x.value.id in self.pools)
        if of(f) or self.is_pool(e):
            self.no(e, "this use of a ThreadPoolExecutor (write: pages = list(pool.map(load, urls)))")
        if getattr(f, "id", "") != "list" or len(e.args) != 1 or e.keywords or not isinstance(e.args[0], ast.Call) or not of(e.args[0].func):
            return None
        c = e.args[0]
        if c.func.attr != "map" or len(c.args) != 2 or c.keywords:
            self.no(e, "this use of a ThreadPoolExecutor (write: pages = list(pool.map(load, urls)))")
        most = self.pools[c.func.value.id] if isinstance(c.func.value, ast.Name) else self.workers(c.func.value)
        fn, xs = c.args[0], self.expr(c.args[1])
        type(self).count += 1
        n, saved = self.count, self.renames
        if isinstance(fn, ast.Lambda) and len(fn.args.args) == 1 and len(ast.dump(fn.args)) == len(ast.dump(ast.parse(f"lambda {fn.args.args[0].arg}: 0", mode="eval").body.args)):
            name = f"{check_name(fn.args.args[0].arg, ln)}__u9{n}"
            self.renames = {**saved, fn.args.args[0].arg: name}
            value = self.expr(fn.body)
            self.renames = saved
        else:
            name = f"item__u9{n}"
            value = N("call", ln, name=self.dotted(fn), args=[N("var", ln, name=name)])
        if value.k != "call" or not value.name:
            self.no(e, "this function for several threads (write a function with def, and give its name)")
        tmp = f"all__h9{n}"
        loop = N("each", ln, name=name, first=None, numbered=False, xs=xs.name if xs.k == "var" else xs, body=[N("append", ln, name=tmp, value=value)], rules=[], decl=False)
        return N("together", ln, items=None, loop=loop, name=tmp, ty=None, most=most)


# ---- checking

class Together:
    """The part of lower.py that knows which requests can be on their way together."""

    def e_together(self, e, want):
        """The work goes in front of the statement, and here only its list is left."""
        if hasattr(e, "made"):
            return e.made
        ln, st = e.line, self.statement
        own = {id(x) for x in walk(e)}
        others = lambda n: any(x.k in ("call", "input", "method") and id(x) not in own and not any(y is e for y in walk(x)) for x in walk(n))
        near = [st.xs] if st.k == "each" else [st.c] if st.k == "if" else [v for v in st.__dict__.values() if isinstance(v, (N, list))]
        if self.hoist is None or others(near):
            self.no("waiting for several things here (give it a line of its own, with a variable for the result)", ln)
        ty = e.ty or (want if want and want.startswith("list") else None)
        if e.loop:
            self.vars[e.name] = ty or "list[?]"
            self.ready.add(e.name)
            start = X("list", ty, line=ln)
            out = self.at_once(e.loop, e.most)
            self.statement = st
            start.ty = self.vars[e.name]
            self.hoist += [S("assign", ln, name=e.name, x=start)] + out
            e.made = X("var", start.ty, a_name=e.name, line=ln)
            return e.made
        if not ty:
            tys = {self.expr(i, None).ty for i in e.items}
            if "void" in tys:
                self.bad("a list cannot hold the result of a function that returns nothing", ln)
            if len(tys) > 1:
                self.no("one list for results of different types" + (" (write: const [a, b] = await Promise.all([...]))" if self.lang == "js" else ""), ln)
        x = self.expr(N("list", ln, items=e.items, ty=ty), None)
        name = self.hide("all", x.ty)
        self.hoist.append(S("assign", ln, name=name, x=x, group=self.group(list(x.a), e.most, ln)))
        e.made = X("var", x.ty, a_name=name, line=ln)
        return e.made

    def s_group(self, s):
        if s.loop:
            return self.at_once(s.loop, s.most)
        out = [y for p in s.parts for y in getattr(self, "s_" + p.k)(p)]
        out[0].group = self.group([y.x for y in out], s.most, s.line)
        return out

    def at_once(self, loop, most):
        self.statement = N("each", loop.line, xs=loop.xs)
        xs = self.expr(N("var", loop.line, name=loop.xs) if isinstance(loop.xs, str) else loop.xs, None)
        if not xs.ty.startswith("list"):
            self.bad(f"this needs a list, not {self.t(xs.ty)}", loop.line)
        out = self.block([loop])
        out[-1].group = self.group(None, most, loop.line, out[-1])
        return out

    def group(self, items, most, line, loop=None):
        g = Group(items, self.lang, most, line)
        self.wholes.append((self.lang, g, loop))
        return g

    def whole_all(self, out):
        """After every function was read: can the parts of each group really be on their way together?"""
        self.known = {}
        for self.lang, g, loop in self.wholes:
            try:
                for x in g.items or [loop.body[-1].x]:
                    c = asked(x)
                    if not c:
                        continue
                    for a in c.a:
                        for y in expressions([[a]]):
                            if y.op == "call" and out[y.fn].changes or a.op == "ref" and y.op in ("call", "input") or loop and not self.calm(y, out):
                                self.no("this call inside another one that runs at the same time as others (put its result in a variable first), which", c.line)
                    if c.op == "call":
                        self.whole(c.fn, out, ())
            except UlfError as e:
                e.line = c.line
                self.errors.append(e)

    def calm(self, x, out, seen=()):
        """Can this run twice without anybody seeing it?"""
        if x.op == "input":
            return x.fn in CALM
        if x.op != "call":
            return True
        if x.fn in seen:
            return True
        body = out[x.fn].body
        return not any(s.k == "print" for s in walk(body)) and all(self.calm(y, out, (*seen, x.fn)) for y in expressions(body))

    def sends(self, fn, out, seen=()):
        return fn not in seen and any(x.op == "input" and x.fn in SENDS or x.op == "call" and self.sends(x.fn, out, (*seen, fn)) for x in expressions(out[fn].body))

    def whole(self, fn, out, seen):
        """Refuses a function that cannot be made in two parts: up to its request, and with its answer."""
        f, name = out[fn], shown(fn)
        tip = "return the value and use it behind the place where you wait, or call it one after another"
        def no(why): raise UlfError(f"'{name}' cannot run at the same time as others: {why}", f.line, "unsupported")
        if fn in seen:
            no("it calls itself")
        if self.known.get(fn):
            return
        if fn in self.prints:
            no(f"it prints ({tip})")
        if f.changes:
            no(f"it changes a list or object that it was given ({tip})")
        if any(self.holds_reply(t) for _, t in f.params):
            no("it is given the answer of another request (give it the text)")
        if groups(f.body):
            no("it waits for several things itself")
        sites = [x for x in expressions(f.body) if x.op == "input" and x.fn in SENDS or x.op == "call" and self.sends(x.fn, out)]
        for s in walk(f.body):
            if s.k == "while" and any(x is y for x in expressions([s.c, s.body, s.update]) for y in sites):
                no("it sends requests in a loop (one request for each call works)")
        for x in expressions(f.body):
            if not any(x is y for y in sites) and not self.calm(x, out):
                no(f"there is a pause, a file, a package or input in it ({tip})")
        if not sites:
            no("it sends no request, so there is nothing to wait for")
        if len(sites) > 1:
            no("it has more than one request in it (one request for each call works)")
        if not self.first_of(f.body, sites[0]):
            no("other work can come before its request on the same line (put the answer of the request in a variable of its own)")
        if sites[0].op == "call":
            self.whole(sites[0].fn, out, (*seen, fn))
        self.known[fn] = True

    def holds_reply(self, ty, seen=()):
        return REPLY in ty or any(n not in seen and n in self.types and any(self.holds_reply(t, (*seen, n)) for _, t, _ in self.types[n].fields) for n in re.findall(r"rec:(\w+)", ty))

    def first_of(self, body, site):
        """Is the request the first thing that its statement works out?"""
        def way(x):
            if x is site:
                return True
            for i, a in enumerate(x.a):
                if any(y is site for y in expressions([[a]])):
                    return way(a) and not (x.op in ("cond", "and", "or") and i) and all(b.op in ("const", "var", "listref", "len") or
                                                                                      b.op == "field" and all(y.op in ("var", "field") for y in expressions([[b]])) for b in x.a[:i])
            return False
        for s in walk(body):
            for x in own(s):
                if any(y is site for y in expressions([[x]])):
                    return s.k in ("assign", "return", "expr", "if", "raise", "append") and way(x)
        return False


def own(s):
    """The values of this statement, without those of the statements inside it."""
    return [v for v in s.__dict__.values() if hasattr(v, "op")]


# ---- the two copies of a function

def first_name(fn): return fn + "__h1"
def rest_name(fn): return fn + "__h2"


def site_of(f, sending):
    return next(x for x in expressions(f.body) if x.op == "input" and x.fn in SENDS or x.op == "call" and x.fn in sending)


def split(funcs, tops):
    """All functions, together with the copies that the groups of this program need."""
    out, todo = dict(funcs), []
    for f in list(funcs.values()) + [t for t in tops if t]:
        for s, g in groups(f.body):
            todo += [c.fn for c in map(asked, g.items or [s.body[-1].x]) if c and c.op == "call"]
    if not todo:
        return funcs
    sending, more = set(), True
    while more:
        new = {n for n, f in funcs.items() if n not in sending and any(x.op == "input" and x.fn in SENDS or x.op == "call" and x.fn in sending for x in expressions(f.body))}
        sending, more = sending | new, bool(new)
    while todo:
        fn = todo.pop()
        if first_name(fn) in out:
            continue
        f = funcs[fn]
        site = site_of(f, sending)
        a, b = copy.copy(f), copy.copy(f)
        a.name, a.ret, a.ensures, a.olds, a.silent = first_name(fn), "i64", [], [], True
        a.body = until(f.body, site, ask(site, False))
        given = X("var", "i64", a_name="given__h0", line=site.line)
        b.name, b.params, b.body = rest_name(fn), f.params + [("given__h0", "i64")], swap(f.body, site, got(site, given))
        out[a.name], out[b.name] = a, b
        if site.op == "call":
            todo.append(site.fn)
    return out


def ask(c, first):
    """Works out a request, and gives its number. first: when it fails, the others are not needed any more."""
    if c.op == "call":
        return X("call", "i64", *c.a, fn=first_name(c.fn), line=c.line)
    return X("input", "i64", *c.a, X("const", "bool", v=first, line=c.line), fn="httpask", lang=c.lang, line=c.line, why=None, throws=getattr(c, "throws", set()))


def got(c, given):
    """The same request, when the answer is there already."""
    x = copy.copy(c)
    x.a, x.fn = (*c.a, given), rest_name(c.fn) if c.op == "call" else c.fn + "got"
    return x


def until(body, site, ask):
    """The part of a function up to its request. Every other way out returns 0: no request. An error is left to the second copy."""
    out = []
    for s in body:
        t = copy.copy(s)
        if any(y is site for x in own(s) for y in expressions([[x]])):
            t = S("return", s.line, x=ask)
        elif s.k == "return":
            t = S("return", s.line, x=X("const", "i64", v=0, line=s.line))
        for k in ("t", "f", "body", "other", "update"):
            if isinstance(getattr(t, k, None), list):
                setattr(t, k, until(getattr(t, k), site, ask))
        if getattr(t, "handlers", None):
            t.handlers = [copy.copy(h) for h in t.handlers]
            for h in t.handlers:
                h.body = until(h.body, site, ask)
        out.append(t)
        if leaves([t]):
            break
    return out


def swap(v, old, new):
    """The same code with one expression replaced. Everything else is shared, not copied."""
    if v is old:
        return new
    if isinstance(v, (list, tuple)):
        got = [swap(i, old, new) for i in v]
        return v if all(a is b for a, b in zip(got, v)) else type(v)(got)
    if isinstance(v, (N, X)):
        for k, i in list(v.__dict__.items()):
            to = swap(i, old, new) if k != "done" else i
            if to is not i:
                v = copy.copy(v)
                setattr(v, k, to)
    return v


# ---- writing Blood

def blood_type(ty):
    from .emit import blood_type
    return blood_type(ty)

class Writer:
    """The part of emit.py that writes groups. self.held says what stands for a value that is worked out already."""

    def stand_in(self, name):
        x = X("var", "i64", a_name=name)
        self.held[id(x)] = name
        self.extra.append(x)  # or another value could get the same id
        return x

    def ask(self, c, g):
        """The number of a request that waits to be sent, or 0 when a function ends without one."""
        s = self.x(ask(c, g.lang == "js"))
        return f"try {{ {s} }} catch {{ ulf_e => {{ 0i64 }} }}" if c.op == "call" and s.endswith("?") else s

    def group(self, s):
        """In front of a statement: sends everything in it, and waits. True when this wrote the statement too."""
        g, calls = s.group, [c for c in map(asked, s.group.items or [s.body[-1].x]) if c]
        if not calls:
            return False
        if s.k == "while":
            self.group_loop(s)
            return True
        for a in [a for c in calls for a in c.a]:
            if a.op not in ("const", "var", "listref", "ref"):
                t = self.temp()
                self.w(f"let {t}: {blood_type(a.ty)} = {self.owned(a)}", a.line or s.line)
                self.held[id(a)] = t
        self.w("UlfNet.begin()", s.line)
        nums = []
        for c in calls:
            nums.append(self.temp())
            self.w(f"let {nums[-1]}: i64 = {self.ask(c, g)}", c.line)
        done = [(c, self.x(got(c, self.stand_in(t)))) for c, t in zip(calls, nums)]
        def again():
            for c, code in done:
                self.look(c, code)
        self.wait(g, calls, again)
        self.held.update({id(c): code for c, code in done})
        return False

    def look(self, c, code):
        """C#: an error counts more than a request that took too long, wherever they stand."""
        if not code.endswith("?"):
            return
        ids = " || ".join(f"ulf_e.kind == {self.f.kind_ids[k]}i64" for k in CANCELED)
        self.w(f"try {{\n    {'' if c.ty == 'void' else f'let {self.temp()}: {blood_type(c.ty)} = '}{code}\n}} catch {{ ulf_e => {{\n    if !({ids}) {{ fail ulf_e }}\n}} }}", c.line)

    def wait(self, g, calls, again):
        t = self.temp()
        self.w(f"let {t}: i64 = UlfNet.together({min(g.most, MOST)}i64)", g.line)
        if g.lang == "js" and any(c.op == "input" for c in calls):  # the error that came first
            self.w(f"if {t} > 0i64 {{\n    let {t}e: i64 = ulf_net_answer({t}, -1.0f64, 1i64, {g.line}i64){'?' if self.on else ''}\n}}", g.line)
        if g.lang == "csharp" and self.on:
            own = {self.f.kind_ids[k] for k in CANCELED}
            thrown = any(n.k == "raise" and n.what in own for c in calls if c.op == "call" for f in self.below(c.fn) for n in walk(f.body))
            self.w("if true {" if thrown else f"if {t} < 0i64 {{", g.line)
            self.ind += 1
            again()
            self.ind -= 1
            self.w("}", g.line)

    def below(self, fn):
        """This function, and all that it calls."""
        seen, todo = set(), [fn]
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                todo += [x.fn for x in expressions(self.funcs[n].body) if x.op == "call"]
        return [self.funcs[n] for n in seen]

    def group_loop(self, s):
        """for x in xs: out.append(load(x)), as two loops: one that asks, and one that takes the answers."""
        g, last = s.group, s.body[-1]
        c, at = asked(last.x), s.c.a[0].a_name
        nums, i, t = self.temp(), self.temp(), self.temp()

        def rounds(inside):
            self.w(f"v_{at} = 0i64", s.line)
            self.w(f"while {self.x(s.c)} {{", s.line)
            self.ind += 1
            self.block(s.body[:-1])
            inside()
            self.ind -= 1
            self.w("}", s.line)

        def take():
            self.held[id(c)] = self.x(got(c, self.stand_in(f"{nums}[v_{at}.to_u64() - 1u64]")))
            self.block([last])
        self.w("{", s.line)
        self.ind += 1
        self.w(f"let {nums}: Vec<i64> = []\nUlfNet.begin()", s.line)
        rounds(lambda: self.w(f"let {t}: i64 = {self.ask(c, g)}\n{nums}.push({t})", c.line))
        self.wait(g, [c], lambda: rounds(lambda: self.look(c, self.x(got(c, self.stand_in(f"{nums}[v_{at}.to_u64() - 1u64]"))))))
        rounds(take)
        self.ind -= 1
        self.w("}", s.line)


from .lower import S, X, expressions  # noqa: E402  (lower.py uses this file too)
