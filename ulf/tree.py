"""Shared pieces: errors, the untyped tree the front ends build, and the list of types."""
import difflib
import re
from keyword import iskeyword


# A field whose name is no plain word, like "user-name" in JSON, is called key__k757365722d6e616d65_ inside ulf.
KEY = re.compile(r"key__k((?:[0-9a-f]{2})*)_")


def key_name(text):
    """The inner name of the field that a program calls u["user-name"]. A plain word stays as it is."""
    return text if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text) and not INNER.search(text) else f"key__k{text.encode('utf-8', 'surrogatepass').hex()}_"


def key_text(name):
    """The other way round."""
    m = KEY.fullmatch(name)
    return bytes.fromhex(m.group(1)).decode("utf-8", "replace") if m else name


INNER = re.compile(r"__[uhm]\d|__dot_|" + KEY.pattern)


def shown(text):
    """Names as people wrote them: without the suffix of block-scoped names (__u) and of functions from other files (__m)."""
    return KEY.sub(lambda m: key_text(m.group()), re.sub(r"__[umh]\d+", "", text).replace("__dot_", "."))


class UlfError(Exception):
    def __init__(self, msg, line=0, code="type"):
        msg = shown(msg)
        super().__init__(msg)
        self.msg, self.line, self.code = msg, line, code


class N:
    """One node: a kind, a source line, and named fields."""
    def __init__(self, kind, line, **kw):
        self.k, self.line = kind, line
        self.__dict__.update(kw)


def walk(x):
    if isinstance(x, N):
        yield x
        for k, v in list(x.__dict__.items()):
            if k != "done":
                yield from walk(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            yield from walk(v)


class Func:
    touches = None  # (the words of its 'touches' rule, the line of it), see touch.py

    def __init__(self, name, params, ret, body, lang, line, requires=(), ensures=()):
        self.name, self.params, self.ret, self.body = name, params, ret, body
        self.lang, self.line = lang, line
        self.requires, self.ensures = list(requires), list(ensures)


def check_name(name, line):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or INNER.search(name):
        raise UlfError(f"name '{name}' must use only letters, digits and _", line, "syntax")
    return name


# Core types. "big" is a JavaScript bigint and "char" is a C# char; both keep their own printing rules.
INTS = {t: (-(1 << b - 1), (1 << b - 1) - 1) for t, b in (("i8", 8), ("i16", 16), ("i32", 32), ("i64", 64))}
INTS.update({t: (0, (1 << b) - 1) for t, b in (("u8", 8), ("u16", 16), ("u32", 32), ("u64", 64))})
RANGE = dict(INTS, big=INTS["i64"], char=INTS["u16"])
FLOATS = ("f64", "f32")
BITS = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "u8": 8, "u16": 16, "u32": 32, "u64": 64, "big": 64, "char": 16}

SHOWN = {
    "python": {"i64": "int", "f64": "float"},
    "js": {"i64": "int", "f64": "float", "str": "string", "big": "bigint"},
    "c": {"file": "FILE *", "i8": "signed char", "u8": "unsigned char", "i16": "short", "u16": "unsigned short", "i32": "int",
          "u32": "unsigned int", "i64": "long", "u64": "unsigned long", "f32": "float", "f64": "double", "str": "const char *"},
    "java": {"i8": "byte", "i16": "short", "i32": "int", "i64": "long", "f32": "float", "f64": "double", "bool": "boolean", "str": "String"},
    "csharp": {"i8": "sbyte", "u8": "byte", "i16": "short", "u16": "ushort", "i32": "int", "u32": "uint",
               "i64": "long", "u64": "ulong", "f32": "float", "f64": "double", "str": "string"},
}


# Built types are text too: list[T], dict[K,V] (a key type never has a comma) and rec:NAME for a struct.
def composite(ty): return ty[:5] in ("list[", "dict[") or ty[:4] == "rec:"
def parts(ty): return ty[5:-1].split(",", 1)


KEYS = tuple(INTS) + ("str", "char", "big")


