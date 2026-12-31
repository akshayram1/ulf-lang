"""Reads .ulf files: splits them into language sections, follows imports between files, and reads each section."""
import ast
import os
import posixpath
import re

from .clike_front import CFront, CsFront, JsFront
from .java_front import JavaFront
from .netlib import SECRET
from .packages import OTHER
from .pkglib import PKGS, inside_only, missing, use_packages
from .py_front import PyFront, py_tree
from . import uilib
from .tree import ALIASES, DROPPED, INTS, JAVA_ACCESS, JAVA_HASHES, JAVA_HOLDERS, JAVA_METHODS, NEWTYPES, OPTIONS, RULED, N, NotYet, Ruled, UlfError, check_name, composite, is_fit, is_opt, plain, walk

NAMES = {"python": "python", "py": "python", "js": "js", "javascript": "js", "c": "c", "c#": "csharp", "csharp": "csharp", "cs": "csharp", "java": "java"}
FRONT = {"python": PyFront, "js": JsFront, "c": CFront, "csharp": CsFront, "java": JavaFront}
OWN = {"math", "sys", "typing", "dataclasses", "json", "os", "os.path", "pathlib", "time", "socket", "urllib.request", "urllib.error", "urllib.parse", "http.client", "concurrent.futures", "hashlib", "asyncio", "functools", "ulf_ui"}  # Python modules that ulf itself knows

# A project is one text: the main file, then every file it uses. Before each used file comes a line with this mark and the file's name.
MARK = "\x01ulf-file "


def pieces(src):
    """[(file name, its first line in the whole text, its text)]. The main file has no name."""
    out, name, start, lines = [], "", 1, src.split("\n")
    at = 0
    for n, line in enumerate(lines):
        if line.startswith(MARK):
            out.append((name, start, "\n".join(lines[at:n])))
            name, start, at = line[len(MARK):], n + 2, n + 1
    return out + [(name, start, "\n".join(lines[at:]))]


def where(src, line):
    """(file name or "", line inside that file) for a line of the whole text."""
    if line and MARK in src:
        for name, start, _ in reversed(pieces(src)):
            if line >= start:
                return name, line - start + 1
    return "", line


def local(src, text):
    """The same sentence, with line numbers of the whole text changed to the lines people see."""
    if MARK not in src:
        return text

    def one(m):
        spots = [where(src, int(n)) for n in re.findall(r"\d+", m.group())]
        files = list(dict.fromkeys(f for f, _ in spots))
        return " and ".join(("lines " if sum(f == g for g, _ in spots) > 1 else "line ") + ", ".join(str(n) for g, n in spots if g == f) + (f" of {f}" if f else "")
                            for f in files)
    return re.sub(r"\blines? \d+(?:(?:, | and )\d+)*", one, text)


def split(src, first=1):
    """[(language, code, its first line)]"""
    sections, cur = [], None
    for n, text in enumerate(src.split("\n"), first):
        m = re.fullmatch(r"use\s+([\w#+.]+)\s*;?\s*", text)
        if m:
            if m.group(1).lower() not in NAMES:
                raise UlfError(f"language '{m.group(1)}' is not supported yet (use python, js, c, csharp or java)", n, "syntax")
            cur = (NAMES[m.group(1).lower()], [], n + 1)
            sections.append(cur)
        elif USE.fullmatch(text):
            if cur:
                cur[1].append("")
        elif cur:
            cur[1].append(text)
        elif text.strip() and not text.startswith(("#", "//")):
            raise UlfError("a .ulf file starts with 'use python', 'use js', 'use c', 'use csharp' or 'use java'", n, "syntax")
    if not sections:
        raise UlfError("a .ulf file needs a line like 'use python'", first, "syntax")
    return [(lang, "\n".join(lines) + "\n", start) for lang, lines, start in sections]


# ---- imports

USE = re.compile(r"use\s+\"([^\"\n]+)\"\s*;?\s*")
JS_IMPORT = re.compile(r"^import\s*(?:type\s*)?(\{[^}]*\}|\*\s*as\s+\w+)\s*from\s*([\"'])(\.{1,2}/[^\"'\n]+)\2", re.M)
JS_PACKAGE = re.compile(r"^import\s*(?:(type\s)\s*)?(?:([\w$]+|\{[^}]*\}|\*\s*as\s+\w+|\w+\s*,\s*\{[^}]*\}|\w+\s*,\s*\*\s*as\s+\w+)\s*from\s*)?([\"'])([^.\"'/\s][^\"'\n\s]*)\3", re.M)
C_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include[ \t]*\"([^\"\n]+)\"", re.M)


