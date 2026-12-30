"""API requests, environment variables and waiting.

net.c sends the requests with the computer's own libcurl. Everything that differs between languages is decided here: which headers and
addresses are fine, what counts as an error, and what a program sees of an answer. The prover knows nothing about answers, except the range
of the status. What the real language would send or read in a way ulf does not copy stops the program, with the reason.
"""
import os
import re

from .tree import HAS, OPTIONS, N, Struct, held, is_opt

JS = "rec:Package__h2"  # a value of an npm package, see pkglib.py

REPLY, REQUEST, CLIENT, CONTENT = "rec:Response__h1", "rec:Request__h1", "rec:HttpClient__h1", "rec:StringContent__h1"
HEADS = "dict[str,str]"
SHAPES = {REPLY: (("id__h0", "i64"), ("status__h0", "i64"), ("reason__h0", "str"), ("url__h0", "str")),
          REQUEST: (("method__h0", "str"), ("url__h0", "str"), ("heads__h0", HEADS), ("body__h0", "str"), ("has__h0", "bool"), ("kind__h0", "str")),
          CLIENT: (("ms__h0", "f64"), ("heads__h0", HEADS)), CONTENT: (("body__h0", "str"), ("kind__h0", "str"))}
NET_WHY = "a request depends on the network: ulf stops for an address, header or answer that it cannot handle as the real language would"
SENT = ["str", "str", HEADS, HEADS, "str", "bool", "str", "f64"]  # method, address, headers, the client's headers, body, is there one, its kind, time limit
# name: (types of the values, type of the result, how it can stop)
NETS = {"http": (SENT, REPLY, NET_WHY), "httptext": (SENT, "str", NET_WHY), "body": (["i64", "i64"], "str", NET_WHY), "content": (["i64"], "str", NET_WHY),
        "nclose": (["i64"], "void", None), "nhead": (["i64", "str", "i64"], "str", None), "nhas": (["i64", "str"], "bool", None),
        "nok": (["i64", "str"], "void", None), "ecode": (["i64"], "i64", None), "ereason": (["i64"], "str", None),
        "env": (["str"], "str", "this environment variable may not be set, or not be text"), "henv": (["str"], "bool", None),
        "quote": (["str", "i64"], "str", None), "urlenc": ([HEADS], "str", None), "nap": (["f64"], "void", "this waiting time can be negative, or far too long")}
# Requests at the same time, see together.py: start one and get its number, and use the answer behind that number.
NETS.update({"httpask": (SENT + ["bool"], "i64", None), "httpgot": (SENT + ["i64"], REPLY, NET_WHY), "httptextgot": (SENT + ["i64"], "str", NET_WHY)})
STILL = ("env", "henv", "nhas", "nhead")  # asking twice gives the same and changes nothing
AWAITED = {"GetAsync": "GET", "DeleteAsync": "DELETE", "PostAsync": "POST", "PutAsync": "PUT", "PatchAsync": "PATCH", "SendAsync": "", "GetStringAsync": "GET"}
CODES = dict(Continue=100, OK=200, Created=201, Accepted=202, NoContent=204, MovedPermanently=301, Found=302, NotModified=304, BadRequest=400, Unauthorized=401,
             PaymentRequired=402, Forbidden=403, NotFound=404, MethodNotAllowed=405, RequestTimeout=408, Conflict=409, Gone=410, UnprocessableEntity=422,
             TooManyRequests=429, InternalServerError=500, NotImplemented=501, BadGateway=502, ServiceUnavailable=503, GatewayTimeout=504)

SECRET = re.compile(r"(?<![A-Za-z0-9])(?:sk-(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[\w-]{35}|"
                    r"xox[abprs]-[0-9A-Za-z-]{10,}|hf_[A-Za-z0-9]{30,}|[sr]k_live_[0-9A-Za-z]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")


def hide(text): return SECRET.sub(lambda m: m.group()[:3] + "...", text)


def c_code():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "net.c"), encoding="utf-8") as f:
        return f.read()




def use_types():
    """Every program that uses the network knows these types."""
    for ty, fields in SHAPES.items():
        if ty[4:] not in OPTIONS:
            s = OPTIONS[ty[4:]] = Struct([("x", "i64", None)], "", 0)
            s.fields = [(n, t, None) for n, t in fields]
            s.hidden = {n for n, _ in fields}


def net(line, fn, args, **kw):
    use_types()
    return N("input", line, fn=fn, args=args, **kw)


