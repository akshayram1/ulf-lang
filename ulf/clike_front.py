"""Reads JavaScript, C and C# into the shared tree. The three share one lexer and most of the grammar."""
import re

from .argslib import CS_ARGS, JS_ARGS, cut, give, no_rule, var
from .netlib import AWAITED, CLIENT, CODES, CONTENT, REPLY, REQUEST, net, use_types
from .pkglib import JS
from . import uilib
from .errors import KINDS, MADE_ELSEWHERE, STOPS
from .together import Syntax
from .tree import DROPPED, INTS, KEYS, RULED, N, Contracts, Func, Struct, UlfError, check_name, composite, is_fit, is_opt, key_name, literal, must, named, optional, own_rules, plain, rule_names, tname, walk

TOK = re.compile(r"""
 (?P<ws>[ \t\r]+|//[^\n]*)|(?P<nl>\n)|(?P<com>/\*.*?\*/)
|(?P<num>(?:0[xX][0-9a-fA-F]+|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)(?P<suf>[A-Za-z]*))(?![\w$.])
|(?P<istr>\$"(?:\\.|\{\{|\}\}|\{(?:"(?:\\.|[^"\\\n])*"|[^{}"\n])*\}|[^"\\\n{])*")
|(?P<id>[A-Za-z_$][A-Za-z0-9_$]*)
|(?P<str>"(?:\\.|[^"\\\n])*")|(?P<sq>'(?:\\.|[^'\\\n])*')|(?P<tpl>`(?:\\.|[^`\\])*`)
|(?P<op>\.\.\.|->|\?\?|===|!==|>>>|<<=|>>=|\+\+|--|\+=|-=|\*=|/=|%=|&=|\|=|\^=|<=|>=|==|!=|&&|\|\||<<|>>|[-+*/%<>=!?:;,.(){}\[\]&|^~])
""", re.X | re.S)
PREC = {"??": 1, "||": 1, "&&": 2, "|": 3, "^": 4, "&": 5, "==": 6, "!=": 6, "===": 6, "!==": 6,
        "<": 7, ">": 7, "<=": 7, ">=": 7, "<<": 8, ">>": 8, ">>>": 8, "+": 9, "-": 9, "*": 10, "/": 10, "%": 10}
ASSIGN = ("=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>=", ">>>=", "++", "--")
ESC = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}
PI = 3.141592653589793


def unescape(s, line, lang=""):
    def code(m):
        n = int(m.group(1) or m.group(2) or m.group(3), 16)
        if m.group(3) and lang != "js" or m.group(2) and lang != "js" or n > 0x10FFFF:
            raise UlfError(f"the escape {m.group()} is not supported here; type the character itself", line, "unsupported")
        return ("\\" if chr(n) in "\\{}" else "") + chr(n)
    s = re.sub(r"\\u([0-9a-fA-F]{4})|\\u\{([0-9a-fA-F]+)\}|\\x([0-9a-fA-F]{2})|\\[^ux]", lambda m: code(m) if m.group(1) or m.group(2) or m.group(3) else m.group(), s)
    try:
        s = s.encode("utf-16-le", "surrogatepass").decode("utf-16-le")
    except UnicodeDecodeError:
        raise UlfError("half a character (a lone surrogate) cannot be in text", line, "unsupported")

    def one(m):
        c = m.group(1)
        if c in "uxUabfve" or c.isdigit() and c != "0":
            raise UlfError(f"the \\{c} escape is not supported yet; type the character itself", line, "unsupported")
        return ESC.get(c, c)
    return re.sub(r"\\(.)", one, s, flags=re.S)


