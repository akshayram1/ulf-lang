"""The ulf command."""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from . import __version__
from .argslib import ARGS_WHY
from .cache import Cache, build_key, own_code, proof_key, sha
from .iolib import FILE_WHY, JSON_WHY
from .netlib import NET_WHY, c_code, hide
from .pkglib import PKG_PACKAGE, PKG_WHY, pkg_c
from .syslib import sys_c
from .textlib import WHY
from .tree import UlfError, shown
from .uilib import UI_ONLY, sources

# The compiler itself is imported only when something must be compiled, so cached runs start faster.

HOME = os.environ.get("ULF_HOME") or os.path.expanduser("~/.ulf")
HELP = """Write Python, JavaScript, C, C# or Java in a .ulf file. Get one fast native program.

  ulf new app.ulf [language]  start a file
  ulf run app.ulf             build and run   (ulf run app.ulf -- a b gives the program two arguments)
  ulf check app.ulf           find mistakes and prove rules, without running   (--json for AI tools)
  ulf build app.ulf -o app    make an executable
  --native                    require native code on check, run or build
  ulf build app.ulf --lib     make a library that Python, Node, C# and C programs can call
  ulf debug app.ulf           run with every rule checked and every change printed
  ulf same app.ulf old new    prove that two functions give the same answer for every input
  ulf receipt app app.ulf     check a program and its source against its proof receipt
  ulf emit app.ulf            show the generated Blood code
  ulf test app.ulf            run the tests in a file: functions called test_..., also with random inputs
  ulf compare app.ulf         compare with real Python, Node, clang, .NET or Java (only for ulf developers)
  ulf model app.ulf           try every order of steps of a state machine, and show the shortest way to a broken rule
  ulf doctor                  what is installed, and what is missing
  ulf add numpy               get a package from pip for this project; npm:semver gets one from npm
  ulf add                     get everything that ulf.lock names, at the same versions
  ulf add TOOL                get a tool that ulf uses: blood, z3, python or node
"""
TRAPS = [
    ("bounds_check", "stopped: a list position is outside the list"),
    ("integer_overflow", "stopped: a whole number got too big or too small for its type"),
    ("division_by_zero", "stopped: division by zero"),
    ("divide_by_zero", "stopped: division by zero"),
    ("shift_out_of_bounds", "stopped: the shift amount is out of range"),
    ("assertion_failed", "stopped: a check failed"),
]


def blood_bin():
    own = os.path.join(HOME, "tools", "blood", "blood")
    p = next((p for p in (own, os.path.expanduser("~/.blood/bin/blood")) if os.path.exists(p)), None) or shutil.which("blood")
    if not p:
        raise UlfError("the Blood compiler is missing. Run: ulf add blood", 0, "setup")
    return p


def read(path, raw=False):
    """The text of a file; with raw, also its exact bytes."""
    try:
        with open(path, "rb") as f:
            data = f.read()
        text = io.StringIO(data.decode("utf-8"), newline=None).read()
        return (text, data) if raw else text
    except (OSError, UnicodeDecodeError) as e:
        raise UlfError(f"cannot read this file ({e.__class__.__name__})", 0, "file")


loaded = {}  # what was read last, so an error can show the right line


def load(path, raw=False):
    """A .ulf file with every file it uses, as one text; with raw, also the bytes that a receipt vouches for."""
    from .front import MARK, project
    from .server import active
    plan = active.get()
    src = loaded[path] = plan.src if plan and path == plan.path else project(path, read)
    if not raw:
        return src
    return src, src.encode() if MARK in src else read(path, raw=True)[1]


def z3_path():
    own = os.path.join(HOME, "tools", "z3", "bin", "z3")
    return own if os.path.exists(own) else shutil.which("z3")


def typed(src):
    """Read and type-check: (functions, main code, has rules)."""
    from .front import parse
    from .lower import lower
    funcs, top, rules, types = parse(src)
    return lower(funcs, top, types) + (rules,)


def drop_checks(funcs, tops, results):
    """Mark the sums that were proved to fit, and return their lines. List positions are always still checked.

    A proof may lean on any rule in the file, and rules are not checked while running, so one unproved rule cancels everything.
    """
    from .verify import checked_sums
    if any(i["kind"] == "rule" for r in results for i in r["items"]) or "main" in funcs and funcs["main"].requires:
        return []
    by_name, lines = {(r["top"], r["name"]): r for r in results}, []
    for f in list(funcs.values()) + [t for t in tops if t]:
        nodes, r = checked_sums(f), by_name.get((f.top, f.name))
        if r and r["sums"] == len(nodes):
            for i in r["free"]:
                nodes[i][0].proved = True
                lines.append(nodes[i][0].line)
    return sorted(lines)


def compile_blood(src, out, check=False, trace=False, trust=None, lib=None, target=None, tests=None, program=None):
    """Returns (lines of removed checks, has rules, Blood line -> ulf line, has no main code). `trust` holds proof results to rely on.
    program: what typed() said about this source. It is changed here, so nothing else can use it afterwards."""
    from .emit import Emit
    funcs, tops, rules = program or typed(src)
    removed = drop_checks(funcs, tops, trust) if trust else []
    if lib:
        lib = lib(funcs)
        target = {"browser": "wasm32-unknown-unknown"}.get(target, target)
    if tests:
        tests = tests(funcs, tops)
        tops = tests.tops
    made_by = Emit(funcs, tops, check, trace)
    code, lines = made_by.generate(lib, tests)
    if lib and lib.ext == "wasm" and (made_by.net or made_by.pkg or made_by.sys):
        raise UlfError("requests, packages, the clock and functions like math.sin do not work in the browser yet", 0, "library")
    if made_by.ui and out:
        if lib:
            raise UlfError("a library cannot open a window (keep the window in a program of its own)", 0, "library")
        if target and not target.startswith("macos") or not target and sys.platform != "darwin":
            raise UlfError(UI_ONLY, 0, "setup")
    if out:
        with tempfile.TemporaryDirectory(prefix="ulf-") as d:
            with open(os.path.join(d, "main.blood"), "w", encoding="utf-8") as f:
                f.write(code)
            with open(os.path.join(d, "package.blood"), "w") as f:
                last = f'ffi: Ffi {{ symbols: ["{lib.name}_*"] }}' if lib else 'entry: "ulfapp.main"'
                small = [(n, code) for n, code, used in (("net", c_code, made_by.net), ("pkg", pkg_c, made_by.pkg), ("sys", sys_c, made_by.sys)) if used]
                if made_by.ui:
                    small += [(n[:-2], lambda t=t: t) for n, t in sources() if n.endswith(".c")]
                    for n, t in sources():
                        with open(os.path.join(d, n), "w", encoding="utf-8") as c:
                            c.write(t)
                if small:  # requests, packages and windows need a small C part
                    names = [f'"ulf_{n}_*"' for n, _ in small] + ([f'"{lib.name}_*"'] if lib else [])
                    ffi = PKG_PACKAGE % (", ".join(names), ", ".join(f'"{n}.c"' for n, _ in small))
                    if made_by.ui:
                        ffi = ffi.replace("linux: Link", 'macos: Link { c_sources: ["ui_mac.m"], c_flags: ["-O2", "-fobjc-arc"], frameworks: ["AppKit"] }, linux: Link')
                    last = ffi if lib else last + "\n    " + ffi
                    for n, code in small:
                        with open(os.path.join(d, n + ".c"), "w", encoding="utf-8") as c:
                            c.write(code())
                f.write('Package {\n    name: "ulfapp"\n    version: "0.1.0"\n    ' + last + "\n}\n")
            # A library remembers its own file name, so it is built under the final one.
            made = os.path.join(d, f"lib{lib.name}.{lib.ext}") if lib else os.path.abspath(out)
            kind = ["ulfapp", "--emit", "cdylib", "--rt-prefix", lib.name + "_rt"] if lib else ["ulfapp.main"]
            r = subprocess.run([blood_bin(), "build"] + kind + ["--opt", "3", "-o", made] + (["--target", target] if target else []), cwd=d, capture_output=True, text=True)
            if lib and not r.returncode:
                shutil.copyfile(made, out)
        if r.returncode:
            text = r.stdout + r.stderr
            if "could not start wasm-ld" in text:
                raise UlfError("building for the browser needs the linker wasm-ld, which was not found. It is part of LLVM's lld", 0, "setup")
            m = re.search(r"main\.blood:(\d+)", text)
            line = max(lines.get(int(m.group(1)), 0), 0) if m else 0
            raise UlfError("ulf made Blood code that Blood refused. This is a bug in ulf, please report it:\n" + text[:1500], line, "internal")
    return removed, rules, lines, not any(tops) and "main" not in funcs