class Struct:
    """fields: [(name, type, default value or None)]. value: assigning copies it, as structs do in C and C#."""
    typed = False  # a Python TypedDict: its fields are written u["name"]
    hidden = ()  # C#: fields that JSON does not see, because they are not public properties
    unset = ()  # C#: properties that JSON can read but not fill
    must = ()  # C#: properties that say 'required'
    error = ""  # a type that extends an error: the kind it extends, or rec:NAME for another type of the program
    label = None  # JavaScript: the name an error gives itself with this.name = "..."
    opt = None  # this is 'T or nothing': the type T
    undef = False  # JavaScript: the 'nothing' is undefined, not null
    labels = {}  # C#: {field: its name in JSON}, from [JsonPropertyName("...")]

    def __init__(self, fields, lang, line, value=False, frozen=False):
        self.fields, self.lang, self.line, self.value, self.frozen = fields, lang, line, value, frozen
        seen = set()
        for name, ty, _ in fields:
            HAS == name or VALUE == name or KEY.fullmatch(name) or check_name(name, line)
            if name in seen or ty == "void":
                raise UlfError(f"field '{name}' " + ("is there twice" if name in seen else "cannot be void"), line, "name")
            seen.add(name)
        if fields == []:
            raise UlfError("a type needs at least one field", line, "unsupported")

    def in_json(self, name):
        """What JSON calls this field."""
        return self.labels.get(name, key_text(name))

    def json_twice(self):
        """Two fields with one name in JSON: .NET stops there, and nobody could say which of the two is meant."""
        names = [self.in_json(f) for f, _, _ in self.fields]
        twice = next((n for n in names if names.count(n) > 1), None)
        if twice is not None:
            a, b = [f for f, _, _ in self.fields if self.in_json(f) == twice][:2]
            raise UlfError(f"'{a}' and '{b}' have the same name in JSON: \"{twice}\"", self.line, "name")

    def type_of(self, name): return next((t for n, t, _ in self.fields if n == name), None)


# 'T or nothing' is a struct with two fields: is there a value, and the value. Its name says what T is, so equal types have equal names.
HAS, VALUE = "has__h0", "value__h0"
OPTIONS = {}  # the ones this program uses: {name: Struct}


def optional(ty, undef=False):
    name = f"opt__h{int(undef)}" + ty.encode().hex()
    if name not in OPTIONS:
        s = OPTIONS[name] = Struct([(HAS, "bool", None), (VALUE, ty, None)], "", 0)
        s.opt, s.undef = ty, undef
    return "rec:" + name


def is_opt(ty): return ty[:10] == "rec:opt__h"
def held(ty): return bytes.fromhex(ty[11:]).decode()  # the T of 'T or nothing'


# A second name for a type, like Month = int. With an 'always' rule above it, it is a type of its own while ulf checks types: fit:NAME.
# So nothing gets into it unchecked, not even through a list. After that (see fits.py) only the plain type is left.
class Ruled:
    """A type with 'always' rules. base: the plain type below it, or None for a type with fields: then the rules are about its fields, not about 'value'. up: the ruled type it was made from, or None. rules: [(kind, expression, line)]"""
    def __init__(self, name, base, up, lang, line):
        self.name, self.base, self.up, self.lang, self.line, self.rules = name, base, up, lang, line, []


ALIASES = {}  # {core name: its type, or None while that is not known yet}
RULED = {}  # {core name: Ruled}
NEWTYPES = set()  # Python: the names that were made with NewType, which convert nothing when they are called
JAVA_HOLDERS, JAVA_METHODS, JAVA_ACCESS = set(), set(), set()  # Java: classes that only hold static functions, the names of functions in other types, and the names of record fields
JAVA_HASHES = []  # Java: the lines that make a map without a fixed order
JAVA_BOX = {"int": "Integer", "char": "Character", "long": "Long", "short": "Short", "byte": "Byte", "double": "Double", "float": "Float", "boolean": "Boolean"}
DROPPED = []  # constants of used files that are written into the code everywhere: [(assignment, language)]. Their types still have to be checked


def rule_names(fields):
    """What an 'always' rule above a type can be about: its fields. One that is no plain word is written value["user-name"]."""
    return fields + (["value"] if "value" not in fields and any(KEY.fullmatch(f) or iskeyword(f) for f in fields) else [])