class Import:
    """file: the name inside the project. names: {name here: name there}, or None for everything. module: the word before the dot, if any."""
    def __init__(self, file, names, module, line):
        self.file, self.names, self.module, self.line = file, names, module, line


class Pack:
    """An import from pip or npm. name: what the program calls it (None if it only loads it), mod: the package, part: one thing from it, or None for all of it."""
    def __init__(self, lang, name, mod, part, line, load=None, type_only=False):
        self.lang, self.name, self.mod, self.part, self.line, self.load, self.type_only = lang, name, mod, part, line, load or mod, type_only


def js_packs(m, line):
    """The packages of one import line."""
    only, what, mod = bool(m.group(1)), m.group(2) or "", m.group(4)
    if mod in ("fs", "node:fs", uilib.MODULE) or re.fullmatch(r"(node:)?assert(/strict)?", mod):
        return []  # ulf reads and writes files itself, and knows assert
    out = [Pack("js", None, mod, None, line, type_only=only)]
    star, braces = re.search(r"\*\s*as\s+(\w+)", what), re.search(r"\{([^}]*)\}", what)
    first = re.match(r"([\w$]+)", what)
    if first:
        out.append(Pack("js", first.group(1), mod, "default", line, type_only=only))
    if star:
        out.append(Pack("js", star.group(1), mod, None, line, type_only=only))
    if braces:
        for x in filter(None, map(str.strip, braces.group(1).split(","))):
            for here, there in renamed(x).items():
                out.append(Pack("js", here, mod, there, line, type_only=only or x.startswith("type ")))
    return out


def bare(code):
    """The code without /* comments */, on the same lines."""
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group().count("\n"), code, flags=re.S)


def renamed(text):
    out = {}
    for part in text.strip("(){} \t\n").replace("\n", " ").split(","):
        if part.strip():
            m = re.fullmatch(r"(?:type\s+(?!as\b))?(\w+)(?:\s+as\s+(\w+))?", part.strip())
            if not m:
                raise ValueError(part.strip())
            out[m.group(2) or m.group(1)] = m.group(1)
    return out


