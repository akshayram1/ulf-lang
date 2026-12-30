"""Proofs about texts: fixed cases, then random functions with random rules, compared with real Python.
A proved rule must never be seen broken, and every example of a broken rule must really break it.
Usage: text_proof_tests.py [seed] [random functions]"""
import collections, itertools, json, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
# (name, wanted: proved, open or broken, code)
CASES = [
    ("join", "proved", '# ensures: result == "Hi " + a\ndef f(a: str) -> str:\n    return "Hi " + a\n'),
    ("join in steps", "proved", '# ensures: result == "<" + a + ">"\ndef f(a: str) -> str:\n    r = "<"\n    r += a\n    r += ">"\n    return r\n'),
    ("starts", "proved", '# ensures: result.startswith("Hi")\ndef f(a: str) -> str:\n    return "Hi " + a\n'),
    ("not starts", "proved", '# ensures: not result.startswith("Ho")\ndef f(a: str) -> str:\n    return "Hi " + a\n'),
    ("starts on two paths", "proved", '# ensures: result.startswith("a") or result.startswith("b")\ndef f(a: str, n: int) -> str:\n    if n > 0:\n        r = "a" + a\n    else:\n        r = "b" + a\n    return r\n'),
    ("ends", "proved", '# ensures: result.endswith(".txt")\ndef f(a: str) -> str:\n    if a.endswith(".txt"):\n        return a\n    return a + ".txt"\n'),
    ("contains", "proved", '# ensures: result == ("@" in a)\ndef f(a: str) -> bool:\n    return "@" in a\n'),
    ("one character", "proved", '# ensures: ("-" in result) == ("-" in a)\ndef f(a: str) -> str:\n    return "x" + a + "y"\n'),
    ("two characters can meet", "open", '# ensures: ("xa" in result) == ("xa" in a)\ndef f(a: str) -> str:\n    return "x" + a\n'),
    ("find", "proved", '# ensures: result == ("@" in a)\ndef f(a: str) -> bool:\n    return a.find("@") >= 0\n'),
    ("number", "proved", '# ensures: result == f"No {n}"\ndef f(n: int) -> str:\n    return "No " + str(n)\n'),
    ("empty", "proved", '# ensures: len(result) >= 1\ndef f(a: str) -> str:\n    return "guest" if a == "" else a\n'),
    ("strip", "proved", '# ensures: result == a.strip()\ndef f(a: str) -> str:\n    return a.strip()\n'),
    ("starts with a longer part", "proved", '# ensures: result.startswith("a" + a)\ndef f(a: str) -> str:\n    return "a" + a + "b"\n'),
    ("the start fits, the rest may not", "open", '# ensures: result.startswith("a" + b)\ndef f(a: str, b: str) -> str:\n    return "ab" + a\n'),
    ("wrong start", "open", '# ensures: result.startswith("Ho")\ndef f(a: str) -> str:\n    return "Hi " + a\n'),
    ("wrong code", "broken", '# ensures: result == 10 or a != "SAVE10"\ndef f(a: str) -> int:\n    return 10 if a == "SAVE20" else 0\n'),
    ("wrong length", "broken", '# requires: len(a) >= 3 and len(a) <= 5\n# ensures: len(result) >= 4\ndef f(a: str) -> str:\n    return a\n'),
    ("wrong word", "broken", '# ensures: result == "free" or result == "paid"\ndef f(n: int) -> str:\n    return "free" if n >= 1000 else "pad"\n'),
    ("a text in a loop", "open", '# ensures: result == a\ndef f(a: str) -> str:\n    r = ""\n    for c in a:\n        r += c\n    return r\n'),
]
WORDS = ["", "a", "b", "ab", "ba", "-", "é", "x-", "aa"]
POOL = ["", "a", "b", "ab", "ba", "aab", "-", "a-b", "é", "x-", "x-a", "😀", "B", "aa", "abab", "bx-", "éa", "Ab", " a "]