class CLike(Syntax):
    tok = TOK
    packs = {}  # names from npm packages: {name: front.Pack}
    lang = types = None
    def lex(self, src, line=1):
        out, i, nl = [], 0, False
        while i < len(src):
            m = self.tok.match(src, i)
            if not m:
                raise UlfError(f"unexpected character {src[i]!r}", line, "syntax")
            kind = next(k for k in ("ws", "nl", "com", "num", "istr", "id", "str", "sq", "tpl", "op") if m.group(k) is not None)
            text = m.group()
            if kind == "nl" or (kind == "com" and "\n" in text):
                nl = True
            elif kind not in ("ws", "com"):
                for t in self.defines.get(text, [(kind, text)]) if kind == "id" else [(kind, text)]:
                    out.append((t[0], t[1], line, nl))
                nl = False
            line += text.count("\n")
            i = m.end()
        out.append(("eof", "end of file", line, True))
        return out

    given, modules = {}, ()  # constants, and other files that are used by name
    recs, foreign = {}, {}  # this file's own types: {name: core name}, and those of other languages: {name: language}
    refs = frozenset()  # C: parameters like 'Point *p' that are used as p->x
    outs = ()  # C#: 'out' variables of TryGetValue that still have to get their value
    errs = {}  # this file's own kinds of errors: {name: core name}
    caught = ()  # inner names of the errors that the handlers around this place have
    late = False  # inside an async function, or in the main code
    member_of = None  # C#: the type whose function is being read, as (core name, its fields, its functions)

    # ---- types that the programmer makes. definition() reads one that starts here, and returns (name, Struct, functions).

    def at_definition(self): return None

    def type_names(self, src, first):
        """[(name, line)] of all types in this section, without looking inside them."""
        self.begin(src, first)
        out, depth = [], 0
        while self.kind() != "eof":
            got = depth == 0 and self.at_definition()
            if got:
                out.append((got, self.line()))
                if self.alias_end():
                    self.i = self.alias_end()
                    continue
                while not self.at("{") and not self.at(";") and self.kind() != "eof":
                    self.i += 1
            depth += {"{": 1, "}": -1}.get(self.text(), 0) if self.kind() == "op" else 0
            self.i += 1
        return out

    def structs(self, src, first):
        self.begin(src, first)
        out, depth = {}, 0
        self.made = out
        while self.kind() != "eof":
            if depth == 0 and self.at_definition():
                if self.alias_end():
                    self.i = self.alias_end()
                    continue
                name, s, _ = self.definition(True)
                out[name] = s
                continue
            depth += {"{": 1, "}": -1}.get(self.text(), 0) if self.kind() == "op" else 0
            self.i += 1
        return out

    # A second name for a type: type Month = int, typedef int Month; or using Month = int;

    def alias_end(self):
        """When such a line starts here: the position behind it. Otherwise 0."""
        return 0

    def alias_type(self): return self.type()

    def aliases(self, src, first):
        """[(name, line, what works out its type)]"""
        self.begin(src, first)
        out, depth, tokens = [], 0, self.t
        while self.kind() != "eof":
            if depth == 0 and self.at_definition() and self.alias_end():
                def read(start=self.i, end=self.alias_end()):
                    self.t, self.i = [*tokens[start:end], ("eof", "end of the type", tokens[start][2], True)], 0
                    ty = self.alias_type()
                    self.eat(";")
                    if self.kind() != "eof":
                        self.no("this second name for a type")
                    return ty
                out.append((self.at_definition(), self.line(), read))
                self.i = self.alias_end()
                continue
            depth += {"{": 1, "}": -1}.get(self.text(), 0) if self.kind() == "op" else 0
            self.i += 1
        return out

    def always(self, name, line, names):
        """The 'always' rules directly above this type."""
        saved, self.scopes = self.scopes, [{n: (n, True) for n in names}]
        rules = self.contracts.always(line, names) and self.rules(line, "always")
        self.scopes = saved
        return rules

    def skip_braces(self):
        self.need("{")
        depth = 1
        while depth:
            depth += {"{": 1, "}": -1}.get(self.next()[1], 0)

    def known(self, name, ln):
        """The core type of one of the programmer's own types, or None."""
        if name in self.errs or name not in self.recs and name in KINDS.get(self.lang, ()):
            self.no("an error as a value (errors can only be thrown and caught)", ln)
        if name in self.foreign and name not in self.recs:
            self.no(f"using the {self.foreign[name]} type '{name}' in another language (pass its fields instead)", ln)
        return named(self.recs[name], ln) if name in self.recs else None

    def close_type(self):
        """The > after a type. In 'Map<string, List<int>>' two of them look like one >>."""
        if self.at(">>") or self.at(">>>"):
            self.t[self.i] = ("op", self.text()[1:]) + self.t[self.i][2:]
        else:
            self.need(">")

    def dict_type(self, ln):
        self.need("<")
        k = self.type()
        self.need(",")
        v = self.type()
        self.close_type()
        if k not in KEYS or v == "void":
            self.no("keys of a type with 'always' rules (use the plain type for the keys)" if is_fit(k) else "a dictionary with these keys (use whole numbers or text)", ln)
        return f"dict[{k},{v}]"

    view = state = None  # in a function that draws: the inner names of the View and of the state
    ui = {}  # names that come from ulf_ui: {name: its full name}

    def begin(self, src, first):
        self.view = self.state = None
        self.recs_async = set(re.findall(r"\basync\s+Task(?:\s*<.*?>)?\s+(\w+)\s*\(", src)) if self.lang == "csharp" else ()
        self.contracts, self.start, self.defines = Contracts(src, "//", first), first, {}
        self.asserts = re.search(r"(?m)^\s*#\s*include\s*<assert\.h>" if self.lang == "c" else r"(?m)^\s*using\s+System\.Diagnostics\s*;", src)
        self.t, self.i, self.uid, self.scopes = self.lex(self.prepare(src), first), 0, 0, [{}]

    def scan(self, src, first):
        """Constants of this section: 'const NAME = plain value' outside every { }."""
        self.begin(src, first)
        values, depth = {}, 0
        self.given = values
        while self.kind() != "eof":
            got = depth == 0 and self.at("const") and self.constant_here()
            if got:
                values[got[0]] = got[1]
                continue
            depth += {"{": 1, "}": -1}.get(self.text(), 0) if self.kind() == "op" else 0
            self.i += 1
        for name in self.defines:  # C: '#define NAME value' can be used by files that include this one
            self.t, self.i = self.lex(name, first), 0
            try:
                v = literal(self.expr())
            except UlfError:
                continue
            if v and self.kind() == "eof":
                values[name] = v
        self.given = {}
        return values

    def constant_here(self):
        """(name, value) when a constant starts here; the position moves behind it. Otherwise None, and nothing moves."""
        start = self.i
        try:
            self.i += 1
            ty = None if self.lang == "js" else self.type()
            name = self.name()
            if self.lang == "js" and self.eat(":"):
                ty = self.type()
            self.const_type, ty = ty, ty and plain(ty)
            v = literal(self.expr()) if self.eat("=") else None
            if v and v.k != "null" and (self.at(";") or self.at("}") or self.kind() == "eof" or self.lang == "js" and self.t[self.i][3]):
                if ty in ("f64", "f32") and v.k in ("int", "float"):
                    v = N("float", v.line, v=float(v.v), ty=ty)
                elif v.k == "int" and ty in INTS and INTS[ty][0] <= v.v <= INTS[ty][1]:
                    v = N("int", v.line, v=v.v, ty=ty)
                elif ty and not (ty == "bool" and v.k == "bool" or ty == "str" and v.k == "str" or ty == getattr(v, "ty", "")):
                    v = None
                if v:
                    return name, v
        except UlfError:
            pass
        self.i = start
        return None

    def constant(self, name, ln):
        x = self.given[name]
        return N(x.k, ln, **{k: v for k, v in x.__dict__.items() if k in ("v", "ty")})

    def parse(self, src, first=1):
        self.begin(src, first)
        funcs, top, self.late = [], [], True
        while self.kind() != "eof":
            if self.at_definition() and self.alias_end():
                name = self.at_definition()
                if self.recs[name] in RULED:
                    RULED[self.recs[name]].rules = self.always(name, self.line(), ("value",))
                self.i = self.alias_end()
            elif self.at_definition():
                name = self.at_definition()
                own_rules(self.recs[name], self.made[name], self.always(name, self.line(), rule_names([f for f, _, _ in self.made[name].fields])))
                funcs += self.definition(False)[2]
            elif self.is_func():
                f = self.func()
                if f:
                    funcs.append(f)
            else:
                top += self.top_stmt()
        self.contracts.finish()
        return funcs, give(top, {"js": JS_ARGS, "csharp": CS_ARGS}[self.lang]) if top else top

    def prepare(self, src): return src
    def top_stmt(self): return self.stmt()

    # ---- tokens
    def kind(self, k=0): return self.t[min(self.i + k, len(self.t) - 1)][0]
    def text(self, k=0): return self.t[min(self.i + k, len(self.t) - 1)][1]
    def line(self): return self.t[self.i][2]
    def at(self, s, k=0): return self.kind(k) in ("op", "id") and self.text(k) == s

    def next(self):
        tok = self.t[self.i]
        if tok[0] == "eof":
            raise UlfError("the code ends too early", tok[2], "syntax")
        self.i += 1
        return tok

    def eat(self, s):
        if self.at(s):
            self.i += 1
            return True
        return False

    def need(self, s):
        if not self.eat(s):
            raise UlfError(f"expected '{s}' but found '{self.text()}'", self.line(), "syntax")

    def name(self):
        if self.kind() != "id":
            raise UlfError(f"expected a name but found '{self.text()}'", self.line(), "syntax")
        return check_name(self.text(), self.next()[2])

    def end(self):
        self.need(";")

    def no(self, what, line=None):
        raise UlfError(f"not supported yet: {what}", line or self.line(), "unsupported")

    # ---- windows, see uilib.py
    def ui_name(self, k=0):
        """The full name if something of ulf_ui stands here, like ui.run, and how many tokens it has."""
        if self.kind(k) != "id" or self.text(k) not in self.ui or any(self.text(k) in s for s in self.scopes):
            return "", 0
        full = self.ui[self.text(k)]
        return (f"{full}.{self.text(k + 2)}", 3) if self.at(".", k + 1) else (full, 1)

    def param_view(self, ps, name, line):
        """The View of a function that draws. It is not a value of the program."""
        if len(ps) != 1 or ps[0][0] == "this" or self.view:
            raise UlfError("a View can only be the second parameter of a function that draws, behind the state", line, "type")
        self.view, self.state = self.declare(name, True, line), ps[0][0]

    def function_name(self):
        ln = self.line()
        if self.at("=>", 1) or self.at("=", 1) and self.at(">", 2) or self.at("("):
            uilib.no("a function without a name as a handler (write a function, and give its name)", ln)
        name = self.name()
        if name in self.modules and self.eat("."):
            name += "." + self.name()
        if not self.at(",") and not self.at(")"):
            uilib.no("this handler (give the name of a function, like setPrice, without brackets)", ln)
        return name

    def values(self, count):
        """The next values of a call, up to its closing bracket."""
        out = []
        while len(out) < count and not self.at(")"):
            out.append(self.expr())
            if not self.eat(","):
                break
        return out

    def ui_stmt(self, ln):
        """v.label(...), v.row(() => { ... }) or ui.run(...), or None."""
        if self.view and self.kind() == "id" and self.at(".", 1) and any(self.text() in s for s in self.scopes) and self.lookup(self.text(), ln) == self.view:
            self.i += 2
            word = uilib.widget_named(self.lang, self.name(), ln)
            if word in uilib.BOXES:
                return self.box(word, ln)
            self.need("(")
            args = self.values(uilib.WIDGETS[word][1])
            handler = self.function_name() if word != "label" and not self.at(")") else None
            extra = self.values(99) if word == "label" or self.eat(",") else []
            self.need(")")
            return uilib.widget(ln, self.lang, self.state, word, args, handler, extra)
        full, size = self.ui_name()
        if full == uilib.RUN:
            self.i += size
            self.need("(")
            args = self.values(4)
            draw = None if self.at(")") else self.function_name()
            self.need(")")
            self.uid += 1
            return uilib.run(ln, args, draw, f"window__u{self.uid}")
        if full:
            uilib.no("this part of ulf_ui (it has run and View)", ln)
        return None

    # ---- names. Every declaration gets its own unique name, so block scoping survives translation.
    def declare(self, name, const, line):
        if name in self.scopes[-1]:
            raise UlfError(f"'{name}' is already declared here", line, "name")
        self.uid += 1
        self.scopes[-1][name] = (f"{name}__u{self.uid}", const)
        return self.scopes[-1][name][0]

    def lookup(self, name, line, write=False):
        for s in reversed(self.scopes):
            if name in s:
                if write and s[name][1]:
                    raise UlfError(f"'{name}' is const and cannot be changed", line, "name")
                return s[name][0]
        raise UlfError(f"'{name}' is not defined here (functions cannot use outside variables yet)", line, "name")

    # ---- contracts, read at the place where the right names are in scope
    def rules(self, line, *kinds):
        out = []
        for kind, text, ln in self.contracts.take(line, kinds):
            saved = self.t, self.i
            self.t, self.i = self.lex(text, ln), 0
            if kind == "ensures":
                self.scopes.append({"result": ("result", True)})
            out.append((kind, self.expr(), ln))
            if kind == "ensures":
                self.scopes.pop()
            if self.kind() != "eof":
                raise UlfError(f"'{kind}' needs one true/false expression", ln, "contract")
            self.t, self.i = saved
        return out

    def finish_func(self, name, ps, ret, ln):
        rules, touches = self.rules(ln, "requires", "ensures"), self.contracts.touches(ln)
        self.need("{")
        body = self.stmts()
        if self.lang == "js":
            no_rule(rules, JS_ARGS)
            body = give(body, JS_ARGS)
        made = Func(name, ps, ret, body, self.lang, ln,
                    [r for r in rules if r[0] == "requires"], [r for r in rules if r[0] == "ensures"])
        made.touches = touches
        return made

    # ---- statements
    def stmts(self):
        out = []
        while not self.at("}"):
            if self.kind() == "eof":
                raise UlfError("missing '}'", self.line(), "syntax")
            out += self.stmt()
        self.need("}")
        return out

    def body(self):
        self.scopes.append({})
        r = self.stmts() if self.eat("{") else self.stmt()
        self.scopes.pop()
        return r

    def stmt(self):
        ln = self.line()
        if self.eat(";"):
            return []
        if self.at("{"):
            return self.body()
        if self.is_decl():
            r = self.decl()
            self.end()
            return r
        if self.eat("if"):
            if self.lang == "c" and self.at("(") and self.at("(", 1) and self.kind(2) == "id" and self.at("=", 3):  # if ((f = fopen(...)) == NULL)
                self.i += 2
                var = self.t[self.i]
                name = self.lookup(self.name(), ln, True)
                self.need("=")
                before = [N("assign", ln, name=name, value=self.expr(), ty=None)]
                self.need(")")
                self.i -= 1
                self.t[self.i] = var
                c = self.expr()
                self.need(")")
                return before + [N("if", ln, c=c, t=self.body(), f=self.body() if self.eat("else") else [])]
            c, saved = self.paren(), self.outs
            first = c
            while first.k in ("logic", "not", "truth"):
                first = first.a
            before, self.outs = (list(saved), ()) if len(saved) == 1 and first.k == "tryget" else ([], saved)
            t = self.body()
            return before + [N("if", ln, c=c, t=t, f=self.body() if self.eat("else") else [])]
        if self.eat("while"):
            if self.at("(") and self.at("(", 1) and self.kind(2) == "id" and self.at("=", 3):  # while ((c = getchar()) != EOF)
                rules = self.rules(ln, "invariant")
                self.i += 2
                var = self.t[self.i]
                name = self.lookup(self.name(), ln, True)
                self.need("=")
                value = self.expr()
                self.need(")")
                self.i -= 1
                self.t[self.i] = var  # the rest of the condition now starts with the variable itself
                c = self.expr()
                self.need(")")
                out = N("if", ln, c=N("not", ln, a=N("truth", ln, a=c)), t=[N("break", ln)], f=[])
                return [N("while", ln, c=N("bool", ln, v=True), body=[N("assign", ln, name=name, value=value, ty=None), out] + self.body(), update=[], rules=rules)]
            c = self.paren()
            rules = self.rules(ln, "invariant")
            return [N("while", ln, c=c, body=self.body(), update=[], rules=rules)]
        if self.eat("do"):
            rules = self.rules(ln, "invariant")
            body = self.body()
            self.need("while")
            out = N("if", self.line(), c=N("not", self.line(), a=N("truth", self.line(), a=self.paren())), t=[N("break", ln)], f=[])
            self.end()
            return [N("while", ln, c=N("bool", ln, v=True), body=body, update=[out], rules=rules)]
        if self.eat("for"):
            return self.for_(ln)
        if self.eat("return"):
            v = None if self.at(";") or self.at("}") or (self.lang == "js" and self.t[self.i][3]) else self.expr()
            self.end()
            return [N("return", ln, value=v)]
        for w in ("break", "continue"):
            if self.eat(w):
                self.end()
                return [N(w, ln)]
        if self.lang != "c" and self.eat("try"):
            return self.try_(ln)
        if self.lang != "c" and self.eat("throw"):
            r = self.throw(ln)
            self.end()
            return [r]
        if self.kind() == "id" and self.text() in ("var", "class", "struct", "union", "enum", "typedef", "switch", "try", "throw",
                                                   "async", "import", "export", "function", "goto", "unsafe", "interface", "record"):
            self.no(f"'{self.text()}' here")
        r = self.simple()
        self.end()
        return r

    # ---- errors

    def error(self, ln):
        """The kind that is named here: a built-in error, or rec:NAME for one of the program's own."""
        n = self.name()
        if n in self.modules and self.eat("."):
            n += "." + self.name()
        if n in self.errs:
            return "rec:" + self.errs[n]
        if self.lang == "js" and n == "TimeoutError":
            self.no('the name TimeoutError here (JavaScript has no such class; compare the name: e.name === "TimeoutError")', ln)
        if n in STOPS:
            self.no(f"{n}: ulf stops the program there, and no catch can prevent that ({STOPS[n]}). This", ln)
        if n in self.recs or n not in KINDS[self.lang]:
            self.no(f"the error '{n}' (use {'Error' if self.lang == 'js' else 'Exception, IOException'} and so on, or a class of your own that extends one)", ln)
        return n

    def block(self):
        if not self.at("{"):
            self.need("{")
        return self.body()

    def try_(self, ln):
        body, handlers, final = self.block(), [], []
        while self.at("catch"):
            line, kinds, name, saved = self.next()[2], None, None, self.caught
            self.scopes.append({})
            if self.eat("("):
                if self.lang == "js":
                    name = self.declare(self.name(), False, line)
                    if self.eat(":") and self.name() not in ("unknown", "any"):
                        self.no("this type behind the caught error (use unknown, or leave it out)", line)
                else:
                    if self.lang == "java":
                        self.eat("final")
                    kinds = [self.error(line)]
                    while self.lang == "java" and self.eat("|"):
                        kinds.append(self.error(line))
                    name = None if self.at(")") else self.declare(self.name(), False, line)
                self.need(")")
                self.caught += (name,) if name else ()
            if self.at("when"):
                self.no("catch ... when", line)
            handlers.append(N("handler", line, kinds=kinds, name=name, body=self.block()))
            self.caught = saved
            self.scopes.pop()
            if self.lang == "js":
                break
        user = self.eat("finally")
        if user:
            final = self.block()
            if any(n.k in ("return", "break", "continue") for n in walk(final)):
                self.no("return, break or continue inside finally", ln)
        if not handlers and not user:
            raise UlfError("a try needs a catch or a finally", ln, "syntax")
        return [N("try", ln, body=body, handlers=handlers, other=[], final=final, user=bool(final))]

    def throw(self, ln):
        if self.at(";") and self.lang == "csharp":
            return N("raise", ln, again=True, name=None, what=None, value=None)
        if self.kind() == "id" and self.text(1) != "(" and not self.at("new"):
            e = self.expr()
            if e.k == "var" and e.name in self.caught:
                return N("raise", ln, again=True, name=e.name, what=None, value=None)
            self.no("throwing this (write: throw new Error(\"message\"))" if self.lang == "js" else "throwing this (write: throw new Exception(\"message\"))", ln)
        if not self.eat("new") and self.lang in ("csharp", "java") or self.kind() != "id":
            self.no("throwing something that is not an error", ln)
        kind = self.error(ln)
        a = self.args() if self.at("(") else []
        if kind in MADE_ELSEWHERE:
            self.no(f"throwing {kind} yourself", ln)
        if len(a) == 2 and not kind.startswith("rec:"):  # the error that caused this one: nothing in ulf can ask for it
            cause = a[1] if self.lang in ("csharp", "java") else dict(a[1].kw).get("cause") if a[1].k == "make" and len(a[1].kw) == 1 else None
            if cause is not None and cause.k == "var" and cause.name in self.caught:
                a.pop()
        if len(a) > 1 or not a and self.lang in ("csharp", "java"):
            self.no("an error without a message, or with several values (write one text)", ln)
        return N("raise", ln, again=False, name=None, what=kind, value=(N("text_only", ln, a=a[0]) if self.lang in ("csharp", "java") else N("tostr", ln, a=a[0])) if a else None)

    def paren(self):
        self.need("(")
        c = self.expr()
        self.need(")")
        return c

    def for_(self, ln):
        self.need("(")
        self.scopes.append({})
        r = self.for_each(ln)
        if r is None:
            init = [] if self.at(";") else self.decl() if self.is_decl() else self.simple()
            self.need(";")
            c = N("bool", ln, v=True) if self.at(";") else self.expr()
            self.need(";")
            up = []
            while not self.at(")"):
                up += self.simple()
                if not self.eat(","):
                    break
            self.need(")")
            rules = self.rules(ln, "invariant")
            r = init + [N("while", ln, c=c, body=self.body(), update=up, rules=rules)]
        self.scopes.pop()
        return r

    def for_each(self, ln): return None

    def simple(self):
        """Assignment, ++/--, printing, list growth or a call."""
        ln, start = self.line(), self.i
        special = (self.lang != "c" and self.ui_stmt(ln)) or self.special_stmt(ln)
        if special is not None:
            return special
        pre = self.next()[1] if self.at("++") or self.at("--") else ""
        e = self.expr()
        op = pre or (self.text() if self.kind() == "op" and self.text() in ASSIGN else "")
        if op:
            if not pre:
                self.next()
            if op != "=" and e.k in ("idx", "field") and any(t[1] == "(" and self.t[start + k - 1][1] != "get" for k, t in enumerate(self.t[start:self.i])):
                self.no("a call or brackets inside the place of an update", ln)
            if op in ("++", "--"):
                v = N("bin", ln, op=op[0], a=e, b=N("one", ln))
            else:
                v = self.expr()
                if op != "=":
                    v = N("bin", ln, op=op[:-1], a=e, b=v)
            if op != "=" and self.lang in ("c", "csharp", "java"):
                v = N("cast", ln, a=v, ty="target")
            if e.k == "var":
                self.lookup(re.sub(r"__u\d+$", "", e.name), ln, True)
                return [N("assign", ln, name=e.name, value=v, ty=None)]
            if e.k == "idx" and e.name:
                return [N("setidx", ln, name=e.name, idx=e.i, value=v)]
            if e.k in ("idx", "field"):
                return [N("set", ln, target=e, value=v)]
            raise UlfError("cannot assign to this", ln, "syntax")
        if e.k == "push":
            return [N("append", ln, name=e.name, obj=e.obj, value=e.value)]
        if e.k == "together":
            return self.alone(e, ln)
        if e.k not in ("call", "method", "input", "pcall", "pnew", "pwait"):
            raise UlfError("this line does nothing", ln, "syntax")
        return [N("expr", ln, e=e)]

    def special_stmt(self, ln): return None

    def assert_(self, ln, c, text=None, lazy=False):
        """text: what to say when it fails. Unless it is lazy, the real language works it out every time, so it must not do anything."""
        if text and not lazy and any(n.k in ("call", "method", "input", "pcall", "pnew", "pwait") for n in walk(text)):
            self.no("a call in the text of an assert (put its result in a variable first)", ln)
        return must(ln, c, text)

    # ---- expressions
    def args(self, close=")"):
        self.need("(" if close == ")" else "{" if close == "}" else "[")
        a = []
        while not self.at(close):
            a.append(self.expr())
            if not self.eat(","):
                break
        self.need(close)
        return a

    def expr(self):
        c = self.binary(1)
        if self.at("?"):
            ln = self.next()[2]
            t = self.expr()
            self.need(":")
            return N("cond", ln, c=c, t=t, f=self.expr())
        return c

    def binary(self, low):
        a = self.unary()
        while self.kind() == "op" and PREC.get(self.text(), 0) >= low or low <= 7 and self.at({"js": "instanceof", "java": "instanceof", "csharp": "is"}.get(self.lang, "\0")):
            if self.kind() == "id":  # e instanceof RangeError, e is IOException, x is null, x is not null
                ln = self.next()[2]
                no = self.lang == "csharp" and self.eat("not")
                if self.lang == "csharp" and self.eat("null"):
                    a = N("cmp", ln, op="!=" if no else "==", a=a, b=N("null", ln))
                    continue
                if a.k != "var" or a.name not in self.caught:
                    self.no("this (it works for caught errors" + (" and null)" if self.lang == "csharp" else ")"), ln)
                a = N("isa", ln, a=a, kinds=[self.error(ln)])
                a = N("not", ln, a=a) if no else a
                continue
            _, op, ln, _ = self.next()
            if len(op) == 3 and self.lang != "js" and (self.lang, op) != ("java", ">>>"):
                self.no(op, ln)
            b = self.binary(PREC[op] + 1)
            if op == "??" or op == "||" and self.lang == "js" and a.k == "method" and a.name == "get":
                a = N("orelse", ln, a=a, b=b, falsy=op == "||")
                continue
            if op in ("&&", "||"):
                a = N("logic", ln, op=op, a=a, b=b)
            elif PREC[op] in (6, 7):
                a = N("cmp", ln, op=op[:2], a=a, b=b, strict=len(op) == 3)
            else:
                a = N("bin", ln, op=op, a=a, b=b)
        return a

    def wait(self, ln):
        """What follows 'await': a request, the text of an answer, a pause, or a call of an async function."""
        if not self.late:
            raise UlfError("'await' works only inside an async function", ln, "syntax")
        if self.at("Promise") and self.at(".", 1) or self.at("Task") and (self.at("WhenAll", 2) or self.at("WhenAny", 2)):
            return self.together(ln)
        e = self.unary()
        if e.k == "call" or e.k == "method" and e.name in self.recs_async:
            e.awaited = True
            return e
        if e.k == "input" and getattr(e, "wait", False):
            e.wait = False
            return e
        got = self.answer(e, ln) if e.k == "method" else None
        if got is None and self.packs:
            return N("pwait", ln, a=e)
        if got is None:
            self.no("'await' here (it works for requests, their answers, and calls of async functions)", ln)
        return got

    recs_async = ()

    def answer(self, e, ln): return None

    def unary(self):
        ln = self.line()
        if self.lang != "c" and self.at("await") and (self.kind(1) == "id" or self.at("(", 1)):
            self.next()
            return self.wait(ln)
        if self.eat("-"):
            a = self.unary()
            return N(a.k, ln, v=-a.v, ty=a.ty) if a.k == "int" and a.v > 0 and self.lang in ("js", "python") else N("neg", ln, a=a)
        if self.eat("+"):
            return self.unary()
        if self.eat("!"):
            return N("not", ln, a=N("truth", ln, a=self.unary()))
        if self.lang == "c" and self.eat("&"):
            return N("addr", ln, a=self.postfix())
        if self.lang == "c" and self.eat("*"):
            e = self.unary()
            return e if e.k == "var" and e.name in self.refs else N("idx", ln, name=e.name if e.k == "var" else None, obj=e, i=N("int", ln, v=0, ty="i32"))
        if self.eat("~"):
            return N("inv", ln, a=self.unary())
        if self.at("++") or self.at("--"):
            self.no("++ or -- inside an expression (put it on its own line)")
        if self.at("(") and self.types and self.is_type(1) and not (self.lang in ("csharp", "java") and self.at(".", 2)):
            self.next()
            ty = self.type()
            self.need(")")
            if self.lang == "c" and self.at("{"):  # (Point){1, 2}
                return self.braces(ty)
            return N("cast", ln, a=self.unary(), ty=ty)
        return self.postfix()

    def postfix(self):
        e = self.first()
        while True:
            ln = self.line()
            if self.at("[") and not (self.lang == "js" and self.t[self.i][3] and e.k == "push"):
                self.next()
                i = self.expr()
                self.need("]")
                e = N("idx", ln, name=e.name if e.k == "var" else None, obj=e, i=i)
            elif self.lang == "c" and (self.at("->") or self.at(".")):
                if self.next()[1] == "->" and not (e.k == "var" and e.name in self.refs):  # p->x is the same as p[0].x
                    e = N("idx", ln, name=e.name if e.k == "var" else None, obj=e, i=N("int", ln, v=0, ty="i32"))
                e = N("field", ln, obj=e, f=self.name())
            elif self.lang == "csharp" and self.at("with") and self.at("{", 1):  # point with { X = 3 }
                self.next()
                made = self.create(None, ln)
                e = N("with", ln, obj=e, kw=made.kw)
            elif self.lang in ("js", "csharp") and self.at("?") and self.at(".", 1):  # a?.b
                self.i += 2
                e = N("chain", ln, obj=e, then=self.member(e, self.name(), ln))
            elif self.lang == "js" and self.at("!") and not self.t[self.i][3]:  # "I know this is not null": ulf checks it
                self.next()
                e = e if e.k == "method" and e.name == "get" else N("must", ln, a=e)
            elif self.lang == "js" and self.packs and self.at("(") and e.k in ("pack", "pcall", "method", "idx", "field"):
                e = N("pcall", ln, f=e, args=self.args())
            elif self.lang != "c" and self.eat("."):
                e = self.member(e, self.name(), ln)
            elif self.lang == "csharp" and self.at("!") and self.kind(1) == "op" and self.text(1) in (";", ")", ".", ",", "]"):
                self.next()  # "I know this is not null": ulf checks it
                e = N("must", ln, a=e)
            else:
                return e

    def first(self):
        kind, text, ln, _ = self.next()
        if kind == "num":
            return self.number(text, ln)
        if kind in ("str", "sq", "tpl", "istr"):
            return self.string(kind, text, ln)
        if text == "(":
            e = self.expr()
            if self.lang == "js" and e.k == "var" and e.name in self.caught and self.eat("as"):  # (e as Error).message
                self.error(ln)
            self.need(")")
            if self.lang == "js" and (e.k == "input" and e.fn == "json" or e.k == "together") and e.ty is None and self.eat("as"):  # (await r.json()) as User
                e.ty = self.type()
            return e
        if text in ("true", "false"):
            return N("bool", ln, v=text == "true")
        r = self.primary(kind, text, ln)
        if r is not None:
            return r
        if kind != "id":
            raise UlfError(f"unexpected '{text}'", ln, "syntax")
        if self.lang == "js" and (self.at("=>") or self.at("=") and self.at(">", 1)):
            self.no("a function as a value (x => ...)", ln)
        if text in self.modules and self.eat("."):
            text += "." + self.name()
            if not self.at("(") and text not in self.given:
                raise UlfError(f"there is no constant '{text.split('.')[1]}' in {text.split('.')[0]}", ln, "import")
        if self.member_of and not any(text in s for s in self.scopes):
            this = N("var", ln, name="this")
            if text in self.member_of[1]:
                return N("field", ln, obj=this, f=text)
            if text in self.member_of[2] and self.at("("):
                return N("method", ln, obj=this, name=text, args=self.args())
        if self.at("("):
            return N("call", ln, name=text, args=self.args())
        if text in self.given and not any(text in s for s in self.scopes):
            return self.constant(text, ln)
        return N("var", ln, name=self.lookup(text, ln))

    def member(self, e, f, ln):
        """e.f or e.f(...)"""
        if self.mapping and f == {"js": "map", "csharp": "Select"}[self.lang] and self.at("("):
            return self.mapped(e, ln)
        if not self.at("("):
            return N("field", ln, obj=e, f=f)
        a = self.args()
        if len(a) == 1 and f == {"js": "push", "csharp": "Add"}[self.lang]:
            return N("push", ln, name=e.name if e.k == "var" else None, obj=e, value=a[0])
        return N("method", ln, obj=e, name=f, args=a)
    def primary(self, kind, text, ln): return None

    def interpolate(self, s, ln, hole):
        """Text with {expressions} inside it."""
        parts, i = [], 0
        for m in re.finditer(hole, s):
            parts.append(N("str", ln, v=self.plain(s[i:m.start()], ln)))
            saved = self.t, self.i
            self.t, self.i = self.lex(m.group(1), ln), 0
            parts.append(N("tostr", ln, a=self.expr()))
            if self.kind() != "eof":
                self.no("format options inside text", ln)
            self.t, self.i = saved
            i = m.end()
        parts.append(N("str", ln, v=self.plain(s[i:], ln)))
        return N("join", ln, parts=parts)

    def plain(self, s, ln): return unescape(s, ln, self.lang)

    def is_type(self, k=0): return self.kind(k) == "id" and (self.text(k) in self.types or self.text(k) in self.recs or self.text(k) in self.foreign)
    def is_decl(self): return self.at("const") or self.is_type()