def imports(name, text, first, has, packs=None):
    """Every import of one file; has(file) says if the project has that file. Names are joined to the folder of this file, or for Python's plain imports to the folder of the main file.
    Imports from pip and npm are added to packs."""
    packs = [] if packs is None else packs
    out, folder = [], posixpath.dirname(name)

    def add(path, names, module, line, base=folder):
        path = re.sub(r"\.(ulf|h|c|js|ts|mjs|py)$", "", path) + ".ulf"
        if path.startswith("/") or "\\" in path:
            raise UlfError("write the path of a used file from this folder, like \"shop/money.ulf\"", line, "import")
        out.append(Import(posixpath.normpath(posixpath.join(base, path)), names, module, line))
    for n, line in enumerate(text.split("\n"), first):
        m = USE.fullmatch(line)
        if m:
            add(m.group(1), None, None, n)
    for lang, code, start in split(text, first):
        at = lambda m: start + bare(code).count("\n", 0, m.start(1))
        if lang == "python":
            try:
                body = py_tree(code).body
            except (SyntaxError, ValueError, RecursionError):
                body = []  # the Python reader reports this properly
            for s in body:
                line = start + s.lineno - 1
                if isinstance(s, ast.Import):
                    for x in s.names:
                        # ulf itself knows only socket.timeout; everything else of it is work for the real Python
                        whole = x.name == "socket" and x.asname is None and re.search(r"\bsocket\.(?!timeout\b)\w", code)
                        if whole or x.name not in OWN and not has(x.name.replace(".", "/") + ".ulf"):
                            packs.append(Pack("python", x.asname or x.name.split(".")[0], x.name if x.asname else x.name.split(".")[0], None, line, x.name))
                        elif x.name not in OWN:
                            if "." in x.name and not x.asname:
                                raise UlfError(f"write 'import {x.name} as ...' or 'from {x.name} import ...' for a file in a folder", line, "import")
                            add(x.name.replace(".", "/"), None, x.asname or x.name, line, "")
                if not isinstance(s, ast.ImportFrom) or not s.level and s.module in OWN | {"__future__"}:
                    continue
                base = posixpath.normpath(posixpath.join(folder, "../" * (s.level - 1))) if s.level else ""
                spot, names = (s.module or "").replace(".", "/"), {x.asname or x.name: x.name for x in s.names}
                at_ = lambda *p: posixpath.normpath(posixpath.join(base, *p)) + ".ulf"
                if not s.level and not has(at_(spot)) and not any(has(at_(spot, t)) for t in names.values()):
                    if "*" in names:
                        raise UlfError("import * from a package is not supported (name what you need, or use: import numpy as np)", line, "unsupported")
                    packs += [Pack("python", h, s.module, t, line) for h, t in names.items()]
                    continue
                inside = {h: t for h, t in names.items() if t != "*" and not (spot and has(at_(spot))) and (not spot or has(at_(spot, t)))}
                for here, there in inside.items():  # from . import helpers, or from shop import helpers where shop is a folder
                    add(posixpath.join(spot, there), None, here, line, base)
                if len(inside) < len(names):
                    add(spot, None if "*" in names else names, None, line, base)
        elif lang == "js":
            for m in JS_PACKAGE.finditer(bare(code)):
                try:
                    packs += js_packs(m, start + bare(code).count("\n", 0, m.start()))
                except ValueError as e:
                    raise UlfError(f"cannot read this import near '{e}'", start + bare(code).count("\n", 0, m.start()), "syntax")
            for m in JS_IMPORT.finditer(bare(code)):
                star = re.fullmatch(r"\*\s*as\s+(\w+)", m.group(1))
                try:
                    add(m.group(3), None if star else renamed(m.group(1)), star and star.group(1), at(m))
                except ValueError as e:
                    raise UlfError(f"cannot read this import near '{e}'", at(m), "syntax")
        elif lang == "c":
            for m in C_INCLUDE.finditer(bare(code)):
                if re.fullmatch(r"ulf_ui(\.h)?", m.group(1)):
                    raise UlfError(uilib.C_WHY, at(m), "unsupported")
                add(m.group(1), None, None, at(m))
    return out


def project(path, read, found=None):
    """The main file and every file it uses, as one text. read(path) gives the text of a file. found gets every use of a package."""
    main = read(path)
    folder, own = os.path.dirname(os.path.abspath(path)), os.path.basename(path)
    if "\x01" in main:
        raise UlfError("this file has a character (code 1) that cannot be in code", 0, "syntax")
    if not re.search(r"^(use\s+\"|from\b|import\b|[ \t]*#[ \t]*include[ \t]*\")", main, re.M):
        return main
    files, todo = {own: main}, [own]
    out, has = [main], lambda file: os.path.isfile(os.path.join(folder, *file.split("/")))

    def fail(name, msg, line=0, code="import"):
        e = UlfError(msg, line, code)
        e.place = (path if name == own else os.path.join(os.path.dirname(path), *name.split("/")), files[name])
        raise e
    found = [] if found is None else found  # (file, package) for everything from pip and npm
    while todo:
        name = todo.pop(0)
        packs = []
        try:
            used = imports(name, files[name], 1, has, packs)
            found += [(name, p) for p in packs]
        except UlfError as e:
            fail(name, e.msg, e.line, e.code)
        for i in used:
            if i.file == own:
                fail(name, f"{own} is the main file, so other files cannot use it. Move what both need into a file of its own", i.line)
            if i.file.startswith("../"):
                fail(name, f"{i.file} is outside the folder of {own}. Keep all files of a project in that folder or below it", i.line)
            if i.file in files:
                continue
            if not has(i.file):
                fail(name, f"there is no file {i.file} in the folder of {own}. (Packages from NuGet cannot be used in ulf)", i.line)
            files[i.file] = read(os.path.join(folder, *i.file.split("/")))
            if "\x01" in files[i.file]:
                fail(i.file, "this file has a character (code 1) that cannot be in code", 0, "syntax")
            todo.append(i.file)
            out += [MARK + i.file, files[i.file]]
    for lang in ("python", "js"):
        need = list(dict.fromkeys(p.load for _, p in found if p.lang == lang and not p.type_only))
        try:
            gone = missing(lang, need, folder) if need else ()
        except UlfError as e:
            fail(*next((name, e.msg, p.line) for name, p in found if p.lang == lang))
        for name, p in found:
            if p.load in gone and p.lang == lang:
                if lang == "python":
                    fail(name, f"there is no file {p.load.replace('.', '/')}.ulf in the folder of {own}, and Python on this computer has no package '{p.load.split('.')[0]}' "
                         f"(to get it: ulf add {OTHER.get(p.load.split('.')[0], p.load.split('.')[0])}, but check the name first: it can differ from the import)", p.line)
                fail(name, f"there is no package '{p.load}' in a node_modules folder here or above (to get it: ulf add npm:{'/'.join(p.load.split('/')[:2 if p.load[0] == '@' else 1])})", p.line)
    return "\n".join(out)


