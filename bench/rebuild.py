"""Where the time goes when a program is built, and how long it takes again after a change of one line. Usage: rebuild.py [functions ...]"""
import os, subprocess, sys, tempfile, time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
ULF = os.path.join(ROOT, "bin", "ulf")
KINDS = ["""
# requires: n >= 0 and n <= 1000
# ensures: result >= 0
def total§(n: int) -> int:
    t = 0
    # invariant: t >= 0 and t <= i * 1000 and i >= 0 and i <= n
    for i in range(n):
        t += i
    return t
""", """
# requires: a >= 0 and a <= 100000
# requires: p >= 0 and p <= 100
# ensures: result >= 0 and result <= a
def cut§(a: int, p: int) -> int:
    off = a * p // 100
    if off > 500:
        off = 500
    return a - off if a >= off else 0
""", """
@dataclass
class Item§:
    name: str
    price: int

def cost§(items: list[Item§]) -> int:
    t = 0
    for x in items:
        if x.price > 0 and x.price < 1000 and t < 1000000:
            t += x.price
    return t
""", """
# requires: a >= 0 and a <= 100000
# ensures: result >= 0 and result <= 300000
def bill§(a: int) -> int:
    first = cut<(a, 10)
    second = cut<(first, 20)
    return first + second + total<(5) % 100
""", """
def label§(name: str, n: int) -> str:
    if len(name) == 0:
        return "nobody"
    return name.strip().upper() + ": " + str(n)
"""]


def program(functions):
    """A program with this many functions of five kinds; some call others."""
    out = ["use python", "from dataclasses import dataclass"]
    for i in range(functions):
        k = i % len(KINDS)
        near = "0" if i < 5 else str(i // 5)
        out.append(KINDS[k].replace("total<", f"total{near}").replace("cut<", f"cut{near}").replace("§", str(i // 5)))
    return "\n".join(out) + f"\nprint(bill0(100), label0('x', {functions}), cost0([Item0('a', 5)]))\n"


def ulf(home, *args):
    t = time.time()
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, env=dict(os.environ, ULF_HOME=home))
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    return time.time() - t


def parts(src):
    """Seconds for each step of a first build, one after another."""
    import ulf.cli as cli
    from ulf.emit import Emit
    from ulf.verify import Verifier
    out, t = {}, time.time()
    funcs, tops, _ = cli.typed(src)
    out["read and check types"], t = time.time() - t, time.time()
    v = Verifier(funcs, tops, cli.z3_path(), 2000, 600)
    v.run()
    out["proofs"], t = time.time() - t, time.time()
    code, _ = Emit(funcs, tops).generate()
    out["write Blood"], t = time.time() - t, time.time()
    with tempfile.TemporaryDirectory() as d:
        cli.compile_blood(src, os.path.join(d, "app"))
        out["Blood and clang"] = time.time() - t - out["read and check types"] - out["write Blood"]
    return out, sum(r["checks"] for r in v.results)


if __name__ == "__main__":
    import ulf.cli as cli
    for n in [int(x) for x in sys.argv[1:]] or [5, 40, 200]:
        src = program(n)
        times, asked = parts(src)
        print(f"{n} functions, {src.count(chr(10))} lines, {asked} questions: " + ", ".join(f"{k} {v:.2f} s" for k, v in times.items()), flush=True)
        # one changed line in the last 'cut': a function with rules, that others call
        changed = src[:src.rindex("off > 500")] + "off > 400" + src[src.rindex("off > 500") + 9:]
        with tempfile.TemporaryDirectory() as d:
            home, p = os.path.join(d, "home"), os.path.join(d, "a.ulf")
            os.makedirs(home)
            os.symlink(os.path.join(cli.HOME, "tools"), os.path.join(home, "tools"))
            for name, text in (("first", src), ("same again", src), ("after a change", changed)):
                with open(p, "w") as f:
                    f.write(text)
                with_proofs = ulf(home, "run", p)
                print(f"  {name:15} ulf run {with_proofs:6.2f} s", end="")
                print(f"   ulf check {ulf(home, 'check', p):6.2f} s", flush=True)