class JsFront(CLike):
    lang = "js"
    names = {"int": "i64", "float": "f64", "number": "f64", "bool": "bool", "boolean": "bool",
             "string": "str", "str": "str", "bigint": "big", "void": "void"}

    def is_func(self):
        if self.at("export") and (self.at("function", 1) or self.at("const", 1)):
            self.next()  # every function can be used by other files anyway
        if self.at("export") and self.at("async", 1):
            self.next()
        return self.at("function") or self.at("async") and self.at("function", 1)

    def answer(self, e, ln):
        """await r.text(), await r.json()"""
        if e.name not in ("text", "json") or e.args:
            return None
        text = net(ln, "read", [e.obj], how=int(e.name == "json"))
        if e.name == "text":
            return text
        return N("input", ln, fn="json", args=[text], ty=self.type() if self.eat("as") else None, strict=False, floats=False)

    def pause(self, ln):
        """new Promise(resolve => setTimeout(resolve, 500))"""
        self.i -= 1
        words = [self.text(k) for k in range(14)]
        k = 3
        if words[k] == "(":
            k += 1
        name = words[k]
        k += 2 if words[k + 1] == ")" else 1
        if words[1:3] != ["Promise", "("] or not (words[k:k + 2] == ["=", ">"] and words[k + 2:k + 6] == ["setTimeout", "(", name, ","] or words[k:k + 5] == ["=>", "setTimeout", "(", name, ","]):
            self.no("this Promise (to wait, write: await new Promise(resolve => setTimeout(resolve, 500)))", ln)
        self.i += k + (6 if words[k] == "=" else 5)
        ms = self.expr()
        self.need(")")
        self.need(")")
        return net(ln, "nap", [N("cast", ln, a=ms, ty="f64")], wait=True)

    def web(self, text, ln):
        """fetch, process.env, encodeURIComponent, AbortSignal.timeout; None if this is something else."""
        if text == "fetch" and self.at("("):
            a = self.args()
            if not 1 <= len(a) <= 2 or len(a) == 2 and (a[1].k != "make" or a[1].ty):
                self.no("this fetch (write its options right here: fetch(url, { method: \"POST\", headers: { ... }, body: ... }))", ln)
            if len(a) == 2 and len(dict(a[1].kw)) < len(a[1].kw):
                self.no("an option that is there twice", ln)
            return net(ln, "fetch", a[:1], kw=a[1].kw if len(a) == 2 else [], wait=True)
        if text == "AbortSignal" and self.eat("."):
            self.need("timeout")
            a = self.args()
            return N("signal", ln, a=a[0]) if len(a) == 1 else self.no("this timeout", ln)
        if text == "encodeURIComponent" and self.at("("):
            a = self.args()
            return net(ln, "quote", [N("tostr", ln, a=a[0]), N("int", ln, v=3, ty="i64")]) if len(a) == 1 else self.no("this encodeURIComponent", ln)
        if text == "process" and self.at(".") and self.at("argv", 1):
            alone = self.text(-2) in ("=", "(", ",", "[", ":", "return")  # in "a" + process.argv[2] ?? "b" the + comes first
            self.i += 2
            if alone and self.at("[") and self.kind(1) == "num" and self.text(1).isdigit() and self.at("]", 2) and (self.at("??", 3) or self.at("||", 3)) and \
                    self.kind(4) in ("str", "sq") and (self.text(5) in (";", ")", ",", "]", "}", ":") or self.kind(5) == "eof" or self.t[self.i + 5][3]):  # process.argv[2] ?? "none"
                n, op, word = self.number(self.text(1), ln), self.text(3), self.string(self.kind(4), self.text(4), ln)
                self.i += 5
                one = N("idx", ln, name=JS_ARGS, obj=var(JS_ARGS, ln), i=n)
                there = N("cmp", ln, op="<", a=n, b=N("len", ln, a=var(JS_ARGS, ln)))
                full = N("cmp", ln, op="!=", a=one, b=N("str", ln, v=""), strict=True)
                return N("cond", ln, c=there if op == "??" else N("logic", ln, op="&&", a=there, b=full), t=one, f=word)
            if not (self.at(".") and self.at("slice", 1) and self.at("(", 2)):
                return var(JS_ARGS, ln)
            self.i += 2
            a = self.args()
            return cut(JS_ARGS, *(a + [None, None])[:2], ln) if len(a) < 3 else self.no("this slice", ln)
        if text == "process" and self.at(".") and self.at("env", 1):
            self.i += 2
            if self.eat("["):
                key = self.expr()
                self.need("]")
            else:
                self.need(".")
                key = N("str", ln, v=self.name())
            if self.at("=") or self.at("?") and self.at(".", 1):
                self.no("this use of process.env", ln)
            if self.at("??") and self.kind(1) in ("str", "sq") or self.at("||") and self.kind(1) in ("str", "sq") and self.text(1)[1:-1] == "":
                self.next()
                kind, word = self.next()[:2]
                return net(ln, "env", [key, self.string(kind, word, ln)], how="maybe")
            if self.at("!") and not self.t[self.i][3]:
                self.next()
                return net(ln, "env", [key], how="must")
            return net(ln, "env", [key], how="maybe")
        if text == "new" and self.at("Promise"):
            return self.pause(ln)
        if text == "Promise" and self.at("."):
            self.no("a Promise without 'await' in front of it", ln)
        return None

    def is_decl(self): return self.at("let") or self.at("const")

    def at_definition(self):
        k = 1 if self.at("export") else 0
        if self.at("class", k) and self.kind(k + 1) == "id":
            return self.text(k + 1)
        if self.at("interface", k) and self.kind(k + 1) == "id" or self.at("type", k) and self.kind(k + 1) == "id" and self.at("=", k + 2):
            return self.text(k + 1)

    def alias_end(self):
        k = 1 if self.at("export") else 0
        if not self.at("type", k) or self.at("{", k + 3):
            return 0
        j = self.i + k + 3
        while self.t[j][0] != "eof" and self.t[j][1] != ";" and not (self.t[j][3] and self.t[j][1] != "|" and self.t[j - 1][1] not in ("|", "=")):
            j += 1
        return j + (self.t[j][1] == ";")

    def alias_type(self):
        self.i += 4 if self.at("export") else 3
        self.eat("|")
        return self.type()

    def definition(self, read):
        """interface Point { x: int; y: int }, or type Point = { x: int, y: int }"""
        self.eat("export")
        if self.at("class"):
            return self.error_class()
        alias, ln = self.next()[1] == "type", self.line()
        name = self.name()
        if alias:
            self.need("=")
        if not self.at("{"):
            self.no("this type (write its fields: type Point = { x: int; y: int })", ln)
        if not read:
            self.skip_braces()
            self.eat(";")
            return name, None, []
        self.need("{")
        fields = []
        while not self.eat("}"):
            self.eat("readonly")
            f = key_name(self.quoted(ln)) if self.kind() in ("str", "sq") else self.name()
            if f == "__proto__":
                self.no("a field called __proto__ (it is not a field in JavaScript)")
            if self.at("("):
                self.no("a function in a type")
            gone = self.eat("?")
            self.need(":")
            ty = self.type()
            if gone and is_opt(ty) and ty[10] == "0":
                self.no("a field that can be missing and also null (choose one)", ln)
            fields.append((f, optional(ty, True) if gone and not is_opt(ty) else ty, None))
            if not (self.eat(";") or self.eat(",") or self.at("}") or self.t[self.i][3]):
                self.need(";")
        self.eat(";")
        return name, Struct(fields, "js", ln), []

    def quoted(self, ln):
        """The name of a field that is written as text: "user-name": string"""
        f = unescape(self.next()[1][1:-1], ln, self.lang)
        if f.isdigit():
            self.no("a number as a field name (JavaScript moves those to the front)", ln)
        return f

    def error_class(self):
        """class NotFound extends Error { constructor(message: string) { super(message); this.name = "NotFound" } }"""
        ln, name, label = self.next()[2], self.name(), None
        if not self.eat("extends"):
            self.no("a class (use an interface and functions; only errors can be classes: class NotFound extends Error {})", ln)
        up = self.recs.get(self.text()) and "rec:" + self.recs[self.next()[1]] or self.error(ln)
        self.need("{")
        if self.eat("constructor"):
            self.need("(")
            p = self.name()
            if self.eat(":"):
                self.type()
            words, form = [p], (")", "{", "super", "(", p, ")")
            for w in form:
                self.need(w)
            self.eat(";")
            if self.at("this") and self.at("name", 2):
                self.i += 3
                self.need("=")
                kind, text = self.next()[:2]
                if kind not in ("str", "sq"):
                    self.no("this name (write it as plain text)", ln)
                label = unescape(text[1:-1], ln, self.lang)
                self.eat(";")
            self.need("}")
        if not self.eat("}"):
            self.no("fields or functions in an error class (only a constructor that calls super(message) and sets this.name)")
        self.eat(";")
        s = Struct((), "js", ln)
        s.error, s.label = up, label
        return name, s, []

    def end(self):
        if self.eat(";") or self.at("}") or self.kind() == "eof" or self.t[self.i][3]:
            return
        raise UlfError(f"unexpected '{self.text()}'", self.line(), "syntax")

    def type(self):
        """string | null, and everything one_type() knows"""
        ln, ty, none = self.line(), None, None
        while True:
            if self.at("null") or self.at("undefined"):
                none = "both" if none else self.text()
                self.next()
            elif ty:
                self.no("a type with several choices (only one type and null or undefined, like string | null)", ln)
            else:
                ty = self.one_type()
            if not self.eat("|"):
                break
        if none == "both" or not ty or none and (is_opt(ty) or ty == "void"):
            self.no("this type (use one type and null, or one type and undefined)", ln)
        return optional(ty, none == "undefined") if none else ty

    def one_type(self):
        ln = self.line()
        if self.ui_name()[0] == uilib.VIEW:
            raise UlfError("a View can only be the second parameter of a function: function draw(state: State, v: View)", ln, "type")
        if self.eat("("):
            ty = self.type()
            self.need(")")
            while self.at("[") and self.at("]", 1):
                self.i += 2
                ty = f"list[{ty}]"
            return ty
        n = self.name()
        if n in self.modules and self.eat("."):
            n += "." + self.name()
        if n in self.packs:
            while self.eat("."):
                self.name()
            if self.at("<"):
                self.no("a type of a package with < > (leave the type out)", ln)
            if self.at("["):
                self.no("a list with values of a package inside", ln)
            return JS
        ty = self.names.get(n) or self.known(n, ln)
        if ty is None and n == "Response":
            use_types()
            ty = REPLY
        if ty is None and n == "Promise":
            self.no("a Promise as a value (await it right where the work starts; Promise<...> is only the result of an async function)", ln)
        if n == "Map":
            ty = self.dict_type(ln)
        elif n == "Array":
            self.need("<")
            ty = f"list[{self.type()}]"
            self.close_type()
        elif n == "Record":
            self.no("Record (use Map<string, ...>: objects also have keys of their own, like 'constructor')", ln)
        elif ty is None:
            raise UlfError(f"unknown type '{n}' (use int, float, number, bigint, bool, string, Map<string, int>, an interface, or a list like int[])", ln)
        while self.at("[") and self.at("]", 1):
            self.i += 2
            if ty == "void":
                self.no("a list of void", ln)
            ty = f"list[{ty}]"
        return ty

    def func(self):
        late, was = self.eat("async"), self.late
        ln = self.next()[2]
        self.late = late
        name = self.name()
        saved, self.scopes = self.scopes, [{}]
        self.need("(")
        ps = []
        while not self.at(")"):
            pl, p = self.line(), self.name()
            if not self.eat(":"):
                raise UlfError(f"parameter '{p}' needs a type, like {p}: int", pl)
            full, size = self.ui_name()
            if full == uilib.VIEW:
                self.i += size
                self.param_view(ps, p, pl)
            else:
                ps.append((self.declare(p, False, pl), self.type()))
            if not self.eat(","):
                break
        self.need(")")
        ret = "void"
        if self.eat(":"):
            if late:
                self.need("Promise")
                self.need("<")
            ret = self.type()
            if late:
                self.close_type()
        f = self.finish_func(name, ps, ret, ln)
        f.view, self.view, self.state = self.view, None, None
        self.scopes, self.late, f.waits = saved, was, late
        return f

    def decl(self):
        if self.at("[", 1):
            return self.apart()
        const, out = self.next()[1] == "const", []
        while True:
            ln, name = self.line(), self.name()
            ty = self.type() if self.eat(":") else None
            if self.eat("="):
                v = self.expr()
                out.append(N("assign", ln, name=self.declare(name, const, ln), value=v, ty=ty))
            elif ty and not const:
                out.append(N("declare", ln, name=self.declare(name, const, ln), ty=ty))
            else:
                raise UlfError(f"give '{name}' a starting value or a type", ln)
            if not self.eat(","):
                return out

    def for_each(self, ln):
        two = self.at("[", 1) and self.at("of", 6)
        if not self.at("of", 2) and not two:
            return None
        const, first = self.next()[1] == "const", None
        if two:  # const [key, value] of map
            self.next()
            first = self.name()
            self.need(",")
        name = self.name()
        if two:
            self.need("]")
        self.need("of")
        xs = self.expr()
        xs = xs.name if xs.k == "var" else xs
        self.need(")")
        first = first and self.declare(first, const, ln)
        u = self.declare(name, const, ln)
        rules = self.rules(ln, "invariant")
        return [N("each", ln, name=u, first=first, xs=xs, body=self.body(), rules=rules)]

    fs = readers = ()

    def stmt(self):
        """const fs = require("fs"), or import: only reading the input is known, so there is nothing to run."""
        words = " ".join(self.text(k) for k in range(40) if self.kind(k) != "eof")
        m = re.match(r"(?:const|let) (\w+) = require \( (['\"])(?:node:)?fs\2 \)(?! \.)|import (?:\* as )?(\w+) from (['\"])(?:node:)?fs\4"
                     r"|(?:const|let|import) \{ ([\w ,]+?) \} (?:= require \( |from )(['\"])(?:node:)?fs\6(?: \))?", words)
        if not m and self.at("import"):
            if self.at("type", 1) and self.at("{", 2):
                self.next()
            k = 1
            while self.kind(k) not in ("str", "sq", "eof"):
                k += 1
            if self.kind(k) != "eof" and self.text(k)[1] != ".":  # front.py has read it
                self.i += k + 1
                self.end()
                return []
            if not (self.at("{", 1) or self.at("*", 1)):
                self.no("this kind of import (write: import { name } from \"./file.ulf\")")
            while self.kind() not in ("str", "sq", "eof"):
                self.next()
            if not self.text().strip("\"'").startswith("."):
                self.no("outside packages (only other .ulf files can be imported, like \"./money.ulf\")")
            self.next()
            self.end()
            return []
        if not m:
            return CLike.stmt(self)
        name = m.group(1) or m.group(3)
        if name:
            self.fs += (name,)
        else:
            for n in m.group(5).replace(" ", "").strip(",").split(","):
                if n not in self.calls:
                    self.no(f"{n} from fs (these work: {', '.join(self.calls)})")
                self.readers += (n,)
        self.i += len(m.group().split(" "))
        self.end()
        return []

    def box(self, word, ln):
        """v.row(() => { ... })"""
        how = f"this '{word}' (write: v.{word}(() => {{ ... }}))"
        for t in ("(", "(", ")"):
            self.eat(t) or uilib.no(how, ln)
        if not self.eat("=>") and not (self.eat("=") and self.eat(">")) or not self.at("{"):
            uilib.no(how, ln)
        body = self.body()
        self.need(")")
        return uilib.box(ln, word, body)

    checks = {}  # names from Node's assert module: {name: the function it is, or "" for the whole module}

    def begin(self, src, first):
        CLike.begin(self, src, first)
        self.checks, self.ui = {}, {}
        for m in re.finditer(r"""(?m)^\s*import\s+(?:type\s+)?(\*\s*as\s+\w+|\{[^}]*\}|\w+)\s*from\s*(["'])ulf_ui\2""", src):
            if m.group(1)[0] == "*":
                self.ui[m.group(1).split()[-1]] = uilib.MODULE
                continue
            for part in m.group(1).strip("{} \n").split(","):
                there, _, here = re.sub(r"^type\s+", "", part.strip()).partition(" as ")
                if there and (m.group(1)[0] != "{" or there not in ("run", "View")):
                    uilib.no(f"{there} from ulf_ui (write: import {{ run, View }} from \"ulf_ui\")", first + src.count("\n", 0, m.start(1)))
                if there:
                    self.ui[here.strip() or there] = f"{uilib.MODULE}.{there}"
        for m in re.finditer(r"""(?m)^\s*import\s+(?:\*\s*as\s+)?(\w+|\{[^}]*\})\s+from\s*(["'])(?:node:)?assert(/strict)?\2""", src):
            for name in m.group(1).strip("{} ").split(","):
                there, _, here = name.strip().partition(" as ")
                if there:
                    self.checks[here.strip() or there] = "" if m.group(1)[0] != "{" or there in ("strict", "default") else there

    def node_assert(self, ln):
        """assert(c, "text"), assert.ok(c), assert.equal(a, b), assert.strictEqual(a, b), assert.fail("text")"""
        f = self.checks[self.next()[1]] or (self.name() if self.eat(".") else "ok")
        if f == "strict" and self.eat("."):
            f = self.name()
        a = self.args()
        if f in ("ok", "assert") and 1 <= len(a) <= 2:
            return self.assert_(ln, *a)
        if f == "fail" and len(a) <= 1:
            return self.assert_(ln, N("bool", ln, v=False), *a)
        if f in ("equal", "strictEqual") and 2 <= len(a) <= 3:
            text = a[2] if len(a) == 3 else None
            self.assert_(ln, a[0], text)  # looks at the text
            return [N("same", ln, a=a[0], b=a[1], strict=f == "strictEqual", value=text)]
        self.no(f"assert.{f} with these values (these work: assert(c), assert.equal(a, b) and assert.strictEqual(a, b), with a text behind them)", ln)

    calls = {"readFileSync": "ftext", "writeFileSync": "fwrite", "appendFileSync": "fappend", "existsSync": "fexists", "unlinkSync": "fremove"}

    def file_call(self, f, ln):
        if f not in self.calls or not self.at("("):
            self.no(f"fs.{f} (these work: {', '.join(self.calls)})", ln)
        if f == "readFileSync":
            return self.read_input(ln)
        a, n = self.args(), 2 if f in ("writeFileSync", "appendFileSync") else 1
        if len(a) == 3 and n == 2 and a[2].k == "str" and a[2].v.lower() in ("utf8", "utf-8"):
            a.pop()
        if len(a) != n:
            self.no(f"{f} with these values", ln)
        return N("input", ln, fn=self.calls[f], args=a)

    def json_value(self, v):
        """What JSON.stringify gets. {...} and [...] written right here can mix types."""
        if v.k == "make" and v.ty is None:
            if any(k.isdigit() for k, _ in v.kw):
                self.no("a number as a field name", v.line)
            return N("jobj", v.line, kw=[(k, self.json_value(x)) for k, x in v.kw])
        if v.k == "list" and not getattr(v, "ty", None):
            return N("jlist", v.line, items=[self.json_value(x) for x in v.items])
        return v

    def json(self, ln):
        self.need(".")
        f, a = self.name(), self.args()
        if f == "parse" and len(a) == 1:
            ty = self.type() if self.eat("as") else None
            return N("input", ln, fn="json", args=a, ty=ty, strict=False, floats=False)
        if f == "stringify" and (len(a) == 1 or len(a) == 3 and a[1].k == "null" and a[2].k == "int"):
            n = min(a[2].v, 10) if len(a) == 3 else 0
            return N("input", ln, fn="jput", args=[self.json_value(a[0])], ascii=False, indent=n if n > 0 else None)
        self.no(f"this JSON.{f} (write JSON.parse(text), JSON.stringify(value) or JSON.stringify(value, null, 2))", ln)

    def read_input(self, ln):
        a = self.args()
        if len(a) == 2 and (a[0].k == "int" and a[0].v == 0 or a[0].k == "str" and a[0].v == "/dev/stdin") and a[1].k == "str" and a[1].v.lower() in ("utf8", "utf-8"):
            return N("input", ln, fn="all", args=[])
        if len(a) == 2 and a[1].k == "str" and a[1].v.lower() in ("utf8", "utf-8") and a[0].k != "int":
            return N("input", ln, fn="ftext", args=a[:1])
        self.no('this readFileSync (write readFileSync(path, "utf8"), or readFileSync(0, "utf8") for the keyboard input)', ln)

    def special_stmt(self, ln):
        if self.kind() == "id" and self.text() in self.checks and not any(self.text() in s for s in self.scopes):
            return self.node_assert(ln)
        if self.at("console"):
            self.next()
            self.need(".")
            err = self.eat("error")
            err or self.need("log")
            return [N("print", ln, args=self.args(), err=err)]
        if self.at("process") and self.at(".", 1) and self.at("exit", 2) and not any("process" in s for s in self.scopes):
            self.i += 3
            a = self.args()
            return [N("exit", ln, value=a[0] if a else None)] if len(a) < 2 else self.no("this process.exit", ln)

    def number(self, text, ln):
        if text.endswith("n"):
            return N("int", ln, v=int(text[:-1], 0), ty="big")
        if re.fullmatch(r"0[xX][0-9a-fA-F]+|\d+", text):
            if len(text) > 1 and text.isdigit() and text[0] == "0":
                raise UlfError("a number cannot start with 0", ln, "syntax")
            v = int(text, 0)
            if v > 2 ** 53:
                raise UlfError("this whole number is too big for JavaScript to hold exactly (use a bigint, like 5n)", ln)
            return N("int", ln, v=v, ty="i64")
        if text[-1].isalpha():
            raise UlfError(f"bad number '{text}'", ln, "syntax")
        return N("float", ln, v=float(text), ty="f64")

    def string(self, kind, text, ln):
        if kind == "istr":
            raise UlfError("unexpected '$'", ln, "syntax")
        if kind != "tpl":
            return N("str", ln, v=unescape(text[1:-1], ln, self.lang))
        s = text[1:-1]
        r = self.interpolate(s, ln, r"(?<!\\)\$\{([^{}]*)\}")
        return r

    def plain(self, s, ln):
        if re.search(r"(?<!\\)\$\{", s):
            self.no("this ${...}", ln)
        return unescape(s, ln, self.lang)

    def primary(self, kind, text, ln):
        pack = lambda name: name in self.packs and not any(name in s for s in self.scopes)
        if kind == "id" and pack(text):
            if self.packs[text].type_only:
                raise UlfError(f"'{text}' is only a type (it was imported with 'type')", ln, "import")
            return N("pack", ln, lang="js", mod=self.packs[text].mod, part=self.packs[text].part)
        if text == "new" and self.kind() == "id" and pack(self.text()):
            f = self.primary("id", self.next()[1], ln)
            while self.eat("."):
                f = N("field", ln, obj=f, f=self.name())
            return N("pnew", ln, f=f, args=self.args() if self.at("(") else [])
        got = self.web(text, ln) if kind == "id" and not any(text in s for s in self.scopes) else None
        if got:
            return got
        if text in self.readers and self.at("("):
            return self.file_call(text, ln)
        if text == "JSON" and self.at("."):
            return self.json(ln)
        if text in ("null", "undefined"):
            return N("null", ln, undef=text == "undefined")
        if text == "Object" and self.at(".") and self.at("fromEntries", 1):
            self.i += 2
            a = self.args()
            if len(a) != 1:
                self.no("this Object.fromEntries", ln)
            return N("entries", ln, a=a[0])
        if text in self.fs or text == "require":
            if text == "require":
                self.args()
            self.need(".")
            return self.file_call(self.name(), ln)
        if text == "parseInt":
            a = self.args()
            if len(a) == 1 or len(a) == 2 and a[1].k == "int" and a[1].v == 10:
                return N("text", ln, fn="toint", args=a[:1])
            self.no("parseInt with another base than 10", ln)
        if text == "String" and self.at("."):
            self.next()
            self.need("fromCharCode")
            a = self.args()
            if len(a) == 1:
                return N("text", ln, fn="chr", args=a)
            self.no("String.fromCharCode with several values", ln)
        if text == "[":
            if self.eat("..."):
                xs = self.expr()
                self.need("]")
                return N("spread", ln, a=xs)
            self.i -= 1
            return N("list", ln, items=self.args("]"))
        if text == "{":
            return self.object(ln)
        if text == "new" and self.eat("Map"):
            ty = None
            if self.at("<"):
                ty = self.dict_type(ln)
            if self.at("(") and self.at("Object", 1) and self.at(".", 2) and self.at("entries", 3):  # new Map(Object.entries(JSON.parse(text)))
                self.i += 4
                a = self.args()
                self.need(")")
                if len(a) == 1 and a[0].k == "input" and a[0].fn == "json" and not a[0].ty:
                    a[0].ty, a[0].entries = ty or "map", True
                    return a[0]
                self.no("Object.entries here (it works for new Map(Object.entries(JSON.parse(text))))", ln)
            a = self.args()
            pairs = a[0].items if len(a) == 1 and a[0].k == "list" else [] if not a else None
            if pairs is None or any(p.k != "list" or len(p.items) != 2 for p in pairs):
                self.no('this new Map (write new Map<string, int>([["a", 1], ["b", 2]]))', ln)
            return N("dict", ln, items=[x for p in pairs for x in p.items], ty=ty)
        if text == "new":
            if not self.at("Array"):
                self.no(f"new {self.text()} (use an interface, and write objects like {{ x: 1, y: 2 }})", ln)
            self.need("Array")
            n = self.args()
            self.need(".")
            self.need("fill")
            v = self.args()
            if len(n) != 1 or len(v) != 1:
                raise UlfError("write new Array(size).fill(value)", ln, "syntax")
            return N("fill", ln, v=v[0], n=n[0])
        if text == "Math":
            self.need(".")
            f = self.name()
            if f == "PI":
                return N("float", ln, v=PI, ty="f64")
            a = self.args()
            if f in ("sqrt", "floor", "ceil", "trunc") and len(a) == 1:
                return N("math", ln, fn=f, a=a[0])
            if f == "abs" and len(a) == 1:
                return N("abs", ln, a=a[0])
            if f in ("min", "max") and len(a) == 2:
                return N("minmax", ln, op=f, a=a[0], b=a[1])
            self.no(f"Math.{f}", ln)
        if text in ("String", "BigInt", "Number") and self.at("("):
            a = self.args()
            if len(a) != 1:
                raise UlfError(f"{text} takes one value", ln)
            return N("tostr", ln, a=a[0]) if text == "String" else N("cast", ln, a=a[0], ty="big" if text == "BigInt" else "f64")

    def object(self, ln):
        """{ x: 1, y }, or { ...old, x: 1 }"""
        base, kw = None, []
        while not self.eat("}"):
            if self.eat("..."):
                if base or kw:
                    self.no("... behind other fields", ln)
                base = self.expr()
            else:
                f = unescape(self.next()[1][1:-1], ln, self.lang) if self.kind() in ("str", "sq") and self.at(":", 1) else self.name()
                kw.append((f, self.expr() if self.eat(":") else N("var", ln, name=self.lookup(f, ln))))
                if f == "__proto__":
                    self.no("a field called __proto__ (it is not a field in JavaScript)", ln)
            if not self.eat(",") and not self.at("}"):
                self.need("}")
        return N("with", ln, obj=base, kw=kw) if base else N("make", ln, ty=None, args=[], kw=kw)

    def member(self, e, f, ln):
        return N("len", ln, a=e, f=f) if f in ("length", "size") and not self.at("(") else CLike.member(self, e, f, ln)