# ---- reading

def carry(x, lang):
    """A constant from another language: the same value, with a type of this language."""
    if x.k == "int":
        ty = "i64" if lang in ("python", "js") and x.ty != "u64" else "i32" if x.ty == "i64" and INTS["i32"][0] <= x.v <= INTS["i32"][1] else x.ty
        return N("int", x.line, v=x.v, ty=ty)
    return N(x.k, x.line, **{k: v for k, v in x.__dict__.items() if k in ("v", "ty")})


RESERVED = {"int", "float", "bool", "str", "list", "dict", "List", "Dict", "Optional", "None", "Map", "Array", "Record", "Promise", "Response", "Dictionary", "Task"}


def second_names(fronts, own_types):
    """Works out what every second name for a type (Month = int) stands for. They may use each other, also across files."""
    todo = []
    for k, mine in enumerate(fronts):
        for _, f, code, start in mine:
            for name, line, read in f.aliases(code, start):
                if name in RESERVED or name in getattr(f, "names", ()) or name in (f.types or ()):
                    raise UlfError(f"'{name}' has a meaning of its own, so it cannot be a new name for a type", line, "name")
                core = own_types[k][name][0]
                ALIASES[core] = None
                todo.append((core, f, line, read))
    while todo:
        wait = []
        for core, f, line, read in todo:
            try:
                ty = read()
            except NotYet as e:
                wait.append((core, f, line, read))
                left = e.args
                continue
            if ty == "void":
                raise UlfError("a second name for 'nothing' is not supported", line, "unsupported")
            if f.contracts.always(line):
                if composite(ty) or ty == "file":
                    what = "a type that can be empty" if is_opt(ty) else "a list" if ty[:4] == "list" else "a dictionary" if ty[:4] == "dict" else "a file" if ty == "file" else "a type with fields"
                    raise UlfError(f"'always' above {what} is not supported yet (it works for numbers, text and true/false; a list can have items of such a type)", line, "unsupported")
                RULED[core] = Ruled(core, plain(ty), ty[4:] if is_fit(ty) else None, f.lang, line)
                ty = "fit:" + core
            ALIASES[core] = ty
        if len(wait) == len(todo):
            raise UlfError(f"the type '{left[0]}' is defined by itself", wait[0][2], "name")
        todo = wait


