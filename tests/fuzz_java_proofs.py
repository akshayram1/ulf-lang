"""Random Java functions with rules about results that real Java gave. A false rule must never be proved, a true rule must never be called broken,
and a function that stopped must never be called safe. Needs a JDK.
python3 tests/fuzz_java_proofs.py [seed] [programs]"""
import os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from fuzz_java import ULF, Make

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from ulf.cli import java_program  # noqa: E402

INTS = ["0", "1", "-1", "7", "-13", "255", "65536", "2147483647", "-2147483648", "1000003"]
LONGS = [x + "L" for x in INTS] + ["9223372036854775807L", "-9223372036854775808L", "4294967296L"]
WORDS = ['""', '"a"', '"abc"', '"a,b,"', '" x "', '"42"', '"aXa"']


class Small(Make):
    def printable(self, depth=1): return self.num(self.r.choice(["int", "long", "byte", "short", "char"]), 0) if self.r.random() < 0.6 else self.text(0)
    def format(self): return self.text(0)


def function(r, i):
    m = Small(r)
    m.vars = {"a": "int", "b": "long", "s": "String", "c": "char"}
    ty = r.choice(["int", "int", "long", "byte", "char", "short", "boolean"])
    body = []
    for _ in range(r.randint(0, 2)):
        t, v = r.choice(["int", "long", "byte", "char", "String", "boolean"]), m.name()
        body.append(f"    {t} {v} = {whole(m, t)};")
        m.vars[v] = t
        if r.random() < 0.5:
            t2 = r.choice(["int", "long"])
            body.append(f"    if ({m.test(1)}) {v} " + (f"= {m.text(0)};" if t == "String" else f"= {m.test(1)};" if t == "boolean" else f"{r.choice(['+=', '-=', '*=', '&=', '<<=', '>>>='])} {whole(m, t2, 1)};"))
    return ty, "\n".join(body + [f"    return {whole(m, ty)};"])


def whole(m, ty, depth=2):
    """Without float and double: the prover works with those as real rules about bits, which takes long."""
    for _ in range(200):
        x = m.text(1) if ty == "String" else m.test(depth) if ty == "boolean" else m.num(ty, depth)
        if not re.search(r"double|float|\d\.\d|\d[ed]\b|\de\d|\d\.\d*f|round|0f", x):
            return x
    return {"String": '"q"', "boolean": "true"}.get(ty, "(" + ty + ") 3")


def run(cmd, **k): return subprocess.run(cmd, capture_output=True, text=True, **k)


def job(seed):
    r = random.Random(seed)
    fs, bad, count = [function(r, i) for i in range(8)], [], [0, 0, 0]
    sets = [(r.choice(INTS), r.choice(LONGS), r.choice(WORDS), f"(char) {r.choice([0, 97, 48, 65535, 90])}") for _ in fs]
    code = "use java\n" + "".join(f"static {ty} f{i}(int a, long b, String s, char c) {{\n{b}\n}}\n" for i, (ty, b) in enumerate(fs))
    show = lambda i, ty: ("(int) " if ty in ("char", "byte", "short") else "") + f"f{i}({', '.join(sets[i])})"
    main = "public static void main(String[] args) {\n" + "".join(f"    System.out.println({show(i, ty)});\n" for i, (ty, _) in enumerate(fs)) + "}\n"
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        got = run(java_program((code + main)[9:], d))
        if got.returncode:
            return seed, [f"real Java stopped: {got.stderr[:300]}"], count, code + main
        seen = got.stdout.split("\n")
        out, lies, at = "use java\n", [], []
        for i, (ty, b) in enumerate(fs):
            lie = r.random() < 0.5
            lies.append(lie)
            a, w, s, c = sets[i]
            value = seen[i] + ("L" if ty == "long" else "")
            res = "result" if ty in ("long", "boolean", "int") else "(int) result"
            at.append(out.count("\n") + 1)
            out += f"// ensures: !(a == {a} && b == {w} && s.equals({s}) && c == {c}) || {res} {'!=' if lie else '=='} {value}\nstatic {ty} f{i}(int a, long b, String s, char c) {{\n{b}\n}}\n"
        with open(p, "w") as f:
            f.write(out + main)
        said = run([sys.executable, ULF, "check", p])
        said = said.stdout + said.stderr
        q = os.path.join(d, "b.ulf")
        with open(q, "w") as f:
            f.write(code + main)
        ran = run([sys.executable, ULF, "run", q])
        rows = ran.stdout.split("\n")
        stopped = len(rows) - 1 if ran.returncode else None
        if ran.returncode and "stopped" not in ran.stderr:
            bad.append("ulf did not run it: " + ran.stderr[:600])
        if any(x != y for x, y in zip(rows[:-1], seen)):
            bad.append("different output")
        for i, lie in enumerate(lies):
            line = next((x for x in said.split("\n") if x.startswith(f"proved: f{i}:")), "")
            proved, broken = "rule(s) hold" in line, re.search(rf"a\.ulf:{at[i]}: error: .*does not always hold.*", said)
            count[0 if proved else 1 if broken else 2] += 1
            if lie and proved:
                bad.append(f"f{i}: a false rule was proved")
            if not lie and broken:
                bad.append(f"f{i}: a true rule was called broken: {broken.group()[:200]}")
            if stopped == i and "cannot stop" in line:
                bad.append(f"f{i}: called safe, but it stopped: {ran.stderr[:300]}")
    return seed, bad, count, out + main + "\n/*\n" + said + "\n*/\n"


if __name__ == "__main__":
    first, n = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(job, range(first, first + n)))
    total = [sum(c[2][k] for c in res) for k in range(3)]
    for seed, bad, _, src in res:
        if bad:
            keep = os.path.join(tempfile.gettempdir(), f"ulf_java_proof_{seed}.ulf")
            with open(keep, "w") as f:
                f.write(src)
            print(f"PROBLEM seed {seed}: {keep}\n  " + "\n  ".join(bad))
    print(f"{sum(not r[1] for r in res)} of {n} programs fine; rules proved {total[0]}, called broken {total[1]}, open {total[2]}")
    sys.exit(any(r[1] for r in res))