def verify(src, cache, ms=2000, budget=40, program=None):
    """Proof results, from the cache if exactly this was asked before. Unfinished answers are never stored. program: what typed() said; it is only read."""
    key = proof_key(src, z3_path(), ms, budget) if cache else None
    got = cache.find_proof(key) if cache else None
    if got is None:
        from .verify import Verifier
        funcs, tops, _ = program or typed(src)
        v = Verifier(funcs, tops, z3_path(), ms, budget)
        got = v.run(cache)
        if cache and v.complete:
            cache.store_proof(key, got, tidy=True)
        elif cache:
            cache.tidy()
    return got


def open_cache(a):
    if a.no_cache:
        return None
    c = Cache(HOME)
    return c if c.dir else None


def say(path, src, line, msg):
    """file:line: message, with the line of code under it."""
    from .front import local, where
    lines, msg = src.split("\n"), local(src, shown(msg))
    code, (file, near) = line, where(src, line)
    if file:
        path = os.path.join(os.path.dirname(path), *file.split("/"))
    print(f"{path}{':' + str(near) if line else ''}: {msg}", file=sys.stderr)
    if 0 < line <= len(lines) and lines[line - 1].strip():
        print(f"    {hide(lines[line - 1].strip())}", file=sys.stderr)


def message(item):
    if item["verdict"] == "broken":
        return item["what"] + (f"  Example: {item['example']}" if item["example"] and item["example"] != "this call" else "")
    what = item["what"]
    for a, b in (("this 'ensures' does not always hold", "could not prove that this 'ensures' always holds"),
                 ("this 'invariant' can be false when the loop starts", "could not prove that this 'invariant' holds when the loop starts"),
                 ("this 'invariant' does not stay true every round", "could not prove that this 'invariant' stays true every round"),
                 ("this call can break", "could not prove that this call never breaks")):
        if what.startswith(a):
            return b + what[len(a):]
    return what + " (not proved, so it may still be fine)"


def hint(item, r):
    """What to do about this problem, in this function."""
    what, broken = item["what"], item["verdict"] == "broken"
    if "never all be true" in what:
        return "No input can follow these rules, so nothing is proved about this function. Fix the 'requires'."
    if what == FILE_WHY:
        return ("This is never proved, because files are outside the program. Handle a missing file (check that it exists, or fopen's NULL), "
                "and keep the calculations in functions of their own, which can be proved.")
    from .verify import CAUGHT
    if what in CAUGHT.values():
        return "The try catches what the real language raises here. ulf stops only where the real language would go on with something else, or raise what ulf cannot copy."
    if "nothing catches the error" in what:
        return "Put a try around it, if the program should go on."
    if what == NET_WHY:
        return ("This is never proved, because the answer comes from outside. Put a try around the request, check the status, "
                "and keep the calculations in functions of their own, which can be proved.")
    if what == PKG_WHY:
        return ("This is never proved, because nobody can prove what a package does. Rules about your own code hold for every answer of the package. "
                "Check its answer (an 'if' in front of its use), and keep the calculations in functions of their own.")
    if what == ARGS_WHY:
        return "This is never proved, because the arguments come from outside. ulf stops with a message there. Check len / argc before using one, and give the values to functions of their own, which can be proved."
    if what == JSON_WHY:
        return "This is never proved, because the text comes from outside. A text that does not fit stops the program with a message. Check the values that were read before using them."
    known = ([f"About {', '.join(repr(c) for c in r['calls'])} only the 'ensures' is known here, not the code: say more there."] if r["calls"] else [])
    loops = f"the loop{'s' if len(r['loops']) > 1 else ''} at line {', '.join(map(str, r['loops']))}"
    if "of '" in what:  # a call
        return "Make sure the 'requires' holds before the call" + ("." if broken else f", or say why it does in an 'invariant' above {loops}." if r["loops"] else ".")
    if item["kind"] == "rule" and broken:
        return ("Work through the code with this input. If the code is right, this input should not be allowed (a 'requires' is missing) or the rule is wrong: "
                "ask the person who owns the rules.")
    if "when the loop starts" in what:
        return " ".join(["Compare the rule with the values just before the loop."] + known)
    if "stay true every round" in what:
        return " ".join(["Work through one round. The rule may need more facts beside it, like the limits of the variables it uses."] + known)
    if item["kind"] == "rule":
        return " ".join((["The code may still be wrong: try a few inputs with 'ulf debug'.",
                          f"If it is right, say in an 'invariant' above {loops} what is true after each round."] if r["loops"] else []) + known
                        or ["The solver could not decide this. Split the calculation into simpler steps."])
    if "run forever" in what:
        return "Work through this loop with this input: nothing changes any more, so its condition stays true."
    limit = "Handle this case in the code, or limit the inputs with a 'requires'. If the rules are agreed, ask first."
    return limit if broken else " ".join(([f"Say how big the values can get in an 'invariant' above {loops}."] if r["loops"] else []) + known + [limit])


def loose(r):
    """A warning when the rules of a function allow several answers, or None."""
    a = r["answer"]
    if a["kind"] != "loose":
        return None
    from .verify import listed
    text = "the rules leave the answer open"
    if len(a["answers"]) == 2:
        text += f": for {listed(a['inputs'])} they allow {' and '.join(str(v).lower() for v in a['answers'])}"
    return text + (f". Even 'return {a['stub']}' would be proved" if a["stub"] else "")


