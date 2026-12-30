"""ulf build --lib, called from real Python, Node, C#, C and C++. Usage: lib_tests.py [seed]"""
import json, os, random, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
sys.dont_write_bytecode = True
ULF = os.path.join(HERE, "..", "bin", "ulf")
EXT = "dylib" if sys.platform == "darwin" else "so"
SRC = """use python
# requires: n >= 0 and n <= 1000000
# ensures: result >= 0
def total(n: int) -> int:
    t = 0
    # invariant: t >= 0 and t <= i * 1000000 and i >= 0 and i <= n
    for i in range(n):
        t += i
    return t
def pick(i: int) -> int:
    xs = [10, 20, 30]
    return xs[i]
def half(x: float, up: bool) -> float:
    return x / 2.0 if up else x
def is_even(n: int) -> bool:
    return n % 2 == 0
use c
int add(int a, int b) { return a + b; }
unsigned long big(unsigned long a) { return a; }
signed char tiny(signed char a, unsigned short b) { return a; }
float thin(float a) { return a * 0.5f; }
"""


def ulf(*args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def make(d, src=SRC, *flags, name="calc.ulf"):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(src)
    return p, os.path.join(d, "calc_lib"), ulf("build", "--lib", p, "-o", os.path.join(d, "calc_lib"), *flags)


def good(d, *a, **k):
    p, out, r = make(d, *a, **k)
    assert r[0] == 0, r
    return p, out, r[1]


def run(cmd, d, **k):
    r = subprocess.run(cmd, cwd=d, capture_output=True, text=True, **k)
    return r.returncode, r.stdout + r.stderr


def py(d, code):
    return run([sys.executable, "-B", "-c", "import calc\ndef t(f, *a):\n    try: return f(*a)\n    except Exception as e: return type(e).__name__\n" + code], d)


def t_python(d):
    out = good(d)[1]
    got = py(out, """
print([calc.total(10), calc.half(3, True), calc.is_even(4), calc.add(-2, 3), calc.big(2**64-1), calc.tiny(-128, 65535), calc.thin(3)])
print([t(calc.total, -1), t(calc.total, 1000001), t(calc.add, 2**31-1, 1), t(calc.pick, 3), t(calc.tiny, 128, 0), t(calc.tiny, 0, -1), t(calc.total, 1.0), t(calc.total, True), t(calc.half, 1, 1), t(calc.half, '1', True), t(calc.big, -1), t(calc.big, 2**64)])
try: calc.pick(-9)
except calc.Stopped as e: print(e)
try: calc.total(-1)
except calc.Refused as e: print(e)
print(calc.total(4))""")
    assert got == (0, "[45, 1.5, True, 1, 18446744073709551615, -128, 1.5]\n['Refused', 'Refused', 'Stopped', 'Stopped', 'OverflowError', 'OverflowError', "
                   "'TypeError', 'TypeError', 'TypeError', 'TypeError', 'OverflowError', 'OverflowError']\npick: a list position is outside the list (calc.ulf:12)\n"
                   "total: requires: n >= 0 and n <= 1000000\n6\n"), got


def shop(d):
    from browser_tests import SHOP
    p = os.path.join(d, "shop.ulf")
    with open(p, "w") as f:
        f.write(SHOP)
    out = os.path.join(d, "shop_lib")
    r = ulf("build", "--lib", p, "-o", out)
    assert r[0] == 0 and "fill: it changes 'xs'" in r[1] and "lookup: it uses dict[str, int]" in r[1], r
    return out


def t_text_and_lists_node(d):
    from browser_tests import CALLS, TYPES
    out = shop(d)
    more = """
const big = shop({ items: Array.from({ length: 20 }, () => item({ name: "a long name that needs memory of its own" })) })
const round = n => { for (let i = 0; i < n; i++) { c.back(big); c.items(["one", "a long name that needs memory of its own"]) } }
gc(); round(5000); gc(); const before = process.memoryUsage().rss; round(50000); gc()
const more = (process.memoryUsage().rss - before) / 1048576
if (more > 40) wrong.push(`${more} MB more after 100,000 calls`)
try { c.at([], 2) } catch (e) { is(e.message, "at: a list position is outside the list (shop.ulf:79)") }
console.log(count > 300, JSON.stringify(wrong))"""
    got = run(["node", "--expose-gc", "-e", "const c = require('./shop.node')\n" + CALLS + more], out)
    assert got == (0, "true []\n"), got
    with open(out + "/shop.d.ts") as f:
        assert f.read().split("\n\n", 1)[1] == TYPES


def t_text_and_lists_python(d):
    out = shop(d)
    got = run([sys.executable, "-B", "-c", r"""
import shop, random, resource, sys, threading
from shop import Item, Shop, Span, P, Opt
def t(f, *a):
    try: return f(*a)
    except Exception as e: return type(e).__name__ + ": " + str(e)
wrong = []
def ok(got, want):
    if got != want and not (isinstance(want, str) and want.endswith("...") and str(got).startswith(want[:-3])): wrong.append((got, want))
S = "\ufeffa\u00f1\U0001f600"
ok(t(shop.hello, "bob"), "hi bob"); ok(t(shop.hello, ""), "Refused: hello: requires: len(name) > 0 and len(name) <= 5"); ok(t(shop.hello, "a\ud800"), "ValueError: name must be text without half..."); ok(t(shop.hello, b"a"), "TypeError: name must be text, not bytes")
ok((shop.size(S), shop.length(S), shop.Start(S), shop.bytes(S)), (4, 5, 5, 10)); ok(t(shop.bytes, "a\0b"), "ValueError: s must be text without \\0..."); ok(shop.size("a\0b"), 3)
ok(shop.at([S, "b"], 0), S); ok(t(shop.at, [], 0), "Stopped: at: a list position is outside the list (shop.ulf:79)")
ok(shop.biggest([1, 2**63 - 1]), 2**63 - 1); ok(shop.biggest((1, 5)), 5); ok(t(shop.biggest, []), "Refused: biggest: ..."); ok(t(shop.biggest, [1, 2**63]), "OverflowError: xs[1] must be..."); ok(t(shop.biggest, [True]), "TypeError: xs[0] must be..."); ok(t(shop.biggest, "12"), "TypeError: xs must be a list, not str")
ok(shop.evens(100000), list(range(0, 200000, 2))); ok(shop.halves([[1, 3.0], []]), [[0.5, 1.5], []]); ok(shop.flip([True, False]), [False, True]); ok([shop.maybe(x) for x in (None, "", S)], [None, "", S]); ok(shop.fetch(1), 2)
def make(**k): return Shop(**{**dict(items=[Item("a", 5, ["x"], None), Item(S, -7, [], "n")], month=3, open=True, span=Span(1, 2)), **k})
ok(shop.back(make()), make()); ok(t(shop.back, make(month=13)), "Refused: back: always: ..."); ok(t(shop.back, make(span=Span(3, 2))), "Refused: back: always: ..."); ok(t(shop.back, make(span=None)), "TypeError: s.span must be Span, not NoneType")
ok(t(shop.back, make(items=[Item("a", 5, ["x", 5], None)])), "TypeError: s.items[0].tags[1] must be text, not int"); ok(t(shop.total, [Item("", 2**63 - 1, [], None), Item("", 1, [], None)]), "Stopped: total: a whole number got too big...")
ok(t(shop.months, [1, 13]), "Refused: months: always: value >= 1 and value <= 12"); ok(shop.items(["ab"]), [Item("ab", 2, ["ab", "ab"], None)])
ok(shop.opt(Opt(1.0, None)), Opt(2.0, None)); ok(shop.half([3], 1), 1.5); ok(t(shop.half, [0], 1), "Refused: half: ..."); ok(shop.half([1e300], 1), float("inf")); ok(shop.twist(P(-5, 2**64 - 1, 0.5, 9)), P(-5, 2**64 - 1, 0.5, 1)); ok(t(shop.twist, P(300, 1, 0.5, 9)), "OverflowError: p.a must be...")
ok(t(shop.size, "x" * 70000000), "OverflowError: s is too big (at most 64 MB)"); ok(t(shop.evens, 9000000), "Stopped: evens: the answer is too big (at most 64 MB)")
def work(k):
    r = random.Random(k)
    word = lambda: "".join(chr(r.choice([65 + r.randrange(26), r.randrange(128), 0x100 + r.randrange(0x500), 0x4e00 + r.randrange(999), 0x1f600 + r.randrange(50)])) for _ in range(r.randrange(40)))
    for _ in range(400):
        s = Shop([Item(word(), r.randrange(-2**63, 2**63), [word() for _ in range(r.randrange(5))], r.choice([None, word()])) for _ in range(r.randrange(9))], r.randint(1, 12), r.random() < 0.5, Span(-r.randrange(99), r.randrange(99)))
        ok(shop.back(s), s)
ts = [threading.Thread(target=work, args=(k,)) for k in range(4)]
[x.start() for x in ts]; [x.join() for x in ts]
s = make(items=[Item("a long name that needs memory of its own", 1, [], None)] * 5)
ps = lambda: __import__("subprocess").run(["ps", "-o", "rss=", "-p", str(__import__("os").getpid())], capture_output=True, text=True).stdout
def many(n):
    for _ in range(n): shop.back(s)
many(3000); before = int(ps()); many(100000); more = int(ps()) - before
ok(more < 20000 or more, True)
print(wrong[:5])"""], out)
    assert got == (0, "[]\n"), got


def t_threads(d):
    out = good(d)[1]
    got = py(out, """
import threading
bad = []
def w(k):
    for i in range(8000):
        n = -1 if (i + k) % 3 == 0 else i % 50
        r = t(calc.total, n)
        if r != ('Refused' if n < 0 else n * (n - 1) // 2): bad.append((n, r))
ts = [threading.Thread(target=w, args=(k,)) for k in range(8)]
[x.start() for x in ts]; [x.join() for x in ts]
print(bad[:3])""")
    assert got == (0, "[]\n"), got


def t_node(d):
    out = good(d)[1]
    got = run(["node", "-e", """
const c = require('./calc.node'), t = (f, ...a) => { try { return f(...a) } catch (e) { return e.code || e.name } }
const s = v => typeof v === 'bigint' ? v + 'n' : v
console.log([c.total(10), c.total(10n), c.half(3, true), c.is_even(4), c.add(-2, 3), c.big(2n**64n-1n), c.tiny(-128, 65535), c.thin(3)].map(s).join())
console.log([t(c.total, -1), t(c.add, 2**31-1, 1), t(c.pick, 3), t(c.tiny, 128, 0), t(c.total, 1.5), t(c.total, NaN), t(c.total, Infinity), t(c.total, '1'), t(c.total), t(c.total, 1, 2),
  t(c.big, -1), t(c.big, 2n**64n), t(c.total, 2**60), t(c.half, 1, 1), t(c.total, null), t(c.add, 1n, 2)].join())
try { c.pick(-9) } catch (e) { console.log(e.message) }
try { c.total(-1) } catch (e) { console.log(e.message) }
const { Worker } = require('worker_threads')
const w = new Worker(`const c = require(${JSON.stringify(require('path').resolve('calc.node'))}); require('worker_threads').parentPort.postMessage(c.add(4, 5))`, { eval: true })
w.on('message', m => console.log('worker', m))"""], out)
    assert got == (0, "45n,45n,1.5,true,1,18446744073709551615n,-128,1.5\nULF_REFUSED,ULF_STOPPED,ULF_STOPPED,RangeError,RangeError,RangeError,RangeError,TypeError,TypeError,"
                   "TypeError,RangeError,RangeError,RangeError,TypeError,TypeError,TypeError\npick: a list position is outside the list (calc.ulf:12)\n"
                   "total: requires: n >= 0 and n <= 1000000\nworker 9\n"), got


def t_csharp(d):
    out = good(d)[1]
    app = os.path.join(d, "app")
    os.mkdir(app)
    with open(app + "/app.csproj", "w") as f:
        f.write(f'<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net11.0</TargetFramework><TreatWarningsAsErrors>true</TreatWarningsAsErrors>'
                f'</PropertyGroup><ItemGroup><Compile Include="{out}/CalcLib.cs" /><None Include="{out}/libcalc.{EXT}" CopyToOutputDirectory="Always" Link="libcalc.{EXT}" /></ItemGroup></Project>')
    with open(app + "/main.cs", "w") as f:
        f.write("""using System; using System.Linq; using System.Threading.Tasks;
string T(Func<object> f) { try { return f().ToString()!; } catch (Exception e) { return e.GetType().Name + "|" + e.Message; } }
Console.WriteLine(string.Join(",", CalcLib.total(10), CalcLib.half(3, true), CalcLib.is_even(4), CalcLib.is_even(5), CalcLib.add(-2, 3), CalcLib.big(ulong.MaxValue), CalcLib.tiny(-128, 65535), CalcLib.thin(3)));
Console.WriteLine(T(() => CalcLib.total(-1))); Console.WriteLine(T(() => CalcLib.add(int.MaxValue, 1))); Console.WriteLine(T(() => CalcLib.pick(3)));
Console.WriteLine(Enumerable.Range(0, 20000).AsParallel().All(i => i % 3 == 0 ? T(() => CalcLib.total(-1)).StartsWith("Refused") : CalcLib.total(i % 50) == (i % 50) * (i % 50 - 1) / 2));
""")
    env = dict(os.environ, DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1", LANG="en_US.UTF-8")
    got = run(["dotnet", "run", "--project", app], d, env=env)
    assert got == (0, "45,1.5,True,False,1,18446744073709551615,-128,1.5\nRefused|total: requires: n >= 0 and n <= 1000000\n"
                   "Stopped|add: a whole number got too big or too small for its type (calc.ulf:18)\nStopped|pick: a list position is outside the list (calc.ulf:12)\nTrue\n"), got


def t_c_and_cpp(d):
    out = good(d)[1]
    code = """#include "calc.h"
#include <stdio.h>
int main(void) { int64_t r = 77; int32_t s = 0; bool b = false;
  if (!calc_fits() || !calc_total(10, &r) || r != 45 || !calc_is_even(4, &b) || !b) return 1;
  r = 77; if (calc_total(-1, &r) || r != 77) return 2;   /* a refused call leaves the answer alone */
  if (calc_call_total(-1, &r, 1) == 1 || r != 77) return 3;   /* the lowest door checks the rule too */
  if (calc_call_total(5, &r, 0) == 1) return 5;
  if (calc_add(2147483647, 1, &s)) return 4;
  printf("%s\\n", calc_why()); return 0; }
"""
    for cc, name in ((["clang", "-std=c11"], "m.c"), (["clang++", "-std=c++17"], "m.cpp")):
        with open(os.path.join(out, name), "w") as f:
            f.write(code)
        got = run(cc + ["-Wall", "-Wextra", "-Werror", name, "-L.", "-lcalc", "-Wl,-rpath," + out, "-o", "m"], out)
        assert got[0] == 0, got
        got = run(["./m"], out)
        assert got[0] == 0 and "integer_overflow" in got[1], got


def t_rules_do_not_wrap(d):
    # In real C#, a + b wraps around, so a careless check would let these inputs in.
    out = good(d, "use csharp\n// requires: a + b < 100\nstatic int F(int a, int b) { return 1; }\n// requires: (uint)a < 5\nstatic int G(int a) { return a; }\n")[1]
    got = py(out, "print(t(calc.F, 2**31-1, 2**31-1), calc.F(1, 2), t(calc.G, -1), calc.G(4))")
    assert got == (0, "Refused 1 Refused 4\n"), got


def t_what_stays_out(d):
    src = SRC + ("use python\ndef fib(n: int) -> int:\n    return n if n < 2 else fib(n - 1) + fib(n - 2)\ndef ping(n: int) -> int:\n    return pong(n)\ndef pong(n: int) -> int:\n    return ping(n)\n"
                 "def uses(n: int) -> int:\n    return fib(n)\ndef show(n: int) -> int:\n    print(n)\n    return n\ndef add_all(xs: dict[str, int]) -> int:\n    return len(xs)\ndef fill(xs: list[int]) -> int:\n    xs[0] = 1\n    return 1\ndef forever(n: int) -> int:\n    while n > 0:\n        n = n + 0\n    return n\nprint(1)\n")
    _, out, text = good(d, src)
    for want in ("fib: it calls itself", "ping: it calls itself", "uses: it calls itself", "show: it prints", "add_all: it uses dict[str, int]", "fill: it changes 'xs'", "forever is not proved to ever end"):
        assert want in text, (want, text)
    assert py(out, "print(hasattr(calc, 'fib'), hasattr(calc, 'total'))") == (0, "False True\n")
    assert "cannot be in a library: it calls itself" in make(d, src, "--functions", "fib")[2][1]
    out = good(d, src, "--functions", "fib", "--allow-recursion")[1]
    assert py(out, "print(calc.fib(20), hasattr(calc, 'total'))") == (0, "6765 False\n")
    assert "there is no function 'nope'" in make(d, src, "--functions", "nope")[2][1]


def t_awkward_names(d):
    src = ("use python\ndef int_(str: int, lambda_: int, out: int, ulf_answer: int) -> int:\n    return str - lambda_ + out + ulf_answer\ndef isinstance(float: int) -> int:\n    return float\n"
           "def TypeError(bool: float) -> float:\n    return bool\nuse js\n// requires: v > 0 // \"quotes\" %s \\ ü\nfunction print(v: int): int { return v }\nfunction int(class_: int, new_: int): int { return class_ }\n")
    _, out, text = good(d, src, name='we"ird*.ulf')
    assert "int: its name has a special meaning" in text
    got = py(out, "print(calc.int_(9, 2, 1, 1), calc.isinstance(4), t(calc.isinstance, 'x'), calc.TypeError(2.5), calc.print(1))\ntry: calc.print(0)\nexcept calc.Refused as e: print(e)")
    assert got[0] == 0 and got[1].startswith("9 4 ") and "v > 0" in got[1], got
    got = run(["node", "-p", "const c = require('./calc.node'); let m; try { c.print(0) } catch (e) { m = e.message }; c.int_(9, 2, 1, 1) + ' ' + m"], out)
    assert got[0] == 0 and got[1].startswith("9 print: requires: v > 0"), got
    with open(out + "/m.c", "w") as f:
        f.write('#include "calc.h"\nint main(void) { int64_t r; return !(calc_int_(9, 2, 1, 1, &r) && r == 9); }\n')
    got = run(["clang", "-Wall", "-Werror", "m.c", "-L.", "-lcalc", "-Wl,-rpath," + out, "-o", "m"], out)
    assert got == (0, "") and run(["./m"], out) == (0, ""), got
    assert make(d, src)[2][0] == 0
    for bad in ("json-x", "class", "Calc", "a__b", "sys"):
        assert "cannot be a library name" in ulf("build", "--lib", os.path.join(d, "calc.ulf"), "-o", os.path.join(d, bad))[1], bad


def t_mixed_builds(d):
    out = good(d)[1]
    keep = shutil.copy(out + "/calc.py", d + "/old.py"), shutil.copy(out + "/calc.node", d + "/old.node")
    good(d, SRC.replace("t += i", "t += i + 0"))
    shutil.copy(keep[0], out + "/calc.py"), shutil.copy(keep[1], out + "/calc.node")
    got = py(out, "print('BAD')")
    assert got[0] == 1 and "come from different builds" in got[1], got
    got = run(["node", "-e", "require('./calc.node'); console.log('BAD')"], out)
    assert got[0] == 1 and "come from different builds" in got[1], got


def t_receipt(d):
    p, out, _ = good(d)
    lib = f"{out}/libcalc.{EXT}"
    got = ulf("receipt", lib, p)
    assert got[0] == 0 and "proved   total" in got[1], got
    with open(out + "/calc.py", "a") as f:
        f.write("#")
    got = ulf("receipt", lib, p)
    assert got[0] == 1 and "calc.py is not the file" in got[1], got
    good(d)
    with open(lib + ".proof.json") as f:
        r = json.load(f)
    for change, want in ((lambda x: x["library"]["functions"].append("nope"), "list of library functions"), (lambda x: x["library"]["files"].update({"../calc.ulf": "x"}), "not allowed"),
                         (lambda x: x.update(library=5), "damaged")):
        new = json.loads(json.dumps(r))
        change(new)
        with open(lib + ".proof.json", "w") as f:
            json.dump(new, f)
        got = ulf("receipt", lib, p)
        assert got[0] == 1 and want in got[1] and "Traceback" not in got[1], got


def t_keeps_other_files(d):
    out = os.path.join(d, "calc_lib")
    os.mkdir(out)
    with open(out + "/calc.py", "w") as f:
        f.write("mine")
    got = make(d)[2]
    assert got[0] == 1 and "not a library made by ulf" in got[1] and os.listdir(out) == ["calc.py"] and open(out + "/calc.py").read() == "mine", got


def t_trust(d):
    text = good(d, SRC, "--trust-proofs")[2]
    assert "2 overflow check(s) removed" in text, text
    got = py(os.path.join(d, "calc_lib"), "print(calc.total(1000), t(calc.total, 2**62), t(calc.add, 2**31-1, 1))")
    assert got == (0, "499500 Refused Stopped\n"), got
    broken = make(d, "use python\n# ensures: result > a\ndef f(a: int) -> int:\n    return a\n")[2]
    assert broken[0] == 1 and "a rule is broken" in broken[1], broken


def fuzz(seed):
    """Random functions through the library, against the small interpreter of 'ulf same': answers, stops and refusals."""
    from fuzz_proofs import pair
    from ulf.cli import typed
    from ulf.same import Runner, Stop, TooLong
    rnd = random.Random(f"pair{seed}")
    src = pair(rnd)
    funcs = typed(src)[0]
    want = []
    for _ in range(500):
        args = (rnd.choice([-128, 127, 0, rnd.randint(-128, 127)]), rnd.randint(-128, 127))
        for n in "fg":
            r = Runner(funcs[n], 100000)
            try:
                want.append((n, args, "Refused" if not r.allowed(args) else r.call(args)))
            except Stop:
                want.append((n, args, "Stopped"))
            except TooLong:
                pass
    with tempfile.TemporaryDirectory() as d:
        out = good(d, src, "--no-verify")[1]
        with open(d + "/want.json", "w") as f:
            json.dump(want, f)
        got = py(out, "import json\nbad = [(n, a, w, t(getattr(calc, n), *a)) for n, a, w in json.load(open('../want.json')) if t(getattr(calc, n), *a) != w]\nprint(bad[:3])")
    return f"lib fuzz {seed}: {len(want)} calls", got == (0, "[]\n"), f"{got}\n{src}"


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(os.path.realpath(d))
            return "lib: " + t.__name__[2:], True, ""
        except Exception:
            import traceback
            return "lib: " + t.__name__[2:], False, traceback.format_exc()


if __name__ == "__main__":
    base = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    with ThreadPoolExecutor(5) as ex:
        a = ex.map(one, [t for n, t in sorted(globals().items()) if n.startswith("t_")])
        res = list(a) + list(ex.map(fuzz, range(base, base + 15)))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text[-1800:] if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} library checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
