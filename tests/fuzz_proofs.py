"""Random attacks on the two features where a wrong proof would hurt. Usage: fuzz_proofs.py [seed] [count]

same   The prover alone (without its quick search) compares random C functions with random translations. Their inputs are so
       small (65536 pairs) that a large part is then run, in random order. "same" with a real difference is a failure.
real   The small interpreter used by 'ulf same' must agree with the native program.
trust  Programs built with --trust-proofs must print the same, and stop at the same inputs, as ordinary ones.
"""
import itertools, os, random, subprocess, sys, tempfile, time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
sys.dont_write_bytecode = True
from fuzz import safe_program, simulate
from ulf.cli import compile_blood, typed, verify, z3_path
from ulf.same import Runner, Same, Stop, TooLong

TRIED = [0]


def pair(rnd):
    """The same random function in C and in Python, often with one small change in the second."""
    cs, ps = [], []
    narrow = rnd.random() < .5
    wrap = rnd.random() < .3
    change = rnd.randint(0, 14)
    count = [0]

    def atom(often=False):
        v = rnd.choice(["a", "b", "t", "k", str(rnd.randint(0, 6))])
        count[0] += 1
        if count[0] == change or often and rnd.random() < .2:  # how a loop ends is where a prover goes wrong most easily
            return v, rnd.choice(["a", "b", "t", "k", str(rnd.randint(0, 6))])
        return v, v

    def e(d=1):
        if d == 0:
            return atom()
        (a, x), (b, y) = e(d - 1), e(d - 1)
        r = rnd.random()
        if r < .6:
            op = rnd.choice("+-*")
            return f"({a} {op} {b})", f"({x} {op} {y})"
        if r < .75:
            op = rnd.choice("&|^")
            return f"({a} {op} {b})", f"({x} {op} {y})"
        n = rnd.randint(1, 5)
        if r < .87:  # C and Python really differ here for negative numbers
            return (f"({a} / {n})", f"({x} // {n})") if rnd.random() < .5 else (f"({a} % {n})", f"({x} % {n})")
        return f"({a} >> {n})", f"({x} >> {n})"

    def test(loop):
        (a, x), (b, y), op = e(rnd.randint(0, 1)), atom(loop), rnd.choice(["<", "<=", ">", ">=", "==", "!="])
        return f"{a} {op} {b}", f"{x} {op} {y}"

    def block(ind, depth, loop):
        c, p = "  " * ind, "    " * ind
        for _ in range(rnd.randint(1, 3)):
            r = rnd.random()
            if r < .5 or not depth:
                v, (x, y) = rnd.choice("tk"), e()
                cs.append(f"{c}{v} = {x};")
                ps.append(f"{p}{v} = {y}")
            elif r < .72:
                x, y = test(loop)
                cs.append(f"{c}if ({x}) {{")
                ps.append(f"{p}if {y}:")
                if loop and rnd.random() < .4 or rnd.random() < .2:
                    w = rnd.choice(["break", "return"]) if loop else "return"
                    (x, y) = atom()
                    cs.append(f"{c}  " + ("break;" if w == "break" else f"return {x};"))
                    ps.append(f"{p}    " + ("break" if w == "break" else f"return {y}"))
                else:
                    block(ind + 1, depth - 1, loop)
                cs.append(c + "}")
            else:
                i, (x, y) = f"i{ind}{len(cs)}", atom(True)
                cs.append(f"{c}for (int {i} = 0; {i} < {x}; {i}++) {{")
                ps.append(f"{p}for {i} in range({y}):")
                block(ind + 1, depth - 1, True)
                if rnd.random() < .5:
                    cs.append(f"{c}  t = t + {i};")
                    ps.append(f"{p}    t = t + {i}")
                cs.append(c + "}")
    if rnd.random() < .3:  # one small loop, which may leave in a different round
        (x, y), (u, v), w = atom(True), atom(True), rnd.choice(["break", "return i", "t = 5 / (i - 3)"])
        cs.append(f"  for (int i = 0; i < {x}; i++) {{ if (i == {u}) {w}; t = i; }}")
        ps.append(f"    for i in range({y}):\n        if i == {v}:\n            {w.replace('/', '//')}\n        t = i")
    else:
        block(1, 2, False)
    ty = "signed char" if narrow else "int"
    rule = rnd.random() < .4
    old = [("// requires: a >= 0 && b >= 0\n" if rule else "") + f"{'unsigned' if wrap else ty} f(signed char a_, signed char b_) {{", f"  {'int' if not wrap else 'unsigned'} a = a_, b = b_, t = 0, k = 1;"]
    if rule:
        old[0] = old[0].replace("a >= 0 && b >= 0", "a_ >= 0 && b_ >= 0")
    ret = "t & 127" if narrow and not wrap else "t"
    return ("use c\n" + "\n".join(old + cs + [f"  return {ret};", "}"]) + "\nuse python\ndef g(a: int, b: int) -> int:\n    t = 0\n    k = 1\n"
            + "\n".join(ps) + f"\n    return {ret}\n")


def many(s, seed):
    """Run inputs for 3 seconds: the first real difference, and how many had an answer."""
    known, end = 0, time.time() + 3
    inputs = list(itertools.product(range(-128, 128), repeat=2))
    random.Random(seed).shuffle(inputs)
    for args in inputs:
        if time.time() > end:
            break
        got = s.run_both(args)
        if got:
            known += 1
            if not got[0]:
                return args, got, known
    return None, None, known