def number_problems(found, src):
    """A short id for each problem. It stays the same when lines move, so a tool can see what is new and what is stuck."""
    lines, seen = src.split("\n"), {}
    for f in found:
        code = lines[f["line"] - 1].strip() if 0 < f["line"] <= len(lines) else ""
        base = sha(json.dumps([f["code"], f.get("function"), f.get("what", f["message"]), code]).encode())[:10]
        seen[base] = seen.get(base, 0) + 1
        f["id"] = base if seen[base] == 1 else f"{base}-{seen[base]}"
        f.pop("what", None)


def own_words(program):
    """Places that show the text of an error for which the real language has other words."""
    from .errors import OWN_WORDS
    from .lower import expressions, walk
    funcs, tops, _ = program
    lines = set()
    for f in list(funcs.values()) + [t for t in tops if t]:
        for h in [h for s in walk(f.body) if s.k == "try" for h in s.handlers]:
            if h.hit & {f.kind_ids[k] for k in OWN_WORDS}:
                lines |= {x.line for x in expressions(h.body) if x.op == "errtext" and x.a[0].a_name == h.name}
    return [f"line {n}: the words of this error can differ from the real language, for example for broken JSON" for n in sorted(lines)]


def cmd_check(a):
    from .receipt import status
    from .touch import listed
    src, found = load(a.file), []
    results, proved, notes, touches = [], False, [], []
    try:
        program = typed(src)
        words, touches = own_words(program), listed(*program[:2], src)
        rules = compile_blood(src, None, program=program)[1]
        notes += words
        if not a.types_only:
            if z3_path():
                results, proved = verify(src, open_cache(a), 3000, a.seconds), True
            elif rules:
                found.append(dict(line=0, severity="warning", code="setup", message="rules were not proved: Z3 is missing. Run: ulf add z3"))
    except UlfError as e:
        found += [dict(line=x.line, severity="error", code=x.code, message=x.msg) for x in getattr(e, "errors", [e])]
    if getattr(a,"server",None) and not found and not a.types_only:
        route_issues=list(a.server.problems(program,results))
        found += route_issues
        for problem in route_issues:
            for r in results:
                if r["name"] == problem["function"] and not r["items"]:
                    r["weak"] = ["route safety"]
    if a.since:
        from .rules import added, changes
        before = load(a.since)
        try:
            found += [dict(line=n, severity="error", code="rules_changed", message=m, hint="Put the rule back, or ask the person who owns it.")
                      for n, m in changes(before, src)]
            notes += [f"{n}: new rule, not in {a.since}: {t}" for n, t in added(before, src)]
        except UlfError as e:
            if e.code == "baseline":
                raise UlfError(f"--since {a.since}: {e.msg}", 0, "file")
            if not found:
                raise
    for r in results:
        for i in r["items"]:
            sev = "error" if i["kind"] == "rule" else "warning"
            found.append(dict(line=i["line"], severity=sev, code=("rule_" if i["kind"] == "rule" else "may_stop_") + i["verdict"],
                              function="main code" if r["top"] else r["name"], message=message(i), what=i["what"], inputs=i["inputs"], returned=i["returned"], hint=hint(i, r)))
    bad = any(f["severity"] == "error" for f in found) or (a.strict and found)
    if a.json:
        from .front import local, where
        number_problems(found, src)
        spot = lambda line: dict(zip(("file", "line"), where(src, line))) if where(src, line)[0] else dict(line=line)
        names = [dict(name=shown(r["name"]), **spot(r["line"]), status=status(r), ends=r["ends"], answer=r["answer"]["kind"], depends_on=[shown(n) for n in r["weak"]])
                 for r in results if not r["top"]]
        for f in names:
            f["classification"] = "native, proved" if f["status"] == "proved" and f["ends"] else "native, not proved"
        notes += [f"{shown(r['name'])}: {loose(r)}" for r in results if loose(r)]
        notes += [f"{shown(r['name'])}: an error can leave it. Then there is no result, and its 'ensures' says nothing" for r in results if r["raises"] and not r["top"]]
        notes += [f"{shown(r['name'])}: it can end the program. Then there is no result, and its 'ensures' says nothing" for r in results if r["exits"] and not r["top"]]
        lines = src.split("\n")
        for f in found:
            f["code_line"] = hide(lines[f["line"] - 1].strip()) if 0 < f["line"] <= len(lines) else ""
            f.update(spot(f["line"]))
            for k in ("message", "hint", "function"):
                if f.get(k):
                    f[k] = local(src, shown(f[k]))
        print(json.dumps(dict(file=a.file, ok=not bad, all_proved=proved and not found and all(status(r) == "proved" and r["ends"] for r in results),
                              proofs_ran=proved, rules_compared=bool(a.since), problems=found, notes=notes, functions=names, touches=touches),
                         indent=2, ensure_ascii=False))
        return int(bool(bad))
    for f in found:
        say(a.file, src, f["line"], f"{f['severity']}: {f['message']}")
        if f["code"].startswith("may_stop_") and f.get("hint"):
            print("  hint: " + f["hint"], file=sys.stderr)
    for r in results:
        if not r["top"] and re.search(r"^use[ \t]+(?:python|py)\b", src, re.M):
            label = "native, proved" if status(r) == "proved" and r["ends"] else "native, not proved"
            print(f"{shown(r['name'])}: {label}")
        if not r["items"] and "route safety" not in r["weak"]:
            what = "main code" if r["top"] else shown(r["name"])
            note = f" (as long as {', '.join(shown(n) for n in r['weak'])} is right)" if r["weak"] else ""
            note += "" if r["ends"] else " (not proved: that it ever ends)"
            print(f"proved: {what}: {str(r['rules']) + ' rule(s) hold and it' if r['rules'] else 'it'} cannot stop on overflow, "
                  f"division or list positions{note}")
            if loose(r):
                print(f"  note: {loose(r)}")
            if r["raises"]:
                print("  note: an error can leave it. Then there is no result, and its 'ensures' says nothing")
            if r["exits"] and not r["top"]:
                print("  note: it can end the program. Then there is no result, and its 'ensures' says nothing")
    for t in touches:
        print(f"touches: {t['file'] + ': ' if 'file' in t else ''}{t['name']}: {', '.join(t['touches']) or 'nothing'}" + (" (a package can do anything)" if "packages" in t["touches"] else ""))
    for n in notes:
        print(f"note: {n}")
    if not found and not results:
        print("no mistakes found")
    return int(bool(bad))


def guard(a, src, rules, cache, always=False, program=None):
    """Files that state rules get them proved before every build. Returns the proof results, or None if nothing was asked."""
    if a.no_verify or not (rules or always):
        return None
    if not z3_path():
        if rules:
            print(f"{a.file}: note: rules were not proved: Z3 is missing. Run: ulf add z3", file=sys.stderr)
        return None
    broken = False
    results = verify(src, cache, program=program)
    for r in results:
        for i in r["items"]:
            if i["kind"] == "rule":
                broken |= i["verdict"] == "broken"
                say(a.file, src, i["line"], ("error: " if i["verdict"] == "broken" else "warning: ") + message(i))
    if broken:
        raise UlfError("not built, because a rule is broken (--no-verify builds anyway)", 0, "rule")
    return results


