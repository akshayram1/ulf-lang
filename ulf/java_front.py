"""Reads Java into the shared tree. The grammar is mostly that of C#, so the reader builds on that one.

A class that only holds static functions, like 'public class Main', is a folder for names: its functions are read as if they stood on their own,
and 'main' is the main code. Classes and records with fields are types.

Java has a few traps where code compiles and quietly does something else than it seems. ulf refuses those: == on text and on boxed numbers
compares objects, the order of a HashMap depends on hash codes, and a list from List.of cannot change.
"""
import re

from .argslib import CS_ARGS, give
from .clike_front import TOK, CFront, CLike, CsFront
from .errors import KINDS
from .netlib import net
from .tree import INTS, JAVA_ACCESS, JAVA_HASHES, JAVA_HOLDERS, JAVA_METHODS, KEYS, N, Struct, UlfError, composite, is_opt, literal, optional, plain, walk

JAVA_TOK = re.compile(TOK.pattern.replace(r"\d+\.\d*|\.\d+|\d+)", r"\d[\d_]*\.[\d_]*|\.\d[\d_]*|\d[\d_]*)").replace(r"0[xX][0-9a-fA-F]+", r"0[xX][0-9a-fA-F_]+")
                      .replace(r"(?P<op>\.\.\.|", r"(?P<op>\.\.\.|::|>>>=|"), re.X | re.S)
JAVA_STOPS = {"ArithmeticException": "check for 0 first", "IndexOutOfBoundsException": "check the length first", "ArrayIndexOutOfBoundsException": "check the length first",
              "StringIndexOutOfBoundsException": "check the length first", "NullPointerException": "check for null first", "ClassCastException": "it cannot happen in ulf",
              "NoSuchElementException": "check hasNextLine first", "NegativeArraySizeException": "check the size first", "AssertionError": "use an if", "OutOfMemoryError": "ulf cannot catch it",
              "StackOverflowError": "ulf cannot catch it", "Throwable": "use Exception", "Error": "use Exception", "ConcurrentModificationException": "change the list behind the loop"}
BOXES = {"Integer": "i32", "Long": "i64", "Short": "i16", "Byte": "i8", "Double": "f64", "Float": "f32", "Boolean": "bool", "Character": "char"}
PARSE = {"parseInt": "i32", "parseLong": "i64", "parseShort": "i16", "parseByte": "i8", "parseDouble": "f64"}
CTYPE = {"isDigit": 0, "isLetter": 1, "isAlphabetic": 1, "isWhitespace": 2, "isLetterOrDigit": 5, "toUpperCase": 3, "toLowerCase": 4}
RESERVED = ("get", "add", "put", "set", "remove", "isEmpty", "contains", "charAt", "indexOf", "trim", "strip", "split", "toString", "getKey", "getValue", "keySet", "values", "entrySet",
            "equals", "clear", "repeat", "hashCode", "getMessage", "getClass", "toUpperCase", "toLowerCase", "isBlank", "toCharArray", "substring", "replace")
FORMAT = re.compile(r"%(?:(%)|(n)|([-0,+]*)(\d+)?(?:\.(\d+))?([dsSfcbx]))")


BLOCK = re.compile(r'"""[ \t]*\n((?:[^\\]|\\.)*?)"""|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|//[^\n]*|/\*.*?\*/', re.S)


def text_block(m):
    """Text between three quotes, as a plain text with the same number of lines behind it."""
    if m.group(1) is None:
        return m.group()
    lines = m.group(1).split("\n")
    real = [x for x in lines[:-1] if x.strip()] + lines[-1:]
    cut = min(len(x) - len(x.lstrip()) for x in real)
    text = "\n".join([x[cut:].rstrip() for x in lines[:-1]] + ([lines[-1][cut:]] if lines[-1].strip() else [""]))
    out = re.sub(r'\\.|["\n]', lambda e: {"\\\n": "", '"': '\\"', "\n": "\\n"}.get(e.group(), e.group()), text, flags=re.S)
    return '"' + out + '"' + "\n" * m.group().count("\n")