def check(src):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.ulf")
        with open(p, "w") as f:
            f.write("use python\n" + src)
        r = subprocess.run([sys.executable, ULF, "check", "--json", "--no-cache", p], capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except ValueError:
        raise AssertionError(f"no answer:\n{src}\n{r.stdout[-500:]}{r.stderr[-1500:]}")


def rules(got):
    return [x for x in got["problems"] if x["code"].startswith("rule")]


def verdict(got):
    bad = rules(got)
    return "proved" if not bad else "broken" if any(x["inputs"] or x["returned"] is not None for x in bad) else "open"


def fixed(case):
    name, want, src = case
    got = check(src)
    return "text: " + name, verdict(got) == want, json.dumps(got)[:900], {}


class Gen:
    def __init__(self, r): self.r = r

    def word(self): return json.dumps(self.r.choice(WORDS), ensure_ascii=False)

    def text(self, d, names):
        r = self.r
        if d <= 0 or r.random() < 0.25:
            return r.choice(names + [self.word()])
        return r.choice([lambda: f"({self.text(d - 1, names)} + {self.text(d - 1, names)})", lambda: f"({self.text(d - 1, names)} + {self.text(d - 1, names)})",
                         lambda: f"{self.text(d - 1, names)}.strip()", lambda: f"({self.text(d - 1, names)} if {self.cond(d - 1, names)} else {self.text(d - 1, names)})"])()

    def cond(self, d, names):
        a, b, r = self.text(d - 1, names), self.text(d - 1, names), self.r
        c = r.choice([f"{a} == {b}", f"{a} != {b}", f"{b} in {a}", f"{a}.startswith({b})", f"{a}.endswith({b})", f"len({a}) {r.choice(['<', '>=', '=='])} {r.randint(0, 3)}",
                      f"{a}.find({b}) {r.choice(['>= 0', '== 0', '< 0', '== 1'])}", f"len({a}) >= len({b})"])
        return f"({c})" if d <= 0 or r.random() < 0.6 else f"({c} {r.choice(['and', 'or'])} {self.cond(d - 1, names)})"

    def function(self):
        r, names, out = self.r, ["a", "b"], []
        for i in range(r.randint(0, 2)):
            out.append(f"    v{i} = {self.text(2, names)}")
            if r.random() < 0.5:
                out += [f"    if {self.cond(1, names)}:", f"        v{i} = {self.text(1, names + [f'v{i}'])}"]
            names = names + [f"v{i}"]
        back = self.text(2, names)
        kind = r.random()
        seen = ["a", "b", "result"]
        w, one = json.dumps(r.choice(["a", "b", "ab", "ba", "aa", "x-"])), r.choice(["in", "starts", "ends"])
        has = (lambda t: f"({w} in {t})") if one == "in" else lambda t: f"{t}.{one}with({w})"
        either = " or ".join(has(n) for n in r.sample(["a", "b"], r.randint(1, 2)))
        rule = f"{has('result')} == ({either})" if r.random() < 0.3 else f"result == {back}" if kind < 0.15 and not out else self.cond(2, seen) if kind < 0.6 else \
            f"not {self.cond(1, seen)} or {self.cond(1, seen)}"
        return out + [f"    return {back}"], rule


def fuzz(seed):
    g, src, count = Gen(random.Random(seed)), "", collections.Counter()
    all_ = []
    for i in range(6):
        body, rule = g.function()
        all_.append(rule)
        src += f"# ensures: {rule}\ndef f{i}(a: str, b: str) -> str:\n" + "\n".join(body) + "\n"
    try:
        got = check(src)
    except AssertionError as e:
        return f"random {seed}", False, str(e), count
    here = {}
    exec(src, here)

    def holds(i, a, b): return bool(eval(all_[i], {"a": a, "b": b, "result": here[f"f{i}"](a, b)}))
    for i in range(6):
        mine = [x for x in rules(got) if x["function"] == f"f{i}"]
        at = f"f{i}: {all_[i]}\n{src}"
        real = next(((a, b) for a, b in itertools.product(POOL, POOL) if not holds(i, a, b)), None)
        if not mine:
            count["proved"] += 1
            if real:
                return f"random {seed}", False, f"UNSOUND: proved, but false for {real!r}: {at}", count
        elif mine[0]["inputs"]:
            count["broken, with an example"] += 1
            a, b = mine[0]["inputs"].get("a", ""), mine[0]["inputs"].get("b", "")
            if "long)" not in a + b and holds(i, a, b):
                return f"random {seed}", False, f"WRONG EXAMPLE {a!r}, {b!r}: {at}", count
        else:
            count["not proved, and it is false" if real else "not proved, but no counterexample was seen"] += 1
    return f"random {seed}", True, "", count


if __name__ == "__main__":
    seed, n = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 30
    total = collections.Counter()
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(fixed, CASES)) + list(ex.map(fuzz, range(seed, seed + n)))
    for name, ok, text, count in res:
        total.update(count)
        if not ok:
            print(f"FAIL  {name}\n{text}")
    print(dict(total))
    print(f"{sum(r[1] for r in res)} of {len(res)} text proof checks passed")
    sys.exit(not all(r[1] for r in res))