class CFront(CLike):
    lang = "c"
    words = ("char", "short", "int", "long", "signed", "unsigned", "float", "double", "_Bool", "bool", "void", "const")
    fixed = {f"{'u' if t[0] == 'u' else ''}int{t[1:]}_t": t for t in INTS}
    fixed.update(size_t="u64", ptrdiff_t="i64", intptr_t="i64", uintptr_t="u64")
    types = frozenset(words) | frozenset(fixed) | {"FILE"}
    consts = {"INT_MAX": ("i32", 1), "INT_MIN": ("i32", 0), "UINT_MAX": ("u32", 1), "LONG_MAX": ("i64", 1), "LONG_MIN": ("i64", 0),
              "ULONG_MAX": ("u64", 1), "LLONG_MAX": ("i64", 1), "LLONG_MIN": ("i64", 0), "SIZE_MAX": ("u64", 1),
              "CHAR_MAX": ("i8", 1), "CHAR_MIN": ("i8", 0), "UCHAR_MAX": ("u8", 1), "SHRT_MAX": ("i16", 1), "SHRT_MIN": ("i16", 0)}
    consts.update({f"{'U' if t[0] == 'u' else ''}INT{t[1:]}_{'MAX' if m else 'MIN'}": (t, m) for t in INTS for m in (0, 1)})

    def prepare(self, src):
        lines = src.split("\n")
        for n, s in enumerate(lines):
            if not s.lstrip().startswith("#"):
                continue
            m = re.fullmatch(r"\s*#\s*define\s+(\w+)\s+(.+?)\s*(?://.*)?", s)
            if m:
                self.defines[m.group(1)] = [("op", "(")] + [t[:2] for t in self.lex(m.group(2), n + self.start)[:-1]] + [("op", ")")]
            elif not re.match(r"\s*#\s*include\s*\"|\s*#\s*pragma\s+once|\s*#\s*include\s*<(stdio|stdint|stdbool|stddef|stdlib|limits|math|float|string|ctype|assert)\.h>", s):
                self.no("this # line (only standard headers and simple #define values work)", n + self.start)
            lines[n] = ""
        return "\n".join(lines)

    def is_type(self, k=0): return CLike.is_type(self, k) or self.lang == "c" and self.at("struct", k)

    def at_definition(self):
        k = 1 if self.at("typedef") else 0
        if self.alias_end():
            return self.t[self.alias_end() - 2][1]
        if not self.at("struct", k):
            return None
        j = k + 1 if self.at("{", k + 1) else k + 2
        if not self.at("{", j):
            return self.no("this typedef (write: typedef struct { int x; int y; } Point;)") if k else None
        if not k:
            return self.text(1)
        depth = 0
        while self.kind(j) != "eof":
            depth += {"{": 1, "}": -1}.get(self.text(j), 0)
            j += 1
            if not depth:
                break
        return self.text(j)

    def alias_end(self):
        if not self.at("typedef"):
            return 0
        j = self.i
        while self.t[j][0] != "eof" and self.t[j][1] not in (";", "{"):
            j += 1
        if self.t[j][1] != ";" or self.at("struct", 1) and (self.i + 4 != j or self.text(2) == self.text(3)):
            return 0  # with fields, or typedef struct Point Point;
        if self.t[j - 1][0] != "id" or j < self.i + 3:
            self.no("this typedef (write: typedef int Month;)")
        return j + 1

    def alias_type(self):
        self.next()
        self.t.pop(-1 if self.t[-2][1] != ";" else -3)  # the new name; what is in front of it is the type
        return self.pointer(self.type(), self.line())

    def definition(self, read):
        """typedef struct { int x, y; } Point;  or  struct Point { int x, y; };"""
        name, ln, typedef = self.at_definition(), self.line(), self.eat("typedef")
        self.next()
        self.kind() == "id" and self.next()
        if not read:
            self.skip_braces()
        else:
            self.need("{")
            fields = []
            while not self.eat("}"):
                if not self.is_type():
                    raise UlfError(f"expected a type but found '{self.text()}'", self.line(), "syntax")
                base = self.type()
                while True:
                    if self.at("*") and not (self.is_char and self.const):
                        self.no("pointers inside a struct (text is const char *)")
                    ty = self.pointer(base, self.line())
                    fields.append((self.name(), ty, None))
                    if self.at("["):
                        self.no("an array inside a struct (for text use const char *)")
                    if not self.eat(","):
                        break
                self.need(";")
        if typedef:
            self.name()
        self.need(";")
        return name, Struct(fields, "c", ln, value=True) if read else None, []

    def braces(self, ty=None):
        """{1, 2} or {.x = 1, .y = 2}"""
        ln, args, kw = self.line(), [], []
        self.need("{")
        while not self.at("}"):
            if self.eat("."):
                f = self.name()
                self.need("=")
                kw.append((f, self.braces() if self.at("{") else self.expr()))
            else:
                args.append(self.braces() if self.at("{") else self.expr())
            if not self.eat(","):
                break
        self.need("}")
        return N("make", ln, ty=ty, args=args, kw=kw, rest="zero")

    def is_func(self):
        k = 1 if self.at("static") else 0
        while self.is_type(k) or self.at("*", k) or self.at("struct", k - 1):
            k += 1
        return self.kind(k) == "id" and self.at("(", k + 1)

    def top_stmt(self):
        self.eat("static")
        got = self.at("const") and self.constant_here()
        if got:
            if is_fit(self.const_type):
                DROPPED.append((N("assign", got[1].line, name=got[0], value=got[1], ty=self.const_type), "c"))
            self.need(";")
            return []
        self.no("code or variables outside a function (put them in main)")

    def type(self):
        ln, ws, fixed = self.line(), [], None
        self.const = self.is_char = False
        if self.eat("FILE"):
            return "file"
        while self.is_type():
            w = self.next()[1]
            if w == "struct":
                w = self.name()
            if w in self.recs or w in self.foreign:
                if ws or fixed:
                    self.no("this type", ln)
                self.const |= self.eat("const")
                return self.known(w, ln) or self.no(f"struct {w}", ln)
            if w == "const":
                self.const = True
            elif w in self.fixed:
                fixed = self.fixed[w]
            else:
                ws.append(w)
        key = sorted(w for w in ws if w not in ("signed", "int")) if ws != ["int"] else []
        base = fixed if fixed and not ws else {
            "": "i32", "char": "i8", "short": "i16", "long": "i64", "long long": "i64", "unsigned": "u32", "char unsigned": "u8",
            "short unsigned": "u16", "long unsigned": "u64", "long long unsigned": "u64", "float": "f32", "double": "f64",
            "_Bool": "bool", "bool": "bool", "void": "void"}.get(" ".join(key))
        if base is None or (fixed and ws):
            self.no(f"the type '{' '.join(ws)}'", ln)
        self.is_char = ws == ["char"]
        return base

    def pointer(self, base, ln):
        """'const char *' is text; any other single pointer is a list."""
        if not self.eat("*"):
            if base == "file":
                self.no("FILE without a * (write: FILE *f)", ln)
            return base
        self.eat("const")
        if self.at("*"):
            self.no("pointers to pointers", ln)
        if base == "file":
            return base
        if self.is_char and self.const:
            return "str"
        if base == "void":
            self.no("void pointers", ln)
        return f"list[{base}]"

    def func(self):
        self.eat("static")
        ln = self.line()
        ret = self.pointer(self.type(), ln)
        name = self.name()
        saved, self.scopes = self.scopes, [{}]
        self.need("(")
        ps, self.refs = [], set()
        if self.at("void") and self.at(")", 1):
            self.next()
        while not self.at(")"):
            pl = self.line()
            if not self.is_type():
                raise UlfError(f"expected a type but found '{self.text()}'", pl, "syntax")
            base = self.type()
            ty = self.texts(name == "main") or self.pointer(base, pl)
            const = self.const
            p = self.name() if self.kind() == "id" else f"unnamed{len(ps)}"
            if self.eat("["):
                if not self.at("]"):
                    self.next()
                self.need("]")
                ty = f"list[{ty}]"
            ps.append((self.declare(p, const and not ty.startswith("list"), pl), ty))
            if not self.eat(","):
                break
        self.need(")")
        f = None
        if not self.eat(";"):
            for i, (p, ty) in enumerate(ps):
                if ty.startswith("list[rec:") and self.points(p.split("__u")[0]):
                    ps[i] = (p, ty[5:-1])
                    self.refs.add(p)
            f = self.finish_func(name, ps, ret, ln)
            f.refs = self.refs
            if name == "main":
                self.main_args(f, ln)
                f.body.append(N("return", ln, value=N("int", ln, v=0, ty="i32")))
        self.scopes = saved
        return f

    def texts(self, main):
        """char **names is a list of texts. So is char *argv[] in main; there the [ ] comes behind the name."""
        k = 2 if self.at("const", 1) else 1
        if self.is_char and self.at("*") and self.at("*", k):
            self.i += k + 1
            self.eat("const")
            return "list[str]"
        if main and self.is_char and self.at("*") and self.at("[", k + 1):
            self.i += k
            return "str"

    def main_args(self, f, ln):
        """int main(int argc, char **argv): nobody calls it with values, so the two are read at its start."""
        if f.ret != "i32" or f.params and [ty for _, ty in f.params] != ["i32", "list[str]"]:
            self.no("this main (write: int main(void), or int main(int argc, char **argv))", ln)
        if f.params:
            count, name = (p for p, _ in f.params)
            no_rule(f.requires + f.ensures, count, name)
            f.params, f.body = [], give(f.body, name, count)

    def points(self, p):
        """Is this pointer used as p->x or *p, so that it means one struct and not a list?"""
        k, depth, arrow, item = 0, 0, False, False
        while self.kind(k) != "eof":
            depth += {"{": 1, "}": -1}.get(self.text(k), 0) if self.kind(k) == "op" else 0
            if self.at(p, k):
                arrow |= self.at("->", k + 1) or self.at("*", k - 1) and self.at("(", k - 2) and self.at(")", k + 1)
                item |= self.at("[", k + 1)
            k += 1
            if not depth:
                break
        if arrow and item:
            self.no(f"using the pointer '{p}' both as one struct (->) and as a list ([ ])")
        return arrow

    def decl(self):
        out, base = [], self.type()
        const, is_char = self.const, self.is_char
        while True:
            ln = self.line()
            self.const, self.is_char = const, is_char
            ty = self.pointer(base, ln)
            name = self.name()
            fixed = ty in ("str",) or not const or ty.startswith("list")
            if self.eat("["):
                size = None if self.at("]") else self.expr()
                self.need("]")
                if self.at("["):
                    self.no("arrays inside arrays", ln)
                if not self.eat("="):
                    raise UlfError(f"give '{name}' starting values, like {{0}}", ln)
                items = self.braces(None)
                items = items.args if not items.kw else self.no("this array", ln)
                v = N("carray", ln, items=items, size=size, el=ty)
                out.append(N("assign", ln, name=self.declare(name, const, ln), value=v, ty=f"list[{ty}]"))
            elif self.eat("="):
                v = self.braces(ty) if self.at("{") else self.expr()
                out.append(N("assign", ln, name=self.declare(name, not fixed, ln), value=v, ty=ty))
            else:
                out.append(N("declare", ln, name=self.declare(name, False, ln), ty=ty))
            if not self.eat(","):
                return out

    def special_stmt(self, ln):
        if self.kind() != "id" or not self.at("(", 1):
            return None
        f = self.text()
        if f in ("printf", "puts", "putchar"):
            self.next()
            a = self.args()
            if f == "putchar" and len(a) == 1:
                return [N("printf", ln, parts=[("%c", a[0])])]
            if not a or a[0].k != "str" and f == "printf":
                self.no("printf without a fixed format text", ln)
            if f == "puts":
                return [N("printf", ln, parts=[("%s", a[0]), "\n"])]
            return [N("printf", ln, parts=self.format(a[0].v, a[1:], ln))]
        if f == "fprintf":
            self.next()
            self.need("(")
            out = self.next()[1] if self.at("stdout") or self.at("stderr") else self.expr()
            self.need(",")
            self.i -= 1
            self.t[self.i] = ("op", "(") + self.t[self.i][2:]
            a = self.args()
            if out == "stderr":
                self.no("writing to stderr", ln)
            if not a or a[0].k != "str":
                self.no("fprintf without a fixed format text", ln)
            parts = self.format(a[0].v, a[1:], ln)
            if out == "stdout":
                return [N("printf", ln, parts=parts)]
            if any(not isinstance(p, str) and p[0][-1] == "c" for p in parts):
                self.no("%c in fprintf (use fputc)", ln)
            return [N("expr", ln, e=N("input", ln, fn="hput", args=[out, N("fmt", ln, parts=parts)]))]
        if f == "free":
            self.next()
            a = self.args()
            if len(a) == 1 and a[0].k == "var":
                return [N("free", ln, name=a[0].name)]
            self.no("this free", ln)
        if f == "exit":
            self.next()
            a = self.args()
            return [N("exit", ln, value=a[0])] if len(a) == 1 else self.no("this exit", ln)
        if f == "assert":
            if not self.asserts:
                raise UlfError("assert needs the line: #include <assert.h>", ln, "import")
            self.next()
            a = self.args()
            if len(a) != 1:
                raise UlfError("assert takes one condition", ln)
            c, text = a[0], None
            if c.k == "logic" and c.op == "&&" and c.b.k == "str":  # assert(n > 0 && "n must be positive")
                c, text = c.a, c.b
            if c.k == "not" and c.a.k == "truth" and c.a.a.k == "str":  # assert(!"this cannot happen")
                c, text = N("bool", ln, v=False), c.a.a
            return self.assert_(ln, c, text)

    def format(self, s, args, ln):
        parts, i = [], 0
        for m in re.finditer(r"%(%|(?:\.(\d+))?(hh|h|ll|l|z|t)?([diuxcsfF]))", s):
            parts.append(s[i:m.start()])
            i = m.end()
            if m.group() == "%%":
                parts.append("%")
            elif not args:
                raise UlfError("printf has more % codes than values", ln)
            else:
                parts.append((m.group(), args.pop(0)))
        parts.append(s[i:])
        if any("%" in p for p in parts if isinstance(p, str) and p != "%"):
            self.no("this printf format (use %d %u %ld %lu %zu %x %c %s %f %.2f)", ln)
        if args:
            raise UlfError("printf has more values than % codes", ln)
        return parts

    def number(self, text, ln):
        t = text.lower()
        if re.fullmatch(r"(0x[0-9a-f]+|\d+)(u|l|ll|ul|ull|lu|llu)?", t):
            digits = t.rstrip("ul")
            if len(digits) > 1 and digits.isdigit() and digits[0] == "0":
                self.no("octal numbers", ln)
            return N("int", ln, v=int(digits, 0), ty=self.int_type(int(digits, 0), t[len(digits):], digits.startswith("0x"), ln))
        ty = "f32" if t[-1] == "f" else "f64"
        try:
            v = float(t.rstrip("f") if ty == "f32" else t.rstrip("d") if self.lang == "csharp" else t)
        except ValueError:
            raise UlfError(f"bad or unsupported number '{text}'", ln, "syntax")
        return N("float", ln, v=v, ty=ty)

    def int_type(self, v, suffix, hexa, ln):
        order = ["i32", "u32", "i64", "u64"]
        if "u" in suffix:
            order = ["u32", "u64"]
        elif self.lang == "c" and not hexa:
            order = ["i32", "i64"]
        if "l" in suffix:
            order = [t for t in order if t.endswith("64")]
        for t in order:
            if v <= INTS[t][1] or (v == INTS[t][1] + 1 and t[0] == "i" and self.at("-", -2) and self.lang == "csharp"):
                return t
        raise UlfError("this whole number is too big", ln)

    def string(self, kind, text, ln):
        if kind == "sq":
            s = unescape(text[1:-1], ln, self.lang)
            if len(s) != 1 or ord(s) > (127 if self.lang == "c" else 0xFFFF):
                raise UlfError("a character must be one simple character", ln, "syntax")
            return N("int", ln, v=ord(s), ty="i32" if self.lang == "c" else "char")
        if kind != "str":
            raise UlfError(f"unexpected '{text[0]}'", ln, "syntax")
        s = unescape(text[1:-1], ln, self.lang)
        while self.lang == "c" and self.kind() == "str":
            s += unescape(self.next()[1][1:-1], ln, self.lang)
        if self.lang == "c" and "\0" in s:
            self.no("\\0 inside text", ln)
        return N("str", ln, v=s)

    def primary(self, kind, text, ln):
        if text in self.consts:
            ty, hi = self.consts[text]
            return N("int", ln, v=INTS[ty][hi], ty="i32" if ty in ("i8", "u8", "i16", "u16") else ty)
        if text == "EOF" and self.lang == "c":
            return N("int", ln, v=-1, ty="i32")
        if text == "NULL" and self.lang == "c":
            return N("null", ln)
        if text in ("EXIT_SUCCESS", "EXIT_FAILURE") and self.lang == "c":
            return N("int", ln, v=int(text == "EXIT_FAILURE"), ty="i32")
        if text == "M_PI":
            return N("float", ln, v=PI, ty="f64")
        if not self.at("("):
            return None
        if text == "calloc":
            self.next()
            n = self.expr()
            for s in (",", "sizeof", "("):
                self.need(s)
            el = self.type()
            self.need(")")
            self.need(")")
            return N("fill", ln, v=N("zero", ln, ty=el), n=n)
        if text in ("malloc", "realloc"):
            self.no(f"{text} (use calloc(count, sizeof(type)))", ln)
        if text in ("sqrt", "floor", "ceil", "trunc", "fabs", "abs", "labs", "llabs"):
            a = self.args()
            if len(a) != 1:
                raise UlfError(f"{text} takes one value", ln)
            if text in ("abs", "labs", "llabs"):
                return N("abs", ln, a=N("cast", ln, a=a[0], ty="i32" if text == "abs" else "i64"))
            a = N("cast", ln, a=a[0], ty="f64")
            return N("abs", ln, a=a) if text == "fabs" else N("math", ln, fn=text, a=a)
        if self.lang == "c" and text in ("fopen", "fclose", "fgetc", "getc", "fputc", "putc", "fputs", "remove"):
            a = self.args()
            if len(a) != {"fclose": 1, "fgetc": 1, "getc": 1, "remove": 1}.get(text, 2):
                raise UlfError(f"{text} got the wrong number of values", ln)
            if text == "fopen":
                how = {"r": 1, "w": 2, "a": 3}.get(a[1].v.replace("b", "", 1) if a[1].k == "str" else "")
                if not how:
                    self.no('this file mode (use "r", "w" or "a")', ln)
                a[1] = N("int", ln, v=how, ty="i64")
            if text in ("fputc", "putc", "fputs"):
                a.reverse()
            fn = {"fopen": "fopen", "fclose": "hclose", "fgetc": "hbyte", "getc": "hbyte", "fputs": "hput", "remove": "fremoved"}.get(text, "hputb")
            return N("input", ln, fn=fn, args=a)
        if self.lang == "c" and text == "strtol":
            a = self.args()
            if len(a) != 3 or a[1].k != "null" or a[2].k != "int" or a[2].v != 10:
                self.no("this strtol (write strtol(text, NULL, 10))", ln)
            return N("text", ln, fn="toint", args=a[:1], to="i64")
        if self.lang == "c":
            kinds = {"isdigit": 0, "isalpha": 1, "isspace": 2, "toupper": 3, "tolower": 4, "isalnum": 5}
            if text in kinds or text in ("strlen", "strcmp", "atoi", "getchar"):
                a = self.args()
                if len(a) != {"strcmp": 2, "getchar": 0}.get(text, 1):
                    raise UlfError(f"{text} got the wrong number of values", ln)
                if text == "getchar":
                    return N("input", ln, fn="byte", args=[])
                if text in kinds:
                    code = N("int", ln, v=kinds[text], ty="i64")
                    return N("text", ln, fn="ctype", args=[N("cast", ln, a=a[0], ty="i64"), code], sign=text[0] == "i", to="i32")
                fn, to = {"strlen": ("len", "u64"), "strcmp": ("cmp", "i32"), "atoi": ("toint", "i32")}[text]
                return N("text", ln, fn=fn, args=a, sign=text == "strcmp", to=to)
        if text in ("scanf", "fgets", "gets", "getline", "memcpy", "strcpy", "strcat", "strncpy", "sprintf", "snprintf", "strtok", "strchr", "strstr", "strncmp", "atof",
                    "strdup", "pow", "fread", "fwrite", "fscanf", "fseek", "ftell", "feof", "rewind", "exit", "perror"):
            self.no(text, ln)