class NetTypes:
    """The part of lower.py that knows requests, answers and HTTP clients."""

    def net_input(self, e, want):
        fn = e.fn
        if fn == "send":
            return self.net_send(e)
        if fn == "fetch":
            return self.net_fetch(e)
        if fn == "netmake":
            return self.net_make(e)
        if fn == "read":
            return self.net_read(e)
        if fn == "env" and e.how != "must":
            return self.net_env(e, want)
        tys = NETS[fn][0]
        args = []
        for a, t in zip(e.args, tys):
            x = self.expr(a, t)
            if t == "f64" and x.ty != t:
                x = self.conv(x, t)
            if x.ty != t:
                self.bad(f"this needs {'text' if t == 'str' else 'a dictionary with text keys and text values' if t == HEADS else 'a number'}, not {self.t(x.ty)}", e.line)
            args.append(x)
        return self.net_x(fn, args, e.line)

    def net_x(self, fn, args, line):
        from .lower import CODE, X
        why = None if fn == "nap" and args[0].op == "const" and 0 <= args[0].v <= 2147483647 else NETS[fn][2]
        return X("input", NETS[fn][1], *args, fn=fn, lang=CODE[self.lang], line=line, why=why, throws=self.raises(fn))

    def lit(self, ty, v, line):
        from .lower import X
        return X("const", ty, v=v, line=line)

    def net_env(self, e, want):
        """A variable that may be missing: nothing, or the given text."""
        from .lower import X
        name, ln = e.args[0], e.line
        if name.k not in ("str", "var"):
            self.no("this name of an environment variable (write it as plain text, or put it in a variable first)", ln)
        there, got = self.net_x("henv", [self.expr(name, "str")], ln), self.net_x("env", [self.expr(name, "str")], ln)
        got.why = "this environment variable may not be UTF-8 text"
        if len(e.args) == 2:
            return X("cond", "str", there, got, self.own(e.args[1], "str", "the value for a missing variable"), line=ln)
        ty = self.opt("str", self.lang == "js")
        return X("cond", ty, there, self.some(got, ty), self.none(ty, ln), line=ln)

    # ---- sending

    def millis(self, e, per):
        """A time limit in milliseconds; -1 is none."""
        from .lower import X
        if e is None or e.k == "null":
            return self.lit("f64", -1.0, e.line if e else 0)
        x = self.expr(e, None)
        if x.ty != "f64":
            x = self.conv(x, "f64")
        if x.op == "const":
            if x.v <= 0:
                self.bad("a time limit must be above 0", e.line)
            return self.lit("f64", float(x.v) * per, e.line)
        return self.net_ms(x, per, e.line)

    def net_ms(self, x, per, line):
        from .lower import X
        return x if per == 1 else X("farith", "f64", x, self.lit("f64", float(per), line), sym="*", line=line)

    def net_text(self, e, what):
        x = self.expr(e, "str")
        if is_opt(x.ty):
            self.empty(x.ty, e.line)
        if x.ty != "str":
            self.bad(f"{what} must be text, not {self.t(x.ty)}", e.line)
        return x

    def net_heads(self, e, line):
        from .lower import CODE, X
        if e is None or e.k == "null":
            return X("dict", HEADS, adds=False, lang=CODE[self.lang], line=line)
        if e.k == "make" and e.ty is None:
            e = N("dict", e.line, items=[y for k, v in e.kw for y in (N("str", e.line, v=k), v)], ty=HEADS)
        x = self.expr(e, HEADS)
        if x.ty != HEADS:
            self.bad(f"headers must be a dictionary with text keys and text values, not {self.t(x.ty)}", e.line)
        return x

    def net_go(self, fn, args, line):
        from .lower import expressions
        busy = sum(any(y.op == "call" or y.op == "input" and y.fn not in ("env", "henv", "jput", "quote", "urlenc") for y in expressions([[a]])) for a in args)
        if busy > 1:
            self.no("several calls inside one request (put their results in variables first), which", line)
        return self.net_x(fn, args, line)

    def fields_of(self, e, ty, what):
        """The parts of a request or content that is written right here, or that is in a variable."""
        from .lower import is_place
        if e.k == "input" and e.fn == "netmake" and e.ty == ty:
            return dict(zip((n for n, _ in SHAPES[ty]), self.net_parts(e)))
        x = self.expr(e, ty)
        if is_opt(x.ty):
            self.empty(x.ty, e.line)
        if x.ty != ty:
            self.bad(f"{what}, not {self.t(x.ty)}", e.line)
        if not is_place(x):
            self.no(f"{self.t(ty)} from a call right here (put it in a variable first), which", e.line)
        return {n: self.field(x, n, e.line) for n, _ in SHAPES[ty]}

    def net_send(self, e):
        ln, a = e.line, e.args
        yes, no, none = (lambda: self.lit("bool", True, ln)), (lambda: self.lit("bool", False, ln)), (lambda: self.lit("str", "", ln))
        if e.how == "urlopen":  # target, data, timeout
            target, data, ms = a[0], a[1], self.millis(a[2], 1000)
            simple = target.k != "input" and self.expr(target, None).ty == "str" or target.k == "input" and target.fn != "netmake"
            if simple:
                url = self.net_text(target, "the address")
                body, has = (none(), no()) if data.k == "null" else (self.net_text(data, "the data"), yes())
                kind = self.lit("str", "application/x-www-form-urlencoded", ln)
                args = [self.lit("str", "GET" if data.k == "null" else "POST", ln), url, self.net_heads(None, ln), self.net_heads(None, ln), body, has, kind, ms]
            else:
                if data.k != "null":
                    self.no("data= beside a Request (give it to the Request)", ln)
                p = self.fields_of(target, REQUEST, "urlopen needs an address or a Request")
                args = [p["method__h0"], p["url__h0"], p["heads__h0"], self.net_heads(None, ln), p["body__h0"], p["has__h0"], p["kind__h0"], ms]
            return self.net_go("http", args, ln)
        client = self.expr(a[0], CLIENT)  # C#: client, address or request, content
        if client.ty != CLIENT:
            self.no(f"await ....{e.how}(...) on {self.t(client.ty)}", ln)
        p = self.fields_of(a[0], CLIENT, "this needs an HttpClient")
        if len(a) != (3 if e.how in ("PostAsync", "PutAsync", "PatchAsync") else 2):
            self.no(f"{e.how} with these values", ln)
        if e.how == "SendAsync":
            q = self.fields_of(a[1], REQUEST, "SendAsync needs an HttpRequestMessage")
            args = [q["method__h0"], q["url__h0"], q["heads__h0"], p["heads__h0"], q["body__h0"], q["has__h0"], q["kind__h0"], p["ms__h0"]]
        else:
            url, body, has, kind = self.net_text(a[1], "the address"), none(), no(), none()
            if len(a) == 3 and a[2].k != "null":
                c = self.fields_of(a[2], CONTENT, "the content must be a StringContent")
                body, has, kind = c["body__h0"], yes(), c["kind__h0"]
            args = [self.lit("str", AWAITED[e.how], ln), url, self.net_heads(None, ln), p["heads__h0"], body, has, kind, p["ms__h0"]]
        return self.net_go("httptext" if e.how == "GetStringAsync" else "http", args, ln)

    def net_fetch(self, e):
        ln, opts = e.line, dict(e.kw)
        for k in opts:
            if k not in ("method", "headers", "body", "signal"):
                self.no(f"the fetch option '{k}' (these work: method, headers, body, signal)", ln)
        body, signal, ms = opts.get("body"), opts.get("signal"), None
        if signal is not None:
            if signal.k != "signal":
                self.no("this signal (write: signal: AbortSignal.timeout(10000))", ln)
            ms = signal.a
        method = opts.get("method")
        if method is None and body is not None:
            self.bad('a request with a body needs a method, like method: "POST"', ln)
        self.ordered([k for k in opts if k in ("method", "headers", "body")] != [k for k in ("method", "headers", "body") if k in opts],
                     [self.expr(v, HEADS if k == "headers" and v.k != "make" else "str") for k, v in opts.items() if k in ("method", "body")], ln)
        args = [self.net_text(method, "the method") if method else self.lit("str", "GET", ln), self.net_text(e.args[0], "the address"),
                self.net_heads(opts.get("headers"), ln), self.net_heads(None, ln), self.net_text(body, "the body") if body else self.lit("str", "", ln),
                self.lit("bool", body is not None, ln), self.lit("str", "text/plain;charset=UTF-8", ln), self.millis(ms, 1)]
        return self.net_go("http", args, ln)

    # ---- objects

    def net_parts(self, e):
        """The values of a new request, content or client, in the order of its fields."""
        from .lower import X, is_place
        ln, kw = e.line, e.kw
        text = lambda n, what: self.net_text(kw[n], what)
        if e.ty == CLIENT:
            return [self.millis(kw["ms"], kw["per"]) if kw.get("ms") else self.lit("f64", 100000.0, ln), self.net_heads(None, ln)]
        if e.ty == CONTENT:
            return [text("body", "the content"), self.lit("str", kw.get("kind", "text/plain") + "; charset=utf-8", ln)]
        heads = self.net_heads(kw.get("heads"), ln)
        if is_place(heads):
            heads = X("copy", HEADS, heads, line=ln)
        body, has, kind = self.lit("str", "", ln), self.lit("bool", False, ln), self.lit("str", "", ln)
        if kw.get("content") is not None and kw["content"].k != "null":
            c = self.fields_of(kw["content"], CONTENT, "the content must be a StringContent")
            body, has, kind = c["body__h0"], self.lit("bool", True, ln), c["kind__h0"]
        elif kw.get("body") is not None and kw["body"].k != "null":
            body, has, kind = text("body", "the data"), self.lit("bool", True, ln), self.lit("str", "application/x-www-form-urlencoded", ln)
        method = text("method", "the method") if kw.get("method") else self.lit("str", "POST" if has.v else "GET", ln)
        return [method, text("url", "the address"), heads, body, has, kind]

    def net_make(self, e):
        from .lower import X
        return X("make", e.ty, *self.net_parts(e), line=e.line)

    def http_error(self, x, e):
        """The number of the answer behind a caught HTTPError."""
        from .lower import X
        if self.lang != "python" or self.caught_as.get(getattr(x, "a_name", None)) != ["HTTPError"]:
            self.no("this of an error (it works for: except urllib.error.HTTPError as e)", e.line)
        return X("errid", "i64", x, line=e.line)

    def net_read(self, e):
        """The text of an answer. how: 0 as text, 1 for json.loads, 2 the bytes, which must be plain UTF-8."""
        x, ln = self.expr(e.args[0], None), e.line
        if x.ty == JS and self.lang == "js" and not e.how:  # await x.text(), where x belongs to a package
            return self.expr(N("pwait", ln, a=N("method", ln, obj=e.args[0], name="text", args=[])), None)
        if x.ty == "file" and self.lang == "python":  # json.load(f) of a file
            return self.expr(N("input", ln, fn="hread", args=e.args), "str")
        if x.ty == "err":
            n = self.http_error(x, e)
        elif x.ty == REPLY:
            n = self.field(x, "id__h0", ln)
        else:
            self.bad(f"this reads the answer of a request, but here is {self.t(x.ty)}", ln)
        return self.net_x("content", [n], ln) if self.lang == "csharp" else self.net_x("body", [n, self.lit("i64", e.how, ln)], ln)

    def net_field(self, e, x):
        """r.status and so on; None if this is no network type."""
        from .lower import X
        if x.ty == "err" and self.lang == "python" and e.f in ("code", "status", "reason"):
            n = self.http_error(x, e)
            return self.net_x("ereason" if e.f == "reason" else "ecode", [n], e.line)
        if x.ty not in SHAPES or e.f.endswith("__h0"):
            return None
        at = (self.lang, e.f)
        if x.ty == REPLY:
            f = {("python", "status"): "status", ("python", "code"): "status", ("js", "status"): "status", ("csharp", "StatusCode"): "status", ("python", "reason"): "reason",
                 ("js", "statusText"): "reason", ("csharp", "ReasonPhrase"): "reason", ("python", "url"): "url", ("js", "url"): "url"}.get(at)
            if at == ("csharp", "StatusCode") and not getattr(e, "number", False):
                self.no("StatusCode here (write (int)r.StatusCode, or compare it: r.StatusCode == HttpStatusCode.OK), which", e.line)
            if f:
                got = self.field(x, f + "__h0", e.line)
                return self.conv(got, "i32") if self.lang == "csharp" and f == "status" else got
            if at in (("js", "ok"), ("csharp", "IsSuccessStatusCode")):
                side = lambda rel, v: X("cmp", "bool", self.field(x, "status__h0", e.line), self.lit("i64", v, e.line), rel=rel, line=e.line)
                return X("and", "bool", side(">=", 200), side("<=", 299), line=e.line)
            if e.f in ("headers", "Headers"):
                self.no(".headers here (these work: " + {"python": 'r.headers.get("name"), r.headers["name"]', "js": 'r.headers.get("name"), r.headers.has("name")'}.get(self.lang, "none in C# yet") + ")", e.line)
        self.no(f".{e.f} of {self.t(x.ty)}", e.line)

    def net_head(self, e, key, default=None, must=False, first=False):
        """A header of an answer. e: the answer. The text, or nothing."""
        from .lower import X
        x, ln = self.expr(e, None), key.line
        if key.k not in ("str", "var"):
            self.no("this name of a header (write it as plain text, or put it in a variable first)", ln)
        n = self.http_error(x, e) if x.ty == "err" else self.field(x, "id__h0", ln)
        name = self.net_text(key, "the name of a header")
        there, got = self.net_x("nhas", [n, name], ln), self.net_x("nhead", [n, name, self.lit("i64", int(first), ln)], ln)
        if default is not None:
            return X("cond", "str", there, got, self.own(default, "str", "the value for a missing header"), line=ln)
        ty = self.opt("str")
        return X("cond", ty, there, self.some(got, ty), self.none(ty, ln), line=ln)

    def is_heads(self, e):
        """The answer whose .headers this is, or None."""
        if e.k == "field" and e.f == "headers" and self.lang != "csharp" and not self.is_plain(e.obj):
            return e.obj
        return None

    def is_plain(self, e):
        ty = self.expr(e, None).ty
        return ty != REPLY and ty != "err"

    def net_method(self, e, want):
        """r.getheader("x"), r.headers.get("x") and so on; None if this is something else."""
        from .lower import X
        a, n = e.args, len(e.args)
        r = self.is_heads(e.obj)
        if r:
            if e.name == "get" and (n == 1 or n == 2 and self.lang == "python"):
                return self.net_head(r, a[0], a[1] if n == 2 and a[1].k != "null" else None, first=self.lang == "python")
            if e.name == "has" and n == 1 and self.lang == "js":
                x = self.expr(r, None)
                return self.net_x("nhas", [self.field(x, "id__h0", e.line), self.net_text(a[0], "the name of a header")], e.line)
            self.no(f".headers.{e.name}", e.line)
        x = self.expr(e.obj, None)
        if x.ty not in SHAPES:
            return None
        if x.ty == REPLY and self.lang == "python":
            if e.name == "getheader" and n in (1, 2):
                return self.net_head(e.obj, a[0], a[1] if n == 2 and a[1].k != "null" else None)
            if e.name in ("getcode", "geturl") and not n:
                return self.field(x, "status__h0" if e.name == "getcode" else "url__h0", e.line)
            if e.name == "close" and not n:
                return self.net_x("nclose", [self.field(x, "id__h0", e.line)], e.line)
            if e.name in ("read", "readline", "readlines"):
                self.no(f".{e.name}({'...' if n else ''}) here (write r.read().decode(), or json.loads(r.read()))", e.line)
        if x.ty == REPLY and (self.lang, e.name, n) == ("csharp", "EnsureSuccessStatusCode", 0):
            return self.net_x("nok", [self.field(x, "status__h0", e.line), self.field(x, "reason__h0", e.line)], e.line)
        if e.name in AWAITED or e.name in ("text", "json", "ReadAsStringAsync"):
            self.bad(f"write 'await' before .{e.name}(...): in ulf every request is waited for right where it is", e.line)
        self.no(f".{e.name}(...) on {self.t(x.ty)}", e.line)

    def net_change(self, line, target, name, value, adds):
        """target.heads[name] = value"""
        from .lower import X
        to = X("dget", "str", self.field(target, "heads__h0", line), self.net_text(name, "the name of a header"), line=line)
        return self.put(line, to, "add" if adds else "set", self.net_text(value, "the value of a header"))

    def net_stmt(self, e):
        """req.add_header(k, v), http.DefaultRequestHeaders.Add(k, v): statements that change a request or a client. None if this is something else."""
        obj, where = e.obj, None
        if self.lang == "python" and e.name == "add_header" and len(e.args) == 2:
            x = self.expr(obj, None)
            return self.net_change(e.line, x, *e.args, False) if x.ty == REQUEST else None
        agent = self.lang == "csharp" and e.name == "ParseAdd" and obj.k == "field" and obj.f == "UserAgent"
        obj = obj.obj if agent else obj
        if self.lang == "csharp" and obj.k == "field" and obj.f in ("DefaultRequestHeaders", "Headers") and (agent or e.name == "Add"):
            x = self.expr(obj.obj, None)
            if x.ty == (CLIENT if obj.f == "DefaultRequestHeaders" else REQUEST):
                if len(e.args) != (1 if agent else 2):
                    self.no("this header", e.line)
                return self.net_change(e.line, x, *([N("str", e.line, v="User-Agent")] if agent else []), *e.args, True)
        return None

    def net_set(self, s):
        """http.Timeout = ..., request.Content = ..., headers.Authorization = ...; None if this is something else."""
        t = s.target
        if self.lang != "csharp" or t.k != "field":
            return None
        if t.f == "Authorization" and t.obj.k == "field" and t.obj.f in ("DefaultRequestHeaders", "Headers"):
            x, v = self.expr(t.obj.obj, None), s.value
            if x.ty in (CLIENT, REQUEST):
                if v.k != "bearer":
                    self.no('this Authorization (write: new AuthenticationHeaderValue("Bearer", key))', s.line)
                return self.net_change(s.line, x, N("str", s.line, v="Authorization"), N("join", s.line, parts=[v.a, N("str", s.line, v=" "), v.b]), False)
        if t.f not in ("Timeout", "Content"):
            return None
        x = self.expr(t.obj, None)
        if (x.ty, t.f) == (CLIENT, "Timeout"):
            if s.value.k != "span":
                self.no("this Timeout (write: TimeSpan.FromSeconds(30))", s.line)
            return self.put(s.line, self.field(x, "ms__h0", s.line), "set", self.millis(s.value.a, s.value.per))
        if (x.ty, t.f) == (REQUEST, "Content"):
            c = self.fields_of(s.value, CONTENT, "the content must be a StringContent")
            c["has__h0"] = self.lit("bool", True, s.line)
            return [y for f in ("body__h0", "kind__h0", "has__h0") for y in self.put(s.line, self.field(x, f, s.line), "set", c[f])]
        return None