def own_rules(core, struct, rules):
    """'always' rules directly above a type with fields."""
    names = [f for f, _, _ in struct.fields]
    for n in walk([r[1] for r in rules]) if "value" not in names else ():
        if n.k == "idx" and n.obj.k == "var" and n.obj.name == "value" and n.i.k == "str" and key_name(n.i.v) in names:
            name = key_name(n.i.v)
            n.__dict__.clear()
            n.k, n.line, n.name = "var", struct.line, name
    if rules and struct.error:
        raise UlfError("'always' above an error is not supported", rules[0][2], "unsupported")
    if rules:
        RULED[core] = r = Ruled(core, None, None, struct.lang, struct.line)
        r.rules = rules


class NotYet(Exception):
    """This second name stands for a type that is not known yet: (core name, line)."""


def named(core, line=0):
    """The type behind one of the programmer's own type names."""
    if core in ALIASES:
        if ALIASES[core] is None:
            raise NotYet(core, line)
        return ALIASES[core]
    return "rec:" + core


def is_fit(ty): return ty[:4] == "fit:"


def plain(ty):
    """Month -> int. Only the type itself, not what is inside a list."""
    return RULED[ty[4:]].base if is_fit(ty) else ty


def bare(ty):
    """The same type without any rules, also inside lists, dictionaries and 'T or nothing'."""
    if "fit:" not in ty and not is_opt(ty):
        return ty
    if is_fit(ty):
        return plain(ty)
    if is_opt(ty):
        return optional(bare(held(ty)), ty[10] == "1")
    if ty[:5] == "dict[":
        k, v = parts(ty)
        return f"dict[{k},{bare(v)}]"
    return f"list[{bare(ty[5:-1])}]" if ty[:5] == "list[" else ty


def line_of(name):
    """This ruled type and the ones it was made from."""
    out = []
    while name:
        out.append(name)
        name = RULED[name].up
    return out


def looser(ty, want):
    """Is every value of type `ty` surely fine as `want`, because only rules are different? list[Month] can be read as list[int]."""
    if ty == want or is_fit(ty) and (want == plain(ty) or is_fit(want) and want[4:] in line_of(ty[4:])):
        return True
    if is_opt(ty) and is_opt(want) and ty[10] == want[10]:
        return looser(held(ty), held(want))
    if ty[:5] == want[:5] == "list[":
        return looser(ty[5:-1], want[5:-1])
    return ty[:5] == want[:5] == "dict[" and parts(ty)[0] == parts(want)[0] and looser(parts(ty)[1], parts(want)[1])


def tname(ty, lang):
    """The name a programmer of this language would use for a core type."""
    if ty == "err":
        return "an error"
    if is_fit(ty):
        return shown(ty[4:])
    if is_opt(ty):
        el = tname(held(ty), lang)
        if lang == "java":
            return JAVA_BOX.get(el, el) + " that can be null"
        return el + ({"python": " | None", "js": " | undefined" if ty[10] == "1" else " | null"}.get(lang, "?"))
    if ty.startswith("list["):
        el = tname(ty[5:-1], lang)
        el = f"({el})" if " | " in el and lang == "js" else el
        return f"list[{el}]" if lang == "python" else f"{el}[]"
    if ty.startswith("dict["):
        k, v = (tname(t, lang) for t in parts(ty))
        if lang == "java":
            return f"Map<{JAVA_BOX.get(k, k)}, {JAVA_BOX.get(v, v)}>"
        return f"dict[{k}, {v}]" if lang == "python" else f"{'Map' if lang == 'js' else 'Dictionary'}<{k}, {v}>"
    if ty.startswith("rec:"):
        return shown(ty[4:])
    return SHOWN[lang].get(ty, ty)


CONTRACT = re.compile(r"\s*(?:#|//)\s*(requires|ensures|invariant|always|touches)\s*:\s*(.*\S)\s*$")

