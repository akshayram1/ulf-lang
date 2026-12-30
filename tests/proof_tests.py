"""Receipts, rule changes, 'ulf same' and --trust-proofs, including attempts to fool each of them."""
import getpass, json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
SUM = """use python
# requires: n >= 0 and n <= 1000
# ensures: result >= 0
def total(n: int) -> int:
    t = 0
    # invariant: t >= 0 and t <= i * 1000 and i >= 0 and i <= n
    for i in range(n):
        t += i
    return t
def risky(a: int) -> int:
    return a + 1
print(total(10), risky(1))
"""


def ulf(*args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def put(d, src, name="a.ulf"):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(src)
    return p


def has(got, code, *texts):
    assert got[0] == code and all(t in got[1] for t in texts), got


# ---- receipts

def built(d, src=SUM, *flags):
    p, app = put(d, src), os.path.join(d, "app")
    has(ulf("build", p, "-o", app, *flags), 0, "built")
    with open(app + ".proof.json") as f:
        return p, app, json.load(f)


def t_receipt_good(d):
    p, app, r = built(d)
    has(ulf("receipt", app, p), 0, "matches", "proved   total", "broken   risky", "not signed")
    assert {f["name"]: f["status"] for f in r["functions"]} == {"total": "proved", "risky": "broken", "main code": "proved"}
    assert "ensures: result >= 0" in r["functions"][0]["rules"] and r["checks_removed"] == 0
    text = json.dumps(r)
    assert d not in text and os.path.realpath(d) not in text and getpass.getuser() not in text and os.path.expanduser("~") not in text


def t_receipt_wrong_files(d):
    p, app, _ = built(d)
    with open(app, "ab") as f:
        f.write(b"x")
    has(ulf("receipt", app, p), 1, "the program is not the one")
    p, app, _ = built(d)
    has(ulf("receipt", app, put(d, SUM + "\n", "b.ulf")), 1, "the source is not the one")


def t_receipt_edited(d):
    p, app, r = built(d)

    def edit(fn, want):
        new = json.loads(json.dumps(r))
        new = fn(new) or new
        with open(app + ".proof.json", "w") as f:
            json.dump(new, f)
        has(ulf("receipt", app, p), 1, want)
    risky = next(i for i, f in enumerate(r["functions"]) if f["name"] == "risky")

    def lie(x):
        x["functions"][risky].update(status="proved", not_proved=[])
        x["summary"].update(proved=3, broken=0)
    edit(lie, "'risky' is broken when proved again; the receipt says proved")
    edit(lambda x: x["functions"][risky].update(not_proved=[]), "different details")
    edit(lambda x: x["functions"][0].update(rules=["ensures: result == 42"]), "different details")
    edit(lambda x: x["functions"].pop(risky) and None, "WRONG")
    edit(lambda x: x["summary"].update(broken=0), "totals")
    edit(lambda x: x.update(not_covered=[]), "limits")
    edit(lambda x: x.update(checks_removed=5), "removed checks")
    edit(lambda x: x.update(trust_proofs=True), "removed checks")
    edit(lambda x: x.update(proofs_ran=False), "no proofs ran")
    for junk in ([], {}, {"format": "ulf-proof-receipt", "version": 1}, {"format": "ulf-proof-receipt", "version": 1, "app": 5, "functions": 7}):
        with open(app + ".proof.json", "w") as f:
            json.dump(junk, f)
        code, text = ulf("receipt", app, p)
        assert code == 1 and "Traceback" not in text, text


def t_receipt_no_verify(d):
    p, app, r = built(d, SUM, "--no-verify")
    assert r["proofs_ran"] is False and r["functions"] == [] and "--no-verify" in r["why_not"]
    has(ulf("receipt", app, p), 0, "built without proofs")


def t_receipt_keeps_other_files(d):
    p = put(d, SUM)
    mine = put(d, '{"my": "data"}', "app.proof.json")
    has(ulf("build", p, "-o", os.path.join(d, "app")), 1, "not an ulf receipt")
    assert open(mine).read() == '{"my": "data"}' and not os.path.exists(os.path.join(d, "app"))


# ---- the loop for AI tools

def since(d, new, old=SUM):
    r = ulf("check", "--json", "--since", put(d, old, "old.ulf"), put(d, new, "new.ulf"))
    j = json.loads(r[1])
    return j, [x["message"] for x in j["problems"] if x["code"] == "rules_changed"]


def t_rules_cannot_be_weakened(d):
    for old, new, want in [
        ("# ensures: result >= 0\n", "", "lost a rule: ensures: result >= 0"),
        ("result >= 0", "result >= -5", "lost a rule"),
        ("n <= 1000\n", "n <= 10\n", "accepts less than before"),
        ("def risky", "# requires: a < 5\ndef risky", "accepts less than before"),
        ("def total(n: int) -> int", "def total(n: int, m: int) -> int", "called differently"),
        ("total", "other", "is gone"),
        ("# ensures: result >= 0\n", "# note ensures: result >= 0\n", "lost a rule"),
    ]:
        j, m = since(d, SUM.replace(old, new))
        assert not j["ok"] and any(want in x for x in m), (new, j)
    moved = SUM.replace("# ensures: result >= 0\n", "").replace("def risky", "# ensures: result >= 0\ndef risky")
    assert since(d, moved)[1]


def t_rules_may_be_improved(d):
    for old, new in [("i <= n\n", "i <= n and 1 < 2\n"), ("# ensures: result >= 0\n", "# ensures: result >= 0\n# ensures: result >= -1\n"),
                     ("t += i", "t = t + i"), ("# ensures: result >= 0", "#   ensures:   result  >= 0"), ("print", "\nprint")]:
        j, m = since(d, SUM.replace(old, new))
        assert j["ok"] and m == [], (new, j)
    broken_types = SUM.replace("return a + 1", "return 'x'")  # a first draft may not even compile
    assert since(d, SUM, broken_types)[1] == []


def t_rules_are_never_lost(d):
    """A misspelled rule must be an error, and an ordinary comment must stay a comment."""
    if os.path.dirname(os.path.dirname(os.path.abspath(__file__))) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from ulf.tree import lost_rule
    for line in ("# ensure: result >= 0", "# require: a > 0", "# Ensures: result >= 0", "# REQUIRES: a != 0", "# ensures result >= 0", "# requries: a >= 0", "// ensure: result === 1",
                 "/* requires: a >= 0 */", " * ensures: result >= 0", "# @ensures: result >= 0", "## ensures: result >= 0", "# invarient: i <= n", "# invariants: i <= n", "# requires:",
                 "// ensures: ", "def f(a: int) -> int:  # ensures: result >= 0", "while (i < n) { // invariant: i <= n", "# required: a >= 0"):
        assert lost_rule(line), line
    for line in ("# Required: a name and an age", "# This ensures that x > 0", "# requires Python 3", "# ensure the file is there", "# measures: a < b", "# requests: 5 > 3", "x = a * ensures",
                 "print('see # requires: a > 0')", 'const s = "// ensures: result > 0"', "* 5 + result", "# result >= 0", "x = 1  # it requires a > 0", "", "// ----", "# returns: result >= 0"):
        assert not lost_rule(line), line
    for lang, sign, code in (("python", "#", "def f(a: int) -> int:\n    return a\nprint(f(1))"), ("js", "//", "function f(a: int): int { return a }\nconsole.log(f(1))")):
        for command in ("check", "run", "build"):
            code_, out = ulf(command, put(d, f"use {lang}\n{sign} ensure: result >= 0\n{code}\n"))[:2]
            assert code_ and ":2: error: this looks like a rule" in out, (lang, command, out)
        code_, out = ulf("run", put(d, f"use {lang}\n{sign} Required: a number\n{code}\n"))[:2]
        assert code_ == 0 and out.strip().endswith("1"), out


def t_inputs_and_ids(d):
    src = "use js\n// ensures: result >= a && result >= b\nfunction max(a: int, b: int): int { return a }\nfunction neg(xs: int[], i: int): int { return xs[i] }\n"
    one = json.loads(ulf("check", "--json", put(d, src))[1])["problems"]
    two = json.loads(ulf("check", "--json", put(d, src.replace("// ens", "\n\n// ens")))[1])["problems"]
    assert [p["id"] for p in one] == [p["id"] for p in two] and len({p["id"] for p in one}) == len(one) == 2
    i = one[0]["inputs"]
    assert one[0]["function"] == "max" and i["b"] > i["a"], one[0]
    i = one[1]["inputs"]
    assert not 0 <= i["i"] < i["length of xs"], one[1]


def t_endless_loop_is_visible(d):
    src = "use python\n# ensures: result == 7\ndef f(n: int) -> int:\n    while True:\n        n = n % 1000003 + 1\n"
    j = json.loads(ulf("check", "--json", put(d, src))[1])
    assert j["functions"][0]["ends"] is False
    has(ulf("check", put(d, src)), 0, "not proved: that it ever ends")
    j = json.loads(ulf("check", "--json", put(d, SUM))[1])
    assert j["functions"][0]["ends"] is True


# ---- trusted proofs

def t_trust(d):
    p, app, r = built(d, SUM, "--trust-proofs")
    assert r["trust_proofs"] and r["checks_removed"] == 2, r  # t += i and the loop counter; not a + 1
    assert subprocess.run([app], capture_output=True, text=True).stdout == "45 2\n"
    has(ulf("receipt", app, p), 0, "2 overflow check(s) were removed")
    assert built(d)[2]["checks_removed"] == 0  # the ordinary build is not mixed up with it in the cache
    has(ulf("build", p, "--no-verify", "--trust-proofs"), 1, "needs the proofs")


def t_trust_keeps_needed_checks(d):
    big = SUM.replace("risky(1)", "risky(9223372036854775807)")
    has(ulf("run", "--trust-proofs", put(d, big)), 101, ":11: stopped: a whole number")
    out = "use python\ndef f(xs: list[int], i: int) -> int:\n    return xs[i]\nprint(f([1, 2], 5))\n"
    has(ulf("run", "--trust-proofs", put(d, out)), 101, ":3: stopped: a list position")


def t_trust_needs_every_rule(d):
    # 'half' leans on a rule about 'odd' that is not proved, so nothing may be removed anywhere.
    src = ("use python\n# ensures: result >= 0 and result <= 10\ndef odd(a: int) -> int:\n    t = 1\n    for i in range(3):\n        t = (t * a) % 11 ^ 0\n    return t\n"
           "def half(a: int) -> int:\n    return odd(a) + 9223372036854775800\nprint(half(2))\n")
    code, text = ulf("build", "--trust-proofs", put(d, src), "-o", os.path.join(d, "app"))
    assert code == 0 and "0 overflow check(s) removed" in text and "every rule in the file must be proved" in text, text
    bad = "use python\n# requires: a < 10\ndef f(a: int) -> int:\n    return a + 1\nprint(f(9223372036854775807))\n"
    has(ulf("run", "--trust-proofs", put(d, bad)), 1, "not built, because a rule is broken")


# ---- what the tool tells an AI (found by letting real ones use it, see notes/trial.md)

def asked(d, src, *flags):
    r = subprocess.run([sys.executable, ULF, "check", "--json", put(d, src), *flags], capture_output=True, text=True)
    return json.loads(r.stdout)


def t_loose_rules(d):
    head = "// requires: a >= -9 && a <= 9 && b >= 1 && b <= 9\n"
    rules = {  # name: (rules, answer, body that also passes)
        "f0": (["result >= a / b"], "loose", None), "f1": (["result == a / b"], "exact", None), "f2": (["result * b <= a", "result * b > a - b"], "exact", None),
        "f3": (["result >= 0 && result <= 9"], "loose", "return 0"), "f4": (["result == 3 || result == a"], "loose", "return a"),
        "f5": (["result >= a", "result <= a"], "exact", None), "f6": (["result > 5 && result % 2 == 0"], "loose", None), "f7": (["a < 0 || result == a"], "loose", "return a"),
        "f8": (["result > 126"], "exact", None), "f9": ([], "no rule", None)}
    src = "use c\n" + "".join(head + "".join(f"// ensures: {r}\n" for r in rs) + f"signed char {n}(signed char a, signed char b) {{ return 0; }}\n" for n, (rs, _, _) in rules.items())
    got = asked(d, src)
    kinds, notes = {f["name"]: f["answer"] for f in got["functions"]}, {n.split(":")[0]: n for n in got["notes"]}
    c_div = lambda a, b: abs(a) // b * (1 if a >= 0 else -1)
    for n, (rs, want, stub) in rules.items():
        assert kinds[n] == want, (n, kinds[n], want)
        assert (stub is None) != (n in notes and "Even" in notes[n]) and (stub or "") in notes.get(n, ""), (n, notes.get(n))
        if rs:  # the same question, answered by trying everything
            code = [compile(r.replace("a / b", "div(a, b)").replace("&&", "and").replace("||", "or"), n, "eval") for r in rs]
            most = max(sum(all(eval(c, {"div": c_div, "a": a, "b": b, "result": r}) for c in code) for r in range(-128, 128)) for a in range(-9, 10) for b in range(1, 10))
            assert (most == 1) == (want == "exact"), (n, most)


def t_loose_never_guesses(d):
    # The solver does not know what a ^ b is, a changed list is also an answer, and rules nobody can follow say nothing.
    got = asked(d, "use python\n# ensures: result == a ^ b\ndef f(a: int, b: int) -> int:\n    return a ^ b\n# ensures: xs[0] == 1\ndef g(xs: list[int]) -> int:\n    xs[0] = 1\n    return 5\n"
                   "# requires: a > 1 and a < 1\n# ensures: result == 1\ndef h(a: int) -> int:\n    return 2\n")
    assert [f["answer"] for f in got["functions"]] == ["unknown"] * 3, got["functions"]


def t_messages(d):
    got = asked(d, "use python\n# requires: a >= 0 and a < 100\n# ensures: result == a * 2\ndef twice(a: int) -> int:\n    return a + 1\n# ensures: result >= 0\ndef some(a: int) -> int:\n    return 1\n"
                   "# requires: n >= 0 and n < 100\n# ensures: result == n\ndef count(n: int) -> int:\n    t = 0\n    # invariant: t == i\n    for i in range(n):\n        t += some(i)\n    return t\n"
                   "def big(a: int) -> int:\n    return a * 3\n")
    p = {(x["function"], x["code"]): x for x in got["problems"]}
    x = p["twice", "rule_broken"]
    assert x["returned"] != x["inputs"]["a"] * 2 and x["returned"] == x["inputs"]["a"] + 1 and x["code_line"] == "# ensures: result == a * 2" and "loop" not in x["hint"], x
    assert "'some'" in p["count", "rule_unproven"]["hint"], p
    assert "in '*'" in p["big", "may_stop_broken"]["message"], p
    assert not got["ok"] and not got["all_proved"] and got["proofs_ran"]
    assert asked(d, "use python\ndef f(a: int) -> int:\n    return a % 7\n")["all_proved"]
    assert not asked(d, "use python\ndef f(a: int) -> int:\n    return a * 7\n")["all_proved"]
    old = put(d, SUM, "old.ulf")
    got = asked(d, SUM.replace("# ensures: result >= 0", "# ensures: result >= 0\n# ensures: result <= n * 1000"), "--since", old)
    assert got["ok"] and any("new rule" in n and "result <= n * 1000" in n for n in got["notes"]), got["notes"]


WINDOW = """use js
// ensures: result >= 0 && result <= sorted.length
function countBelow(sorted: int[], want: int): int {
  let lo = 0
  let hi = sorted.length
  while (lo <= hi) {
    const mid = Math.floor((lo + hi) / 2)
    if (sorted[mid] < want) { lo = mid + 1 } else { hi = mid }
  }
  return lo
}
"""


def t_real_inputs(d):
    # The solver alone could not say anything here. Every input shown must fail in the real, built program too.
    got = {p["code_line"][:5]: p for p in asked(d, WINDOW)["problems"]}
    ends, at = got["while"], got["if (s"]
    assert "run forever" in ends["message"] and "list position" in at["message"], got
    call = lambda i: WINDOW + f"const q: int[] = [{', '.join(map(str, i['sorted']))}]\nconsole.log(countBelow(q, {i['want']}))\n"
    code, text = ulf("run", "--no-verify", put(d, call(at["inputs"])))
    assert code and "list position is outside" in text, text
    app = os.path.join(d, "app")
    code, text = ulf("build", "--no-verify", put(d, call(ends["inputs"])), "-o", app)
    assert code == 0, text
    try:
        subprocess.run([app], capture_output=True, timeout=3)  # started directly, so the time-out really stops it
        raise AssertionError("it ended")
    except subprocess.TimeoutExpired:
        pass
    src = ("use python\n# requires: debt >= 0 and debt <= 1000000 and pay >= 1 and pay <= 1000000\n# ensures: result * pay >= debt\ndef months(debt: int, pay: int) -> int:\n"
           "    left = debt\n    count = 0\n    while left > 1:\n        left -= pay\n        count += 1\n    return count\n")
    p = next(p for p in asked(d, src)["problems"] if p["code"] == "rule_broken")
    assert p["returned"] * p["inputs"]["pay"] < p["inputs"]["debt"], p
    good = asked(d, src.replace("left > 1", "left > 0"))["problems"]
    assert good and all(p["code"].endswith("unproven") for p in good), good  # right code is never called broken
    text = ulf("check", put(d, src.replace("left > 1", "left > 0")))[1]
    assert "could not prove that this 'ensures' always holds" in text, text


def t_nothing_to_run(d):
    p = put(d, "use python\ndef f(a: int) -> int:\n    return a\n")
    for _ in range(2):  # the second time comes from the cache
        has(ulf("run", p), 0, "no main code")
    assert "no main code" not in ulf("run", put(d, SUM))[1] and "no main code" not in ulf("run", put(d, "use c\nint main(void) { return 0; }\n"))[1]


def t_same_explains(d):
    src = C % ("int f(int n) { int s = 0; while (n != 0) { s += n % 10; n /= 10; } return s; }",
               "def g(n: int) -> int:\n    s = 0\n    while n != 0:\n        if n > 0:\n            s += n % 10\n            n = n // 10\n        else:\n            s -= (-n) % 10\n            n = -((-n) // 10)\n    return s")
    has(ulf("same", put(d, src), "f", "g"), 1, "proved for every input where f does not stop", "--where-old-works", "invariant")
    has(ulf("same", "--where-old-works", put(d, src), "f", "g"), 0, "same:")
    helped = src.replace(" while (n != 0) {", "\n// invariant: (n >= 0 && s >= 0 && s + n <= 2147483647) || (n <= 0 && s <= 0 && s + n >= -2147483648)\nwhile (n != 0) {", 1)
    has(ulf("same", put(d, helped), "f", "g"), 0, "same:")
    code, text = ulf("same", "--json", put(d, "use c\nint f(int a) { return b; }\n"), "f", "g")
    assert code == 1 and json.loads(text)["answer"] == "error" and "line 2" in json.loads(text)["reason"], text


# ---- same

C = "use c\n%s\nuse python\n%s\n"
SAME = [  # (old C, new Python, flags, answer)
    ("max", "int f(int a, int b) { return a > b ? a : b; }", "def g(a: int, b: int) -> int:\n    if b > a:\n        return b\n    return a", [], "same"),
    ("overflow counts", "int f(int a) { return a + 1; }", "def g(a: int) -> int:\n    return a + 1", [], "different"),
    ("overflow ignored", "int f(int a) { return a + 1; }", "def g(a: int) -> int:\n    return a + 1", ["--where-old-works"], "same"),
    ("division rounds differently", "int f(int a) { return a / 2; }", "def g(a: int) -> int:\n    return a // 2", [], "different"),
    ("requires is honoured", "// requires: a >= 0\nint f(int a) { return a / 2; }", "def g(a: int) -> int:\n    return a // 2", [], "same"),
    ("both stop", "int f(int a) { return 7 / a; }", "def g(a: int) -> int:\n    return int(7 / a) if a == 0 else 7 // a if a > 0 else -(7 // -a)", [], "not_proved"),
    ("new refuses more", "int f(int a) { return a; }", "# requires: a > -5000\ndef g(a: int) -> int:\n    return a", [], "different"),
    ("wrap", "unsigned f(unsigned a) { return a + 1; }", "def g(a: int) -> int:\n    return a + 1", [], "different"),
    ("wrap copied", "unsigned f(unsigned a) { return a + 1; }", "def g(a: int) -> int:\n    return (a + 1) % 4294967296", [], "same"),
    ("gcd", "// requires: a >= 0 && b >= 0\nint f(int a, int b) { while (b != 0) { int t = a % b; a = b; b = t; } return a; }",
     "def g(x: int, y: int) -> int:\n    while y != 0:\n        r = x % y\n        x = y\n        y = r\n    return x", [], "same"),
    ("prime", "int f(int n) { if (n < 2) return 0; for (int d = 2; d < n; d++) { if (n % d == 0) return 0; } return 1; }",
     "def g(n: int) -> int:\n    if n < 2:\n        return 0\n    for d in range(2, n):\n        if n % d == 0:\n            return 0\n    return 1", [], "same"),
    ("one round less", "int f(int n) { int t = 0; for (int i = 0; i < n; i++) t = i; return t; }",
     "def g(n: int) -> int:\n    t = 0\n    for i in range(n - 1):\n        t = i\n    return t", [], "different"),
    ("rare difference", "int f(int a, int b) { return 0; }",
     "def g(a: int, b: int) -> int:\n    if a * 3 + b == 1234567 and a - b == 54321:\n        return 1\n    return 0", [], "different"),
    ("rare difference in a loop", "int f(int n) { int t = 0; for (int i = 0; i < n; i++) t = i; return t; }",
     "def g(n: int) -> int:\n    t = 0\n    for i in range(n):\n        t = i\n    if n * 2 == 86420864:\n        t = 5\n    return t", ["--where-old-works"], "not same"),
    ("new never ends", "int f(int a) { return 1; }", "def g(a: int) -> int:\n    while a > 1000000:\n        a = a + 0\n    return 1", [], "not_proved"),
    ("both may never end, at different inputs", "int f(int a) { while (a == 1000003) { a = a + 0; } return 1; }",
     "def g(a: int) -> int:\n    while a == 1000033:\n        a = a + 0\n    return 1", [], "not_proved"),
    ("only new stops, deep in a loop", "int f(int n) { int t = 0; for (int i = 0; i < n; i++) t = 1; return t; }",
     "def g(n: int) -> int:\n    t = 0\n    for i in range(n):\n        t = 1 if i != 30000000 else 1 // (i - 30000000)\n    return t", [], "not same"),
    ("false invariant", "int f(int n) { int t = 0;\n // invariant: t == 5\n for (int i = 0; i < n; i++) t = 1;\n return 1; }", "def g(n: int) -> int:\n    return 1", [], "not_proved"),
    ("impossible requires", "// requires: a > 1 && a < 1\nint f(int a) { return 1; }", "def g(a: int) -> int:\n    return 2", [], "not_proved"),
    ("huge numbers in a rule", "// requires: (a * a * a * a * a | 1) > 0 || a < 0\nint f(int a) { return a > 2000000 ? 1 : 0; }", "def g(a: int) -> int:\n    return 0", [], "different"),
    ("ring", "// requires: s > 0\nint f(int p, int d, int s) { long n = (long)p + d; int r = (int)(n % s); if (r < 0) r += s; return r; }",
     "def g(p: int, d: int, s: int) -> int:\n    return (p + d) % s", [], "same"),
    ("remainder by any number", "// requires: b != 0\nint f(int a, int b) { return (int)((long)a % b); }",
     "def g(a: int, b: int) -> int:\n    r = a % b\n    return r - b if r != 0 and (a < 0) != (b < 0) else r", [], "same"),
    ("division by any number", "// requires: b != 0\nlong f(int a, int b) { return (long)a / b; }",
     "def g(a: int, b: int) -> int:\n    return a // b + (1 if a % b != 0 and (a < 0) != (b < 0) else 0)", [], "same"),
    ("division by any number, wrong", "// requires: b != 0\nlong f(int a, int b) { return (long)a / b; }",
     "def g(a: int, b: int) -> int:\n    return a // b + (1 if a % b != 0 and a < 0 else 0)", [], "different"),
    ("calls", "int h(int a) { return a; }\nint f(int a) { return h(a); }", "def g(a: int) -> int:\n    return a", [], "not_proved"),
    ("decimals", "double f(double a) { return a; }", "def g(a: float) -> float:\n    return a", [], "not_proved"),
    ("printing", "#include <stdio.h>\nint f(int a) { printf(\"x\"); return a; }", "def g(a: int) -> int:\n    return a", [], "not_proved"),
    ("bits", "unsigned f(unsigned a, unsigned b) { return (a ^ b) >> 3; }", "def g(a: int, b: int) -> int:\n    return (a ^ b) >> 3", [], "same"),
    ("other bits", "unsigned f(unsigned a, unsigned b) { return a ^ b; }", "def g(a: int, b: int) -> int:\n    return a | b", [], "different"),
]


def same(case):
    name, old, new, flags, want = case
    with tempfile.TemporaryDirectory() as d:
        code, text = ulf("same", "--json", put(d, C % (old, new)), "f", "g", *flags)
        try:
            got = json.loads(text)["answer"]
        except ValueError:
            return "same: " + name, False, text
        ok = got != "same" if want == "not same" else got == want
        return "same: " + name, ok and (code == 0) == (got == "same"), "" if ok else text


LOOP = [  # Loops that look alike but leave in a different round. The quick search is off, so the prover stands alone.
    ("limit", "for (int i = 0; i < a; i++) t = i;", "for i in range(b):\n        t = i"),
    ("break", "for (int i = 0; i < 9; i++) { if (i == a) break; t = i; }", "for i in range(9):\n        if i == b:\n            break\n        t = i"),
    ("return", "for (int i = 0; i < 9; i++) { if (i == a) return i; }", "for i in range(9):\n        if i == b:\n            return i"),
    ("stop", "for (int i = 0; i < 9; i++) { t = 5 / (i - a); t = 0; }", "for i in range(9):\n        t = 5 // (i - b)\n        t = 0"),
]


def alone(case):
    sys.path.insert(0, os.path.dirname(HERE))
    sys.dont_write_bytecode = True
    from ulf.cli import typed, z3_path
    from ulf.same import Same
    name, c, p = case
    src = C % ("int f(int a, int b) { int t = 0; " + c + " return t; }", "def g(a: int, b: int) -> int:\n    t = 0\n    " + p + "\n    return t")
    out = []
    for old_works in (False, True):
        s = Same(typed(src)[0], "f", "g", z3_path(), 20, old_works)
        s.samples = []
        out.append(s.prove())
    return "prover alone: " + name, (None, None) not in out, str(out)


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(d)
            return t.__name__[2:], True, ""
        except Exception:
            import traceback
            return t.__name__[2:], False, traceback.format_exc()


if __name__ == "__main__":
    with ThreadPoolExecutor(5) as ex:
        a, b = ex.map(one, [t for n, t in sorted(globals().items()) if n.startswith("t_")]), ex.map(same, SAME)
        res = list(a) + list(b) + list(ex.map(alone, LOOP))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} proof checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