def prepare(a, src, cache, d, lib=None, lib_key=None):
    """(program, line map, lines of removed checks, proof results). Rules are always settled first, cached program or not."""
    if getattr(a,"server",None):
        program = typed(src)
        if a.trust_proofs or getattr(a, "target", None):
            raise UlfError("build a native server locally with all runtime checks", 1, "setup")
        proofs = a.server.verify(a,program)
        exe = os.path.join(d,"app")
        a.server.build(a,program,exe)
        a.empty = False
        return exe, {}, [], proofs
    debug = a.command == "debug"
    trust = not debug and a.trust_proofs
    if trust and a.no_verify:
        raise UlfError("--trust-proofs needs the proofs, so it cannot go with --no-verify", 0, "setup")
    if trust and not z3_path():
        raise UlfError("--trust-proofs needs Z3. Run: ulf add z3", 0, "setup")
    everything = trust or a.command == "build"
    results = []

    def settle(rules, program=None):
        if not debug:
            results.append(guard(a, src, rules, cache, everything, program))

    def make(exe):
        program = typed(src)
        if not results:
            settle(program[2], program)
        removed, rules, lines, empty = compile_blood(src, exe, debug, debug, results[0] if trust else None, lib, getattr(a, "target", None), program=program)
        return rules, lines, removed, empty
    if cache:
        key = build_key(src, blood_bin(), shutil.which("clang"), debug, debug, proof_key(src, z3_path(), 2000, 40) if trust else None, lib_key, getattr(a, "target", None))
        got = cache.find_app(key)
        if got:
            settle(got[1]["rules"])
        else:
            try:
                got = cache.app(key, make)
            except OSError as e:
                print(f"ulf: note: building without the cache ({e.strerror or e})", file=sys.stderr)
        if got:
            if not results:  # another ulf stored the program first
                settle(got[1]["rules"])
            a.empty = got[1]["empty"]
            return got[0], got[1]["lines"], got[1]["removed"], results[0] if results else None
    exe = os.path.join(d, "app")
    _, lines, removed, a.empty = make(exe)
    return exe, lines, removed, results[0] if results else None


def copy_out(data, out, mode=0o777):
    """Put a finished file in place in one step, so a stopped build never leaves half of it. Returns its SHA-256."""
    if os.path.isdir(out):
        raise UlfError(f"the output {out} is a folder", 0, "file")
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(out)), prefix=".ulf-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(tmp, mode & ~mask)
            os.replace(tmp, out)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError as e:
        raise UlfError(f"cannot write {out} ({e.strerror})", 0, "file")
    return sha(data)


def cmd_build(a):
    from . import receipt
    if a.lib and a.target not in (None, "browser"):
        raise UlfError("--lib can only be built for this computer or for the browser", 0, "setup")
    if a.target == "browser" and not a.lib:
        raise UlfError("--target browser makes a library that a web page can call, so it needs --lib", 0, "setup")
    if a.lib:
        return build_library(a)
    if a.functions or a.allow_recursion:
        raise UlfError("--functions and --allow-recursion go with --lib", 0, "setup")
    src, data = load(a.file, raw=True)
    out = a.out or os.path.splitext(a.file)[0]
    if os.path.abspath(out) == os.path.abspath(a.file):
        raise UlfError("the output would replace the source file", 0, "file")
    if os.path.isdir(out):
        raise UlfError(f"the output {out} is a folder", 0, "file")
    note = receipt.path_for(out)
    if os.path.abspath(note) == os.path.abspath(a.file):
        raise UlfError("the receipt would replace the source file", 0, "file")
    receipt.writable(note)
    with tempfile.TemporaryDirectory(prefix="ulf-") as d:
        exe, _, removed, results = prepare(a, src, open_cache(a), d)
        with open(exe, "rb") as f:
            app = copy_out(f.read(), out)
    why = None if results is not None else "--no-verify was used" if a.no_verify else "Z3 is missing"
    text = receipt.make(a.file, src, sha(data), out, app, results, why, removed, bool(a.trust_proofs), blood_bin(), z3_path())
    if a.target:
        text["tools"]["target"] = a.target
    copy_out((json.dumps(text, indent=2, ensure_ascii=False) + "\n").encode(), note, 0o666)
    print(f"built {out}  (what was proved: {note})")
    say_removed(a, removed, results)
    return 0


def build_library(a):
    from . import receipt
    from .library import EXT, Library
    src, data = load(a.file, raw=True)
    stem = os.path.splitext(os.path.basename(a.file))[0]
    out = os.path.abspath(a.out or os.path.join(os.path.dirname(os.path.abspath(a.file)), stem.lower() + "_lib"))
    name = os.path.basename(out)
    name = name[:-4] if name.endswith("_lib") and len(name) > 4 else name
    wanted = [n.strip() for n in a.functions.split(",") if n.strip()] if a.functions else None

    def lib(funcs):
        made = Library(src, funcs, name, wanted, a.allow_recursion)
        made.ext = "wasm" if a.target else EXT
        return made
    plan = lib(typed(src)[0])
    file = f"{name}.wasm" if a.target else f"lib{name}.{EXT}"
    note = receipt.path_for(os.path.join(out, file))
    if os.path.lexists(out):  # only ever write into a folder that ulf made for this library
        if os.path.islink(out) or not os.path.isdir(out) or os.listdir(out) and not os.path.lexists(note):
            raise UlfError(f"{out} exists and is not a library made by ulf, so nothing was written", 0, "file")
        receipt.writable(note)
    with tempfile.TemporaryDirectory(prefix="ulf-") as d:
        exe, lines, removed, results = prepare(a, src, open_cache(a), d, lib, [name, wanted, a.allow_recursion])
        made = os.path.join(d, file)
        shutil.copyfile(exe, made)
        files = plan.web(os.path.basename(a.file)) if a.target else plan.files(lines, os.path.basename(a.file), made, d)
        try:
            os.makedirs(out, exist_ok=True)
        except OSError as e:
            raise UlfError(f"cannot make the folder {out} ({e.strerror})", 0, "file")
        with open(made, "rb") as f:
            app = copy_out(f.read(), os.path.join(out, file))
    sums = {n: copy_out(b, os.path.join(out, n), 0o777 if n.endswith(".node") else 0o666) for n, b in files.items()}
    why = None if results is not None else "--no-verify was used" if a.no_verify else "Z3 is missing"
    about = {"functions": [f.name for f in plan.funcs], "requires_checked_on_every_call": True, "files": sums}
    text = receipt.make(a.file, src, sha(data), file, app, results, why, removed, bool(a.trust_proofs), blood_bin(), z3_path(), about)
    if a.target:
        text["tools"]["target"] = a.target
    copy_out((json.dumps(text, indent=2, ensure_ascii=False) + "\n").encode(), note, 0o666)
    print(f"built {out}\n  functions: {', '.join(about['functions'])}")
    for n, w in plan.left_out:
        print(f"  left out:  {n}: {w}")
    ends = {r["name"]: r["ends"] for r in results or [] if not r["top"]}
    for n in about["functions"]:
        if not ends.get(n):
            print(f"  note:      {n} is not proved to ever end. If it does not, the calling app hangs")
    say_removed(a, removed, results)
    return 0