ALMOST = re.compile(r"\s*(?:#+|//+|/\*+|\*)\s*@?([A-Za-z]{5,11})\b\s*(:?)(.*)$")
BEHIND = re.compile(r"(.*\S.*?)\s(?:#|//|/\*)\s*(requires|ensures|invariant|always|touches)\s*:(.*)$")
CONDITION = re.compile(r"[<>]|[=!]=|\bresult\b|\bold\(")
# 'always' is also an ordinary word, so a comment that starts with it is a rule only when it looks like one.
COMPARES = re.compile(r"(?<![-=<])>|<(?!-)|[=!]=")
ABOUT_VALUE = re.compile(r"\w\(\s*value\b|\bvalue\.\w+\(|[\"']\s+in\s+value\b|^\s*(?:!|not\s+)?value\s*$|\bvalue\s*(?:[<>]|[=!]=)|(?:[<>]|[<>=!]=)\s*value\b")
WORDS = {"and", "or", "not", "true", "false", "True", "False"}


def like_code(text):
    """Is this an expression, and not a sentence? In a sentence two plain words follow each other."""
    pairs = re.findall(r"(?=\b([A-Za-z_]\w*)\s+([A-Za-z_]\w*))", text)
    return bool(COMPARES.search(text)) and all({a, b} & (WORDS | {"in", "is", "if", "else"}) for a, b in pairs)


def only_names(text, names):
    """'ready or not started', where these are fields: a rule without any comparison."""
    words = re.findall(r"\w+", re.sub(r"\b(this|self)\.", "", text))
    return any(w in names for w in words) and all(w in names or w in WORDS for w in words)


# What a function can reach outside its own calculation. A 'touches' rule above a function lists all that is allowed; touch.py finds what is true.
TOUCHES = ("read files", "write files", "network", "environment", "packages", "input", "arguments", "clock", "print", "window", "exit", "parameters")
SHORT = {"files": ("read files", "write files"), "nothing": ()}


def touch_words(text, line):
    """'files, network' as a set of the words in TOUCHES."""
    names = [" ".join(w.split()) for w in text.split(",")]
    for i, w in enumerate(names):
        if w not in TOUCHES and w not in SHORT:
            near = difflib.get_close_matches(w.lower(), TOUCHES + tuple(SHORT), 1, 0.6)
            raise UlfError(f"'touches' does not know '{w}'" + (f" (did you mean '{near[0]}'?)" if near else "") + f". The words are: nothing, files, {', '.join(TOUCHES)}, with commas between them", line, "contract")
        if w in names[:i]:
            raise UlfError(f"'{w}' is in this 'touches' twice", line, "contract")
    if "nothing" in names and len(names) > 1:
        raise UlfError("'touches: nothing' cannot allow anything else", line, "contract")
    return frozenset(t for w in names for t in SHORT.get(w, (w,)))


def like_touches(text):
    """Is this the list of a 'touches' rule, maybe misspelled, and not a sentence?"""
    names = [" ".join(re.findall(r"[a-z]+", w)) for w in re.split(r",|;|&|\band\b", text.lower())]
    return any(difflib.get_close_matches(w, TOUCHES + tuple(SHORT), 1, 0.8) for w in names)


ABOVE = {"invariant": "loop", "always": "type"}


def lost_rule(line):
    """Why this comment looks like a rule but would not be read as one, or None. A rule that is quietly ignored is worse than an error."""
    m = BEHIND.match(line)
    if m and not re.match(r"\s*(#|//|/?\*)", line) and all(m.group(1).count(q) % 2 == 0 for q in "\"'`") and \
            (like_touches(m.group(3)) if m.group(2) == "touches" else (COMPARES.search(m.group(3)) or ABOUT_VALUE.search(m.group(3))) if m.group(2) == "always" else CONDITION.search(m.group(3))):
        return f"this '{m.group(2)}' is not read here: a rule needs its own line, directly above the {ABOVE.get(m.group(2), 'function')}"
    m = ALMOST.match(line)
    if not m:
        return None
    word, colon, rest = m.groups()
    kind = difflib.get_close_matches(word.lower(), ("requires", "ensures", "invariant", "always", "touches"), 1, 0.82)
    if not kind:
        return None
    if kind[0] == "always" and not (like_code(rest) or ABOUT_VALUE.search(rest)):
        return None
    sign = "//" if re.match(r"\s*(/|\*)", line) else "#"
    if colon and word == kind[0] and not rest.strip(" */"):
        return f"this '{word}' is empty. Write the rule behind it, on the same line"
    if (like_touches(rest) or colon and word.lower() == "touches") if kind[0] == "touches" else CONDITION.search(rest):  # an ordinary sentence like "Required: a name" stays a comment
        return f"this looks like a rule, but ulf would not read it. Write '{sign} {kind[0]}: ...', or change the words if it is only a comment"
    return None