def parse(src):
    OPTIONS.clear()
    for table in (ALIASES, RULED, NEWTYPES, DROPPED, JAVA_HOLDERS, JAVA_METHODS, JAVA_ACCESS, JAVA_HASHES):
        table.clear()
    for n, line in enumerate(src.split("\n"), 1):
        if SECRET.search(line):
            raise UlfError("there is a secret key in this file. Anyone who gets the file or the program could use it. Read it from an environment variable instead "
                           "(Python: os.environ[\"NAME\"], JavaScript: process.env.NAME, C#: Environment.GetEnvironmentVariable(\"NAME\"), Java: System.getenv(\"NAME\")), and make a new key if this one was shared", n, "secret")
    files = pieces(src)
    many = len(files) > 1
    names = [f[0] for f in files]
    fronts, consts = [], []
    for name, first, text in files:
        mine, values = [], {}
        for lang, code, start in split(text, first):
            f = FRONT[lang]()
            mine.append((lang, f, code, start))
            for k, v in f.scan(code, start).items():
                if k in values:
                    raise UlfError(f"the constant '{k}' is defined twice", v.line, "name")
                values[k] = v
        fronts.append(mine)
        consts.append((lang, values))
    packs = [[] for _ in files]
    used = [imports(name, text, first, names.__contains__, ps) for name, (_, first, text), ps in zip(names, files, packs)]
    if any(packs):
        use_packages()
    for mine, ps in zip(fronts, packs):
        for lang, f, _, _ in mine:
            f.packs = {p.name: p for p in ps if p.name and p.lang == lang}
    types, own_types = {}, []  # own_types: per file {name: (core name, language)}
    for k, mine in enumerate(fronts):
        here = {}
        for lang, f, code, start in mine:
            for n, line in f.type_names(code, start):
                if n in here:
                    raise UlfError(f"the type '{n}' is defined twice", line, "name")
                here[n] = (f"{check_name(n, line)}__m{k}" if k else check_name(n, line), lang)
        own_types.append(here)
    for k, mine in enumerate(fronts):
        seen = dict(own_types[k])
        for i in used[k]:
            there = own_types[names.index(i.file)]
            for here, name in (i.names or {n: n for n in there}).items():
                if name in there:
                    here = f"{i.module}.{here}" if i.module else here
                    if seen.get(here, there[name]) != there[name]:
                        raise UlfError(f"two types are called '{here}' here: one comes from {i.file}", i.line, "name")
                    seen[here] = there[name]
        for lang, f, code, start in mine:
            f.modules = {i.module for i in used[k] if i.module}
            f.recs = {n: core for n, (core, other) in seen.items() if other == lang}
            f.foreign = {n: other for n, (_, other) in seen.items() if other != lang}
    second_names(fronts, own_types)
    if ALIASES:  # now it is known what 'const LIMIT: Month = 5' is
        for k, mine in enumerate(fronts):
            for lang, f, code, start in mine:
                consts[k][1].update(f.scan(code, start))
    for k, mine in enumerate(fronts):
        for lang, f, code, start in mine:
            types.update({own_types[k][n][0]: s for n, s in f.structs(code, start).items()})
    wrong = next((s for s in types.values() for _, t, _ in s.fields for n in re.findall(r"rec:(\w+)", t) if n in types and types[n].error), None)
    if wrong:
        raise UlfError("an error as a field is not supported yet (errors can only be raised and caught)", wrong.line, "unsupported")
    for mine in fronts:
        for _, f, _, _ in mine:
            f.errs = {n: core for n, core in f.recs.items() if core in types and types[core].error}
    wrong = next((s for s in types.values() if s.error[:4] == "rec:" and s.error[4:] not in types), None)
    if wrong:
        raise UlfError("an error class must extend an error", wrong.line, "type")
    types.update(OPTIONS)
    no_loops(types)
    read, contracts = [], False
    for k, mine in enumerate(fronts):
        funcs, tops = [], []
        for lang, f, code, start in mine:
            f.given = {n: carry(v, lang) if other != lang else v for other, vs in [consts[k]] for n, v in vs.items()}
            for i in used[k]:
                there = consts[names.index(i.file)][1]
                for here, name in (i.names or {n: n for n in there}).items():
                    if name in there:
                        f.given[f"{i.module}.{here}" if i.module else here] = carry(there[name], lang)
            fs, body = f.parse(code, start)
            contracts |= f.contracts.any
            funcs += fs
            if k:
                DROPPED.extend((s, lang) for s in body if s.k == "assign" and s.name.split("__u")[0] in f.given and "fit:" in str(s.ty))
                body = [s for s in body if not (s.k == "assign" and s.name.split("__u")[0] in f.given)]
                bad = body[0].line if body else next((x.line for x in fs if x.name == "main"), None)
                if bad:
                    raise UlfError("a file that other files use can only have functions, types and constants (no main code)", bad, "import")
            if body:
                tops.append((lang, body))
            tops += [(lang, None) for x in fs if lang == "c" and x.name == "main"]
        read.append((funcs, tops))
    if many:
        link(names, used, read, [set(c[1]) | set(t) for c, t in zip(consts, own_types)])
    uilib.views([f for fs, _ in read for f in fs], [t for _, ts in read for t in ts])
    waits(read)
    types.update(OPTIONS)
    if any(packs):
        spots = [(s.line, t) for s in types.values() if s.lang for _, t, _ in s.fields if t in PKGS or inside_only(t)] + \
            [(f.line, t) for fs, _ in read for f in fs for t in [f.ret] + [t for _, t in f.params] if inside_only(t)]
        if spots:
            raise UlfError("a value of a package inside a list, a dictionary, a struct, or together with None is not supported yet (a variable or a parameter can hold one)", spots[0][0], "unsupported")
    if any(t for _, ts in read for t in ts) or any(f.name == "main" for fs, _ in read for f in fs):
        for lang in ("js", "python"):
            loads = list({(p.load, p.part if p.load == p.mod else None): N("pkgload", p.line, lang=lang, mod=p.load, part=p.part if p.load == p.mod else None)
                          for ps in packs for p in ps if p.lang == lang and not p.type_only}.values())
            if loads:
                read.insert(0, ([], [(lang, loads)]))
    return [f for fs, _ in read for f in fs], [t for _, ts in read for t in ts], contracts, types