def say_removed(a, removed, results):
    if a.trust_proofs:
        print(f"{len(removed)} overflow check(s) removed, because they were proved to be unnecessary")
        if not removed and any(i["kind"] == "rule" for r in results for i in r["items"]):
            print("none could be removed: every rule in the file must be proved first")


def cmd_receipt(a):
    from . import receipt
    path = a.file if a.file.endswith(".proof.json") else receipt.path_for(a.file)
    app = path[:-len(".proof.json")]
    got = receipt.load(path)
    src, data = load(a.source, raw=True)
    results, removable, funcs = None, [], {}
    try:
        funcs, tops, _ = typed(src)
        if z3_path():
            if getattr(a, "server", None):
                results = a.server.verify(a, typed(src))
            else:
                results = verify(src, open_cache(a))
            removable = drop_checks(funcs, tops, results)
    except UlfError as e:
        raise UlfError(f"{a.source}:{e.line}: {e.msg}", 0, e.code)
    bad = receipt.compare(got, receipt.file_sha(app), src, sha(data), results, removable)
    bad += receipt.compare_library(got, os.path.dirname(os.path.abspath(path)), funcs)
    for b in bad:
        print(f"WRONG: {b}")
    if bad:
        tools = got.get("tools") if isinstance(got.get("tools"), dict) else {}
        if tools.get("ulf_code_sha256") != own_code():
            print("note: the receipt was made by a different version of ulf, which can explain different proofs")
        return 1
    print("the receipt matches this program and this source" + (", and its proofs were repeated" if results is not None and got["proofs_ran"] else ""))
    if results is None:
        print("note: Z3 is missing, so the proofs were NOT repeated. Run: ulf add z3")
    elif not got["proofs_ran"]:
        print("note: this program was built without proofs")
    else:
        for f, r in zip(receipt.functions(results, src), results):
            print(f"  {f['status']:8} {f['name']}" + ("" if f["ends"] else "  (not proved: that it ever ends)") + (f"  ({loose(r)})" if loose(r) else ""))
    if got["trust_proofs"]:
        print(f"  {got['checks_removed']} overflow check(s) were removed because of these proofs")
    print("It is not signed: this does not show who built the program, or that it was really built from this source.")
    return 0


def cmd_same(a):
    from .same import Same, explain
    if not z3_path():
        raise UlfError("this needs Z3. Run: ulf add z3", 0, "setup")
    try:
        from .front import local
        src = load(a.file)
        funcs, _, _ = typed(src)
        a.old, a.new = (n if n in funcs else next((f for f in funcs if shown(f) == n), n) for n in (a.old, a.new))
        got = Same(funcs, a.old, a.new, z3_path(), a.seconds, a.where_old_works).answer()
        got = {k: local(src, shown(v)) if isinstance(v, str) else v for k, v in got.items()}
    except UlfError as e:
        if not a.json:
            raise
        got = dict(old=a.old, new=a.new, answer="error", reason="; ".join(f"line {x.line}: {x.msg}" if x.line else x.msg for x in getattr(e, "errors", [e])))
    print(json.dumps(dict(file=a.file, **got), indent=2, ensure_ascii=False) if a.json else explain(got))
    return int(got["answer"] != "same")


def stopped(err, lines, src, path, tell=None):
    """Turn a Blood trap into one clear message about the .ulf line. tell: what to do with it, instead of printing it."""
    from .front import local
    kept, told = [], None
    for x in err.splitlines():
        if re.match(r"backtrace:|\s+#\d+ ", x):
            continue
        m = re.match(r"stopped on line (\d+): (.*)", x)
        if m:  # a file or JSON function said why, right before it stopped
            told = int(m.group(1)), "stopped: " + m.group(2)
            continue
        m = re.match(r"blood trap: (\w+).*?main\.blood:(\d+)(?::\d+)?:?\s*(.*)", x)
        if not m:
            kept.append(x)
            continue
        kind, line, rest = m.group(1), lines.get(int(m.group(2)), 0), m.group(3)
        text = dict(TRAPS).get(kind, f"stopped: {kind.replace('_', ' ')}")
        inside = re.search(r"\bulfapp\.(ulf_\w+)", x)
        inside = inside.group(1) if inside else ""
        if inside in WHY:
            text, rest = "stopped: " + WHY[inside], ""
        elif inside.startswith("ulf_must"):
            text, rest = "stopped: this value is empty (null)", ""
        elif inside.startswith("ulf_nonzero"):
            text, rest = "stopped: division by zero", ""
        elif re.match(r"ulf_(fit|f2)", inside):
            text, rest = "stopped: this number does not fit here", ""
        elif kind == "assertion_failed" and line > 0 and re.search(r"\bulfapp\.(f_|ulf_top)", x):
            text = "stopped: this value breaks the 'always' rule of its type"
        elif line < 0 and kind == "assertion_failed":
            text = "stopped: division by zero, or a number that does not fit"
        if "index 18446744069414584321 " in rest:
            text, rest = "stopped: this key is not in the dictionary", ""
        elif "index 18446744069414584320 " in rest:
            text, rest = "stopped: this key is already in the dictionary", ""
        elif "index 18446744069414584319 " in rest:
            text, rest = "stopped: a key was added to the dictionary while looping over it", ""
        if told:
            (line, text), rest, told = told, "", None
        line = max(line, 0)
        if line and re.match(r"\s*(#|//)\s*(requires|ensures|invariant|always)", src.split("\n")[line - 1]):
            text = "stopped: this rule is broken" if kind != "integer_overflow" else "stopped: this rule cannot be checked, because a number in it got too big"
        print("\n".join(local(src, shown(k)) for k in kept), end="\n" if kept else "", file=sys.stderr)
        kept = []
        (tell or say)(path, src, line, text + (f" ({rest})" if rest else ""))
        if not line and not tell:
            print("    run 'ulf debug' to see the last line that worked", file=sys.stderr)
    if kept:
        print("\n".join(local(src, shown(k)) for k in kept), file=sys.stderr)


def run_exe(exe, lines, src, path, capture=False, given=None, args=()):
    env = dict(os.environ, ULF_PACKAGES=os.environ.get("ULF_PACKAGES") or os.path.dirname(os.path.abspath(path)))  # packages are looked for next to the source
    r = subprocess.run([path, *args], executable=exe, input=given, stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE, env=env)
    stopped(r.stderr.decode("utf-8", "replace"), lines, src, path)
    return r.returncode, r.stdout


