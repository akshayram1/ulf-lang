"""The type rules that only Java has. Lower (lower.py) asks here when the code is Java."""
from .textlib import CODE
from .tree import BITS, FLOATS, HAS, INTS, JAVA_HASHES, RANGE, N, UlfError, composite, held, is_opt, parts, plain, walk

KEPT = "a list from List.of or Arrays.asList, or a map from Map.of, cannot change, and ulf would lose that here. Make a new one: new ArrayList<>(List.of(...)). This"


class JavaTypes:
    kept = frozenset()  # variables that hold a list or map that cannot change

    # ---- lists and maps that cannot change

    def not_kept(self, line): self.no(KEPT, line)

    def keep(self, s):
        """After an assignment, or before a return."""
        fixed = getattr(s.value, "kept", False) or s.value.k == "var" and s.value.name in self.kept
        if s.k == "return":
            return fixed and not self.free(self.ret) and self.not_kept(s.line)
        if fixed and s.name in self.changed:
            self.not_kept(s.line)
        if fixed:
            self.kept.add(s.name)

    def in_order(self, line):
        if self.lang == "java" and JAVA_HASHES:
            self.no(f"going over a map in a program that uses HashMap or Map.of (line {JAVA_HASHES[0]}): their order depends on hash codes. Write new LinkedHashMap<>() there, which keeps the order in which "
                    "the keys were added. This", line)

    # ---- numbers

    def boxed(self, x, ty, line):
        """A value for an Integer, a Long and so on: Java does not turn an int into a Long there."""
        small = x.op == "const" and x.ty == "i32" and ty in ("i8", "i16", "char") and RANGE[ty][0] <= x.v <= RANGE[ty][1]
        num = lambda t: t in RANGE or t in FLOATS
        if x.ty != plain(ty) and num(x.ty) and num(plain(ty)) and not small:
            self.bad(f"Java does not turn {self.t(x.ty)} into {self.t(self.opt(ty)).split(' ')[0]} by itself" +
                     (" (write an L behind the number)" if x.op == "const" and ty == "i64" else " (write .0 behind the number)" if x.op == "const" and ty == "f64" else f" (add a cast: ({self.t(ty)}) value)"), line)

    def e_jboxed(self, e, want):
        x = self.expr(e.a, want)
        if want and not is_opt(want):
            self.boxed(x, want, e.line)
        return x

    def java_allowed(self, x, want):
        a = x.ty
        if x.op == "const" and a in ("i8", "i16", "char", "i32") and want in ("i8", "i16", "char", "i32"):
            return RANGE[want][0] <= x.v <= RANGE[want][1]
        if a in RANGE and want in FLOATS:
            return True
        if a in RANGE and want in INTS:
            return RANGE[want][0] <= RANGE[a][0] and RANGE[a][1] <= RANGE[want][1]
        return (a, want) == ("f32", "f64")

    def java_shift(self, op, a, b, line):
        """Each side is worked out on its own, and only the low bits of the amount count. >>> works on the bits without a sign."""
        from .lower import X
        a, b = self.promote(a), self.promote(b)
        mid = "u" + a.ty[1:] if op == ">>>" else a.ty
        n = self.fold(X("bits", mid, self.conv(b, mid), X("const", mid, v=BITS[a.ty] - 1), sym="&", line=line))
        return self.conv(self.fold(X("shift", mid, self.conv(a, mid), n, sym=op[:2], line=line)), a.ty)

    def java_choice(self, t, f):
        """c ? 'x' : 0 is a char: a constant int takes the smaller type of the other side."""
        for a, b in ((t, f), (f, t)):
            if a.ty in ("i8", "i16", "char") and b.op == "const" and b.ty == "i32" and RANGE[a.ty][0] <= b.v <= RANGE[a.ty][1]:
                return (a, self.conv(b, a.ty)) if a is t else (self.conv(b, a.ty), a)
        if {t.ty, f.ty} == {"i8", "i16"}:
            return self.conv(t, "i16"), self.conv(f, "i16")
        return t, f

    def is_box(self, e):
        """Is this an object like Integer, and not a plain int?"""
        if e.k == "method" and e.name in ("get", "getOrDefault"):
            return not self.expr(e.obj, None).ty.startswith("rec:")
        return getattr(e, "box", False) or is_opt(self.raw(e).ty)

    def java_cmp(self, e, a, b):
        """== compares objects by their place in memory. equals() is written as a comparison with eq=True."""
        eq, ln = getattr(e, "eq", None), e.line
        obj = lambda x: x.ty == "str" or composite(x.ty)
        if eq is None and e.op in ("==", "!="):
            if obj(a) and not is_opt(a.ty) or obj(b) and not is_opt(b.ty):
                self.no(f"{e.op} on {self.t(a.ty if obj(a) else b.ty)}: Java compares there if it is the very same object, not what is inside. Write a.equals(b). This", ln)
            if self.is_box(e.a) and self.is_box(e.b):
                self.no(f"{e.op} on two boxed values: Java compares there if it is the very same object, so 1000 can differ from 1000. Write a.equals(b). This", ln)
        if eq == "case" and is_opt(a.ty):
            self.empty(a.ty, ln)
        if eq is True:
            if is_opt(a.ty):
                self.empty(a.ty, ln)
            if a.ty in RANGE or a.ty in FLOATS or a.ty == "bool":
                other = held(b.ty) if is_opt(b.ty) else b.ty
                if not self.is_box(e.a):
                    self.bad(f"{self.t(a.ty)} is a plain value and has no equals (write ==)", ln)
                if a.ty in FLOATS:
                    self.no("equals on Double and Float (it differs from == for NaN and -0.0)", ln)
                if a.ty != other:
                    self.no(f"equals on two different types, {self.t(a.ty)} and {self.t(other)}: the answer is always false, which", ln)
            if a.ty[:5] in ("list[", "dict["):
                self.no("equals on lists and maps (compare the items)", ln)
        if is_opt(a.ty) != is_opt(b.ty) and eq is None:  # an Integer that can be null, next to an int
            self.empty(a.ty if is_opt(a.ty) else b.ty, ln)
        return a, b

    # ---- text

    def java_show(self, e, x):
        from .lower import X, is_place
        if e.k == "method" and e.name == "get" and self.is_dict(e.obj):  # the text null when the key is missing
            self.no_calls([e.obj] + e.args, "get", e.line)
            return X("cond", "str", self.dict_has(e.obj, e.args[0], e.line), self.java_words(x, e.line), X("const", "str", v="null", line=e.line), line=e.line)
        if x.ty == "err":
            self.no("printing a whole error, with the package in front of its name (use e.getMessage())", e.line)
        if x.ty.startswith("rec:") and not is_opt(x.ty) or is_opt(x.ty) and composite(held(x.ty)):
            if is_opt(x.ty):
                self.empty(x.ty, e.line)
            if f"{x.ty[4:]}__dot_toString" in self.funcs:
                return self.expr(N("call", e.line, name=f"{x.ty[4:]}__dot_toString", args=[e]), "str")
            if not is_place(x):
                self.no("turning a new object into text (put it in a variable first)", e.line)
        elif is_opt(x.ty) and not is_place(x) and x.op != "cond":
            self.empty(x.ty, e.line)
        return self.java_words(x, e.line)

    def java_words(self, x, line):
        """What String.valueOf gives."""
        from .lower import X
        ty = plain(x.ty)
        if ty == "str":
            return x
        if is_opt(ty):
            empty = X("const", "str", v="null", line=line)
            if x.op == "none":
                return empty
            if x.op == "make":
                return self.java_words(x.a[1], line)
            if x.op == "cond":
                return X("cond", "str", x.a[0], self.java_words(x.a[1], line), self.java_words(x.a[2], line), line=line)
            if composite(held(ty)):
                self.no(f"turning {self.t(ty)} into text", line)
            return X("cond", "str", self.has(x), self.java_words(self.take_out(x), line), empty, line=line)
        if ty.startswith("rec:"):
            s = self.types[ty[4:]]
            if not s.record:
                self.no(f"turning a {self.t(ty)} into text: Java shows a number that changes with every run (write a function String toString() in the class, or make it a record). This", line)
            if f"{ty[4:]}__dot_toString" in self.funcs:
                self.no("turning a record inside a record into text, when it has its own toString", line)
            out = []
            for i, (f, t, _) in enumerate(s.fields):
                out += [X("const", "str", v=(", " if i else self.t(ty) + "[") + f + "=", line=line), self.java_words(X("field", t, x, f=f, line=line), line)]
            return X("join", "str", *out, X("const", "str", v="]", line=line), line=line)
        if ty.startswith("list"):
            self.no("turning a list or an array into text (write a loop; for a list of String: String.join(\", \", list)), which", line)
        if ty.startswith("dict") or ty == "void":
            self.no(f"turning {self.t(ty)} into text" + (" (write a loop over entrySet())" if ty != "void" else ""), line)
        return X("show", "str", x, mode="java", line=line)

    def e_jvalue(self, e, want):
        x = self.expr(e.a, None)
        if x.ty == "list[char]":
            return self.text("fromunits", [x], e.line)
        if getattr(e, "fresh", False) and x.ty != "str":
            self.no("this new String", e.line)
        return self.show(e.a)

    def e_jnew(self, e, want):
        from .lower import X
        x = self.expr(e.a, None) if e.a else X("const", "str", v="", line=e.line)
        if x.ty != "str":
            self.no("new StringBuilder(...) with something that is not text", e.line)
        return x

    def e_jitems(self, e, want):
        """Arrays.toString"""
        from .lower import X
        x = self.expr(e.a, None)
        if x.ty != "list[str]":
            self.no("Arrays.toString for this array (it works for String[]; write a loop for the others)", e.line)
        word = lambda v: X("const", "str", v=v, line=e.line)
        return X("join", "str", word("["), self.text("glue", [word(", "), x], e.line), word("]"), line=e.line)

    def e_jformat(self, e, want):
        """String.format"""
        from .lower import X
        ln, out = e.line, []
        num = lambda v: X("const", "i64", v=v, line=ln)
        for p in e.parts:
            if isinstance(p, str):
                out.append(X("const", "str", v=p, line=ln))
                continue
            flags, width, digits, kind, a = p
            x = self.expr(a, None)
            if is_opt(x.ty) and kind != "s":
                self.empty(x.ty, a.line)
            wrong = lambda what: self.bad(f"%{kind} needs {what}, not {self.t(x.ty)}" + (" (Java stops there)" if kind in "dxf" else " in ulf"), ln)
            if kind == "d":
                if x.ty not in INTS:
                    wrong("a whole number")
                r = X("show", "str", x, mode="java", line=ln)
            elif kind == "f":
                if x.ty not in FLOATS:
                    wrong("a double")
                if digits > 60:
                    self.no("more than 60 decimals", ln)
                if "0" in flags or "," in flags or "+" in flags:
                    self.odd_float(x, ln)
                r = self.text("jfix", [self.conv(x, "f64"), num(digits)], ln)
            elif kind == "x":
                if x.ty not in INTS:
                    wrong("a whole number")
                r = X("hex", "str", self.conv(x, "u" + x.ty[1:]), mode="c", line=ln)
            elif kind == "c":
                if x.ty != "char":
                    wrong("a char")
                r = X("show", "str", x, mode="java", line=ln)
            elif kind == "b":
                if x.ty != "bool":
                    wrong("a boolean")
                r = X("show", "str", x, mode="java", line=ln)
            else:
                r = self.show(a)
            if "," in flags:
                r = self.text("group", [r], ln)
            if "+" in flags:
                least = X("cmp", "bool", x, X("const", x.ty, v=0.0 if x.ty in FLOATS else 0, line=ln), rel=">=", line=ln)
                if x.ty in FLOATS:  # -0.0 keeps its minus
                    least = X("not", "bool", self.text("starts", [r, X("const", "str", v="-", line=ln)], ln), line=ln)
                r = X("join", "str", X("cond", "str", least, X("const", "str", v="+", line=ln), X("const", "str", v="", line=ln), line=ln), r, line=ln)
            if width:
                r = self.text("pad", [r, num(width), num(1 if "-" in flags else 2 if "0" in flags else 0)], ln)
            out.append(r)
        return X("join", "str", *out, line=ln)

    def odd_float(self, x, line):
        """With these flags Java writes infinity and NaN in another way."""
        if x.op != "const":
            self.no("0, + or , together with %f (Java changes its rules there for infinity; use %.2f with a width)", line)

    # ---- Math

    def e_jround(self, e, want):
        from .lower import X
        x = self.num(e.a)
        if x.ty in BITS and x.ty != "i64":
            return self.conv(x, "i32")  # Math.round(float)
        if x.ty == "i64":
            self.no("Math.round of a long (it goes through float)", e.line)
        r = self.text("jround", [self.conv(x, "f64")], e.line)
        if x.ty == "f64":
            return r
        lo, hi = (X("const", "i64", v=v, line=e.line) for v in INTS["i32"])
        r = X("minmax", "i64", X("minmax", "i64", r, lo, fn="max", py=False, line=e.line), hi, fn="min", py=False, line=e.line)
        return self.conv(r, "i32")

    def e_jfloor(self, e, want):
        from .lower import X
        a, b = self.promote(self.num(e.a)), self.promote(self.num(e.b))
        if a.ty not in INTS or b.ty not in INTS:
            self.bad("floorDiv and floorMod need whole numbers", e.line)
        ty = "i32" if a.ty == b.ty == "i32" or e.op == "%" and b.ty == "i32" else "i64"
        return self.conv(X("floordiv" if e.op == "//" else "floormod", "i64", self.conv(a, "i64"), self.conv(b, "i64"), line=e.line), ty, "fit")

    def e_jexact(self, e, want):
        from .lower import X
        a = self.promote(self.num(e.a))
        if e.op == "int":
            if a.ty not in INTS:
                self.bad("toIntExact needs a long", e.line)
            return self.conv(a, "i32", "fit")
        a, b = self.same(a, self.num(e.b), e.line)
        if a.ty not in INTS:
            self.bad("this needs whole numbers", e.line)
        return X("arith", a.ty, a, b, sym=e.op, mode="trap", line=e.line)

    def e_jtyped(self, e, want):
        """Integer.valueOf(x), Integer.toString(x), Character.isDigit(c)"""
        x = self.expr(e.a, None)
        if x.ty == "str" and getattr(e, "parse", False):
            return self.expr(N("text", e.line, fn="toint", args=[e.a], to=e.ty) if e.ty in INTS else N("text", e.line, fn="tofloat", args=[e.a]) if e.ty == "f64" else self.no("valueOf for this text", e.line), want)
        if e.ty == "char" and x.ty != "char" and not is_opt(x.ty):
            self.no(f"this function of Character with {self.t(x.ty)} (it needs a char)", e.line)
        return self.own(e.a, e.ty, "this value")

    def e_jsum(self, e, want): self.no("a function as a value", e.line)
    def e_jswitch(self, e, want): self.no("a switch with a block, a throw or a worked-out value inside another expression (use it right after 'return' or '=')", e.line)
    def e_jopen(self, e, want): self.no("this option here", e.line)

    # ---- lists and maps

    def e_jcopy(self, e, want):
        """new ArrayList<>(other)"""
        from .lower import X, is_place
        want, ln = e.ty or (held(want) if want and is_opt(want) else want), e.line
        if e.a.k == "method" and e.a.name in ("keySet", "values") and not e.a.args and self.is_dict(e.a.obj):
            self.in_order(ln)
            d = self.expr(e.a.obj, None)
            k, el = parts(d.ty)
            if e.a.name == "values" and not self.free(el):
                self.no("a list with second names for the objects of a map", ln)
            return X("dkeys", f"list[{k}]", d, line=ln) if e.a.name == "keySet" else X("dvals", f"list[{el}]", d, line=ln)
        x = self.expr(e.a, want)
        if not x.ty.startswith("list"):
            self.no(f"new ArrayList<>(...) with {self.t(x.ty)} (it works with a list, keySet() and values())", ln)
        if is_place(x) and not self.free(x.ty[5:-1]):
            self.no("copying a list of things that change", ln)
        return X("copy", x.ty, x, line=ln) if is_place(x) else x

    def no_calls(self, nodes, what, line):
        if any(n.k in ("call", "input", "method", "text") and not (n.k == "method" and n.name in ("get", "charAt")) for n in walk(nodes)):
            self.no(f"a call inside {what} (put it in a variable first), which", line)

    def java_stmt(self, s, e):
        """Calls that stand on their own line and change a list or a map. None: not one of those."""
        from .lower import X, S
        if e.k != "method":
            return None
        ty, n, ln = self.expr(e.obj, None).ty, len(e.args), s.line
        if ty.startswith("list"):
            if (e.name, n) == ("set", 2):
                el = ty[5:-1]
                return self.s_set(N("set", ln, target=N("idx", ln, name=e.obj.name if e.obj.k == "var" else None, obj=e.obj, i=e.args[0]), value=N("jboxed", ln, a=e.args[1]) if not is_opt(el) else e.args[1]))
            if (e.name, n) == ("add", 1):
                return self.s_append(N("append", ln, name=e.obj.name if e.obj.k == "var" else None, obj=e.obj, value=N("jboxed", ln, a=e.args[0])))
            if e.name in ("add", "remove", "clear", "sort", "addAll", "forEach", "removeIf"):
                self.no(f".{e.name}({'...' if n else ''}) on a list here (these work: add(x), set(i, x), get(i), size(), contains(x); to take items out, build a new list)", ln)
            return None
        if not ty.startswith("dict"):
            return None
        d = self.expr(e.obj, None)
        k, el = parts(d.ty)
        how = {("put", 2): "set", ("remove", 1): "drop", ("clear", 0): "clear", ("merge", 2): "merge", ("putIfAbsent", 2): "absent"}.get((e.name, n))
        if not how:
            self.no(f".{e.name}(...) on {self.t(d.ty)} here", ln)
        if how == "clear":
            return self.put(ln, d, how)
        key = self.own(N("jboxed", ln, a=e.args[0]), k, "the key")
        to = X("dget", el, d, key, line=ln)
        if how == "drop":
            return self.put(ln, to, how)
        x = self.own(N("jboxed", ln, a=e.args[1]), el, "the value")
        if how in ("merge", "absent"):
            self.no_calls([e.obj] + e.args, e.name, ln)
            has = self.dict_has(e.obj, e.args[0], ln)
            if how == "absent":
                return [S("if", ln, c=X("not", "bool", has, line=ln), t=self.put(ln, to, "set", x), f=[])]
            if el not in ("i32", "i64"):
                self.no("merge on a map without Integer or Long values", ln)
            x = X("cond", el, has, X("arith", el, to, x, sym="+", mode="wrap", line=ln), x, line=ln)
        return self.put(ln, to, "set", x)

    def java_map(self, e, x, want):
        from .lower import X
        n, ln, a = len(e.args), e.line, e.args
        k, el = parts(x.ty)
        key = lambda: self.boxed(self.expr(a[0], k), k, ln)
        if (e.name, n) == ("get", 1):
            key()
            if want and is_opt(want) and plain(held(want)) == plain(el):
                return self.maybe_get(e, x, a[0], self.opt(el))
            return self.dict_get(e.obj, a[0], None, ln)
        if (e.name, n) == ("getOrDefault", 2):
            key()
            self.boxed(self.expr(a[1], el), el, ln)
            return self.dict_get(e.obj, a[0], a[1], ln)
        if (e.name, n) == ("containsKey", 1):
            key()
            return self.dict_has(e.obj, a[0], ln)
        if (e.name, n) == ("isEmpty", 0):
            return X("cmp", "bool", X("size", "i64", x, line=ln), X("const", "i64", v=0, line=ln), rel="==", line=ln)
        if e.name in ("put", "remove", "merge", "clear", "putIfAbsent"):
            self.no(f".{e.name}(...) inside another expression (put it on its own line)", ln)
        self.no(f".{e.name}(...) on a map here (these work: put, get, getOrDefault, containsKey, remove, putIfAbsent, clear, size, isEmpty, merge(key, number, Integer::sum), "
                "and for loops over entrySet(), keySet() and values())", ln)

    def java_method(self, e, x, want):
        """None: the common code knows what to do."""
        from .lower import X
        n, ln, a, ty = len(e.args), e.line, e.args, x.ty
        if ty == "err":
            self.no(f".{e.name}() of an error", ln)
        if ty.startswith("rec:"):
            s = self.types[ty[4:]]
            own = f"{ty[4:]}__dot_{e.name}" in self.funcs
            if e.name == "toString" and not n:
                return self.show(e.obj)
            if not own and not n and s.record and s.type_of(e.name):  # the accessor of a record
                return self.expr(N("field", ln, obj=e.obj, f=e.name), want)
            return None
        if e.name == "toString" and not n:
            if not self.is_box(e.obj) and ty != "str":
                self.bad(f"{self.t(ty)} is a plain value and has no toString (write String.valueOf(x))", ln)
            return self.show(e.obj)
        if e.name in ("size", "length") and not n:
            return self.expr(N("len", ln, a=e.obj, f=e.name), want)
        if ty.startswith("list"):
            if (e.name, n) == ("get", 1):
                if self.expr(a[0], "i32").ty not in ("i32", "i16", "i8", "char"):
                    self.bad("the position must be an int", ln)
                return self.expr(N("idx", ln, name=e.obj.name if e.obj.k == "var" else None, obj=e.obj, i=a[0]), want)
            if (e.name, n) == ("contains", 1):
                el = plain(ty[5:-1])
                self.boxed(self.expr(a[0], el), el, ln)
                return self.contains(x, self.own(a[0], el, "the item"), ln)
            if (e.name, n) == ("isEmpty", 0):
                return X("cmp", "bool", X("size", "i64", x, line=ln), X("const", "i64", v=0, line=ln), rel="==", line=ln)
            if e.name in ("add", "set", "remove"):
                self.no(f".{e.name}(...) inside another expression (put it on its own line)", ln)
        if ty == "str":
            if e.name in ("isEmpty", "isBlank") and not n:
                y = self.text("strip", [x], ln) if e.name == "isBlank" else x
                return X("cmp", "bool", self.text("len", [y], ln), X("const", "i64", v=0, line=ln), rel="==", line=ln)
            vals = [self.expr(i, None) for i in a]
            if e.name in ("contains", "startsWith", "endsWith", "split") and any(v.ty == "char" for v in vals):
                self.bad(f"{e.name} needs text, not a char (write \"x\")", ln)
            if e.name == "replace" and n == 2 and vals[0].ty != vals[1].ty:
                self.bad("replace needs two texts or two chars", ln)
            if e.name == "split" and n == 1:
                return self.java_split(x, vals[0], ln)
        return None

    def java_split(self, x, by, line):
        """The separator is a pattern. ulf knows the plain ones."""
        from .lower import X
        if by.op != "const":
            self.no("split with a text that is not written right here (it is a pattern)", line)
        v, out, i = by.v, "", 0
        if v == "\\s+":
            return self.text("jwords", [x], line)
        while i < len(v):
            if v[i] == "\\" and i + 1 < len(v) and not v[i + 1].isalnum():
                i += 1
            elif v[i] in "\\[](){}.*+?^$|":
                self.no(f"the pattern \"{v}\" in split (these work: plain text like \",\", special characters with two backslashes like \"\\\\|\", and \"\\\\s+\")", line)
            out += v[i]
            i += 1
        if not out:
            self.no("split with an empty text (use toCharArray())", line)
        return self.text("jsplit", [x, X("const", "str", v=out, line=line)], line)