def waits(read):
    """Every call of an async function must be waited for right there: ulf does one thing at a time."""
    late = {f.name: f for fs, _ in read for f in fs if getattr(f, "waits", False)}
    methods = {n.split("__dot_")[1] for n in late if "__dot_" in n}
    for fs, tops in read:
        for lang, body in [(f.lang, f.body) for f in fs] + [t for t in tops if t[1]]:
            last = body[-1] if (lang, body) in tops and lang == "js" and body and body[-1].k == "expr" else None
            for n in walk(body):
                now = getattr(n, "awaited", False) or last is not None and n is last.e  # main(); as the last line of a program
                if n.k == "call" and n.name in late and not now or n.k == "method" and n.name in methods and not now:
                    raise UlfError(f"write 'await' before this call of '{n.name}': in ulf every async function is waited for right where it is called", n.line, "unsupported")
                if n.k == "input" and getattr(n, "wait", False):
                    raise UlfError("write 'await' before this: in ulf every request and pause is waited for right where it is", n.line, "unsupported")
                if n.k == "call" and getattr(n, "awaited", False) and n.name not in late:
                    raise UlfError(f"'{n.name}' is not an async function, so there is nothing to await", n.line, "type")


def no_loops(types):
    """A struct cannot contain itself, not even inside a list or as 'T or nothing': it has a fixed size."""
    inside = {n: {m for _, ty, _ in s.fields for m in re.findall(r"rec:(\w+)", ty)} for n, s in types.items()}
    for n, s in types.items():
        seen, todo = set(), list(inside[n])
        while todo:
            m = todo.pop()
            if m == n:
                raise UlfError(f"the type '{n}' contains itself, which is not supported yet (keep positions in a list instead)", s.line, "unsupported")
            if m not in seen:
                seen.add(m)
                todo += inside.get(m, ())


def link(names, used, read, others):
    """Gives functions of used files their own inner names, and points every call to the right one."""
    own = [{f.name: f"{f.name}__m{k}" if k and "__dot_" not in f.name else f.name for f in fs} for k, (fs, _) in enumerate(read)]
    for k, (funcs, tops) in enumerate(read):
        scope = dict(own[k])
        for i in used[k]:
            j = names.index(i.file)
            for here, name in (i.names or {n: n for n in own[j] if "__dot_" not in n}).items():
                if name not in own[j]:
                    if name in others[j]:
                        continue
                    raise UlfError(f"{i.file} has no function, type or constant '{name}'", i.line, "import")
                here = f"{i.module}.{here}" if i.module else here
                if scope.get(here, own[j][name]) != own[j][name]:
                    raise UlfError(f"two functions are called '{here}' here: one comes from {i.file}", i.line, "name")
                scope[here] = own[j][name]
        for n in walk([f.body for f in funcs] + [b for _, b in tops if b] + [r for f in funcs for r in f.requires + f.ensures]):
            if n.k == "call":
                n.name = scope.get(n.name, n.name)
        for f in funcs:
            f.name = own[k][f.name]