def cmd_run(a):
    src = load(a.file)
    with tempfile.TemporaryDirectory(prefix="ulf-") as d:
        exe, lines, *_ = prepare(a, src, open_cache(a), d)
        if a.empty:
            print(f"{a.file}: note: this file only has functions and no main code, so nothing was run", file=sys.stderr)
        if getattr(a,"server",None):
            with subprocess.Popen([exe, *a.args]) as child:
                try:
                    return child.wait()
                except KeyboardInterrupt:
                    import signal
                    child.send_signal(signal.SIGINT)
                    return child.wait()
        return run_exe(exe, lines, src, a.file, args=a.args)[0]


def cmd_emit(a):
    from .emit import Emit
    print(Emit(*typed(load(a.file))[:2]).generate()[0], end="")
    return 0


def java_home():
    """The folder with javac and java, or None. macOS has a 'java' that only says that there is no Java, so it is tried out."""
    spots = [os.path.join(os.environ["JAVA_HOME"], "bin")] if os.environ.get("JAVA_HOME") else []
    for root in ("/opt/homebrew/opt", "/usr/local/opt"):
        spots += sorted((os.path.join(root, n, "bin") for n in (os.listdir(root) if os.path.isdir(root) else ()) if n.startswith("openjdk")), reverse=True)
    spots += [os.path.dirname(shutil.which("javac"))] if shutil.which("javac") else []
    for s in spots:
        try:
            if all(subprocess.run([os.path.join(s, n), "-version"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0 for n in ("javac", "java")):
                return s
        except OSError:
            continue
    return None


def java_program(code, d):
    """Compiles Java code, and returns the command that runs it. Functions outside a class get one, which Java 21 itself needs."""
    from .java_front import JavaFront
    home = java_home()
    if not home:
        raise UlfError("this comparison needs a Java JDK (javac), which is not installed (programs themselves do not need it)", 0, "setup")
    line = r"(?m)^[ \t]*import(?:[ \t]+static)?[ \t]+[\w.]+(?:\.\*)?[ \t]*;"
    uses = "".join(x.strip() + "\n" for x in dict.fromkeys(m.group() for m in re.finditer(line, code)))
    uses += "" if "import" in uses else "import java.util.*;\nimport java.nio.file.*;\nimport java.io.*;\n"
    main, body = JavaFront().parts(re.sub(line, "", code))
    p = os.path.join(d, "UlfMain.java")
    with open(p, "w", encoding="utf-8") as f:
        f.write(uses + body)
    r = subprocess.run([os.path.join(home, "javac"), "-nowarn", "-encoding", "UTF-8", "-d", d, p], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise UlfError("real Java does not accept this program:\n" + r.stdout.replace(p, "Java"), 0, "setup")
    return [os.path.join(home, "java"), "-ea", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-cp", d, main]


def original(src, d, given=None, packs=None, args=()):
    """What real Python, Node, clang, .NET or Java prints. packs: the folder where the packages of this program are."""
    from .front import pieces, split
    files = [(name, split(text)) for name, _, text in pieces(src) if text.strip()]
    if any(len(parts) != 1 or parts[0][0] != files[0][1][0][0] for _, parts in files):
        raise UlfError("compare needs files with one language, because no other tool can run a mixed program")
    lang, code, _ = files[0][1][0]
    ext = {"python": ".py", "js": ".ts", "c": ".ulf", "csharp": ".cs", "java": ".java"}[lang]
    real = lambda text: re.sub(r"(from\s*[\"']\.[^\"']*?)(?:\.ulf|\.js|\.ts)?([\"'])", r"\1.ts\2", text) if lang == "js" else \
        re.sub(r"(#\s*include\s*\"[^\"\n]*?)(?:\.ulf|\.h|\.c)?\"", r'\1.ulf"', text) if lang == "c" else text
    if lang == "python" and sys.version_info < (3, 10):  # older versions of Python know 'str | None' only this way
        real = lambda text: "from __future__ import annotations\n" + text if "| None" in text and "__future__" not in text else text
        old = real
        real = lambda text: (lambda t: t.replace("import urllib.request\n", "import urllib.request, socket; TimeoutError = socket.timeout\n", 1))(old(text))
    code = real(code)
    for name, parts in files[1:]:
        if lang == "java":
            continue
        if lang == "csharp":  # .NET compiles all files together; as one file, its 'using' lines must come first
            uses = lambda text: "".join(x + "\n" for x in dict.fromkeys(re.findall(r"^using [\w.]+;", text, re.M)))
            both = code + parts[0][1]
            code = uses(both) + re.sub(r"^using [\w.]+;", "", both, flags=re.M)
            continue
        p = os.path.join(d, *(name[:-4] + ext).split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(("#pragma once\n" if lang == "c" else "") + real(parts[0][1]))
    if lang == "java":
        cmd, given_env = java_program("\n".join([code] + [parts[0][1] for _, parts in files[1:]]), d), dict(os.environ, LANG="en_US.UTF-8")
        r = subprocess.run(cmd + list(args), input=given, stdout=subprocess.PIPE, env=given_env)
        return r.returncode, r.stdout
    p = os.path.join(d, "ulf_main." + {"python": "py", "js": "ts", "c": "c", "csharp": "cs"}[lang])
    if lang == "csharp":
        code = "#:property PublishAot=false\n#pragma warning disable\n" + code  # .NET prints warnings into the program's output
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    if lang == "c":
        subprocess.run(["clang", "-O1", "-w", "-ffp-contract=off", p, "-lm", "-o", p + ".out"], check=True)
    cmd = {"python": [sys.executable, "-s", p], "js": ["node", "--no-warnings", p], "c": [p + ".out"], "csharp": ["dotnet", "run", p]}[lang]
    if packs and lang in ("python", "js"):
        from .packages import ready
        from .pkglib import command
        own = ready(packs, lang)
        cmd = [command(lang, own)] + [x for x in cmd[1:] if own or x != "-s"]
    if lang == "python" and sys.version_info < (3, 10) and re.search(r"^\s*match\s+.+:\s*$", code, re.M) and cmd[0] == sys.executable:
        new = os.path.join(HOME, "tools", "python", "bin", "python3")
        cmd[0] = new if os.path.isfile(new) else next((shutil.which(f"python3.{v}") for v in range(14,9,-1) if shutil.which(f"python3.{v}")), "")
        if not cmd[0]:
            raise UlfError("comparing match requires Python 3.10 or newer (ulf add python)", 0, "setup")
    if not shutil.which(cmd[0]):
        raise UlfError(f"this comparison needs {cmd[0]}, which is not installed (programs themselves do not need it)", 0, "setup")
    env = dict(os.environ, DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1", LANG="en_US.UTF-8")
    if packs and lang == "python":
        env["PYTHONPATH"] = os.pathsep.join([packs] + ([own] if own else [x for x in [env.get("PYTHONPATH")] if x]))
    if packs and lang == "js":
        up = os.path.dirname(own) if own else packs
        while not os.path.isdir(os.path.join(up, "node_modules")) and up != os.path.dirname(up):
            up = os.path.dirname(up)
        if os.path.isdir(os.path.join(up, "node_modules")):
            os.symlink(os.path.join(up, "node_modules"), os.path.join(d, "node_modules"))
    r = subprocess.run(cmd + (["--"] if lang == "csharp" and args else []) + list(args), input=given, stdout=subprocess.PIPE, env=env)
    return r.returncode, r.stdout


def cmd_test(a):
    from .testing import run
    return run(a)


def cmd_model(a):
    from .model import run
    return run(a)


def cmd_compare(a):
    from .front import project
    src, found = load(a.file), []
    project(a.file, read, found)
    packs = os.path.dirname(os.path.abspath(a.file)) if found else None
    from .lower import expressions
    funcs, tops, _ = typed(src)
    line = next((x.line for f in list(funcs.values()) + [t for t in tops if t] for x in expressions(f.body) if x.op == "input" and x.fn == "uiopen"), 0)
    if line:
        raise UlfError("a program with a window cannot be compared: ulf_ui is a part of ulf, and the real language does not have it", line, "setup")
    if not a.twice:
        line = next((x.line for f in list(funcs.values()) + [t for t in tops if t] for x in expressions(f.body) if x.op == "input" and x.fn in ("http", "httptext")), 0)
        if line:
            raise UlfError("ulf compare runs the program two times, so every request would be sent twice (and paid twice). If that is fine, add --twice", line, "setup")
    with tempfile.TemporaryDirectory(prefix="ulf-") as d:
        exe = os.path.join(d, "app")
        lines = compile_blood(src, exe)[2]
        given = None
        if a.input:  # both programs get the same input
            with open(a.input, "rb") as f:
                given = f.read()
        code, got = run_exe(exe, lines, src, a.file, True, given, a.args)
        want_code, want = original(src, d, given, packs, a.args)
    if (code, got) == (want_code, want):
        print(f"same output: {a.file}")
        return 0
    g, w = got.decode("utf-8", "replace").split("\n"), want.decode("utf-8", "replace").split("\n")
    print(f"DIFFERENT: {a.file} (exit code: original {want_code}, ulf {code})")
    for n in range(max(len(g), len(w))):
        x, y = (w[n] if n < len(w) else "<nothing>"), (g[n] if n < len(g) else "<nothing>")
        if x != y:
            print(f"  output line {n + 1}\n    original: {x}\n    ulf:      {y}")
            break
    return 1


STARTERS = {
    "python": 'use python\n\n# requires: a >= 0 and a <= 1000 and b >= 0 and b <= 1000\n# ensures: result >= a and result >= b\n'
              'def add(a: int, b: int) -> int:\n    return a + b\n\nprint("2 + 3 =", add(2, 3))\n',
    "js": 'use js\n\n// requires: a >= 0 && a <= 1000 && b >= 0 && b <= 1000\n// ensures: result >= a && result >= b\n'
          'function add(a: int, b: int): int {\n  return a + b\n}\n\nconsole.log("2 + 3 =", add(2, 3))\n',
    "c": 'use c\n#include <stdio.h>\n\n// requires: a >= 0 && a <= 1000 && b >= 0 && b <= 1000\n// ensures: result >= a && result >= b\n'
         'int add(int a, int b) {\n    return a + b;\n}\n\nint main(void) {\n    printf("2 + 3 = %d\\n", add(2, 3));\n    return 0;\n}\n',
    "csharp": 'use csharp\nusing System;\n\nConsole.WriteLine($"2 + 3 = {Add(2, 3)}");\n\n'
              '// requires: a >= 0 && a <= 1000 && b >= 0 && b <= 1000\n// ensures: result >= a && result >= b\n'
              'static int Add(int a, int b) {\n    return a + b;\n}\n',
    "java": 'use java\n\npublic class Main {\n    // requires: a >= 0 && a <= 1000 && b >= 0 && b <= 1000\n    // ensures: result >= a && result >= b\n'
            '    static int add(int a, int b) {\n        return a + b;\n    }\n\n    public static void main(String[] args) {\n        System.out.println("2 + 3 = " + add(2, 3));\n    }\n}\n',
}


def cmd_new(a):
    from .front import NAMES
    lang = NAMES.get(a.language.lower())
    if not lang:
        raise UlfError(f"unknown language '{a.language}' (use python, js, c, csharp or java)")
    try:
        with open(a.file, "x", encoding="utf-8") as f:
            f.write(STARTERS[lang])
    except FileExistsError:
        raise UlfError("this file already exists", 0, "file")
    print(f"created {a.file}\ntry: ulf run {a.file}")
    return 0


def cmd_doctor(a):
    import platform
    ok = True
    print(f"ulf {__version__}  (Python {platform.python_version()}, {platform.system()} {platform.machine()})")
    try:
        v = subprocess.run([blood_bin(), "--version"], capture_output=True, text=True).stdout.split("(")[0].strip()
        print(f"  ok       {v}")
        if v != "blood 0.0.21":
            print("           note: this ulf was tested with blood 0.0.21")
    except UlfError:
        ok = False
        print("  MISSING  blood, needed to build programs.    Fix: ulf add blood")
    if shutil.which("clang"):
        print("  ok       clang (Blood uses it for the last step)")
    else:
        ok = False
        print("  MISSING  clang, needed to build programs.    Fix: " + ("xcode-select --install" if sys.platform == "darwin" else "install clang with your package manager"))
    print("  ok       z3 (proves rules)" if z3_path() else "  optional z3, needed to prove rules.          Fix: ulf add z3")
    from .packages import tool
    for name, what in (("python", "pip"), ("node", "npm")):
        print(f"  ok       {name} (runs packages from {what})" if os.path.exists(tool(name)) else f"  optional {name}, only for packages from {what}.   'ulf add' gets it with the first package")
    return 0 if ok else 1


def cmd_add(a):
    from .packages import install
    from .tools import PROGRAM, add
    tools = [n for n in a.names if n in PROGRAM]
    for n in tools:
        add(n, HOME)
    rest = [n for n in a.names if n not in PROGRAM]
    return install(rest, os.getcwd()) if rest or not tools else 0


WITH_ARGS = ("run", "debug", "compare")  # these start the program, so they can give it arguments


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ulf", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"ulf {__version__}")
    sub = ap.add_subparsers(dest="command", metavar="COMMAND")
    for name, fn in (("run", cmd_run), ("check", cmd_check), ("build", cmd_build), ("debug", cmd_run), ("emit", cmd_emit),
                     ("test", cmd_test), ("compare", cmd_compare), ("new", cmd_new)):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        p.add_argument("file")
        if name in WITH_ARGS:
            p.add_argument("args", nargs="*", metavar="ARGUMENT", help="arguments for the program. Those that start with - go behind --, like: ulf " + name + " app.ulf -- -v file.txt")
        if name in ("run", "build", "debug", "check"):
            p.add_argument("--no-cache", action="store_true", help="build and prove again, and store nothing")
        if name in ("check", "run", "build"):
            p.add_argument("--native", action="store_true", help="require native code throughout")
            p.add_argument("--legacy-python", action="store_true", help="also check compatibility with the original native Python subset")
        if name in ("run", "build"):
            p.add_argument("--no-verify", action="store_true", help="skip proving the rules")
            p.add_argument("--trust-proofs", action="store_true", help="faster: leave out overflow checks that were proved unnecessary")
        if name == "test":
            p.add_argument("--runs", type=int, default=200, metavar="N", help="how many inputs to try for a test that takes values (default 200)")
            p.add_argument("--seed", type=int, metavar="N", help="repeat the random inputs of an earlier run")
            p.add_argument("--seconds", type=float, default=10, metavar="N", help="a test that runs longer than this with one input has failed (default 10)")
            p.add_argument("--json", action="store_true", help="for AI tools")
            p.add_argument("--no-cache", action="store_true", help="build again, and store nothing")
        if name == "compare":
            p.add_argument("--twice", action="store_true", help="also for programs that send requests: they are sent two times")
            p.add_argument("--input", metavar="FILE", help="give both programs this file as input")
        if name == "build":
            p.add_argument("-o", "--out")
            p.add_argument("--lib", action="store_true", help="make a library for Python, Node, C# and C programs")
            p.add_argument("--target", choices=["linux-x64", "linux-arm64", "macos-arm64", "browser"], help="build for another computer (needs a linker and C library for it), or with --lib for a web page")
            p.add_argument("--functions", metavar="A,B", help="with --lib: only these functions")
            p.add_argument("--allow-recursion", action="store_true", help="with --lib: allow functions that call themselves")
        if name == "check":
            p.add_argument("--json", action="store_true")
            p.add_argument("--since", metavar="OLD.ulf", help="also fail if rules are weaker than in this earlier version")
            p.add_argument("--strict", action="store_true", help="anything not proved is a failure")
            p.add_argument("--types-only", action="store_true", help="skip the proofs")
            p.add_argument("--seconds", type=int, default=60, help="time limit for the proofs")
        if name == "new":
            p.add_argument("language", nargs="?", default="python")
    p = sub.add_parser("receipt")
    p.set_defaults(fn=cmd_receipt)
    p.add_argument("file", help="the program, or its .proof.json")
    p.add_argument("source", help="the .ulf file it was built from")
    p.add_argument("--no-cache", action="store_true", help="prove again, and store nothing")
    p = sub.add_parser("same")
    p.set_defaults(fn=cmd_same)
    p.add_argument("file")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--json", action="store_true")
    p.add_argument("--seconds", type=int, default=30, help="time limit")
    p.add_argument("--where-old-works", action="store_true", help="ignore inputs that stop the old function")
    p = sub.add_parser("model", description="Tries every order of steps. Exit code: 0 everything holds in every reachable state, 1 a rule is broken, 3 the search did not finish, so nothing is sure.")
    p.set_defaults(fn=cmd_model)
    p.add_argument("file")
    p.add_argument("--states", type=int, default=100_000, metavar="N", help="give up after this many different states (default 100000)")
    p.add_argument("--seconds", type=float, default=60, metavar="N", help="give up after this time (default 60)")
    p.add_argument("--strict", action="store_true", help="a state that no step leads out of is a failure too")
    p.add_argument("--json", action="store_true", help="for AI tools")
    p.add_argument("--no-cache", action="store_true", help="prove again, and store nothing")
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    p = sub.add_parser("add")
    p.add_argument("names", nargs="*", metavar="NAME", help="numpy, numpy==2.6.0, npm:semver, or a tool: blood, z3, python, node")
    p.set_defaults(fn=cmd_add)
    argv = sys.argv[1:] if argv is None else list(argv)
    at = argv.index("--") if argv and argv[0] in WITH_ARGS and "--" in argv else len(argv)
    a, rest = ap.parse_known_args(argv[:at])  # everything behind the first -- belongs to the program
    if rest:
        ap.error("unrecognized arguments: " + " ".join(rest) + (f" (put the arguments of your program behind --, like: ulf {a.command} app.ulf -- {' '.join(rest)})" if a.command in WITH_ARGS else ""))
    a.invocation = argv
    if at < len(argv):
        a.args += argv[at + 1:]
    if not a.command:
        print(HELP)
        return 0
    try:
        if a.command in ("check", "run", "build", "receipt", "compare"):
            path = a.source if a.command == "receipt" else a.file
            raw = read(path)
            if "FastAPI" in raw:
                from . import server
                if server.candidate(raw):
                    loaded[path] = raw
                    try:
                        a.server = server.Plan(raw)
                    except UlfError as e:
                        if e.code != "server_unsupported":
                            raise
                        from .hybrid import execute
                        return execute(a,path,raw,e,server=True)
                    if a.command == "compare":
                        raise UlfError("compare a server using tests/server_tests.py",1,"unsupported")
                    a.server.path = path
                    if getattr(a,"lib",False) or getattr(a,"since",None):
                        raise UlfError("server modules cannot be libraries or --since baselines",1,"unsupported")
                    token = server.active.set(a.server)
                    try:
                        if not getattr(a,"native",False):
                            try:
                                typed(raw)
                            except UlfError as e:
                                if e.code not in ("type","unsupported"):
                                    raise
                                from .hybrid import execute
                                return execute(a,path,raw,e,server=True)
                        return a.fn(a)
                    finally:
                        server.active.reset(token)
            if re.search(r"^use[ \t]+(?:py|python)\s*;?\s*$",raw,re.M) and not (
                    getattr(a,"native",False) or getattr(a,"lib",False) or getattr(a,"legacy_python",False)
                    or getattr(a,"since",None)):
                from .front import MARK
                try:
                    source = load(path)
                    typed(source)
                except UlfError as e:
                    if MARK in loaded.get(path, "") or getattr(e, "place", (path,))[0] != path:
                        raise
                    if re.search(r"^use[ \t]+(?:js|javascript|c|cs|csharp|java)\b",raw,re.M):
                        if e.code=="unsupported":
                            raise UlfError(e.msg+" (REAL Python cannot be linked into mixed-language files)",e.line,e.code)
                        raise
                    from .hybrid import execute
                    return execute(a,path,raw,e)
        if getattr(a, "legacy_python", False):
            from .py_native import legacy
            token = legacy.set(True)
            try:
                typed(load(a.file))
            finally:
                legacy.reset(token)
        return a.fn(a)
    except UlfError as e:
        path = getattr(a, "file", None) or "ulf " + a.command
        src = loaded.get(path, "")
        if hasattr(e, "place"):  # a problem while following imports, in one of the files
            path, src = e.place
        elif not src and path.endswith(".ulf") and os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                src = f.read()
        if a.command == "check" and a.json:
            problems = [dict(code=x.code, line=x.line, message=x.msg, severity="error") for x in getattr(e,"errors",[e])]
            print(json.dumps(dict(file=a.file,ok=False,all_proved=False,proofs_ran=False,problems=problems,functions=[],touches=[],notes=[])))
            return 1
        for x in getattr(e, "errors", [e]):
            say(path, src, x.line, "error: " + x.msg)
        return 1
