"""Random programs: ulf must print exactly what the real language prints. Usage: fuzz.py [seed]
And: whatever the verifier calls safe must never stop when it runs."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
CS = {"sbyte": 7, "byte": 8, "short": 15, "ushort": 16, "int": 31, "uint": 32, "long": 63, "ulong": 64}
C = {"signed char": 7, "unsigned char": 8, "short": 15, "unsigned short": 16, "int": 31, "unsigned int": 32, "long": 63, "unsigned long": 64}
SIGNED = {"sbyte", "short", "int", "long", "signed char"}


def program(lang, rnd):
    names, out = {}, []
    types = {"csharp": CS, "c": C}.get(lang)
    if lang == "csharp":  # C# bans mixing ulong with signed numbers, so a program gets one or the other
        only = ("uint", "ulong") if rnd.random() < .3 else [t for t in CS if t != "ulong"]
        types = {t: CS[t] for t in only}
    for i in range(14):
        n = f"v{i}"
        if types:
            t = rnd.choice(list(types))
            bits = types[t]
            hi = 2 ** bits - 1
            small = lang == "c" and t in SIGNED
            v = rnd.randint(-40, 40) if small else rnd.choice([0, 1, hi, hi - 1, rnd.randint(0, hi), rnd.randint(0, 50)])
            if t in SIGNED and rnd.random() < .5 and v > 0:
                v = -v
            suffix = {"ulong": "UL", "long": "L", "unsigned long": "UL"}.get(t, "")
            out.append(f"{t} {n} = {v}{suffix};")
            names[n] = t
        else:
            v = rnd.randint(-10 ** rnd.randint(1, 4), 10 ** rnd.randint(1, 4))
            out.append(f"{n} = {v}" if lang == "python" else f"let {n} = {v};")
            names[n] = "int"
        # doubles
    for i in range(6):
        v = repr(rnd.choice([0.1, 1.5, -2.25, 1e10, 3.0, rnd.uniform(-9, 9)]))
        names[f"d{i}"] = "double"
        out.append({"python": f"d{i} = {v}", "js": f"let d{i} = {v};"}.get(lang, f"double d{i} = {v};"))
    ints = [n for n in names if n[0] == "v"]
    floats = [n for n in names if n[0] == "d"]

    def iexp(d):
        if d == 0 or rnd.random() < .15:
            return rnd.choice(ints) if rnd.random() < .8 else str(rnd.randint(0, 9))
        k = rnd.random()
        a, b = iexp(d - 1), iexp(d - 1)
        if k < .5:
            return f"({a} {rnd.choice('+-*')} {b})"
        if k < .62:
            if lang == "js":
                return f"Math.floor({a} / ({b} * 2 + 1))"
            op = {"python": rnd.choice(["//", "%"])}.get(lang, rnd.choice("/%"))
            return f"({a} {op} {rnd.choice([3, 7, 10, 255])})"
        if k < .8:
            return f"({a} {rnd.choice('&|^')} {b})"
        if k < .9:
            return f"({a} >> {rnd.randint(0, 7)})"
        return f"({a} if {bexp(d - 1)} else {b})" if lang == "python" else f"({bexp(d - 1)} ? {a} : {b})"

    def fexp(d):
        if d == 0:
            return rnd.choice(floats)
        a, b = fexp(d - 1), rnd.choice([fexp(d - 1), iexp(1)])
        if lang == "js" and "v" in b:
            b = f"({b} + 0)"  # known difference: ulf's whole numbers have no minus zero
        return f"({a} {rnd.choice('+-*/')} {b})" if lang != "python" else f"({a} {rnd.choice('+-*')} {b})"

    def bexp(d):
        op = rnd.choice(["<", "<=", ">", ">=", "==", "!="])
        if lang == "js" and op[1:] == "=" and op[0] in "=!":
            op += "="
        r = f"({iexp(max(0, d - 1))} {op} {iexp(max(0, d - 1))})"
        if d and rnd.random() < .3:
            r = f"({r} {rnd.choice(['and', 'or'] if lang == 'python' else ['&&', '||'])} {bexp(d - 1)})"
        return r
    for i in range(60):
        e, k = (iexp(2), "i") if i % 3 == 0 else (fexp(2), "f") if i % 3 == 1 else (bexp(2), "b")
        if lang == "python":
            out.append(f"print({e})")
        elif lang == "js":
            out.append(f"console.log({'0.5 + ' if k == 'i' else ''}{e});")
        elif lang == "csharp":
            out.append(f"Console.WriteLine({e});")
        elif k == "i":
            out.append(f'printf("%lu\\n", (unsigned long)({e}));')
        else:
            out.append(f'printf("{"%.17f" if k == "f" else "%d"}\\n", {e});')
        # narrow stores
        if types and i % 5 == 0:
            n = rnd.choice(ints)
            out.append(f"{n} = ({names[n]})({iexp(1)});" if not (lang == "c" and names[n] in ("int", "long")) else f"{n} -= 1;")
    body = "\n".join(out)
    if lang == "c":
        return "use c\n#include <stdio.h>\nint main(void) {\n" + body + "\nreturn 0;\n}\n"
    return f"use {lang}\n" + ("using System;\n" if lang == "csharp" else "") + body + "\n"


def compare(job):
    lang, seed = job
    src = program(lang, random.Random(f"{lang}{seed}"))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, f"{lang}{seed}.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([ULF, "compare", p], capture_output=True, text=True)
        # C# refuses some random mixes, like ulong with int. If only ulf refuses, that is a bug too.
        both = lang == "csharp" and "error CS" in r.stdout + r.stderr
        if lang == "csharp" and ": error: " in r.stderr and not both:
            c = os.path.join(d, "u.cs")
            with open(c, "w") as f:
                f.write("#pragma warning disable\n" + src.split("\n", 1)[1])
            both = b"error CS" in subprocess.run(["dotnet", "run", c], stdout=subprocess.PIPE).stdout
        if lang == "c" and "stopped: a whole number" in r.stderr:
            # C gives no meaning to this overflow, and ulf stops. Ask clang's own checker to confirm it.
            c = os.path.join(d, "u.c")
            with open(c, "w") as f:
                f.write(src.split("\n", 1)[1])
            subprocess.run(["clang", "-w", "-fsanitize=undefined", "-fno-sanitize-recover=all", c, "-o", c + ".out"], check=True)
            if subprocess.run([c + ".out"], capture_output=True).returncode:
                return job, "undefined in C", "", src
        return job, "same" if r.returncode == 0 else "refused" if both else "BAD", r.stdout + r.stderr, src


def safe_program(rnd):
    """A small function with loops and lists, plus calls to it with many inputs."""
    lines = ["use python", "def f(a: int, b: int) -> int:", "    xs = [0] * %d" % rnd.randint(1, 6), "    t = 0", "    k = %d" % rnd.randint(0, 3)]

    def e(d=1):
        if d == 0:
            return rnd.choice(["a", "b", "t", "k", str(rnd.randint(-3, 12))])
        return f"({e(d - 1)} {rnd.choice(['+', '-', '*', '//', '%', '&', '>>'])} {e(d - 1)})"

    def block(ind, depth):
        pad = "    " * ind
        for _ in range(rnd.randint(1, 3)):
            r = rnd.random()
            if r < .3:
                lines.append(f"{pad}{rnd.choice(['t', 'k'])} = {e()}")
            elif r < .5:
                lines.append(f"{pad}xs[{rnd.choice(['k', 't', e()])}] = {e(0)}")
            elif r < .6:
                lines.append(f"{pad}t += xs[{e(0)}]")
            elif depth and r < .8:
                lines.append(f"{pad}if {e(0)} {rnd.choice(['<', '>', '==', '<='])} {e(0)}:")
                block(ind + 1, depth - 1)
            elif depth:
                v = f"i{ind}"
                lines.append(f"{pad}for {v} in range({rnd.randint(-1, 3)}, {rnd.choice(['len(xs)', '5', 'b'])}):")
                lines.append(f"{pad}    {rnd.choice([f'xs[{v}] = {v}', f't = {v}', 'k += 1', f'if {v} > 2: break'])}")
                block(ind + 1, depth - 1)
            else:
                lines.append(f"{pad}k += 1")
    block(1, 2)
    lines.append("    return t")
    return "\n".join(lines) + "\n"


def sound(seed):
    """If the verifier says f is safe, no input may stop it."""
    import json
    rnd = random.Random(f"safe{seed}")
    src = safe_program(rnd)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "s.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([ULF, "check", "--json", "--seconds", "8", p], capture_output=True, text=True)
        try:
            info = json.loads(r.stdout)
            fn = info["functions"][0]
        except (ValueError, IndexError):
            return seed, "BAD", r.stdout + r.stderr, src
        py = src.split("\n", 1)[1]
        spots = [0, 1, -1, 2, 3, 5, 7, -4, 40, 2 ** 31, 2 ** 62, 2 ** 63 - 1, -2 ** 63]
        # Real Python plays the program, with ulf's limits checked after each run.
        env = {}
        exec(compile(py.replace("def f", "def f"), "f", "exec"), env)
        stops = None
        for a in spots:
            for b in [x for x in spots if x < 100]:
                got = simulate(py, a, b)
                if got:
                    stops = (a, b, got)
                    break
            if stops:
                break
        broken = [i for i in info["problems"] if i["code"].endswith("broken")]
        if fn["status"] == "proved":
            return seed, "BAD" if stops else "proved", f"proved safe, but stops: {stops}", src
        for i in broken:  # every example must really stop the program
            import re
            m = re.search(r"a = (-?\d+), b = (-?\d+)", i["message"])
            if m and int(m[2]) < 1000 and not simulate(py, int(m[1]), int(m[2])):
                return seed, "BAD", f"example does not stop: {i}", src
        return seed, "broken" if broken else "open", "", src


class Num(int):
    """A 64-bit whole number that stops on overflow, like ulf's."""