class CsFront(CFront):
    lang = "csharp"
    names = {"sbyte": "i8", "byte": "u8", "short": "i16", "ushort": "u16", "int": "i32", "uint": "u32", "long": "i64",
             "ulong": "u64", "float": "f32", "double": "f64", "bool": "bool", "char": "char", "string": "str", "void": "void"}
    names.update({"nint": "i64", "nuint": "u64"})
    system = {"SByte": "sbyte", "Byte": "byte", "Int16": "short", "UInt16": "ushort", "Int32": "int", "UInt32": "uint", "Int64": "long", "UInt64": "ulong",
              "Single": "float", "Double": "double", "Boolean": "bool", "Char": "char", "String": "string"}
    types = frozenset(names) | {"decimal", "object", "dynamic", "List", "Dictionary", "Task", "HttpClient", "HttpResponseMessage", "HttpRequestMessage", "StringContent"}
    nets = {"HttpClient": CLIENT, "HttpResponseMessage": REPLY, "HttpRequestMessage": REQUEST, "StringContent": CONTENT}
    consts = {}
    marks = ("static", "public", "private", "internal", "readonly", "sealed", "required", "async")

    def prepare(self, src):
        return re.sub(r"(?m)^[ \t]*using [\w.]+;", "", src)

    def begin(self, src, first):
        CFront.begin(self, src, first)
        self.names_json = re.search(r"(?m)^[ \t]*using[ \t]+System\.Text\.Json\.Serialization;", src)
        self.scopes[0]["args"] = (CS_ARGS, True)  # the main code always has these
        self.ui = {"Ui": "Ui", "View": uilib.VIEW} if re.search(r"(?m)^[ \t]*using\s+UlfUi\s*;", src) else {}
        if self.ui:
            self.types = CsFront.types | {"View"}
            wrong = next((n for n in ("View", "Ui") if n in self.recs), None)
            if wrong:
                raise UlfError(f"'{wrong}' has a meaning of its own in a file with 'using UlfUi;', so a type needs another name", first, "name")

    def is_func(self):
        k = 0
        while self.kind(k) == "id" and self.text(k) in self.marks:
            k += 1
        if not self.is_type(k):
            return False
        k = self.skip_type(k)
        return self.kind(k) == "id" and self.at("(", k + 1)

    def skip_type(self, k):
        k, depth = k + 1, 0
        if self.at("<", k):
            while self.kind(k) != "eof":
                depth += {"<": 1, ">": -1, ">>": -2, ">>>": -3}.get(self.text(k), 0)
                k += 1
                if depth <= 0:
                    break
        while self.at("?", k) or self.at("[", k) and self.at("]", k + 1):
            k += 1 if self.at("?", k) else 2
        return k

    def alias_end(self):
        k = 1 if self.at("global") else 0
        if not self.at("using", k) or self.kind(k + 1) != "id" or not self.at("=", k + 2):
            return 0
        j = self.i
        while self.t[j][0] != "eof" and self.t[j][1] != ";":
            j += 1
        return j + 1

    def alias_type(self):
        self.i += 4 if self.at("global") else 3
        if self.at("System") and self.at(".", 1) and self.text(2) in self.system:
            self.i += 3
            return self.names[self.system[self.t[self.i - 1][1]]]
        return self.type()

    def at_definition(self):
        k = 0
        if self.alias_end():
            return self.text(2 if self.at("global") else 1)
        while self.kind(k) == "id" and self.text(k) in self.marks:
            k += 1
        if not any(self.at(w, k) for w in ("class", "struct", "record")) or self.kind(k + 1) != "id":
            return None
        k += 2 if self.at("record", k) and (self.at("struct", k + 1) or self.at("class", k + 1)) else 1
        return self.text(k)

    def definition(self, read):
        """class, struct or record: fields, and functions that work with them."""
        name, ln = self.at_definition(), self.line()
        while self.text() in self.marks:
            if self.at("static"):
                self.no("static classes (write functions outside a class)")
            self.next()
        kind = self.next()[1]
        value = kind == "struct" or kind == "record" and self.at("struct")
        while self.text() != name:
            self.next()
        self.next()
        if self.at(":") and kind == "class" and (self.text(1) in KINDS["csharp"] or self.text(1) in STOPS or self.text(1) in self.recs):
            return self.error_class(name, ln)
        if self.at(":") or self.at("<"):
            self.no("a type that extends another type, or has type parameters")
        fields, funcs, places, seen, unset, must, labels = [], [], [], set(), set(), set(), {}
        if self.at("("):  # record Point(int X, int Y)
            self.next()
            while not self.at(")"):
                label = self.json_name(True)
                ty = self.type()
                fields.append((self.name(), ty, None))
                if label is not None:
                    labels[fields[-1][0]] = label
                if not self.eat(","):
                    break
            self.need(")")
        by_place = bool(fields)
        seen |= {f for f, _, _ in fields}
        if not self.eat(";"):
            self.need("{")
            while not self.eat("}"):
                label = self.json_name()
                start, line, marks = self.i, self.line(), set()
                while self.text() in self.marks:
                    marks.add(self.text())
                    if self.at("static"):
                        self.no("static members (write a function outside the class)")
                    self.next()
                if self.at(name) and self.at("(", 1):
                    self.no(f"constructors (write 'new {name} {{ Field = value }}', or a record like 'record {name}(int X)')")
                if self.at("const"):
                    self.no("const inside a class (put it outside)")
                if self.at("("):
                    self.no("this inside a class")
                k = self.skip_type(0)
                if self.at("(", k + 1):
                    if label is not None:
                        self.no("JsonPropertyName above a function", line)
                    places.append((start, self.text(k)))
                    while not self.at("{") and not self.at("=>") and not (self.at("=") and self.at(">", 1)):
                        self.next()
                    if not self.at("{"):
                        self.no("=> functions (use { return ...; })")
                    self.skip_braces()
                    continue
                ty = self.type() if read else self.skip_to(k)
                while True:
                    f, default = self.name(), None
                    if label is not None:
                        labels[f] = label
                    if self.at("{"):  # { get; set; }
                        self.next()
                        if "public" in marks:
                            seen.add(f)
                        if not (self.at("get") and self.at(";", 1) and (self.at("set", 2) or self.at("init", 2))):
                            unset.add(f)
                        if "required" in marks:
                            must.add(f)
                        while not self.eat("}"):
                            if self.next()[1] not in ("get", "set", "init", "private", ";"):
                                self.no("a property with its own code (write a function)", line)
                    elif self.at("=") and self.at(">", 1):
                        self.no("=> properties (write a function)", line)
                    if self.eat("="):
                        default = self.starting(line)
                        self.at(";") and self.next()
                        fields.append((f, ty, default))
                        break
                    fields.append((f, ty, default))
                    if self.eat(","):
                        continue
                    if not self.eat(";") and self.t[self.i - 1][1] != "}":
                        self.need(";")
                    break
        end = self.i
        if not read:
            core = self.recs[name]
            self.member_of = (core, {f for f, _, _ in fields}, {n for _, n in places})
            for start, _ in places:
                self.i = start
                funcs.append(self.func(core))
            self.member_of, self.i = None, end
        s = Struct(fields, "csharp", ln, value=value, frozen=False) if read else None
        if s:
            s.by_place, s.hidden, s.unset, s.must, s.labels = by_place, {f for f, _, _ in fields} - seen, unset, must, labels
            s.json_twice()
        return name, s, funcs

    def json_name(self, by_place=False):
        """[JsonPropertyName("user_name")] in front of a property: its name in JSON. None if there is nothing."""
        name = None
        while self.at("["):
            ln = self.next()[2]
            target = self.at("property") and self.at(":", 1)
            self.i += 2 if target else 0
            if not (self.eat("JsonPropertyName") and self.eat("(") and self.kind() == "str"):
                self.no("this attribute (only [JsonPropertyName(\"name\")] works)", ln)
            if by_place and not target:
                self.no("this attribute (in a record, C# needs: [property: JsonPropertyName(\"name\")])", ln)
            if not self.names_json:
                self.no("JsonPropertyName without a line 'using System.Text.Json.Serialization;' at the top, which", ln)
            if name is not None:
                self.no("two names in JSON for one property", ln)
            name = self.plain(self.next()[1][1:-1], ln)
            if not (self.eat(")") and self.eat("]")):
                self.no("this attribute (only [JsonPropertyName(\"name\")] works)", ln)
        return name

    def error_class(self, name, ln):
        """class NotFound : Exception { public NotFound(string message) : base(message) { } }"""
        self.next()
        up = "rec:" + self.recs[self.next()[1]] if self.text() in self.recs else self.error(ln)
        self.need("{")
        self.eat("public")
        ok = self.eat(name) and self.eat("(") and self.eat("string")
        p = self.next()[1]
        if not (ok and all(self.eat(w) for w in (")", ":", "base", "(", p, ")", "{", "}", "}"))):
            self.no(f"this error class (write: class {name} : Exception {{ public {name}(string message) : base(message) {{ }} }})", ln)
        s = Struct((), "csharp", ln)
        s.error = up
        return name, s, []

    def skip_to(self, k):
        self.i += k

    def starting(self, line):
        """The starting value of a field: a plain value, or a new empty list or dictionary."""
        x = self.expr()
        if x.k in ("list", "dict", "new", "make") and not getattr(x, "items", None) and not getattr(x, "args", None) and not getattr(x, "kw", None):
            return x
        return literal(x) or self.no("this starting value of a field (use a plain value, or new())", line)

    def top_stmt(self):
        if self.at("namespace") or self.at("static") or self.at("public"):
            self.no(f"'{self.text()}' here")
        return self.stmt()

    def box(self, word, ln):
        word = uilib.name_of("csharp", word)
        uilib.no(f"this '{word}' (write: using (v.{word}()) {{ ... }})", ln)

    def ui_name(self, k=0):
        full, size = CFront.ui_name(self, k)
        return uilib.RUN if full == "Ui.Run" else full, size

    def is_decl(self): return self.at("const") or self.at("var") or self.is_type() and not self.at(".", 1) and self.kind(self.skip_type(0)) == "id"

    def type(self):
        ln, n = self.line(), self.name()
        ty = self.names.get(n) or self.known(n, ln)
        if n == "List":
            self.need("<")
            ty = f"list[{self.type()}]"
            self.close_type()
        elif n == "Dictionary":
            ty = self.dict_type(ln)
        elif ty is None and n in self.nets:
            use_types()
            ty = self.nets[n]
        elif ty is None and n == "Task":
            self.no("a Task as a value (await it right where the work starts; Task<...> is only the result of an async function)", ln)
        elif ty is None:
            self.no(f"the type '{n}'", ln)
        ty = optional(ty) if ty != "void" and self.eat("?") else ty
        while self.at("[") and self.at("]", 1):
            self.i += 2
            ty = f"list[{ty}]"
            ty = optional(ty) if self.eat("?") else ty
        if "void" in ty and ty != "void":
            self.no("a list of void", ln)
        return ty

    def func(self, owner=None):
        ln, late, was = self.line(), False, self.late
        while self.text() in self.marks:
            late |= self.next()[1] == "async"
        if late:
            if not self.eat("Task"):
                self.no("an async function that does not return a Task", ln)
            ret = "void"
            if self.eat("<"):
                ret = self.type()
                self.close_type()
            name = self.name()
        else:
            ret, name = self.type(), self.name()
        self.late = late
        saved, self.scopes = self.scopes, [{}]
        self.need("(")
        ps = []
        if owner:
            ps, name = [("this", "rec:" + owner)], f"{owner}__dot_{name}"
        while not self.at(")"):
            pl = self.line()
            if not self.is_type():
                self.no(f"'{self.text()}' in parameters", pl)
            if self.at("View") and "View" in self.ui:
                self.next()
                self.param_view(ps, self.name(), pl)
            else:
                ty = self.type()
                ps.append((self.declare(self.name(), False, pl), ty))
            if not self.eat(","):
                break
        self.need(")")
        if self.eat("="):
            self.no("=> functions (use { return ...; })", ln)
        f = self.finish_func(name, ps, ret, ln)
        f.view, self.view, self.state = self.view, None, None
        self.scopes, self.late, f.waits = saved, was, late
        return f

    def answer(self, e, ln):
        """await http.GetAsync(url), await r.Content.ReadAsStringAsync(), await Task.Delay(500)"""
        if e.name in AWAITED:
            return net(ln, "send", [e.obj] + e.args, how=e.name)
        if e.name == "ReadAsStringAsync" and not e.args and e.obj.k == "field" and e.obj.f == "Content":
            return net(ln, "read", [e.obj.obj], how=0)

    def web(self, text, ln):
        """HttpClient and what belongs to it; None if this is something else."""
        dot = lambda *names: self.at(".") and self.text(1) in names
        if text == "HttpMethod" and self.eat("."):
            return N("str", ln, v=self.name().upper())
        if text == "HttpStatusCode" and self.eat("."):
            n = self.name()
            return N("int", ln, v=CODES[n], ty="i32", code=True) if n in CODES else self.no(f"HttpStatusCode.{n} (write its number: (int)r.StatusCode == 418)", ln)
        if text == "TimeSpan" and self.eat("."):
            per = {"FromMilliseconds": 1, "FromSeconds": 1000, "FromMinutes": 60000}.get(self.name())
            a = self.args()
            return N("span", ln, a=a[0], per=per) if per and len(a) == 1 else self.no("this TimeSpan (write TimeSpan.FromSeconds(30))", ln)
        if text == "Encoding" and self.eat("."):
            self.need("UTF8")
            return N("utf8", ln)
        if text == "Uri" and dot("EscapeDataString"):
            self.i += 2
            a = self.args()
            return net(ln, "quote", [a[0], N("int", ln, v=4, ty="i64")]) if len(a) == 1 else self.no("this EscapeDataString", ln)
        if text == "Environment" and dot("Exit"):
            self.no("Environment.Exit in this place (write it as a line of its own)", ln)
        if text == "Environment" and dot("GetEnvironmentVariable"):
            self.i += 2
            a = self.args()
            if len(a) != 1:
                self.no("this GetEnvironmentVariable", ln)
            if self.at("!"):
                self.next()
                return net(ln, "env", a, how="must")
            if self.at("??") and self.kind(1) == "str":
                self.next()
                kind, word = self.next()[:2]
                return net(ln, "env", a + [self.string(kind, word, ln)], how="maybe")
            return net(ln, "env", a, how="maybe")
        if text == "Task" and dot("Delay"):
            self.i += 2
            a = self.args()
            return net(ln, "nap", [N("cast", ln, a=a[0], ty="f64")], wait=True) if len(a) == 1 and a[0].k != "span" else self.no("this Task.Delay (write await Task.Delay(500))", ln)
        if text == "Task" and self.at("."):
            self.no("a Task without 'await' in front of it", ln)
        if text == "new" and self.at("AuthenticationHeaderValue"):
            self.next()
            a = self.args()
            return N("bearer", ln, a=a[0], b=a[1]) if len(a) == 2 else self.no("this AuthenticationHeaderValue", ln)
        if text == "new" and self.text() in self.nets and self.text() not in self.recs:
            n = self.name()
            a, kw = self.args() if self.at("(") else [], {}
            if self.eat("{"):
                while not self.eat("}"):
                    f = self.name()
                    self.need("=")
                    kw[f] = self.expr()
                    if not self.eat(",") and not self.at("}"):
                        self.need("}")
            if n == "HttpClient" and not a and not set(kw) - {"Timeout"} and (not kw or kw["Timeout"].k == "span"):
                return net(ln, "netmake", [], ty=CLIENT, kw=dict(ms=kw["Timeout"].a, per=kw["Timeout"].per) if kw else {})
            if n == "StringContent" and not kw and 1 <= len(a) <= 3 and (len(a) == 1 or a[1].k == "utf8") and (len(a) < 3 or a[2].k == "str" and re.fullmatch(r"[\w.+-]+/[\w.+-]+", a[2].v)):
                return net(ln, "netmake", [], ty=CONTENT, kw=dict(body=a[0], **(dict(kind=a[2].v) if len(a) == 3 else {})))
            if n == "HttpRequestMessage" and len(a) == 2 and not set(kw) - {"Content"}:
                return net(ln, "netmake", [], ty=REQUEST, kw=dict(method=a[0], url=a[1], content=kw.get("Content")))
            self.no(f"this new {n}" + (' (write new StringContent(text, Encoding.UTF8, "application/json"))' if n == "StringContent" else ""), ln)
        return None

    def decl(self):
        const, out = self.eat("const"), []
        ty = None if self.eat("var") else self.type()
        while True:
            ln, name = self.line(), self.name()
            if self.eat("="):
                v = N("list", ln, items=self.args("}")) if self.at("{") else self.expr()
                out.append(N("assign", ln, name=self.declare(name, const, ln), value=v, ty=ty, const=const))
            elif ty:
                out.append(N("declare", ln, name=self.declare(name, False, ln), ty=ty))
            else:
                raise UlfError(f"give '{name}' a starting value", ln)
            if not self.eat(","):
                return out

    def stmt(self):
        ln = self.line()
        if self.eat("foreach"):
            self.need("(")
            ty, first = None, None
            if self.at("KeyValuePair"):
                self.i += self.skip_type(0)
            elif self.at("var") and self.at("(", 1):  # var (key, value)
                self.i += 2
                first = self.name()
                self.need(",")
            elif not self.eat("var"):
                ty = self.type()
            name = self.name()
            if first:
                self.need(")")
            self.need("in")
            xs = self.expr()
            xs = xs.name if xs.k == "var" else xs
            self.need(")")
            self.scopes.append({})
            first = first and self.declare(first, True, ln)
            u = self.declare(name, True, ln)
            rules = self.rules(ln, "invariant")
            r = [N("each", ln, name=u, first=first, xs=xs, body=self.body(), rules=rules, ty=ty)]
            self.scopes.pop()
            return r
        if self.at("using") and self.at("(", 1) and self.view and self.at(".", 3) and self.lookup(self.text(2), ln) == self.view:  # using (v.Row()) { ... }
            self.i += 4
            word = uilib.widget_named("csharp", self.name(), ln)
            if word not in uilib.BOXES or not (self.eat("(") and self.eat(")") and self.eat(")") and self.at("{")):
                uilib.no("this 'using' (write: using (v.Row()) { ... })", ln)
            return uilib.box(ln, word, self.body())
        if self.at("using") and (self.at("var", 1) or self.text(1) in self.nets):  # using var http = new HttpClient();
            self.next()
            r = self.decl()
            self.end()
            if any(x.k != "assign" or not (x.value.k == "input" and x.value.fn in ("netmake", "send")) for x in r):
                self.no("using here (it works for HttpClient, requests and answers)", ln)
            return r
        r = CLike.stmt(self)
        if self.outs:
            self.no("TryGetValue in this place (write it first in an 'if')", ln)
        return r

    def special_stmt(self, ln):
        if self.at("Debug") and self.at(".", 1) and self.text(2) in ("Assert", "Fail"):
            if not self.asserts:
                raise UlfError("Debug.Assert needs the line: using System.Diagnostics;", ln, "import")
            self.i += 2
            f, a = self.name(), self.args()
            if f == "Fail" and len(a) == 1:
                return self.assert_(ln, N("bool", ln, v=False), a[0])
            if f == "Fail" or not 1 <= len(a) <= 2:
                self.no(f"Debug.{f} with these values (write Debug.Assert(condition, \"text\"))", ln)
            return self.assert_(ln, *a, lazy=a[-1].k == "join")  # $"..." is worked out only when it is needed
        if self.at("Console"):
            self.next()
            self.need(".")
            f = self.name()
            err = f == "Error" and self.eat(".")
            f = self.name() if err else f
            if f in ("ReadLine", "ReadKey", "Read"):
                self.no(f"Console.{f} without using its value", ln)
            if f not in ("WriteLine", "Write"):
                self.no(f"Console.{f}", ln)
            a = self.args()
            if len(a) > 1:
                self.no("Console.WriteLine with several values (use $\"{a} {b}\")", ln)
            return [N("print", ln, args=a, end="\n" if f == "WriteLine" else "", err=bool(err))]
        if self.at("Environment") and self.at(".", 1) and self.at("Exit", 2):
            self.i += 3
            a = self.args()
            return [N("exit", ln, value=a[0])] if len(a) == 1 else self.no("this Environment.Exit", ln)

    def string(self, kind, text, ln):
        if kind == "istr":
            return self.interpolate(text[2:-1], ln, r"""(?<!\{)\{((?:"(?:\\.|[^"\\])*"|[^{}"])+)\}(?!\})""")
        return CFront.string(self, kind, text, ln)

    def plain(self, s, ln):
        return unescape(s, ln, self.lang).replace("{{", "{").replace("}}", "}")

    def static(self, ty, f, ln):
        """string.Join(...), char.IsDigit(...), int.Parse(...)"""
        a = self.args()
        exact = bool(a) and a[-1].k == "ordinal"
        if ty == "str" and (f == "CompareOrdinal" and len(a) == 2 or f == "Compare" and len(a) == 3 and exact):
            return N("text", ln, fn="cmp", args=a[:2], sign=True, to="i32")
        if ty == "str" and f == "Join" and len(a) == 2:
            return N("text", ln, fn="glue", args=a)
        if ty == "str" and f == "IsNullOrEmpty" and len(a) == 1:
            empty = N("cmp", ln, op="==", a=N("len", ln, a=a[0]), b=N("int", ln, v=0, ty="i32"))
            return N("logic", ln, op="||", a=N("cmp", ln, op="==", a=a[0], b=N("null", ln)), b=empty) if a[0].k in ("var", "field") else empty
        what = {"IsAsciiDigit": 0, "IsDigit": 0, "IsAsciiLetter": 1, "IsLetter": 1, "IsWhiteSpace": 2, "IsLetterOrDigit": 5, "IsAsciiLetterOrDigit": 5}
        if ty == "char" and len(a) == 1 and (f in what or f in ("ToUpperInvariant", "ToLowerInvariant")):
            code = N("int", ln, v=what.get(f, 3 if "Upper" in f else 4), ty="i64")
            r = N("text", ln, fn="ctype", args=[N("cast", ln, a=a[0], ty="i64"), code], yes=f in what)
            return r if f in what else N("cast", ln, a=r, ty="char")
        if f == "Parse" and ty in INTS and len(a) == 1:
            return N("text", ln, fn="toint", args=a, to=ty)
        if f == "Parse" and ty == "f64" and len(a) == 2 and a[1].k == "invariant":
            return N("text", ln, fn="tofloat", args=a[:1])
        tip = " (add CultureInfo.InvariantCulture, or the answer depends on the computer's language)" if f == "Parse" and ty == "f64" else ""
        self.no(f"{tname(ty, 'csharp')}.{f}{tip}", ln)

    def primary(self, kind, text, ln):
        got = self.web(text, ln) if kind == "id" and not any(text in s for s in self.scopes) else None
        if got:
            return got
        if text == "StringComparison" and self.eat("."):
            self.need("Ordinal")
            return N("ordinal", ln)
        if text == "CultureInfo" and self.eat("."):
            self.need("InvariantCulture")
            return N("invariant", ln)
        if text == "Console" and self.eat("."):
            f = self.name()
            if f == "ReadLine":
                self.args()
                return N("input", ln, fn="line", args=[])
            if f == "In" and self.eat("."):
                self.need("ReadToEnd")
                self.args()
                return N("input", ln, fn="all", args=[])
            self.no(f"Console.{f}", ln)
        if text == "File" and self.eat("."):
            f = self.name()
            one = {"ReadAllText": ("ftext", 1), "ReadAllLines": ("flines", 1), "WriteAllText": ("fwrite", 2), "AppendAllText": ("fappend", 2),
                   "WriteAllLines": ("fputlines", 2), "Exists": ("fisfile", 1), "Delete": ("fremove", 1)}
            a = self.args() if self.at("(") else []
            if f not in one or len(a) != one[f][1]:
                self.no(f"this File.{f} (these work: {', '.join(one)})", ln)
            return N("input", ln, fn=one[f][0], args=a)
        if text == "JsonSerializer" and self.eat("."):
            return self.json(ln)
        if text == "null":
            return N("null", ln)
        if text == "new" and self.at("{"):  # new { name = "x", n = 1 }
            self.next()
            kw = []
            while not self.at("}"):
                if self.kind() == "id" and self.at("=", 1):
                    f = self.name()
                    self.next()
                    kw.append((f, self.expr()))
                else:
                    v, f = self.expr(), self.t[self.i - 1]
                    if v.k not in ("var", "field"):
                        self.no("a value without a name in new { }", ln)
                    kw.append((f[1], v))
                if not self.eat(","):
                    break
            self.need("}")
            return N("anon", ln, kw=kw)
        if text in self.names and self.eat("."):
            f = self.name()
            ty = self.names[text]
            if self.at("("):
                return self.static(ty, f, ln)
            if ty == "str" and f == "Empty":
                return N("str", ln, v="")
            if f in ("MaxValue", "MinValue") and ty in INTS:
                return N("int", ln, v=INTS[ty][f == "MaxValue"], ty=ty)
            self.no(f"{text}.{f}", ln)
        if text == "this" and self.member_of:
            return N("var", ln, name="this")
        if text == "new":
            if self.at("List") or self.at("Dictionary") or self.at("(") or self.at_own():
                return self.create(None if self.at("(") else self.type(), ln)
            if self.eat("["):
                self.need("]")
                return N("list", ln, items=self.args("}"))
            if self.at("string") and self.at("(", 1):
                self.next()
                a = self.args()
                if len(a) == 2:
                    return N("text", ln, fn="times", args=a)
                if len(a) == 1:
                    return N("text", ln, fn="fromunits", args=a)
                self.no("this new string", ln)
            n = self.name()
            el = self.names.get(n) or self.known(n, ln)
            self.need("[")
            n = None if self.at("]") else self.expr()
            self.need("]")
            if self.at("{"):
                return N("list", ln, items=self.args("}"), ty=f"list[{el}]")
            if n is None or el in (None, "void") or plain(el) == "str":
                self.no("this array", ln)
            return N("fill", ln, v=N("zero", ln, ty=el), n=n)
        if text == "Math":
            self.need(".")
            f = self.name()
            if f == "PI":
                return N("float", ln, v=PI, ty="f64")
            a = self.args()
            if f in ("Sqrt", "Floor", "Ceiling", "Truncate") and len(a) == 1:
                fn = {"Ceiling": "ceil", "Truncate": "trunc"}.get(f, f.lower())
                return N("math", ln, fn=fn, a=N("cast", ln, a=a[0], ty="f64"))
            if f == "Abs" and len(a) == 1:
                return N("abs", ln, a=a[0])
            if f in ("Min", "Max") and len(a) == 2:
                return N("minmax", ln, op=f.lower(), a=a[0], b=a[1])
            self.no(f"Math.{f}", ln)
        if text in ("checked", "unchecked", "decimal", "stackalloc"):
            self.no(f"'{text}'", ln)

    def json(self, ln):
        f = self.name()
        if f == "Deserialize" and self.eat("<"):
            ty = self.type()
            self.close_type()
            a = self.args()
            if len(a) == 1:
                return N("input", ln, fn="json", args=a, ty=ty, strict=False, floats=False)
        elif f == "Serialize" and self.at("("):
            self.next()
            v, indent = self.expr(), None
            if self.eat(","):
                words = " ".join(self.text(k) for k in range(8))
                if not words.startswith("new JsonSerializerOptions { WriteIndented = true }"):
                    self.no("these JSON options (only new JsonSerializerOptions { WriteIndented = true } works)", ln)
                self.i += 7
                indent = 2
            self.need(")")
            return N("input", ln, fn="jput", args=[self.json_value(v)], ascii=True, indent=indent)
        self.no("this JSON call (write JsonSerializer.Deserialize<Type>(text) or JsonSerializer.Serialize(value))", ln)

    def json_value(self, v):
        if v.k == "anon":
            return N("jobj", v.line, kw=[(k, self.json_value(x)) for k, x in v.kw])
        return v

    def at_own(self): return self.kind() == "id" and self.text() in self.recs and (self.at("(", 1) or self.at("{", 1))

    def create(self, ty, ln):
        """What follows 'new T' or 'new': (values) and { items } or { Field = value }"""
        a = self.args() if self.at("(") else []
        kw, items, adds = [], [], True
        if self.eat("{"):
            while not self.at("}"):
                if self.eat("["):  # ["key"] = value
                    items.append(self.expr())
                    self.need("]")
                    self.need("=")
                    items.append(self.expr())
                    adds = False
                elif self.at("{") and (ty is None or ty.startswith("dict")):  # { "key", value }
                    items += self.args("}")
                elif self.kind() == "id" and self.at("=", 1):
                    f = self.name()
                    self.need("=")
                    kw.append((f, self.expr()))
                else:
                    items.append(self.expr())
                if not self.eat(","):
                    break
            self.need("}")
        if ty is None:
            return N("new", ln, args=a, kw=kw, items=items, adds=adds)
        if ty.startswith("rec:"):
            return N("make", ln, ty=ty, args=a, kw=kw, rest="default")
        if not composite(ty):
            self.no(f"'new' for {tname(ty, 'csharp')}", ln)
        if a:
            self.no("a size or a copy here (start empty and add the items)", ln)
        return N("dict" if ty.startswith("dict") else "list", ln, items=items, ty=ty, adds=adds)

    def member(self, e, f, ln):
        if f in ("Length", "Count") and not self.at("("):
            return N("len", ln, a=e, f=f)
        if f == "TryGetValue":
            self.need("(")
            key = self.expr()
            self.need(",")
            self.need("out")
            ty = None
            if self.at("var") or self.is_type() and self.kind(1) != "op":
                ty = None if self.eat("var") else plain(self.type())  # when the key is missing it gets 0, whatever the rules of its type say
                name = self.declare(self.name(), False, ln)
            else:
                name = self.lookup(self.name(), ln, True)
            self.need(")")
            self.outs += (N("assign", ln, name=name, value=N("method", ln, obj=e, name="GetValueOrDefault", args=[key]), ty=ty),)
            return N("tryget", ln, obj=e, key=key)
        if f in ("Key", "Value") and e.k == "var" and not self.at("("):
            return N("field", ln, obj=e, f=f)
        return CLike.member(self, e, f, ln)
