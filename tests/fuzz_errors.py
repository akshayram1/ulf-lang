"""Random functions with try, raise, finally, loops and empty values: ulf must do what real Python, Node and .NET do.
python3 tests/fuzz_errors.py [seed] [programs for each language]"""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
UP = {"Low": "Bad", "Bad": None, "Other": None}  # the program's own errors; Num is what the language raises for a text that is no number
NUM = {"python": "ValueError", "js": "RangeError", "csharp": "FormatException"}
HEAD = {
    "python": "use python\nclass Bad(Exception):\n    pass\nclass Low(Bad):\n    pass\nclass Other(Exception):\n    pass\n",
    "js": "use js\nclass Bad extends Error { constructor(m: string) { super(m); this.name = \"Bad\" } }\nclass Low extends Bad { constructor(m: string) { super(m); this.name = \"Low\" } }\n"
          "class Other extends Error { constructor(m: string) { super(m); this.name = \"Other\" } }\n",
    "csharp": "use csharp\nusing System;\nusing System.Collections.Generic;\n"}
TAIL = "class Bad : Exception { public Bad(string m) : base(m) { } }\nclass Low : Bad { public Low(string m) : base(m) { } }\nclass Other : Exception { public Other(string m) : base(m) { } }\n"


class Make:
    def __init__(self, r, lang):
        self.r, self.lang, self.py, self.funcs, self.n = r, lang, lang == "python", 0, 0

    # ---- numbers from 0 to 96, so nothing can overflow

    def num(self, depth=2):
        r = self.r
        k = r.random()
        if depth and k < 0.3:
            return f"(({self.num(depth - 1)} {r.choice('+*')} {self.num(depth - 1)}) % 97)"
        if depth and k < 0.45 and self.funcs and not self.calm:
            return f"f{r.randrange(self.funcs)}({self.num(depth - 1)})"
        if depth and k < 0.55 and self.lang != "js" and not self.calm:
            t = r.choice(['"7"', '"x"', '""', '" 12 "'])
            return f"int({t})" if self.py else f"int.Parse({t})"
        if k < 0.62 and self.known:
            v = r.choice(self.known)
            return v + ".Value" if self.lang == "csharp" else v
        return r.choice(["a", "b", "c", "n", str(r.randint(0, 9))])

    def test(self, depth=1):
        r = self.r
        if depth and r.random() < 0.25:
            return f"({self.test(0)} {r.choice(['and', 'or'] if self.py else ['&&', '||'])} {self.test(0)})"
        return f"{self.num(1)} {r.choice(['<', '<=', '>', '==' if self.lang != 'js' else '==='])} {self.num(1)}"

    def empty(self, v, no=False):
        if self.py:
            return f"{v} is {'not ' if no else ''}None"
        return f"{v} {'!' if no else '='}={'=' if self.lang == 'js' else ''} null"

    # ---- statements, as lines

    def put(self, *lines): self.out += ["    " * self.ind + x for x in lines]

    def show(self, *parts):
        a = ", ".join(parts)
        self.put(f"print({a})" if self.py else f"console.log({a})" if self.lang == "js" else 'Console.WriteLine($"' + " ".join("{" + p + "}" for p in parts) + '");')

    def let(self, v, x): self.put(f"{v} = {x}" + (";" if self.lang == "csharp" else ""))

    def inside(self, head, fn, *a):
        self.put(head + (":" if self.py else " {"))
        self.ind += 1
        left = fn(*a)
        self.ind -= 1
        if not self.py:
            self.put("}")
        return left

    def body(self, depth, size=None):
        """Returns True when nothing behind it can run."""
        known = list(self.known)
        for _ in range(size or self.r.randint(1, 3)):
            if self.stmt(depth):
                self.known = known
                return True
        self.known = known
        return False

    def stmt(self, depth):
        r, end = self.r, ";" if self.lang == "csharp" else ""
        k = r.random()
        if self.calm or depth == 0:
            k *= 0.5
        if k < 0.15:
            self.show(*(r.choice("abc") for _ in range(2)))
        elif k < 0.3:
            self.let(r.choice("abc"), self.num())
        elif k < 0.36:
            v = r.choice("op")
            some = r.random() < 0.5
            self.let(v, self.num(1) if some else "None" if self.py else "null")
            self.known = [x for x in self.known if x != v]
        elif k < 0.42:
            self.show(r.choice("op")) if self.lang != "csharp" else self.put(f'Console.WriteLine($"[{{{r.choice("op")}}}]");')
        elif k < 0.5 and not self.calm:
            j = r.random()
            if j < 0.35 and self.loops:
                self.put(r.choice(["break", "continue"]) + end)
                return True
            if j < 0.6:
                self.put(f"return {self.num()}{end}")
                return True
            if j < 0.7 and self.caught:
                self.put({"python": "raise", "js": f"throw {self.caught[-1]}", "csharp": "throw;"}[self.lang])
                return True
            self.n += 1
            kind = r.choice(["Bad", "Low", "Other", NUM[self.lang] if self.lang != "csharp" else "Bad"])
            self.put(f'raise {kind}(f"m{self.n} {{a}}")' if self.py else f"throw new {kind}(`m{self.n} ${{a}}`)" if self.lang == "js" else f'throw new {kind}($"m{self.n} {{a}}");')
            return True
        elif k < 0.6:
            v = r.choice("op")
            left = self.checked(v, depth)
            return left
        elif k < 0.7:
            t = self.test()
            x = self.inside(f"if {t}" if self.py else f"if ({t})", self.body, depth - 1)
            if r.random() < 0.5:
                y = self.inside("else", self.body, depth - 1)
                self.known = []
                return x and y
            self.known = []
        elif k < 0.8:
            self.n += 1
            i, m, known = f"i{self.n}", r.randint(1, 3), self.known
            self.known, self.loops = [], self.loops + 1
            self.inside({"python": f"for {i} in range({m})", "js": f"for (let {i} = 0; {i} < {m}; {i}++)", "csharp": f"for (int {i} = 0; {i} < {m}; {i}++)"}[self.lang], self.body, depth - 1)
            self.known, self.loops = [], self.loops - 1
        else:
            return self.attempt(depth)
        return False

    def checked(self, v, depth):
        no = self.r.random() < 0.5
        c = self.empty(v, no)
        known = self.known

        def part(yes):
            self.known = [x for x in known if x != v] + ([v] if yes else [])
            return self.body(depth - 1)
        x = self.inside(f"if {c}" if self.py else f"if ({c})", part, no)
        y = self.inside("else", part, not no)
        self.known = []
        return x and y

    def attempt(self, depth):
        r, known = self.r, self.known
        self.known = []
        kinds = r.sample(["Low", "Bad", "Other", NUM[self.lang]], r.randint(1, 3)) if r.random() < 0.8 else []
        kinds.sort(key=lambda k: k == "Bad")  # Low before Bad, or .NET refuses it
        every = not kinds or r.random() < 0.3
        final = r.random() < 0.4
        self.n += 1
        e = f"e{self.n}"
        lefts = [self.inside("try", self.body, depth - 1)]
        inner = f"{e}.message" if self.lang == "js" else f"{e}.Message"

        def handler(kind):
            self.known = []
            self.caught.append(e)
            if self.py:
                self.put(f"print('{kind}', type({e}).__name__, {e})")
            elif self.lang == "js":
                self.put(f"console.log('{kind}', {inner}, `${{{e}}}`)")
            else:
                self.put(f'Console.WriteLine("{kind} " + {e}.GetType().Name + " " + {inner});')
            left = self.body(depth - 1)
            self.caught.pop()
            return left
        if self.lang == "js":
            def chain():
                sides = []
                for i, k in enumerate(kinds):
                    sides.append(self.inside(("else " if i else "") + f"if ({e} instanceof {k})", handler, k))
                if kinds:
                    def rest():
                        self.put(f"throw {e}")
                        return True
                    sides.append(self.inside("else", (lambda: handler("all")) if every else rest))
                    return all(sides)
                return handler("all")
            lefts.append(self.inside(f"catch ({e})", chain))
        else:
            for k in kinds:
                lefts.append(self.inside(f"except {k} as {e}" if self.py else f"catch ({k} {e})", handler, k))
            if every:
                lefts.append(self.inside(f"except Exception as {e}" if self.py else f"catch (Exception {e})", handler, "all"))
        self.known = []
        if self.py and r.random() < 0.3 and not lefts[0]:
            lefts[0] = self.inside("else", self.body, depth - 1)
        if final:
            calm, self.calm = self.calm, True
            self.inside("finally", self.body, 0)
            self.calm = calm
        self.known = []
        return all(lefts)

    def function(self):
        self.out, self.ind, self.known, self.calm, self.loops, self.caught = [], 1, [], False, 0, []
        end = ";" if self.lang == "csharp" else ""
        for i, v in enumerate("abc"):
            self.put({"python": f"{v} = {i + 1}", "js": f"let {v}: int = {i + 1}", "csharp": f"int {v} = {i + 1};"}[self.lang])
        for v, x in (("o", "n"), ("p", "")):
            x = x or ("None" if self.py else "null")
            self.put({"python": f"{v}: int | None = {x}", "js": f"let {v}: int | null = {x}", "csharp": f"int? {v} = {x};"}[self.lang])
        if not self.body(3, 4):
            self.put(f"return ((a + b) % 97){end}")
        i = self.funcs
        self.funcs += 1
        head = {"python": f"def f{i}(n: int) -> int:", "js": f"function f{i}(n: int): int {{", "csharp": f"static int f{i}(int n) {{"}[self.lang]
        return "\n".join([head] + self.out + ([] if self.py else ["}"])) + "\n"

    def program(self, size=14):
        fs = "".join(self.function() for _ in range(size))
        calls = ""
        for i in range(size):
            for n in (0, 1, 4):
                calls += {"python": f"try:\n    print('f{i}', f{i}({n}))\nexcept Exception as e:\n    print('out', type(e).__name__, e)\n",
                          "js": f"try {{ console.log('f{i}', f{i}({n})) }} catch (e) {{ console.log('out', String(e)) }}\n",
                          "csharp": f"try {{ Console.WriteLine($\"f{i} {{f{i}({n})}}\"); }} catch (Exception e) {{ Console.WriteLine(\"out \" + e.GetType().Name + \" \" + e.Message); }}\n"}[self.lang]
        return HEAD[self.lang] + (calls + fs + TAIL if self.lang == "csharp" else fs + calls)


def job(a):
    seed, lang = a
    src = Make(random.Random(f"{seed}{lang}"), lang).program()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        with open(p, "w") as f:
            f.write(src)
        r = subprocess.run([sys.executable, ULF, "compare", p], capture_output=True, text=True)
    return seed, lang, r.returncode == 0, src, r.stdout[-1500:] + r.stderr[-1500:]


if __name__ == "__main__":
    first, count = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(job, [(first + i, lang) for i in range(count) for lang in NUM]))
    bad = [r for r in res if not r[2]]
    for seed, lang, _, src, said in bad[:4]:
        keep = os.path.join(tempfile.gettempdir(), f"ulf_errors_{seed}_{lang}.ulf")
        with open(keep, "w") as f:
            f.write(src)
        print(f"PROBLEM seed {seed} {lang}: {keep}\n{said}\n")
    print(f"{len(res) - len(bad)} of {len(res)} random programs (14 functions each) did the same as the real language")
    sys.exit(bool(bad))