class JavaFront(CsFront):
    lang = "java"
    tok = JAVA_TOK
    names = {"byte": "i8", "short": "i16", "int": "i32", "long": "i64", "float": "f32", "double": "f64", "boolean": "bool", "char": "char", "String": "str", "void": "void"}
    lists, maps, readers_ = ("List", "ArrayList"), ("Map", "HashMap", "LinkedHashMap"), ("Scanner", "BufferedReader")
    types = frozenset(names) | frozenset(BOXES) | frozenset(lists + maps + readers_) | {
        "StringBuilder", "Object", "Set", "HashSet", "TreeMap", "Optional", "Path", "File", "Random", "LinkedList", "Queue", "Deque", "ArrayDeque", "Stack", "Iterator", "BigDecimal", "BigInteger"}
    nets = {}
    marks = ("static", "public", "private", "protected", "final", "abstract", "sealed", "synchronized")

    # ---- the text, and classes that only hold functions

    def prepare(self, src):
        src = re.sub(r"(?m)^[ \t]*(?:import(?:[ \t]+static)?|package)[ \t]+[\w.]+(?:\.\*)?[ \t]*;", "", src)
        src = BLOCK.sub(text_block, src)
        return re.sub(r"@(?:Override|Deprecated|FunctionalInterface|SuppressWarnings\s*\([^)\n]*\))", lambda m: " " * len(m.group()), src)

    def begin(self, src, first):
        CLike.begin(self, src, first)
        self.asserts, self.ui, self.names_json = True, {}, False
        self.main_code, self.nullable, self.boxes, self.builders, self.readers, self.pairs = None, set(), set(), set(), set(), set()
        self.in_main = self.reads_input = False
        while self.unwrap():
            pass
        self.look_at_types()
        names, t, out = JAVA_HOLDERS, self.t, []
        for i, x in enumerate(t):  # Main.add(1) is add(1)
            if x[0] == "id" and x[1] in names and t[i + 1][1] == "." and t[i + 2][0] == "id" and (not out or out[-1] is None or out[-1][1] != "."):
                if t[i + 3][1] != "(" and self.twice(t[i + 2][1]):
                    self.no(f"two variables with the name '{t[i + 2][1]}', next to {x[1]}.{t[i + 2][1]} (rename one)", x[2])
                out.append(None)
            elif out and out[-1] is None:
                out[-1] = ("op", "\0", 0, False)
            else:
                out.append(x)
        self.t = self.fixed_marks([x for x in out if x[1] != "\0"])

    def parts(self, code):
        """For 'ulf compare': (the class to start, the same code in a form that real Java takes as one file)."""
        self.defines = {}
        flat = BLOCK.sub(lambda m: m.group() if m.group(1) is None else '""' + re.sub(r"[^\n]", " ", m.group()[2:]), code)  # each token stays at its place
        t = self.t = self.lex(self.prepare(flat))
        i, words, loose, main = 0, code.split("\n"), [], None
        spots, pos, short = [], 0, False
        for _, text, line, _ in t[:-1]:  # where each token starts
            pos = max(pos, sum(map(len, words[:line - 1])) + line - 1)
            pos = code.index(text, pos)
            spots.append(pos)
            pos += len(text)
        cuts = []
        while t[i][0] != "eof":  # one piece at the outside after the other
            k = i
            while t[k][0] != "eof" and t[k][1] not in ("{", ";"):
                k += 1
            head = [x[1] for x in t[i:k]]
            end = self.close(k) if t[k][1] == "{" else k
            kind = next((w for w in head if w in ("class", "record", "interface", "enum")), None)
            if not kind or kind == "record" and "(" in head and head.index("(") < head.index("record"):
                loose.append(i)
                if "main" in head and "(" in head:
                    main = "UlfMain"
                    short = head[head.index("(") + 1] == ")"  # void main(), which older Java cannot start
                    if "public" not in head and not short:
                        cuts.append((spots[i], 0, "public "))
            elif main is None and any(t[j][1] == "main" and t[j + 1][1] == "(" for j in range(k, end)):
                main = head[head.index(kind) + 1]
            for j in range(i, k):
                if t[j][1] == "public" and kind:
                    cuts.append((spots[j], 6, ""))
            if "static" not in head and (loose or kind == "class"):
                cuts.append((spots[i], 0, "\0"))
            i = end + 1
        for spot, n, new in sorted(cuts, reverse=True):
            code = code[:spot] + new + code[spot + n:]
        return main or "UlfMain", "class UlfMain {" + code.replace("\0", "static ") + ("\npublic static void main(String[] args) throws Exception { main(); }" if short else "") + "\n}\n" if loose else code.replace("\0", "")

    def close(self, i):
        """The position of the } that belongs to the { at i."""
        depth = 0
        while self.t[i][0] != "eof":
            depth += {"{": 1, "}": -1}.get(self.t[i][1], 0) if self.t[i][0] == "op" else 0
            if not depth:
                return i
            i += 1
        raise UlfError("missing '}'", self.t[i][2], "syntax")

    def twice(self, name):
        """Do two places make a variable with this name?"""
        t = self.t
        return sum(t[i][1] == name and (t[i - 1][0] == "id" and t[i - 1][1] not in ("return", "new", "case", "throw") or t[i - 1][1] in (">", "]")) and t[i + 1][1] in ("=", ";", ",", ")", ":")
                   for i in range(1, len(t) - 1)) > 1

    def members(self, i, end):
        """The pieces directly inside a class: (first token, behind the last token, its marks, the token behind the marks)."""
        t = self.t
        while i < end:
            k = j = i
            while t[k][1] in self.marks:
                k += 1
            value = False
            while j < end and t[j][1] != ";" and (t[j][1] != "{" or value):
                value = value or t[j][1] == "="
                j = self.close(j) + 1 if t[j][1] in ("{", "(") else j + 1
            j = self.close(j) if j < end and t[j][1] == "{" else j
            yield i, j + 1, [x[1] for x in t[i:k]], t[k][1]
            i = j + 1

    def hoist(self, name, k, end):
        """A class with fields can have static functions and constants too. They move behind it, and Name.f(1) finds them there."""
        t, own, out = self.t, [], []
        for a, b, marks, word in self.members(k + 1, end):
            if word not in ("class", "record", "interface", "enum") and "static" in marks:
                out.append((a, b))
            elif word in ("class", "record", "interface", "enum") or [x[1] for x in t[a + len(marks):b]] == [name, "(", ")", "{", "}"] and "private" in marks:
                pass
            else:
                own.append(a)
        if not out or not own and t[k - 1][1] != ")":
            return False
        JAVA_HOLDERS.add(name)
        moved = [x for a, b in out for x in t[a:b]]
        for a, b in reversed(out):
            del t[a:b]
        n = end - len(moved) + 1
        t[n:n] = moved
        return True

    def unwrap(self):
        """Takes away the first class at the outside that has static functions or constants."""
        t, i, start = self.t, 0, 0
        while t[i][0] != "eof":
            if t[i][1] in ("class", "record") and t[i][0] == "id" and t[i + 1][0] == "id" and (t[i][1] == "class" or t[i + 2][1] == "("):
                k = i + 2
                while t[k][1] != "{" and t[k][0] != "eof":
                    k += 1
                if t[k][0] == "eof":
                    return False
                end = self.close(k)
                if self.hoist(t[i + 1][1], k, end):
                    return True
                if t[i][1] == "class" and self.holds(k + 1, end):
                    if k > i + 2:
                        raise UlfError("not supported yet: a class with static functions that extends or implements another type", t[i][2], "unsupported")
                    name, inside = t[i + 1][1], t[k + 1:end]
                    JAVA_HOLDERS.add(name)
                    for j in range(len(inside) - 4):  # private Main() { }
                        if [x[1] for x in inside[j:j + 5]] == [name, "(", ")", "{", "}"] and (not j or inside[j - 1][1] in ("private", "public", "}", ";")):
                            del inside[j - (j > 0 and inside[j - 1][1] in ("private", "public")):j + 5]
                            break
                    self.t = t[:start] + inside + t[end + 1:]
                    return True
                i = end + 1
                start = i
                continue
            if t[i][1] == "{" and t[i][0] == "op":
                i = self.close(i)
            if t[i][1] in ("}", ";"):
                start = i + 1
            i += 1
        return False

    def look_at_types(self):
        """Remembers which functions and record fields the program's own types have: the reader does not know what 'cart.add(5)' is about."""
        t, i = self.t, 0
        while t[i][0] != "eof":
            if t[i][1] in ("class", "record") and t[i][0] == t[i + 1][0] == "id" and (t[i][1] == "class" or t[i + 2][1] == "("):
                name, k = t[i + 1][1], i + 2
                while t[i][1] == "record" and t[k][1] != "{" and t[k][0] != "eof":
                    if t[k][0] == "id" and t[k + 1][1] in (",", ")"):
                        if t[k][1] in RESERVED:
                            self.no(f"a record field with the name '{t[k][1]}' (it is also a function of text, lists or maps)", t[k][2])
                        JAVA_ACCESS.add(t[k][1])
                    k += 1
                while t[k][1] != "{" and t[k][0] != "eof":
                    k += 1
                end = self.close(k)
                k += 1
                while k < end:
                    if t[k][1] == "{" and t[k][0] == "op":
                        k = self.close(k)
                    elif t[k][0] == "id" and t[k + 1][1] == "(" and t[k][1] != name and (t[k - 1][0] == "id" and t[k - 1][1] not in ("new", "return") or t[k - 1][1] in (">", "]")):
                        if t[k][1] in ("equals", "compareTo", "hashCode", "equalsIgnoreCase", "formatted"):
                            self.no(f"your own '{t[k][1]}' (give the function another name)", t[k][2])
                        JAVA_METHODS.add(t[k][1])
                    k += 1
                i = end
            i += 1

    def holds(self, i, end):
        """Is there a static function or constant directly inside?"""
        t = self.t
        while i < end:
            if t[i][1] == "static":
                k = i
                while t[k][1] in self.marks:
                    k += 1
                if t[k][1] not in ("class", "record", "interface", "enum"):
                    return True
            i = self.close(i) + 1 if t[i][1] == "{" and t[i][0] == "op" else i + 1
        return False

    def fixed_marks(self, t):
        """'private static final int MAX = 5;' becomes 'const int MAX = 5;', which is how the others write it."""
        out, i, depth = [], 0, 0
        while i < len(t):
            if not depth and t[i][0] == "id" and t[i][1] in self.marks:
                k = i
                while t[k][1] in self.marks:
                    k += 1
                j = k
                while t[j][0] != "eof" and t[j][1] not in ("(", "{", ";", "="):
                    j += 1
                if t[j][1] == "=" and any(x[1] == "final" for x in t[i:k]):
                    out.append(("id", "const") + t[i][2:])
                    i = k
                    continue
            depth += {"{": 1, "}": -1}.get(t[i][1], 0) if t[i][0] == "op" else 0
            out.append(t[i])
            i += 1
        return out

    def parse(self, src, first=1):
        funcs, top = CLike.parse(self, src, first)
        if self.main_code is not None:
            top = top + (give(self.main_code, CS_ARGS) or [N("if", self.main_line, c=N("bool", self.main_line, v=False), t=[], f=[])])
        return funcs, top

    def top_stmt(self):
        if self.at("const"):
            ln, got = self.line(), self.constant_here()
            if not got:
                self.no("a static value that is not one plain number, text or true/false (make a function that returns it)", ln)
            self.need(";")
            return []
        while self.text() in self.marks:
            self.next()
        if any(self.at(w) for w in ("interface", "enum", "class", "record", "@")):
            self.no(f"'{self.text()}' here")
        if self.is_type():
            self.no("a variable outside a function (use 'static final' for a constant, or give the value to the function)")
        self.no(f"'{self.text()}' outside a function (put it into main)")

    # ---- types

    def alias_end(self): return 0

    def is_func(self):
        k = 0
        while self.kind(k) == "id" and self.text(k) in self.marks:
            k += 1
        if self.at("<", k):
            self.no("a function with type parameters")
        if not self.is_type(k):
            return False
        k = self.skip_type(k)
        return self.kind(k) == "id" and self.at("(", k + 1)

    def at_definition(self):
        k = 0
        while self.kind(k) == "id" and self.text(k) in self.marks:
            k += 1
        return self.text(k + 1) if (self.at("class", k) or self.at("record", k)) and self.kind(k + 1) == "id" and (self.at("class", k) or self.at("(", k + 2) or self.at("<", k + 2)) else None

    def type(self, inner=False):
        ln, n = self.line(), self.name()
        self.builder = self.path = False
        if n == "Path" and not inner and not self.at("["):
            ty, self.path = "str", True
        elif n in BOXES:
            ty = BOXES[n] if inner else optional(BOXES[n])
            if self.at("["):
                self.no(f"{n}[] (use the plain type, like int[], or a List<{n}>)", ln)
        elif n in self.lists:
            self.need("<")
            ty = f"list[{self.item_type()}]"
            self.close_type()
        elif n in self.maps:
            self.need("<")
            k = self.item_type()
            self.need(",")
            v = self.item_type()
            self.close_type()
            if k not in KEYS:
                self.no("a map with these keys (use whole numbers or String)", ln)
            ty = f"dict[{k},{v}]"
        elif n == "StringBuilder":
            if inner:
                self.no("a StringBuilder inside a list or a map (use String)", ln)
            ty, self.builder = "str", True
        elif n in self.readers_:
            self.no(f"a {n} here (make it in the function that reads, like: {n} in = " + ("new Scanner(System.in)" if n == "Scanner" else "new BufferedReader(new InputStreamReader(System.in))") + ")", ln)
        else:
            ty = self.names.get(n) or self.known(n, ln)
            if ty is None:
                tips = {"Set": "a Map<String, Boolean>", "HashSet": "a Map<String, Boolean>", "TreeMap": "a LinkedHashMap", "Object": "the real type", "LinkedList": "an ArrayList"}
                self.no(f"the type '{n}'" + (f" (use {tips[n]})" if n in tips else ""), ln)
        if inner and n in self.names and n not in ("String",) and not self.at("["):
            raise UlfError(f"Java needs a type like {next((b for b, t in BOXES.items() if t == ty), 'Integer')} between < and >, not {n}", ln, "type")
        while self.at("[") and self.at("]", 1):
            self.i += 2
            ty = f"list[{ty}]"
        if "void" in ty and ty != "void":
            self.no("a list of void", ln)
        return ty

    def item_type(self):
        if self.at("?") or self.at(">"):
            self.no("this type between < and > (write the type itself, like List<Integer>)")
        return self.type(True)

    def can_be_null(self, ty, name):
        """Java does not say which texts and objects can be null. ulf looks at the function: a name that is compared with null, or gets null, can be."""
        return optional(ty) if name in self.nullable and not is_opt(ty) and (ty == "str" or composite(ty)) else ty

    def look_for_null(self, start):
        """Names that the function whose { is at `start` compares with null or sets to null. The name 'return' stands for its result."""
        out, t = set(), self.t
        for i in range(start, self.close(start)):
            if t[i][1] == "null" and t[i][0] == "id":
                if t[i - 1][1] in ("==", "!=", "=") and t[i - 2][0] == "id" and t[i - 3][1] != ".":
                    out.add(t[i - 2][1])
                if t[i + 1][1] in ("==", "!=") and t[i + 2][0] == "id" and t[i + 3][1] != ".":
                    out.add(t[i + 2][1])
                j = i
                while t[j][1] not in (";", "{", "}"):
                    j -= 1
                back = any(x[1] == "return" for x in t[j:i])  # also in: if (x) return null;
                if back and t[i - 1][1] in ("return", "?", ":") and t[i + 1][1] in (";", ":"):
                    out.add("return")
                if t[i - 1][1] in ("==", "!=") and t[i - 2][1] == ")":
                    k, depth = i - 2, 0
                    while True:
                        depth += {")": 1, "(": -1}.get(t[k][1], 0)
                        if not depth:
                            break
                        k -= 1
                    if t[k + 1][0] == "id" and t[k + 2][1] == "=":
                        out.add(t[k + 1][1])
                if t[i - 1][1] in ("?", ":") and not back:  # String s = ok ? "x" : null;
                    k = j
                    while k < i and t[k][1] != "=":
                        k += 1
                    if k < i:
                        out.add(t[k - 1][1])
        return out

    def error(self, ln):
        n = self.text()
        if n in JAVA_STOPS and n not in self.errs:
            self.no(f"{n}: ulf stops the program there, and no catch can prevent that ({JAVA_STOPS[n]}). This", ln)
        if self.at(".", 1):
            self.no(f"the error '{n}' with its package (import it, and write the short name)", ln)
        return CLike.error(self, ln)

    def definition(self, read):
        """A record or a class: its fields, and the functions that work with them."""
        name, ln = self.at_definition(), self.line()
        while self.text() in self.marks:
            if self.at("abstract") or self.at("sealed"):
                self.no(f"'{self.text()}' here")
            self.next()
        record = self.next()[1] == "record"
        self.next()
        if self.at("extends") and (self.text(1) in KINDS["java"] or self.text(1) in JAVA_STOPS or self.text(1) in self.recs):
            return self.error_class(name, ln)
        if self.at("extends") or self.at("implements") or self.at("<"):
            self.no("a type that extends or implements another type, or has type parameters")
        fields, funcs, places, made = [], [], [], None
        if record:
            self.need("(")
            while not self.at(")"):
                ty = self.type()
                self.plain_field(ln)
                fields.append((self.name(), ty, None))
                if not self.eat(","):
                    break
            self.need(")")
            made = [f for f, _, _ in fields]
            if self.at("implements"):
                self.no("a type that implements another type")
        self.need("{")
        while not self.eat("}"):
            start, line = self.i, self.line()
            while self.text() in self.marks:
                if self.at("static"):
                    self.no(f"a static function or value in a type with fields (put it outside '{name}')")
                self.next()
            if self.at(name) and (self.at("(", 1) or self.at("{", 1)):
                if record:
                    self.no(f"a constructor in a record (to check values, write '// always: ...' above it)", line)
                if made is not None:
                    self.no("a second constructor", line)
                made, fields = self.constructor(name, fields, line)
                continue
            if self.at("class") or self.at("record") or self.at("interface") or self.at("enum"):
                self.no(f"'{self.text()}' inside a type with fields")
            if not self.is_type():
                raise UlfError(f"expected a type but found '{self.text()}'", line, "syntax")
            k = self.skip_type(0)
            if self.at("(", k + 1):
                places.append((start, self.text(k)))
                while not self.at("{") and not self.at(";"):
                    self.next()
                self.skip_braces()
                continue
            if record:
                self.no("another field inside a record")
            ty = self.type() if read else self.skip_to(k)
            if read:
                self.plain_field(line)
            while True:
                f = self.name()
                default = self.field_start(ty, line) if self.eat("=") else None
                fields.append((f, ty, default))
                if not self.eat(","):
                    break
            self.need(";")
        end = self.i
        if not read:
            core = self.recs[name]
            self.member_of = (core, {f for f, _, _ in fields}, {n for _, n in places})
            for start, _ in places:
                self.i = start
                funcs.append(self.func(core))
            self.member_of, self.i = None, end
        s = Struct(fields, "java", ln, value=False, frozen=record) if read else None
        if s:
            s.record, s.made, s.by_place = record, made, True
        return name, s, funcs

    paths = frozenset()

    def plain_field(self, line):
        if self.builder:
            self.no("a StringBuilder as a field (use String)", line)

    def field_start(self, ty, line):
        return self.braces() if self.at("{") else self.starting(line)

    def constructor(self, name, fields, line):
        """Account(int balance) { this.balance = balance; }: which field gets which value."""
        why = "a constructor that does more than 'this.field = value' (write a function that makes the object)"
        self.next()
        self.need("(")
        ps, types, got, start = [], [], {}, {}
        while not self.at(")"):
            self.eat("final")
            types.append(self.type())
            ps.append(self.name())
            if not self.eat(","):
                break
        self.need(")")
        self.need("{")
        while not self.eat("}"):
            this = self.eat("this") and self.eat(".")
            f = self.name()
            if not self.eat("=") or not this and f in ps:
                self.no(why, line)
            if self.kind() == "id" and self.text() in ps and self.at(";", 1):
                if self.text() in got:
                    self.no(why, line)
                got[self.next()[1]] = f
            else:
                start[f] = self.field_start(None, line)
            self.need(";")
        if set(got) != set(ps):
            self.no("a constructor with a value that no field gets", line)
        rest = [(f, ty, start.get(f, d)) for f, ty, d in fields]
        if not set(got.values()) | set(start) <= {f for f, _, _ in fields}:
            self.no("fields below the constructor (put them above it)", line)
        for p, ty in zip(ps, types):
            if ty != next(t for f, t, _ in fields if f == got[p]) and next(t for f, t, _ in fields if f == got[p]) is not None:
                self.no(f"a constructor whose '{p}' has another type than the field", line)
        return [got[p] for p in ps], rest

    def error_class(self, name, ln):
        """class NotFound extends RuntimeException { NotFound(String message) { super(message); } }"""
        self.next()
        up = "rec:" + self.recs[self.next()[1]] if self.text() in self.recs else self.error(ln)
        self.need("{")
        self.eat("public")
        ok = self.eat(name) and self.eat("(") and self.eat("String")
        p = self.next()[1]
        if not (ok and all(self.eat(w) for w in (")", "{", "super", "(", p, ")", ";", "}", "}"))):
            self.no(f"this error class (write: class {name} extends RuntimeException {{ {name}(String message) {{ super(message); }} }})", ln)
        s = Struct((), "java", ln)
        s.error = up
        return name, s, []

    # ---- functions

    def func(self, owner=None):
        ln = self.line()
        while self.text() in self.marks:
            if self.at("abstract") or self.at("synchronized"):
                self.no(f"'{self.text()}' here")
            self.next()
        ret = self.type()
        if self.builder or self.path:
            self.no("a function that returns a StringBuilder or a Path (return a String)", ln)
        self.paths, name = set(), self.name()
        main = name == "main" and not owner
        start = self.i
        while not self.at("{", 0) and not self.at(";"):
            self.next()
        if self.at(";"):
            self.no("a function without a body", ln)
        self.nullable, self.i = self.look_for_null(self.i), start
        if "return" in self.nullable and ret != "void":
            ret = optional(ret) if not is_opt(ret) else ret
        saved, self.scopes = self.scopes, [{}]
        self.need("(")
        ps = []
        if owner:
            ps, name = [("this", "rec:" + owner)], f"{owner}__dot_{name}"
        while not self.at(")"):
            pl = self.line()
            self.eat("final")
            if not self.is_type():
                self.no(f"'{self.text()}' in parameters", pl)
            boxed, ty = self.text() in BOXES, self.type()
            if self.builder:
                self.no("a StringBuilder as a parameter (give the function a String, and return the new one)", pl)
            if self.at("..."):
                self.no("a parameter that takes any number of values (use a list)", pl)
            path, p = self.path, self.name()
            if main:
                if ty != "list[str]" or ps:
                    self.no("this main (write: public static void main(String[] args))", pl)
                self.scopes[-1][p] = (CS_ARGS, True)
                ps.append((p, ty))
            else:
                ps.append((self.declare(p, False, pl), self.can_be_null(ty, p)))
                boxed and self.boxes.add(ps[-1][0])
                path and self.paths.add(ps[-1][0])
            if not self.eat(","):
                break
        self.need(")")
        if self.eat("throws"):  # Java wants these for some errors. ulf finds out by itself
            while self.next()[1] != "{":
                pass
            self.i -= 1
        self.in_main = main
        f = self.finish_func(name, [] if main else ps, ret, ln)
        self.in_main = False
        f.view = self.view = self.state = None
        self.scopes, f.waits = saved, False
        if not main:
            return f
        if ret != "void" or self.main_code is not None:
            self.no("this main (write: public static void main(String[] args), one time)", ln)
        if f.requires or f.ensures or f.touches:
            raise UlfError("a rule above 'main' is not supported: nobody calls it with values. Put the rule above another function", ln, "contract")
        for n in walk(f.body):
            if n.k == "try" and any(m.k == "return" for m in walk(n)):
                self.no("return inside a try in main", n.line)
        for n in walk(f.body):
            if n.k == "return":  # in main this ends the program
                n.k, n.value = "exit", None
        self.main_code, self.main_line = f.body, ln
        return None

    # ---- statements

    def is_decl(self):
        if self.at("final") or self.at("var") and self.kind(1) == "id":
            return True
        return self.is_type() and not self.at(".", 1) and self.kind(self.skip_type(0)) == "id"

    def braces(self):
        """{1, 2} or {{1, 2}, {3, 4}}"""
        ln, items = self.line(), []
        self.need("{")
        while not self.at("}"):
            items.append(self.braces() if self.at("{") else self.expr())
            if not self.eat(","):
                break
        self.need("}")
        return N("list", ln, items=items)

    def decl(self):
        const, out = self.eat("final"), []
        if self.text() in self.readers_:
            return self.reader()
        boxed = self.text() in BOXES
        ty = None if self.eat("var") else self.type()
        builder, path = ty is not None and self.builder, ty is not None and self.path
        while True:
            ln, name = self.line(), self.name()
            if self.at("["):
                self.no(f"[ ] behind the name (write: int[] {name})", ln)
            t = ty and self.can_be_null(ty, name)
            if builder and is_opt(t):
                self.no("a StringBuilder that can be null", ln)
            if self.eat("="):
                v = self.braces() if self.at("{") else self.expr()
                builds = v.k in ("jnew", "join", "text") and getattr(v, "sb", None) == ""
                if builder and not builds:
                    self.no("a StringBuilder that does not start with 'new StringBuilder(...)'", ln)
                if not ty and v.k == "null":
                    raise UlfError(f"Java needs the type of '{name}' here, not var", ln, "type")
                out.append(N("assign", ln, name=self.declare(name, const, ln), value=v, ty=t, const=const, guess=ty is None))
                if builder or not ty and builds:
                    self.builders.add(out[-1].name)
            elif ty:
                out.append(N("declare", ln, name=self.declare(name, False, ln), ty=t))
                if builder:
                    self.no("a StringBuilder without a starting value", ln)
            else:
                raise UlfError(f"give '{name}' a starting value", ln)
            if boxed:
                self.boxes.add(out[-1].name)
            if path or not ty and self.is_path(out[-1].value):
                self.paths.add(out[-1].name)
            if path and out[-1].k == "assign" and v.k != "cond" and not self.is_path(v):
                self.bad_path(ln)
            if not self.eat(","):
                return out

    def reader(self):
        """Scanner in = new Scanner(System.in); the name then stands for the input."""
        ln, kind = self.line(), self.next()[1]
        name = self.declare(self.name(), True, ln)
        want = ["=", "new", "Scanner", "(", "System", ".", "in", ")"] if kind == "Scanner" else \
            ["=", "new", "BufferedReader", "(", "new", "InputStreamReader", "(", "System", ".", "in", ")", ")"]
        if not all(self.eat(w) for w in want):
            self.no(f"this {kind} (write: {kind} in {' '.join(want).replace(' . ', '.').replace('( ', '(').replace(' )', ')').replace(' (', '(')};)", ln)
        if not self.in_main or len(self.scopes) > 1 or self.reads_input:  # it takes more input than it gives, so what a second one gets depends on luck
            self.no(f"a {kind} here (make one, at the start of main, outside loops and ifs, and give other functions the text)", ln)
        self.reads_input = True
        self.readers.add(name)
        return []

    def for_each(self, ln):
        k = 1 if self.at("final") else 0
        pair = self.at("Map", k) and self.at(".", k + 1)
        j = self.skip_type(k + 2) if pair else k + 1 if self.at("var", k) else self.skip_type(k) if self.is_type(k) else 0
        if not j or self.kind(j) != "id" or not self.at(":", j + 1):
            return None
        self.i += k
        ty, guess, boxed = None, False, self.text() in BOXES
        if pair:
            self.i += j - k
        elif self.eat("var"):
            guess = True
        else:
            ty = plain(BOXES.get(self.text()) or self.type())
            self.i += 1 if boxed else 0
        name = self.name()
        self.need(":")
        xs = self.expr()
        self.need(")")
        entries = xs.k == "method" and xs.name == "entrySet" and not xs.args
        if pair and not entries:
            self.no("this loop over pairs (write: for (Map.Entry<String, Integer> e : map.entrySet()))", ln)
        if xs.k == "method" and not xs.args:
            xs.name = {"entrySet": "entries", "keySet": "keys"}.get(xs.name, xs.name)
        self.scopes.append({})
        u = self.declare(name, True, ln)
        if entries:
            self.pairs.add(u)
        if boxed:
            self.boxes.add(u)
        rules = self.rules(ln, "invariant")
        r = [N("each", ln, name=u, first=None, xs=xs.name if xs.k == "var" else xs, body=self.body(), rules=rules, ty=ty, guess=guess and not entries)]
        self.scopes.pop()
        return r

    def stmt(self):
        ln = self.line()
        if self.at("switch"):
            return self.switch(ln)
        if self.eat("assert"):
            c = self.expr()
            text = self.expr() if self.eat(":") else None
            self.need(";")
            return self.assert_(ln, c, text and N("tostr", ln, a=text), lazy=True)
        if self.at("throw") and self.at("new", 1) and self.at("AssertionError", 2):
            self.i += 3
            a = self.args()
            self.need(";")
            return self.assert_(ln, N("bool", ln, v=False), N("tostr", ln, a=a[0]) if a else None, lazy=True)
        if self.at("try") and self.at("(", 1):
            self.no("try ( ... ) (open it before the try)")
        if self.kind() == "id" and self.at(":", 1) and not self.at("default") or self.text() in ("break", "continue") and self.kind(1) == "id":
            self.no("labels for loops (put the inner loop into a function, or use a boolean)", ln)
        if self.at("synchronized") or self.at("yield") and self.kind(1) == "id" and not self.yields:
            self.no(f"'{self.text()}' here")
        if self.at("yield") and self.yields and self.text(1) not in ("=", ".", "++", "--"):
            self.next()
            v = self.expr()
            self.need(";")
            return [N("yields", ln, value=v)]
        self.returning = self.at("return")  # nobody sees the builder after a return, so there it may change inside the expression
        out = CLike.stmt(self)
        self.returning = False
        return self.chosen(out)

    def simple(self):
        ln, start = self.line(), self.i
        if self.kind() == "id" and self.at(".", 1) and any(self.text() in s for s in self.scopes):
            name = self.lookup(self.text(), ln)
            if name in self.builders:
                got = self.build(name, ln)
                if got:
                    return got
                self.i = start
            if name in self.readers and self.at("close", 2):
                self.i += 3
                self.args()
                return []
        return CLike.simple(self)

    def build(self, name, ln):
        """sb.append(x).append(y); and the other changes of a StringBuilder"""
        self.i += 1
        now = N("var", ln, name=name)
        while self.eat("."):
            f, a = self.name(), None
            if f not in ("append", "reverse", "insert", "setLength"):
                return None
            a = self.args()
            if f == "append" and len(a) == 1:
                now = N("join", ln, parts=(now.parts if now.k == "join" else [now]) + [a[0]])
            elif f == "reverse" and not a:
                now = N("text", ln, fn="rev", args=[now])
            elif f == "insert" and len(a) == 2 and a[0].k == "int" and a[0].v == 0:
                now = N("join", ln, parts=[a[1], now])
            elif f == "setLength" and len(a) == 1:
                now = N("text", ln, fn="jpart", args=[now, N("int", ln, v=0, ty="i64"), a[0]])
            else:
                self.no(f"this .{f}(...) of a StringBuilder", ln)
        if not self.at(";") and not self.at(")") and not self.at(","):
            self.no("this change of a StringBuilder", ln)
        return [N("assign", ln, name=name, value=now, ty="str")]

    def switch(self, ln):
        """A switch is a row of ifs. The value is worked out once."""
        self.next()
        x = self.paren()
        self.uid += 1
        name = f"case__u{self.uid}"
        out, cases = [N("assign", ln, name=name, value=x, ty=None)], []
        self.need("{")
        while not self.eat("}"):
            line, tests, last = self.line(), [], False
            while self.at("case") or self.at("default"):
                if self.next()[1] == "default":
                    last = True
                else:
                    while True:
                        tests.append(N("cmp", line, op="==", a=N("var", line, name=name), b=self.label(line), eq="case"))
                        if not self.eat(","):
                            break
                if self.at("->"):
                    break
                self.need(":")
            if not tests and not last:
                raise UlfError(f"expected 'case' but found '{self.text()}'", line, "syntax")
            if last and tests:
                self.no("'default' together with a case", line)
            self.scopes.append({})
            if self.eat("->"):
                body = self.body() if self.at("{") else self.stmt()
                if any(n.k == "break" for n in self.outer(body)):
                    self.no("break inside 'case ... ->'", line)
            else:
                body, over = [], False
                while not self.at("case") and not self.at("default") and not self.at("}"):
                    if self.at("break") and self.at(";", 1):
                        self.i += 2
                        over = True
                        break
                    if self.at("{"):
                        close = self.close(self.i)
                        self.scopes.append({})
                        self.next()
                        while self.i < close and not self.at("break"):
                            body += self.stmt()
                        if self.eat("break"):
                            self.need(";")
                            over = True
                        self.need("}")
                        self.scopes.pop()
                        if over:
                            break
                        continue
                    body += self.stmt()
                if any(n.k == "break" for n in self.outer(body)):
                    self.no("break in the middle of a case (use an if)", line)
                if not over and not self.at("}") and not (body and body[-1].k in ("return", "raise", "continue", "exit", "halt")):
                    self.no("a case that goes on into the next one (end it with break)", line)
            self.scopes.pop()
            cases.append((tests, last, body, line))
        if any(last for _, last, _, _ in cases[:-1]):
            self.no("'default' before other cases (put it at the end)", ln)
        rest = []
        for tests, last, body, line in reversed(cases):
            if last:
                rest = body
                continue
            c = tests[0]
            for t in tests[1:]:
                c = N("logic", line, op="||", a=c, b=t)
            rest = [N("if", line, c=c, t=body, f=rest)]
        return out + rest

    def outer(self, body):
        """All nodes, but not those inside a loop."""
        for n in body:
            yield n
            if n.k not in ("while", "each", "range"):
                for v in n.__dict__.values():
                    if isinstance(v, list) and v and isinstance(v[0], N):
                        yield from self.outer(v)

    def label(self, line):
        x = literal(self.binary(2))
        return x or self.no("this case (use a plain number, text or character)", line)

    yields = 0

    def chosen(self, out):
        """return switch (x) { ... } and v = switch (x) { ... } with blocks inside: a row of ifs that return, or that set v."""
        last = out[-1] if out else None
        v = getattr(last, "value", None)
        if last is None or last.k not in ("return", "assign") or not isinstance(v, N) or v.k != "jswitch":
            return out
        if last.k == "return":
            return out[:-1] + v.first + self.each_end(v.body, lambda x: N("return", x.line, value=x.value), v.line)
        if getattr(last, "guess", False):
            self.no("var with this switch (write the type)", v.line)
        put = lambda x: N("assign", x.line, name=last.name, value=x.value, ty=None)
        return out[:-1] + v.first + ([N("declare", last.line, name=last.name, ty=last.ty)] if last.ty else []) + self.each_end(v.body, put, v.line)

    def each_end(self, body, put, line):
        """The body with put(yield) in place of every yield. A yield must be the last thing that happens."""
        hits = lambda x: any(n.k == "yields" for n in walk(x))
        for i, n in enumerate(body):
            if n.k == "yields":
                return body[:i] + [put(n)]
            if hits(n):
                if n.k != "if" or hits(n.c):
                    self.no("yield inside a loop or a try", n.line)
                rest = body[i + 1:]
                ends = lambda x: x and (x[-1].k in ("yields", "return", "raise", "exit", "halt") or x[-1].k == "if" and ends(x[-1].t) and ends(x[-1].f))
                sides = [self.each_end(x if ends(x) else x + rest, put, line) for x in (n.t, n.f)]
                return body[:i] + [N("if", n.line, c=n.c, t=sides[0], f=sides[1])]
        if not body or body[-1].k not in ("return", "raise", "exit", "halt"):
            self.no("a block in a switch that does not end with yield", line)
        return body

    def switch_value(self, ln):
        """int days = switch (month) { case 2 -> 28; case 4, 6 -> 30; default -> 31; };"""
        x = self.paren()
        first, blocks = [], False
        if x.k not in ("var", "field"):
            self.uid += 1
            first, blocks = [N("assign", ln, name=f"case__u{self.uid}", value=x, ty=None)], True
            x = N("var", ln, name=f"case__u{self.uid}")
        self.need("{")
        cases, other = [], None
        while not self.eat("}"):
            line, tests = self.line(), []
            if other is not None:
                self.no("'default' before other cases (put it at the end)", line)
            if not self.eat("default"):
                self.need("case")
                while True:
                    tests.append(N("cmp", line, op="==", a=x, b=self.label(line), eq="case"))
                    if not self.eat(","):
                        break
            if not self.eat("->"):
                self.no("this switch that gives a value (write: case 1 -> value;)", line)
            if self.at("{") or self.at("throw"):
                blocks, self.yields = True, self.yields + 1
                self.scopes.append({})
                v = self.body() if self.at("{") else self.stmt()
                self.scopes.pop()
                self.yields -= 1
            else:
                v = self.expr()
                self.need(";")
            if tests:
                cases.append((tests, v, line))
            else:
                other = v
        if other is None:
            self.no("a switch that gives a value without 'default'", ln)
        part = lambda v: v if isinstance(v, list) else [N("yields", v.line, value=v)]
        if blocks:
            other = part(other)
        for tests, v, line in reversed(cases):
            c = tests[0]
            for t in tests[1:]:
                c = N("logic", line, op="||", a=c, b=t)
            if blocks:
                other = [N("if", line, c=c, t=part(v), f=other)]
                continue
            other = N("cond", line, c=c, t=v, f=other)
        return N("jswitch", ln, first=first, body=other) if blocks else other

    def special_stmt(self, ln):
        if self.at("System") and self.at(".", 1) and (self.at("out", 2) or self.at("err", 2)):
            err = self.at("err", 2)
            self.i += 3
            self.need(".")
            f, a = self.name(), self.args()
            if f in ("printf", "format"):
                return [N("print", ln, args=[self.format(a, ln)], end="", err=err)]
            if f == "flush" and not a:
                return []
            if f not in ("println", "print") or len(a) > 1 or f == "print" and not a:
                self.no(f"System.{'err' if err else 'out'}.{f} with these values", ln)
            return [N("print", ln, args=a, end="\n" if f == "println" else "", err=err)]
        if self.at("System") and self.at(".", 1) and self.at("exit", 2):
            self.i += 3
            a = self.args()
            return [N("exit", ln, value=a[0])] if len(a) == 1 else self.no("this System.exit", ln)
        if self.at("Files") and self.at(".", 1) and self.at("deleteIfExists", 2):
            self.i += 3
            a = self.args()
            if len(a) != 1 or not self.is_path(a[0]):
                self.bad_path(ln)
            if a[0].k == "text" and a[0].args[0].k not in ("var", "str"):
                self.no("this deleteIfExists (put the path in a variable first)", ln)
            return [N("if", ln, c=N("input", ln, fn="fexists", args=a), t=[N("expr", ln, e=N("input", ln, fn="fremove", args=a))], f=[])]

    def format(self, a, ln):
        """printf and String.format"""
        if not a or a[0].k != "str":
            self.no("a format that is not a fixed text", ln)
        s, vals, parts, i = a[0].v, a[1:], [], 0
        for m in FORMAT.finditer(s):
            parts.append(s[i:m.start()])
            i = m.end()
            if m.group(1) or m.group(2):
                parts.append("%" if m.group(1) else "\n")
                parts[-1] = (parts[-1],)
                continue
            if not vals:
                raise UlfError("this format has more % codes than values", ln)
            flags, kind = m.group(3), m.group(6)
            if len(set(flags)) < len(flags) or "0" in flags and ("-" in flags or not m.group(4)) or "-" in flags and not m.group(4) or \
                    kind not in "df" and set(flags) - {"-"} - ({"0"} if kind == "x" else set()) or m.group(5) and kind != "f" or kind == "S":
                self.no(f"{m.group()} in this format", ln)
            parts.append((flags, int(m.group(4) or 0), int(m.group(5) or 6), kind, vals.pop(0)))
        parts.append(s[i:])
        if any("%" in p for p in parts if isinstance(p, str)):
            self.no("this format (these work: %d %s %f %.2f %c %b %x %n %%, with a width like %5d or %-10s)", ln)
        if vals:
            raise UlfError("this format has more values than % codes", ln)
        return N("jformat", ln, parts=[p[0] if isinstance(p, tuple) and len(p) == 1 else p for p in parts])

    # ---- values

    def number(self, text, ln):
        if text[-1:] == "_" or "_." in text or "._" in text:
            raise UlfError(f"bad or unsupported number '{text}'", ln, "syntax")
        t = text.lower().replace("_", "")
        m = re.fullmatch(r"(0x[0-9a-f]+|\d+)(l?)", t)
        if not m:
            ty = "f32" if t[-1] == "f" else "f64"
            try:
                return N("float", ln, v=float(t.rstrip("fd")), ty=ty)
            except ValueError:
                raise UlfError(f"bad or unsupported number '{text}'", ln, "syntax")
        if len(m.group(1)) > 1 and m.group(1).isdigit() and t[0] == "0":
            self.no("octal numbers", ln)
        v, bits = int(m.group(1), 0), 64 if m.group(2) else 32
        if v >> bits or t[:2] != "0x" and v > 1 << bits - 1 or t[:2] != "0x" and v == 1 << bits - 1 and not self.minus:
            raise UlfError("this whole number is too big" + (" for an int (write an L behind it)" if bits == 32 else ""), ln)
        return N("int", ln, v=v - (1 << bits) if v >> bits - 1 else v, ty=f"i{bits}")

    minus = returning = path = False  # path: the type that was just read is Path

    def unary(self):
        ln = self.line()
        if self.at("-") and self.kind(1) == "num":
            self.next()
            self.minus = True
            x = self.number(self.next()[1], ln)
            self.minus = False
            lo = INTS[x.ty][0] if x.k == "int" else None
            return N(x.k, ln, v=x.v if x.v == lo else -x.v, ty=x.ty)
        return CLike.unary(self)

    def string(self, kind, text, ln):
        if kind == "tpl":
            raise UlfError("unexpected '`'", ln, "syntax")
        if self.kind() == "str" and text == '""' and self.t[self.i][2] == ln:
            self.no('text between """', ln)
        text = re.sub(r"\\s", " ", text) if "\\s" in text and "\\\\" not in text else text
        return CFront.string(self, kind, text, ln)

    def plain(self, s, ln): return CLike.plain(self, s, ln)

    def first(self):
        """In a type's own functions, x() is the value of the record's field x."""
        if self.member_of and self.kind() == "id" and self.text() in self.member_of[1] and self.at("(", 1) and self.at(")", 2) and self.text() not in self.member_of[2] \
                and not any(self.text() in s for s in self.scopes):
            ln = self.line()
            f = self.next()[1]
            self.i += 2
            return N("field", ln, obj=N("var", ln, name="this"), f=f)
        e = CLike.first(self)
        if e.k == "var" and e.name in self.boxes:
            e.box = True
        if e.k == "var" and e.name in self.readers and not self.at("."):
            self.no("the input as a value", e.line)
        return e

    def primary(self, kind, text, ln):
        if kind != "id" or any(text in s for s in self.scopes):
            return None
        if text == "null":
            return N("null", ln)
        if text == "this" and self.member_of:
            return N("var", ln, name="this")
        if text == "switch":
            return self.switch_value(ln)
        if text == "new":
            return self.make(ln)
        if self.at("::") or self.at("->"):
            self.no("a function as a value", ln)
        if not self.eat("."):
            return None
        if text == "System" and self.at("getenv"):
            self.next()
            a = self.args()
            return net(ln, "env", a, how="maybe") if len(a) == 1 else self.no("this getenv", ln)
        if text in ("Path", "Paths"):
            f, a = self.name(), self.args()
            return N("text", ln, fn="jpath", args=a) if f in ("of", "get") and len(a) == 1 else self.no(f"this {text}.{f} (write Path.of(\"notes.txt\"))", ln)
        if text in BOXES and self.text() in ("MAX_VALUE", "MIN_VALUE") and BOXES[text] in INTS:
            return N("int", ln, v=INTS[BOXES[text]][self.next()[1] == "MAX_VALUE"], ty=BOXES[text])
        if text == "Math" and self.eat("PI"):
            return N("float", ln, v=3.141592653589793, ty="f64")
        if text in ("Math", "Files", "Arrays", "List", "Map", "String") or text in BOXES:
            f = self.name()
            if not self.at("("):
                self.no(f"{text}.{f}", ln)
            return getattr(self, "of_" + (text.lower() if text not in BOXES else "box"))(f, self.args(), ln, text) or self.no(f"{text}.{f} with these values", ln)
        if text in self.types or text in ("Collections", "Objects", "Stream", "IntStream", "Collectors", "LocalDate", "Instant", "Duration", "HttpClient", "Thread", "System"):
            self.no(f"{text}.{self.text()}", ln)
        self.i -= 1
        return None

    def of_math(self, f, a, ln, _):
        n = len(a)
        if f in ("sqrt", "floor", "ceil") and n == 1:
            return N("math", ln, fn=f, a=N("cast", ln, a=a[0], ty="f64"))
        if f == "abs" and n == 1:
            return N("abs", ln, a=a[0])
        if f in ("min", "max") and n == 2:
            return N("minmax", ln, op=f, a=a[0], b=a[1])
        if f == "round" and n == 1:
            return N("jround", ln, a=a[0])
        if f in ("floorMod", "floorDiv") and n == 2:
            return N("jfloor", ln, op="//" if f == "floorDiv" else "%", a=a[0], b=a[1])
        if f in ("addExact", "subtractExact", "multiplyExact") and n == 2:
            return N("jexact", ln, op={"a": "+", "s": "-", "m": "*"}[f[0]], a=a[0], b=a[1])
        if f == "toIntExact" and n == 1:
            return N("jexact", ln, op="int", a=a[0], b=None)

    def is_path(self, e): return e.k == "text" and e.fn == "jpath" or e.k == "var" and e.name in self.paths

    def bad_path(self, ln): raise UlfError('Java needs a Path here: write Path.of("notes.txt"), not only the text', ln, "type")

    def of_files(self, f, a, ln, _):
        more = 0
        if a and not self.is_path(a[0]):
            self.bad_path(ln)
        while f == "writeString" and len(a) > 2 and a[-1].k == "jopen":
            more |= a.pop().v
        if more not in (0, 3):
            self.no("these options (write: StandardOpenOption.CREATE, StandardOpenOption.APPEND)", ln)
        one = {("readString", 1): "ftext", ("readAllLines", 1): "flines", ("writeString", 2): "fappend" if more else "fwrite", ("write", 2): "fputlines", ("exists", 1): "fexists",
               ("isRegularFile", 1): "fisfile", ("delete", 1): "fremove"}.get((f, len(a)))
        return N("input", ln, fn=one, args=a) if one else None

    def of_arrays(self, f, a, ln, _):
        if f == "asList":
            return N("list", ln, items=a, kept=True, boxed=True)
        if f == "toString" and len(a) == 1:
            return N("jitems", ln, a=a[0])

    def of_list(self, f, a, ln, _):
        if f == "of":
            return N("list", ln, items=a, kept=True, boxed=True)

    def of_map(self, f, a, ln, _):
        if f == "of" and len(a) % 2 == 0:
            JAVA_HASHES.append(ln)
            return N("dict", ln, items=a, adds=True, kept=True, boxed=True)

    def of_string(self, f, a, ln, _):
        if f == "valueOf" and len(a) == 1:
            return N("jvalue", ln, a=a[0])
        if f == "format":
            return self.format(a, ln)
        if f == "join" and len(a) == 2:
            return N("text", ln, fn="glue", args=a)
        if f == "join" and len(a) > 2:
            return N("text", ln, fn="glue", args=[a[0], N("list", ln, items=a[1:], ty="list[str]")])

    def of_box(self, f, a, ln, box):
        ty = BOXES[box]
        if PARSE.get(f) == ty and len(a) == 1:
            return N("text", ln, fn="toint", args=a, to=ty) if ty != "f64" else N("text", ln, fn="tofloat", args=a)
        if f == "parseBoolean" and box == "Boolean" and len(a) == 1:
            return N("cmp", ln, op="==", a=N("text", ln, fn="lower", args=a), b=N("str", ln, v="true"), eq=True)
        if f == "toString" and len(a) == 1:
            return N("tostr", ln, a=N("jtyped", ln, a=a[0], ty=ty))
        if f == "valueOf" and len(a) == 1:
            return N("jtyped", ln, a=a[0], ty=ty, parse=True, box=True)
        if box == "Character" and f in CTYPE and len(a) == 1:
            r = N("text", ln, fn="ctype", args=[N("cast", ln, a=N("jtyped", ln, a=a[0], ty="char"), ty="i64"), N("int", ln, v=CTYPE[f], ty="i64")], yes=f[:2] == "is")
            return r if f[:2] == "is" else N("cast", ln, a=r, ty="char")

    def make(self, ln):
        """What follows 'new'."""
        n = self.text()
        if n in self.recs and self.at("(", 1):
            ty = self.type()
            return N("make", ln, ty=ty, args=self.args(), kw=[], rest="default")
        if n == "StringBuilder" and self.at("(", 1):
            self.next()
            a = self.args()
            if len(a) > 1:
                self.no("this new StringBuilder", ln)
            return N("jnew", ln, a=a[0] if a and a[0].k != "int" else None, sb="")
        if n in self.lists or n in self.maps:
            kind = self.next()[1]
            if kind in ("List", "Map"):
                self.no(f"'new {kind}' (write new {'ArrayList' if kind == 'List' else 'LinkedHashMap'}<>())", ln)
            ty = None
            if not self.eat("<"):
                self.no(f"new {kind} without <>", ln)
            if not self.eat(">"):
                self.i -= 2
                ty = self.type()
            if kind == "HashMap":
                JAVA_HASHES.append(ln)
            a = self.args()
            if self.at("{"):
                self.no("{ } behind new", ln)
            if len(a) > 1 or a and kind not in self.lists:
                self.no(f"this new {kind} (start empty and add the items)", ln)
            if a:
                return N("jcopy", ln, a=a[0], ty=ty)
            return N("list" if kind in self.lists else "dict", ln, items=[], ty=ty, adds=False) if ty else N("new", ln, args=[], kw=[], items=[], adds=False)
        if n == "String" and self.at("(", 1):
            self.next()
            a = self.args()
            return N("jvalue", ln, a=a[0], fresh=True) if len(a) == 1 else self.no("this new String", ln)
        if self.kind(1) == "op" and self.at("[", 1) and self.is_type():
            el = self.names.get(n) or self.known(n, ln)
            if n in BOXES:
                self.no(f"{n}[] (use the plain type, like int[], or a List<{n}>)", ln)
            self.next()
            sizes, deep = [], 0
            while self.eat("["):
                if not self.at("]"):
                    if len(sizes) < deep:
                        self.need("]")
                    sizes.append(self.expr())
                self.need("]")
                deep += 1
            ty = "list[" * deep + el + "]" * deep
            if self.at("{") and not sizes:
                r = self.braces()
                r.ty = ty
                return r
            if not sizes or len(sizes) < deep:
                self.no("an array without all its sizes", ln)
            if el == "str" or composite(el) or is_opt(el):
                self.no("an array of empty places (they would all be null; use an ArrayList, or give the values)", ln)
            return self.grid(ln, sizes, el)
        self.no(f"new {n}", ln)

    def grid(self, ln, sizes, el):
        """new int[2][3]: a loop that adds one new row after the other"""
        if len(sizes) == 1:
            return N("fill", ln, v=N("zero", ln, ty=el), n=sizes[0])
        if any(literal(s) is None and s.k != "var" and not (s.k == "len" and s.a.k == "var") for s in sizes):
            self.no("these sizes (put them in variables first)", ln)
        self.uid += 2
        rows, at = f"rows__u{self.uid}", f"at__u{self.uid - 1}"
        inner = self.grid(ln, sizes[1:], el)
        loop = N("each", ln, name=at, first=None, xs=N("fill", ln, v=N("zero", ln, ty="i32"), n=sizes[0]), body=[N("append", ln, name=rows, value=inner)], rules=[], ty=None)
        return N("compr", ln, name=rows, loop=loop)

    def postfix(self):
        e = CLike.postfix(self)
        if self.at("instanceof") and not (e.k == "var" and e.name in self.caught):
            self.no("instanceof here (it works for caught errors)")
        return e

    def member(self, e, f, ln):
        """e.f or e.f(...)"""
        if f in ("class",):
            self.no(f".{f}", ln)
        if e.k == "var" and e.name in self.readers:
            return self.read(f, ln)
        if not self.at("("):
            if f == "length":
                return N("len", ln, a=e, f=f)
            return N("field", ln, obj=e, f=f)
        a = self.args()
        n = len(a)
        if self.is_path(e):
            return N("jvalue", ln, a=e) if f == "toString" and not n else self.no(f".{f}() of a Path (work with the String, and use Path.of(text) only where you open the file)", ln)
        if e.k == "var" and e.name in self.caught:
            if f == "getMessage" and not n:
                return N("field", ln, obj=e, f="Message")
            if f == "getClass" and not n and self.eat(".") and self.eat("getSimpleName") and self.eat("(") and self.eat(")"):
                return N("field", ln, obj=N("method", ln, obj=e, name="GetType", args=[]), f="Name")
            self.no(f".{f}() of an error (these work: getMessage(), getClass().getSimpleName())", ln)
        if e.k == "var" and e.name in self.pairs and f in ("getKey", "getValue") and not n:
            return N("field", ln, obj=e, f=f[3:], box=True)
        if e.k == "var" and e.name in self.builders and self.returning and f in ("append", "reverse"):
            e.sb = ""
        if e.k == "var" and e.name in self.builders and not self.returning and f in ("append", "reverse", "insert", "setLength", "deleteCharAt", "delete", "replace", "setCharAt"):
            self.no("changing a StringBuilder inside another expression (put it on its own line)", ln)
        if getattr(e, "sb", None) == "":  # new StringBuilder(s).reverse().toString()
            if f == "append" and n == 1:
                return N("join", ln, parts=[e, a[0]], sb="")
            if f == "reverse" and not n:
                return N("text", ln, fn="rev", args=[e], sb="")
            if f == "toString" and not n:
                return N("tostr", ln, a=e)
        if e.k == "var" and e.name in self.builders and f in ("equals", "compareTo"):
            self.no("comparing a StringBuilder (use its toString())", ln)
        if f == "equals" and n == 1:
            return N("cmp", ln, op="==", a=e, b=a[0], eq=True)
        if f == "equalsIgnoreCase" and n == 1:
            return N("cmp", ln, op="==", a=N("text", ln, fn="lower", args=[e]), b=N("text", ln, fn="lower", args=a), eq=True)
        if f == "compareTo" and n == 1:
            return N("text", ln, fn="cmp", args=[e, a[0]], sign=True, to="i32")
        if f == "formatted":
            return self.format([e] + a, ln)
        if f in JAVA_ACCESS and f not in JAVA_METHODS and not n:  # the accessor of a record: p.x()
            return N("field", ln, obj=e, f=f)
        if f in ("length", "size") and not n and f not in JAVA_METHODS:
            return N("len", ln, a=e, f=f)
        if f == "add" and n == 1 and f not in JAVA_METHODS:
            return N("push", ln, name=e.name if e.k == "var" else None, obj=e, value=N("jboxed", ln, a=a[0]))
        if f == "merge" and n == 3 and a[2].k == "jsum":
            return N("method", ln, obj=e, name="merge", args=a[:2], alters=True)
        return N("method", ln, obj=e, name=f, args=a, alters=f in ("put", "remove", "putIfAbsent", "add"))

    def read(self, f, ln):
        a = self.args() if self.at("(") else [None]
        if f in ("nextLine", "readLine") and not a:
            return N("input", ln, fn="line", args=[], maybe=f == "readLine")
        if f == "hasNextLine" and not a:
            return N("input", ln, fn="more", args=[])
        self.no(f".{f}() of the input" + (" (write: Integer.parseInt(in.nextLine().trim()))" if f in ("nextInt", "nextDouble", "nextLong", "next") else ""), ln)

    def expr(self):
        if self.at("Integer") and self.at("::", 1) and self.at("sum", 2) or self.at("Long") and self.at("::", 1) and self.at("sum", 2):
            ln = self.line()
            self.i += 3
            return N("jsum", ln)
        if self.at("StandardOpenOption") and self.at(".", 1):
            self.i += 2
            ln, f = self.line(), self.name()
            return N("jopen", ln, v={"CREATE": 1, "APPEND": 2}.get(f) or self.no(f"StandardOpenOption.{f}", ln))
        if self.kind() == "id" and self.at("->", 1) or self.at("(") and (self.at(")", 1) and self.at("->", 2) or self.kind(1) == "id" and (self.at(",", 2) or self.at(")", 2) and self.at("->", 3))):
            self.no("a function as a value (x -> ...)")
        return CLike.expr(self)