def one_same(seed):
    rnd = random.Random(f"pair{seed}")
    src = pair(rnd)
    old_works = rnd.random() < .5
    try:
        funcs = typed(src)[0]
    except Exception as e:
        return "same", "BAD", f"{e}", src
    s = Same(funcs, "f", "g", z3_path(), 6, old_works)
    if s.unsupported():
        return "same", "BAD", s.unsupported(), src
    s.samples = [a for a in [(0, 0), (1, 2), (3, 1), (-1, 5), (100, 7), (-128, 127)] if (s.run_both(a) or [0])[0]]
    try:
        why, hit = s.prove()
    except Exception as e:
        return "same", "BAD", f"{type(e).__name__}: {e}", src
    if hit:
        return "same", "different", "", src
    if why:
        return "same", "not proved", "", src
    args, got, known = many(s, seed)
    TRIED[0] += known
    return "same", "BAD" if args else "same, and no input disagreed", f"said same, but {args}: {got} (old_works={old_works})", src


def one_real(seed):
    """The interpreter against the native program."""
    rnd = random.Random(f"pair{seed}")
    src = pair(rnd)
    funcs = typed(src)[0]
    good, stops, want = [], {}, []
    for _ in range(150):
        args = (rnd.randint(-128, 127), rnd.randint(-128, 127))
        for n in "fg":
            r = Runner(funcs[n], 200000)
            try:
                want.append(str(r.call(args)))
                good.append(f"print({n}({args[0]}, {args[1]}))")
            except Stop:
                stops[n] = args
            except TooLong:
                pass
    with tempfile.TemporaryDirectory() as d:
        def run(name, lines):
            exe = os.path.join(d, name)
            compile_blood(src.replace("// requires", "// was") + "\n".join(lines) + "\n", exe)
            return subprocess.run([exe], capture_output=True, text=True)
        r = run("good", good)
        if r.returncode or r.stdout.split() != want:
            return "real", "BAD", r.stderr[:300] + str([x for x in zip(good, r.stdout.split(), want) if x[1] != x[2]][:2]), src
        for n, args in stops.items():
            if run("stop" + n, [f"print({n}({args[0]}, {args[1]}))"]).returncode != 101:
                return "real", "BAD", f"{n}{args} should stop", src
    return "real", "agrees", "", src


def lit(v):
    return "(-9223372036854775807 - 1)" if v == -2 ** 63 else str(v)


def one_trust(seed):
    rnd = random.Random(f"trust{seed}")
    src, limit = safe_program(rnd), rnd.choice([None, None, 10, 1000])
    body = src.split("\n", 1)[1]
    if limit:
        src = src.replace("def f", f"# requires: a >= -{limit} and a <= {limit} and b >= -{limit} and b <= {limit}\ndef f")
    pool = [0, 1, -1, 2, 5, -7, 9, 10, -10, 100, 999, -1000] + ([] if limit else [2 ** 31, 2 ** 62, 2 ** 63 - 1, -2 ** 63])
    inputs = [(a, b) for a in pool for b in pool if b < 1001 and (not limit or max(abs(a), abs(b)) <= limit)]
    rnd.shuffle(inputs)
    good, stops = [], []
    for a, b in inputs[:40]:
        why = simulate(body, a, b)
        if why == "OverflowError":  # the stop that a wrongly removed check would lose
            stops.insert(0, (a, b))
        elif why:
            stops.append((a, b))
        else:
            good.append((a, b))
    removed = 0
    with tempfile.TemporaryDirectory() as d:
        for i, calls in enumerate([good] + [[s] for s in stops[:3]]):
            text = src + "\n".join(f"print(f({lit(a)}, {lit(b)}))" for a, b in calls) + "\n"
            outs = []
            for trust in (None, verify(text, None, 1000, 8)):
                exe = os.path.join(d, f"p{i}{bool(trust)}")
                removed = max(removed, len(compile_blood(text, exe, trust=trust)[0]))
                r = subprocess.run([exe], capture_output=True, text=True)
                outs.append((r.returncode, r.stdout))
            if outs[0] != outs[1] or (outs[0][0] == 0) != (i == 0):
                return "trust", "BAD", f"{calls[:3]}: {outs}"[:600], src
    return "trust", "same, checks removed" if removed else "same, nothing to remove", "", src


def job(j):
    TRIED[0] = 0
    try:
        got = j[0](j[1])
    except Exception:
        import traceback
        got = j[0].__name__[4:], "BAD", traceback.format_exc()[-1500:], ""
    return j[1], got, TRIED[0]


if __name__ == "__main__":
    base, count = int(sys.argv[1]) if len(sys.argv) > 1 else 0, int(sys.argv[2]) if len(sys.argv) > 2 else 20
    jobs = [(one_same, base + i) for i in range(count * 5)] + [(one_real, base + i) for i in range(count)] + [(one_trust, base + i) for i in range(count * 2)]
    tally, bad, tried = {}, 0, 0
    with ProcessPoolExecutor(6) as ex:
        for seed, (kind, verdict, text, src), n in ex.map(job, jobs):
            tried += n
            tally[kind, verdict] = tally.get((kind, verdict), 0) + 1
            if verdict == "BAD":
                bad += 1
                if bad <= 3:
                    print(f"BAD {kind} {seed}\n{text}\n{src}")
    for (kind, verdict), n in sorted(tally.items()):
        print(f"{kind:6} {verdict}: {n}")
    print(f"inputs run to check the answers 'same': {tried}")
    sys.exit(bool(bad))