# ---- the runtime. ulf_raise(line, kind, message, why) raises, or stops the program when nothing can catch.

BLOOD_NET = r'''
extern service UlfNet {
    fn go(method: [u8], url: [u8], heads: [u8], body: [u8], has: i64, ms: i64, u: i64) -> i64 = "ulf_net_go"
    fn begin() = "ulf_net_begin"
    fn start(method: [u8], url: [u8], heads: [u8], body: [u8], has: i64, ms: i64, u: i64, first: i64) -> i64 = "ulf_net_start"
    fn together(most: i64) -> i64 = "ulf_net_together"
    fn num(id: i64, what: i64) -> i64 = "ulf_net_num"
    fn copy(id: i64, what: i64, mut out: [u8]) = "ulf_net_copy"
    fn env(name: [u8]) -> i64 = "ulf_net_env"
    fn envcopy(name: [u8], mut out: [u8]) = "ulf_net_envcopy"
    fn nap(ms: i64) = "ulf_net_nap"
}
fn ulf_net_room(n: i64) -> Vec<u8> {
    let out: Vec<u8> = []
    let i: i64 = 0i64
    while i < n { out.push(0u8)
        i = i + 1i64 }
    out
}
fn ulf_net_bytes(id: i64, what: i64) -> Vec<u8> needs { UlfNet } {
    let out: Vec<u8> = ulf_net_room(UlfNet.num(id, what))
    if out.len() > 0u64 { UlfNet.copy(id, what, mut out) }
    out
}
fn ulf_net_str(id: i64, what: i64) -> str needs { UlfNet } { std.text.from_utf8(ulf_net_bytes(id, what)) ?? "?" }
/// %41 and so on. how: 0 quote, 1 quote with safe="", 2 quote_plus, 3 encodeURIComponent, 4 Uri.EscapeDataString
fn ulf_in_quote(s: str, how: i64, u: i64, line: i64, mut f: UlfIn) -> str {
    let digits: str = "0123456789ABCDEF"
    let out: Vec<u8> = []
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        let same: bool = ulf_digit(b) || (b >= 65u8 && b <= 90u8) || (b >= 97u8 && b <= 122u8) || b == 45u8 || b == 46u8 || b == 95u8 || b == 126u8 || (b == 47u8 && how == 0i64) || (how == 3i64 && (b == 33u8 || (b >= 39u8 && b <= 42u8)))
        if same { out.push(b) } else {
            if b == 32u8 && how == 2i64 { out.push(43u8) } else {
                out.push(37u8)
                out.push(digits.byte((b / 16u8).to_u64()))
                out.push(digits.byte((b % 16u8).to_u64()))
            }
        }
        i = i + 1u64
    }
    std.text.from_utf8(out) ?? "?"
}
fn ulf_in_urlenc(names: Vec<str>, values: Vec<str>, u: i64, line: i64, mut f: UlfIn) -> str {
    let out: str = ""
    let i: u64 = 0u64
    while i < names.len() {
        if i > 0u64 { out.push("&") }
        out.push(ulf_in_quote(names[i], 2i64, u, line, mut f))
        out.push("=")
        out.push(ulf_in_quote(values[i], 2i64, u, line, mut f))
        i = i + 1u64
    }
    out
}
fn ulf_net_name(name: str, line: i64) needs { std.sys.Stdio } {
    let i: u64 = 0u64
    while i < name.len() {
        if name.byte(i) == 0u8 || name.byte(i) == 61u8 { ulf_stop(line, "this is not a name of an environment variable") }
        i = i + 1u64
    }
    if name.len() == 0u64 { ulf_stop(line, "this is not a name of an environment variable") }
}
fn ulf_in_henv(name: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { std.sys.Stdio, UlfNet } {
    ulf_net_name(name, line)
    UlfNet.env(std.bytes.of_str(name).view_of()) >= 0i64
}
fn ulf_in_env(name: str, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, UlfNet } {
    ulf_net_name(name, line)
    let n: i64 = UlfNet.env(std.bytes.of_str(name).view_of())
    if n < 0i64 { ulf_stop(line, "the environment variable '$name' is not set") }
    let out: Vec<u8> = ulf_net_room(n)
    if n > 0i64 { UlfNet.envcopy(std.bytes.of_str(name).view_of(), mut out) }
    let good: bool = true
    let s: str = std.text.from_utf8(out) ?? ulf_bad(mut good)
    if !good { ulf_stop(line, "the environment variable '$name' is not UTF-8 text") }
    s
}
fn ulf_in_nap(ms: f64, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, UlfNet } {
    if !(ms >= 0.0f64 && ms <= 2147483647.0f64) { ulf_stop(line, "this waiting time is negative or far too long") }
    UlfNet.nap(ms.to_i64())
}
fn ulf_net_token(s: str) -> bool {
    let i: u64 = 0u64
    while i < s.len() {
        let b: u8 = s.byte(i)
        if !(ulf_digit(b) || (b >= 65u8 && b <= 90u8) || (b >= 94u8 && b <= 122u8) || b == 33u8 || (b >= 35u8 && b <= 39u8) || b == 42u8 || b == 43u8 || b == 45u8 || b == 46u8 || b == 124u8 || b == 126u8) { return false }
        i = i + 1u64
    }
    s.len() > 0u64
}
fn ulf_net_low(s: str) -> str {
    let out: Vec<u8> = []
    let i: u64 = 0u64
    while i < s.len() { out.push(if s.byte(i) >= 65u8 && s.byte(i) <= 90u8 { s.byte(i) + 32u8 } else { s.byte(i) })
        i = i + 1u64 }
    std.text.from_utf8(out) ?? "?"
}
/// The text without spaces and line ends around it.
fn ulf_net_trim(s: str) -> str {
    let a: u64 = 0u64
    let b: u64 = s.len()
    while a < b && (s.byte(a) == 32u8 || s.byte(a) == 9u8 || s.byte(a) == 10u8 || s.byte(a) == 13u8) { a = a + 1u64 }
    while b > a && (s.byte(b - 1u64) == 32u8 || s.byte(b - 1u64) == 9u8 || s.byte(b - 1u64) == 10u8 || s.byte(b - 1u64) == 13u8) { b = b - 1u64 }
    ulf_part(s, a, b)
}
/// One header, checked. A line end in a value could smuggle in more headers, so no language allows it. The value is never shown: it may be a key.
fn ulf_net_line(name: str, given: str, u: i64, line: i64) -> str needs { std.sys.Stdio } {
    let low: str = ulf_net_low(name)
    if !ulf_net_token(name) { ulf_stop(line, "this header name has a character that headers cannot have") }
    if low == "content-length" || low == "transfer-encoding" || low == "host" || low == "connection" || low == "expect" || low == "te" || low == "trailer" || low == "upgrade" || low == "keep-alive" || low == "accept-encoding" || low == "proxy-authorization" {
        ulf_stop(line, "ulf sets the header '$name' itself")
    }
    if u == 3i64 && low == "content-type" { ulf_raise(line, K(csharp.InvalidOperationException), "Misused header name, 'Content-Type'. Make sure request headers are used with HttpRequestMessage, response headers with HttpResponseMessage, and content headers with HttpContent objects.", "in C# the Content-Type belongs to the StringContent") }
    if u == 3i64 && low.starts_with("content-") { ulf_stop(line, "in C# the header '$name' belongs to the content, which ulf does not support") }
    let value: str = if u == 1i64 { ulf_net_trim(given) } else { given.clone() }
    let i: u64 = 0u64
    while i < value.len() {
        let b: u8 = value.byte(i)
        if b == 10u8 || b == 13u8 {
            if u == 0i64 && i + 1u64 < value.len() && (value.byte(i + 1u64) == 32u8 || value.byte(i + 1u64) == 9u8 || value.byte(i + 1u64) == 10u8) { ulf_stop(line, "the header '$name' has a line end in it") }
            if u == 0i64 { ulf_raise(line, K(python.ValueError), "Invalid header value for '$name'", "the header '$name' has a line end in it") }
            if u == 1i64 { ulf_raise(line, K(js.TypeError), "Headers.append: this is an invalid header value for '$name'.", "the header '$name' has a line end in it") }
            ulf_raise(line, K(csharp.FormatException), "New-line or NUL characters are not allowed in header values.", "the header '$name' has a line end in it")
        }
        if (b < 32u8 && b != 9u8) || b > 126u8 { ulf_stop(line, "the header '$name' has a character that is not plain ASCII") }
        i = i + 1u64
    }
    if ulf_net_trim(value).len() == 0u64 { "$name;\n" } else { "$name: $value\n" }
}
fn ulf_net_heads(names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, has: bool, kind: str, u: i64, line: i64) -> str needs { std.sys.Stdio } {
    let out: str = ""
    let seen: Vec<str> = []
    let typed: bool = false
    let i: u64 = 0u64
    while i < names.len() + base.len() {
        let mine: bool = i < names.len()
        let name: str = if mine { names[i].clone() } else { base[i - names.len()].clone() }
        let value: str = if mine { values[i].clone() } else { base_values[i - names.len()].clone() }
        let low: str = ulf_net_low(name)
        let again: bool = false
        let k: u64 = 0u64
        while k < seen.len() { if seen[k] == low { again = true }
            k = k + 1u64 }
        if again && mine { ulf_stop(line, "the header '$name' is there twice") }
        let text: str = ulf_net_line(name, value, u, line)
        if !again { out.push(text) }
        if low == "content-type" { typed = true }
        seen.push(low)
        i = i + 1u64
    }
    if has && !typed && kind.len() > 0u64 { out.push("Content-Type: $kind\n") }
    out
}
/// The address, checked and written the way this language sends it.
fn ulf_net_url(url: str, u: i64, line: i64) -> str needs { std.sys.Stdio } {
    let low: str = ulf_net_low(url)
    if !low.starts_with("http://") && !low.starts_with("https://") {
        if url.contains(":") { ulf_stop(line, "only addresses that start with http:// or https:// work") }
        if u == 0i64 { ulf_raise(line, K(python.ValueError), "unknown url type: ${ulf_repr(url)}", "the address does not start with http:// or https://") }
        if u == 1i64 { ulf_raise(line, K(js.TypeError), "Failed to parse URL from $url", "the address does not start with http:// or https://") }
        ulf_raise(line, K(csharp.InvalidOperationException), "An invalid request URI was provided. Either the request URI must be an absolute URI or BaseAddress must be set.", "the address does not start with http:// or https://")
    }
    let digits: str = "0123456789ABCDEF"
    let i: u64 = if low.starts_with("https://") { 8u64 } else { 7u64 }
    let first: u64 = i
    while i < url.len() && url.byte(i) != 47u8 && url.byte(i) != 63u8 && url.byte(i) != 35u8 {
        let b: u8 = url.byte(i)
        if !(ulf_digit(b) || (b >= 65u8 && b <= 91u8) || (b >= 97u8 && b <= 122u8) || b == 93u8 || b == 45u8 || b == 46u8 || b == 95u8 || b == 58u8) { ulf_stop(line, "the name of the server in this address has a character that ulf does not support (user:password@ and names like münchen.de do not work)") }
        i = i + 1u64
    }
    if i == first { ulf_stop(line, "this address has no server name") }
    let out: Vec<u8> = []
    let k: u64 = 0u64
    while k < i { out.push(url.byte(k))
        k = k + 1u64 }
    let path: str = ulf_net_low(ulf_part(url, i, url.len()))
    let ends: u64 = 0u64
    while ends < path.len() && path.byte(ends) != 63u8 && path.byte(ends) != 35u8 { ends = ends + 1u64 }
    let steps: str = "${ulf_part(path, 0u64, ends).replace("%2e", ".")}/"
    if u != 0i64 && (steps.contains("/./") || steps.contains("/../")) { ulf_stop(line, "this address has a /./ or /../ in it (write the address that you mean)") }
    let query: bool = false
    while i < url.len() && url.byte(i) != 35u8 {
        let b: u8 = url.byte(i)
        if b == 63u8 { query = true }
        if b < 32u8 || b == 127u8 { ulf_stop(line, "this address has a line end or another control character in it") }
        if b == 34u8 || b == 60u8 || b == 62u8 || b == 92u8 || b == 94u8 || b == 96u8 || (b >= 123u8 && b <= 125u8) { ulf_stop(line, "this address has a character that must be written like %7B (encode the parts of an address first)") }
        if b == 32u8 && u == 0i64 { ulf_raise(line, K(python.InvalidURL), "URL can't contain control characters: there is a space in it", "this address has a space in it (use urllib.parse.quote)") }
        if b > 127u8 && u == 0i64 { ulf_stop(line, "this address has a character that is not plain ASCII (use urllib.parse.quote)") }
        if b == 32u8 && i + 1u64 == url.len() { ulf_stop(line, "this address ends with a space") }
        if b == 32u8 || b > 127u8 || (b == 39u8 && query && u == 1i64) {
            out.push(37u8)
            out.push(digits.byte((b / 16u8).to_u64()))
            out.push(digits.byte((b % 16u8).to_u64()))
        } else { out.push(b) }
        i = i + 1u64
    }
    std.text.from_utf8(out) ?? "?"
}
fn ulf_net_seconds(ms: i64) -> str { if ms % 1000i64 == 0i64 { "${ms / 1000i64}" } else { "${ms.to_f64() / 1000.0f64}" } }
/// The answer took too long.
fn ulf_net_late(u: i64, line: i64, ms: i64, early: bool) needs { std.sys.Stdio } {
    let why: str = "the server did not answer in time"
    if u == 0i64 && early { ulf_raise(line, K(python.URLError), "<urlopen error timed out>", why) }
    if u == 0i64 { ulf_raise(line, K(python.TimeoutError), "timed out", why) }
    if u == 1i64 { ulf_raise(line, K(js.TimeoutError), "The operation was aborted due to timeout", why) }
    ulf_raise(line, K(csharp.TaskCanceledException), "The request was canceled due to the configured HttpClient.Timeout of ${ulf_net_seconds(ms)} seconds elapsing.", why)
}
/// Checks a request, and sends it (how 0) or only gets it ready for UlfNet.together (1, or 2 when the first error ends the others).
fn ulf_net_begin(method: str, url: str, heads: str, body: str, has: bool, limit: f64, u: i64, line: i64, how: i64) -> i64 needs { std.sys.Stdio, UlfNet } {
    let low: str = ulf_net_low(method)
    let word: str = if u == 1i64 && (low == "get" || low == "post" || low == "put" || low == "delete" || low == "head" || low == "options") { ulf_case(method, 97u8, true) } else { method.clone() }
    if !ulf_net_token(word) || low == "connect" || low == "trace" { ulf_stop(line, "ulf cannot send a request with this method") }
    if u == 1i64 && has && (word == "GET" || word == "HEAD") { ulf_raise(line, K(js.TypeError), "Request with GET/HEAD method cannot have body.", "a GET or HEAD request cannot have a body") }
    if limit != -1.0f64 && !(limit >= 1.0f64 && limit <= 2147483647.0f64) { ulf_stop(line, "a time limit must be at least a millisecond, and not far too long") }
    let ms: i64 = limit.to_i64()
    let to: str = ulf_net_url(url, u, line)
    if how > 0i64 { return UlfNet.start(std.bytes.of_str(word).view_of(), std.bytes.of_str(to).view_of(), std.bytes.of_str(heads).view_of(), std.bytes.of_str(body).view_of(), if has { 1i64 } else { 0i64 }, ms, u, how - 1i64) }
    UlfNet.go(std.bytes.of_str(word).view_of(), std.bytes.of_str(to).view_of(), std.bytes.of_str(heads).view_of(), std.bytes.of_str(body).view_of(), if has { 1i64 } else { 0i64 }, ms, u)
}
fn ulf_net_send(method: str, url: str, heads: str, body: str, has: bool, limit: f64, u: i64, line: i64) -> i64 needs { std.sys.Stdio, UlfNet } {
    ulf_net_answer(ulf_net_begin(method, url, heads, body, has, limit, u, line, 0i64), limit, u, line)
}
/// What came of this request: its number again, or the error of this language.
fn ulf_net_answer(id: i64, limit: f64, u: i64, line: i64) -> i64 needs { std.sys.Stdio, UlfNet } {
    let ms: i64 = limit.to_i64()
    let taken: i64 = UlfNet.num(id, 10i64)
    let k: i64 = UlfNet.num(id, 5i64)
    let own: str = ulf_net_str(id, 4i64)
    if k == 8i64 { ulf_stop(line, "this computer has no libcurl, which requests need (on Linux: install libcurl4)") }
    if k == 7i64 { ulf_stop(line, "the server sent this request on to an address that is not safe (from https to http, or no web address)") }
    if k == 10i64 { ulf_stop(line, "this is not a web address") }
    if k == 12i64 { ulf_stop(line, "the answer is bigger than 1 GB") }
    if k == 2i64 || k == 3i64 { ulf_net_late(u, line, ms, k == 2i64) }
    if k > 0i64 {
        let why: str = if k == 11i64 { "the server keeps sending this request on to other addresses" } else { if k == 9i64 { "no safe connection to the server: $own" } else { if k == 5i64 { "the server did not answer with HTTP" } else { if k == 4i64 { "the server closed the connection without an answer" } else { "no connection to the server: $own" } } } }
        if u == 1i64 { ulf_raise(line, K(js.TypeError), "fetch failed", why) }
        if u == 3i64 { ulf_raise(line, K(csharp.HttpRequestException), own, why) }
        if k == 4i64 { ulf_raise(line, K(python.RemoteDisconnected), "Remote end closed connection without response", why) }
        if k == 5i64 { ulf_raise(line, K(python.BadStatusLine), why, why) }
        if k == 6i64 { ulf_raise(line, K(python.ConnectionResetError), "[Errno 54] Connection reset by peer", why) }
        if k == 11i64 { ulf_raise_net(line, K(python.HTTPError), "HTTP Error ${UlfNet.num(id, 6i64)}: The HTTP server returned a redirect error that would lead to an infinite loop.\nThe last 30x error message was:\n${ulf_net_str(id, 0i64)}", why, id) }
        ulf_raise(line, K(python.URLError), "<urlopen error $own>", why)
    }
    let packed: str = ulf_net_low(ulf_net_find(id, "content-encoding", 0i64))
    if packed != "" && packed != "identity" { ulf_stop(line, "the server sent a compressed answer, although ulf did not ask for one") }
    let status: i64 = UlfNet.num(id, 6i64)
    if u == 0i64 && status > 299i64 { ulf_raise_net(line, K(python.HTTPError), "HTTP Error $status: ${ulf_net_str(id, 0i64)}", "the server answered $status ${ulf_net_str(id, 0i64)}", id) }
    if u == 3i64 && UlfNet.num(id, 7i64) == 2i64 { ulf_net_late(u, line, ms, false) }
    if u == 3i64 && UlfNet.num(id, 7i64) == 1i64 { ulf_raise(line, K(csharp.HttpRequestException), "Error while copying content to a stream.", "the connection broke in the middle of the answer") }
    id
}
fn ulf_in_http(method: str, url: str, names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, body: str, has: bool, kind: str, limit: f64, u: i64, line: i64, mut f: UlfIn) -> S_Response__h1 needs { std.sys.Stdio, UlfNet } {
    let id: i64 = ulf_net_send(method, url, ulf_net_heads(names, values, base, base_values, has, kind, u, line), body, has, limit, u, line)
    S_Response__h1 { f_id__h0: id, f_status__h0: UlfNet.num(id, 6i64), f_reason__h0: ulf_net_str(id, 0i64), f_url__h0: ulf_net_str(id, 1i64) }
}
fn ulf_in_httpask(method: str, url: str, names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, body: str, has: bool, kind: str, limit: f64, first: bool, u: i64, line: i64, mut f: UlfIn) -> i64 needs { std.sys.Stdio, UlfNet } {
    ulf_net_begin(method, url, ulf_net_heads(names, values, base, base_values, has, kind, u, line), body, has, limit, u, line, if first { 2i64 } else { 1i64 })
}
/// given: the number of this request when it was sent together with others, or 0
fn ulf_in_httpgot(method: str, url: str, names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, body: str, has: bool, kind: str, limit: f64, given: i64, u: i64, line: i64, mut f: UlfIn) -> S_Response__h1 needs { std.sys.Stdio, UlfNet } {
    let id: i64 = if given > 0i64 { ulf_net_answer(given, limit, u, line) } else { ulf_net_send(method, url, ulf_net_heads(names, values, base, base_values, has, kind, u, line), body, has, limit, u, line) }
    S_Response__h1 { f_id__h0: id, f_status__h0: UlfNet.num(id, 6i64), f_reason__h0: ulf_net_str(id, 0i64), f_url__h0: ulf_net_str(id, 1i64) }
}
fn ulf_in_httptextgot(method: str, url: str, names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, body: str, has: bool, kind: str, limit: f64, given: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, UlfNet } {
    let id: i64 = if given > 0i64 { ulf_net_answer(given, limit, u, line) } else { ulf_net_send(method, url, ulf_net_heads(names, values, base, base_values, has, kind, u, line), body, has, limit, u, line) }
    ulf_in_nok(UlfNet.num(id, 6i64), ulf_net_str(id, 0i64), u, line, mut f)
    ulf_in_content(id, u, line, mut f)
}
fn ulf_in_nok(status: i64, reason: str, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio } {
    if status < 200i64 || status > 299i64 { ulf_raise(line, K(csharp.HttpRequestException), if reason == "" { "Response status code does not indicate success: $status." } else { "Response status code does not indicate success: $status ($reason)." }, "the server answered $status $reason") }
}
fn ulf_in_httptext(method: str, url: str, names: Vec<str>, values: Vec<str>, base: Vec<str>, base_values: Vec<str>, body: str, has: bool, kind: str, limit: f64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, UlfNet } {
    let id: i64 = ulf_net_send(method, url, ulf_net_heads(names, values, base, base_values, has, kind, u, line), body, has, limit, u, line)
    ulf_in_nok(UlfNet.num(id, 6i64), ulf_net_str(id, 0i64), u, line, mut f)
    ulf_in_content(id, u, line, mut f)
}
/// The values of a header, or "". first: only the first one, as Python's r.headers["x"] does.
fn ulf_net_find(id: i64, name: str, first: i64) -> str needs { UlfNet } {
    let all: str = ulf_net_str(id, 2i64)
    let want: str = ulf_net_low(name)
    let out: str = ""
    let found: bool = false
    let a: u64 = 0u64
    while a < all.len() {
        let b: u64 = a
        while b < all.len() && all.byte(b) != 10u8 { b = b + 1u64 }
        let c: u64 = a
        while c < b && all.byte(c) != 58u8 { c = c + 1u64 }
        if c < b && ulf_net_low(ulf_part(all, a, c)) == want && !(found && first == 1i64) {
            c = c + 1u64
            while c < b && (all.byte(c) == 32u8 || all.byte(c) == 9u8) { c = c + 1u64 }
            if found { out.push(", ") }
            out.push(ulf_part(all, c, b))
            found = true
        }
        a = b + 1u64
    }
    out
}
fn ulf_in_nhas(id: i64, name: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfNet } {
    ulf_net_low("\n${ulf_net_str(id, 2i64)}").contains("\n${ulf_net_low(name)}:")
}
fn ulf_in_nhead(id: i64, name: str, first: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { UlfNet } {
    ulf_net_find(id, name, first)
}
fn ulf_in_nclose(id: i64, u: i64, line: i64, mut f: UlfIn) needs { UlfNet } { let gone: i64 = UlfNet.num(id, 9i64) }
fn ulf_in_ecode(id: i64, u: i64, line: i64, mut f: UlfIn) -> i64 needs { UlfNet } { UlfNet.num(id, 6i64) }
fn ulf_in_ereason(id: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { UlfNet } {
    if UlfNet.num(id, 5i64) == 11i64 { "The HTTP server returned a redirect error that would lead to an infinite loop.\nThe last 30x error message was:\n${ulf_net_str(id, 0i64)}" } else { ulf_net_str(id, 0i64) }
}
/// Python and JavaScript: the text of the answer, once. how: 0 as text, 1 for json.loads, 2 the bytes
fn ulf_in_body(id: i64, how: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, UlfNet } {
    if UlfNet.num(id, 8i64) == 1i64 {
        if u == 0i64 { ulf_stop(line, "this answer was already read or closed (keep the text in a variable)") }
        ulf_raise(line, K(js.TypeError), "Body is unusable: Body has already been read", "this answer was already read (keep the text in a variable)")
    }
    if UlfNet.num(id, 7i64) == 2i64 { ulf_net_late(u, line, 0i64, false) }
    let d: Vec<u8> = ulf_net_bytes(id, 3i64)
    let gone: i64 = UlfNet.num(id, 9i64)
    if UlfNet.num(id, 7i64) == 1i64 {
        let why: str = "the connection broke in the middle of the answer"
        if u == 0i64 { ulf_raise(line, K(python.IncompleteRead), "IncompleteRead(${d.len()} bytes read)", why) }
        ulf_raise(line, K(js.TypeError), "terminated", why)
    }
    let good: bool = true
    let s: str = std.text.from_utf8(d) ?? ulf_bad(mut good)
    if !good && u == 0i64 && how < 2i64 { ulf_raise(line, K(python.UnicodeDecodeError), "this answer is not UTF-8 text", "this answer is not UTF-8 text") }
    if !good { ulf_stop(line, "this answer is not UTF-8 text") }
    let marked: bool = s.len() >= 3u64 && s.byte(0u64) == 239u8 && s.byte(1u64) == 187u8 && s.byte(2u64) == 191u8
    if marked && u == 1i64 { return ulf_part(s, 3u64, s.len()) }
    if marked && how > 0i64 { ulf_stop(line, "this answer starts with a byte order mark") }
    s
}
/// C#: the text of the answer, as often as you like.
fn ulf_in_content(id: i64, u: i64, line: i64, mut f: UlfIn) -> str needs { std.sys.Stdio, UlfNet } {
    let kind: str = ulf_net_low(ulf_net_find(id, "content-type", 0i64))
    if kind.contains("charset") && !kind.contains("charset=utf-8") && !kind.contains("charset=\"utf-8\"") && !kind.contains("charset=us-ascii") { ulf_stop(line, "this answer is not UTF-8 text ($kind)") }
    let good: bool = true
    let s: str = std.text.from_utf8(ulf_net_bytes(id, 3i64)) ?? ulf_bad(mut good)
    if !good { ulf_stop(line, "this answer is not UTF-8 text") }
    if s.len() >= 3u64 && s.byte(0u64) == 239u8 && s.byte(1u64) == 187u8 && s.byte(2u64) == 191u8 { ulf_part(s, 3u64, s.len()) } else { s }
}
'''
