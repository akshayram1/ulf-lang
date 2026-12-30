"""Random functions with errors, finally and empty values, with random rules. Real Python runs them: a rule that is 'proved' must never be seen broken.
python3 tests/fuzz_error_proofs.py [seed] [programs]"""
import json, os, random, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from fuzz_errors import HEAD, ULF, Make


class Small(Make):
    """Short functions about one try, with simple numbers, so that the solver has an answer for most of them."""
    def num(self, depth=2):
        k = self.r.random()
        if k < 0.08 and self.funcs and not self.calm:
            return f"f{self.r.randrange(self.funcs)}({self.r.choice('nab')})"
        if k < 0.14 and self.known:
            return self.r.choice(self.known)
        return self.r.choice(["a", "b", "c", "n", str(self.r.randint(0, 9)), str(self.r.randint(0, 9))])

    def body(self, depth, size=None):
        if size != 4:
            return Make.body(self, depth, size)
        return self.attempt(2) or self.put(f"return {self.r.choice('abc')}") or True


def job(seed):
    r = random.Random(seed)
    m = (Small if seed % 4 else Make)(r, "python")
    fs = [m.function() for _ in range(8)]
    calls = "import json\nout = {}\nimport io, contextlib\nfor f in (" + "".join(f"f{i}, " for i in range(8)) + "):\n    for n in range(0, 97, 3):\n        try:\n            with contextlib.redirect_stdout(io.StringIO()):\n" \
            "                got = f(n)\n            out.setdefault(f.__name__, []).append([n, got])\n        except Exception:\n            pass\nprint(json.dumps(out))\n"
    code = HEAD["python"].split("\n", 1)[1] + "".join(fs)
    with tempfile.TemporaryDirectory() as d:
        real = os.path.join(d, "real.py")
        with open(real, "w") as f:
            f.write("from __future__ import annotations\n" + code + calls)
        seen = json.loads(subprocess.run([sys.executable, "-I", real], capture_output=True, text=True, check=True).stdout)
        rules, src = {}, HEAD["python"]
        for i, f in enumerate(fs):
            got = [v for _, v in seen.get(f"f{i}", [])] or [0]
            k = r.choice([max(got), min(got), r.choice(got), max(got) - 1, 1, 2, 3])
            rules[f"f{i}"] = (r.choice(["<=", ">=", "==", "==", "!=", "!="]), k)
            src += f"# requires: n >= 0 and n <= 96\n# ensures: result {rules[f'f{i}'][0]} {k}\n" + f
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write(src)
        q = subprocess.run([sys.executable, ULF, "check", "--json", "--no-cache", "--seconds", "20", os.path.join(d, "a.ulf")], capture_output=True, text=True)
    info = json.loads(q.stdout)
    if not info["proofs_ran"]:
        return 0, [(seed, "no proofs", q.stdout[-800:], src)]
    good = {f["name"] for f in info["functions"]} - {p["function"] for p in info["problems"] if p["code"].startswith("rule_")} - {f["name"] for f in info["functions"] if f["depends_on"]}
    bad = []
    for n in good:
        op, k = rules[n]
        broken = [(a, v) for a, v in seen.get(n, []) if not eval(f"{v} {op} {k}")]
        if broken:
            bad.append((seed, n, f"proved: result {op} {k}, but real Python gives {broken[:3]}", src))
    return len(good), bad


if __name__ == "__main__":
    first, count = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 20
    with ThreadPoolExecutor(3) as ex:
        res = list(ex.map(job, range(first, first + count)))
    wrong = [b for _, bad in res for b in bad]
    for seed, name, text, src in wrong[:3]:
        print(f"WRONG PROOF seed {seed} {name}: {text}\n{src}\n")
    print(f"{sum(g for g, _ in res)} rules proved in {count * 8} functions, {len(wrong)} of them wrong")
    sys.exit(bool(wrong))