for _op in ("add", "sub", "mul", "floordiv", "mod", "and", "rshift", "neg"):
    def _make(op):
        def go(self, *o):
            r = getattr(int, f"__{op}__")(self, *o)
            if not -2 ** 63 <= r < 2 ** 63 or op == "mod" and self == -2 ** 63 and o[0] == -1:
                raise OverflowError
            return Num(r)
        return go
    setattr(Num, f"__{_op}__", _make(_op))
    if _op != "neg":
        setattr(Num, f"__r{_op}__", (lambda op: lambda self, o: getattr(Num(o), f"__{op}__")(self))(_op))


def simulate(py, a, b):
    env = {}
    exec(py, env)
    try:
        env["f"](Num(a), Num(b))
    except (OverflowError, ZeroDivisionError, IndexError, ValueError) as e:
        return type(e).__name__
    return None


if __name__ == "__main__":
    base = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 12
    jobs = [(l, base + i) for i in range(count) for l in (sys.argv[3].split(",") if len(sys.argv) > 3 else ("python", "js", "c", "csharp"))]
    bad = 0
    with ThreadPoolExecutor(6) as ex:
        a, b = ex.map(compare, jobs), ex.map(sound, range(base, base + count * 5))
        for part, title in ((list(a), "same output as the real language"), (list(b), "verifier answers")):
            tally = {}
            for job, verdict, text, src in part:
                tally[verdict] = tally.get(verdict, 0) + 1
                if verdict == "BAD":
                    bad += 1
                    if bad <= 4:
                        print(f"BAD {job}\n{text[:900]}\n{src if len(src) < 1500 else ''}")
            print(f"{title}: {tally}")
    sys.exit(bool(bad))