class Contracts:
    """'requires', 'ensures', 'invariant', 'always' and 'touches' comments, tied to the next line of code."""
    def __init__(self, src, comment, first=1):
        self.at, self.used, wait = {}, set(), []
        self.words, words = {}, []  # comments like 'always: close the file'. Directly above a type they may still be rules, see always()
        for n, line in enumerate(src.split("\n"), first):
            m = CONTRACT.match(line)
            if m and m.group(1) == "always" and not COMPARES.search(m.group(2)) and not ABOUT_VALUE.search(m.group(2)):
                words.append((m.group(1), m.group(2), n))
                continue
            if m:
                wait.append((m.group(1), m.group(2), n))
                continue
            lost = lost_rule(line)
            if lost:
                raise UlfError(lost, n, "contract")
            if line.strip() and not line.strip().startswith(comment):
                if wait:
                    self.at[n] = wait
                if words:
                    self.words[n] = words
                wait, words = [], []
        self.loose = wait
        self.any = any(c[0] != "touches" for cs in [wait, *self.at.values()] for c in cs)  # is there anything to prove?

    def take(self, line, kinds):
        got = [c for c in self.at.get(line, []) if c[0] in kinds]
        self.used |= {c[2] for c in got}
        return got

    def touches(self, line):
        """The 'touches' rule above the function on this line: (its words, its own line), or None."""
        got = self.take(line, ("touches",))
        if len(got) > 1:
            raise UlfError("a function can have only one 'touches' rule. Put all its words in one line", got[1][2], "contract")
        return (touch_words(got[0][1], got[0][2]), got[0][2]) if got else None

    def always(self, line, names=("value",)):
        """The rules directly above a type. names: what they can be about."""
        for c in self.words.get(line, []):
            if only_names(c[1], names):
                self.at[line] = sorted(self.at.get(line, []) + [c], key=lambda c: c[2])
                self.any = True
        self.words.pop(line, None)
        return [c for c in self.at.get(line, []) if c[0] == "always"]

    def finish(self):
        for kind, _, line in self.loose + [c for cs in self.at.values() for c in cs]:
            if line not in self.used:
                raise UlfError(f"this '{kind}' must sit directly above a {ABOVE.get(kind, 'function')}", line, "contract")


def must(ln, c, text=None):
    """An assert: 'if this is not true, stop'. So the text is worked out only when it is needed, and code behind it may rely on the condition."""
    stop = N("halt", ln, value=text)
    if c.k == "bool" and not c.v or c.k == "int" and c.v == 0 and c.ty == "i32":  # assert(0) in C
        return [stop]
    return [N("if", ln, c=N("not", ln, a=N("truth", ln, a=c)), t=[stop], f=[])]


def literal(x):
    """The plain value of a constant like 60 * 60 or -1.5, as one node, or None."""
    if x.k in ("int", "float", "str", "bool", "null"):
        return x
    if x.k == "neg":
        a = literal(x.a)
        return N(a.k, x.line, v=-a.v, ty=a.ty) if a and a.k in ("int", "float") else None
    if x.k == "bin" and x.op in "+-*":
        a, b = literal(x.a), literal(x.b)
        if a and b and a.k == b.k and a.k in ("int", "float") and a.ty == b.ty:
            v = a.v + b.v if x.op == "+" else a.v - b.v if x.op == "-" else a.v * b.v
            fits = RANGE[a.ty][0] <= v <= RANGE[a.ty][1] if a.k == "int" else abs(v) < float("inf") and a.ty == "f64"
            return N(a.k, x.line, v=v, ty=a.ty) if fits else None
        if a and b and a.k == b.k == "str" and x.op == "+":
            return N("str", x.line, v=a.v + b.v)
    return None
