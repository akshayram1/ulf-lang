"""ulf model: known puzzles in all four languages, claims that must not be accepted, limits, and random machines compared with a search in plain Python.

python3 tests/model_tests.py [how many random machines] [seed]
"""
import json, os, random, subprocess, sys, tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
HEAD = {"python": "use python\nfrom dataclasses import dataclass, replace\nfrom typing import Optional\n", "js": "use js\n",
        "c": "use c\n#include <stdbool.h>\n#include <assert.h>\n#include <string.h>\n", "csharp": "use csharp\nusing System.Diagnostics;\n"}

# ---- the airlock: two doors, never both open. GUARD is the line that makes it right.
AIRLOCK = {
    "python": """# always: not (inner and outer)
@dataclass
class Airlock:
    inner: bool
    outer: bool

def start() -> Airlock:
    return Airlock(False, False)
# requires: not a.outer
def open_inner(a: Airlock) -> Airlock:
    return replace(a, inner=True)
# requires: not a.inner
def open_outer(a: Airlock) -> Airlock:
    return replace(a, outer=True)
def close_both(a: Airlock) -> Airlock:
    return Airlock(False, False)
""",
    "js": """// always: !(inner && outer)
interface Airlock { inner: boolean; outer: boolean }
function start(): Airlock { return { inner: false, outer: false } }
// requires: !a.outer
function openInner(a: Airlock): Airlock { return { ...a, inner: true } }
// requires: !a.inner
function openOuter(a: Airlock): Airlock { return { ...a, outer: true } }
function closeBoth(a: Airlock): Airlock { return { inner: false, outer: false } }
""",
    "c": """// always: !(inner && outer)
typedef struct { bool inner; bool outer; } Airlock;
Airlock start(void) { return (Airlock){false, false}; }
// requires: !a.outer
Airlock open_inner(Airlock a) { return (Airlock){true, a.outer}; }
// requires: !a.inner
Airlock open_outer(Airlock a) { return (Airlock){a.inner, true}; }
Airlock close_both(Airlock a) { return (Airlock){false, false}; }
""",
    "csharp": """// always: !(Inner && Outer)
record Airlock(bool Inner, bool Outer);
static Airlock Start() { return new Airlock(false, false); }
// requires: !a.Outer
static Airlock OpenInner(Airlock a) { return a with { Inner = true }; }
// requires: !a.Inner
static Airlock OpenOuter(Airlock a) { return a with { Outer = true }; }
static Airlock CloseBoth(Airlock a) { return new Airlock(false, false); }
"""}

# ---- two processes and one lock. With the bug, looking at the lock and taking it are two steps.
LOCK = {
    "python": """@dataclass
class Lock:
    a: int
    b: int
    busy: bool
def start() -> Lock:
    return Lock(0, 0, False)
# requires: who >= 0 and who <= 1 and not l.busy and (l.a if who == 0 else l.b) == 0
def look(l: Lock, who: int) -> None:
    if who == 0:
        l.a = 1
    else:
        l.b = 1
    TAKE
# requires: who >= 0 and who <= 1 and (l.a if who == 0 else l.b) == 1
def enter(l: Lock, who: int) -> None:
    l.busy = True
    if who == 0:
        l.a = 2
    else:
        l.b = 2
# requires: who >= 0 and who <= 1 and (l.a if who == 0 else l.b) == 2
def leave(l: Lock, who: int) -> None:
    l.busy = False
    if who == 0:
        l.a = 0
    else:
        l.b = 0
def never_both_inside(l: Lock) -> bool:
    return l.a == 2 and l.b == 2
""",
    "js": """interface Lock { a: int; b: int; busy: boolean }
function start(): Lock { return { a: 0, b: 0, busy: false } }
// requires: who >= 0 && who <= 1 && !l.busy && (who === 0 ? l.a : l.b) === 0
function look(l: Lock, who: int): void { if (who === 0) l.a = 1; else l.b = 1; TAKE }
// requires: who >= 0 && who <= 1 && (who === 0 ? l.a : l.b) === 1
function enter(l: Lock, who: int): void { l.busy = true; if (who === 0) l.a = 2; else l.b = 2 }
// requires: who >= 0 && who <= 1 && (who === 0 ? l.a : l.b) === 2
function leave(l: Lock, who: int): void { l.busy = false; if (who === 0) l.a = 0; else l.b = 0 }
function neverBothInside(l: Lock): boolean { return l.a === 2 && l.b === 2 }
""",
    "c": """typedef struct { int a; int b; bool busy; } Lock;
Lock start(void) { Lock l = {0, 0, false}; return l; }
// requires: who >= 0 && who <= 1 && !l->busy && (who == 0 ? l->a : l->b) == 0
void look(Lock *l, int who) { if (who == 0) l->a = 1; else l->b = 1; TAKE }
// requires: who >= 0 && who <= 1 && (who == 0 ? l->a : l->b) == 1
void enter(Lock *l, int who) { l->busy = true; if (who == 0) l->a = 2; else l->b = 2; }
// requires: who >= 0 && who <= 1 && (who == 0 ? l->a : l->b) == 2
void leave(Lock *l, int who) { l->busy = false; if (who == 0) l->a = 0; else l->b = 0; }
bool never_both_inside(Lock l) { return l.a == 2 && l.b == 2; }
""",
    "csharp": """static Lock Start() { return new Lock { A = 0, B = 0, Busy = false }; }
// requires: who >= 0 && who <= 1 && !l.Busy && (who == 0 ? l.A : l.B) == 0
static void Look(Lock l, int who) { if (who == 0) l.A = 1; else l.B = 1; TAKE }
// requires: who >= 0 && who <= 1 && (who == 0 ? l.A : l.B) == 1
static void Enter(Lock l, int who) { l.Busy = true; if (who == 0) l.A = 2; else l.B = 2; }
// requires: who >= 0 && who <= 1 && (who == 0 ? l.A : l.B) == 2
static void Leave(Lock l, int who) { l.Busy = false; if (who == 0) l.A = 0; else l.B = 0; }
static bool NeverBothInside(Lock l) { return l.A == 2 && l.B == 2; }
class Lock { public int A; public int B; public bool Busy; }
"""}
TAKE = {"python": "l.busy = True", "js": "l.busy = true", "c": "l->busy = true;", "csharp": "l.Busy = true;"}

# ---- the water jugs: measure 4 with a jug of 5 and one of 3. The shortest way has 6 steps.
JUGS = {
    "python": """@dataclass
class Jugs:
    big: int
    small: int
def start() -> Jugs:
    return Jugs(0, 0)
def fill_big(j: Jugs) -> Jugs:
    return Jugs(5, j.small)
def fill_small(j: Jugs) -> Jugs:
    return Jugs(j.big, 3)
def empty_big(j: Jugs) -> Jugs:
    return Jugs(0, j.small)
def empty_small(j: Jugs) -> Jugs:
    return Jugs(j.big, 0)
def big_to_small(j: Jugs) -> Jugs:
    n = min(j.big, 3 - j.small)
    return Jugs(j.big - n, j.small + n)
def small_to_big(j: Jugs) -> Jugs:
    n = min(j.small, 5 - j.big)
    return Jugs(j.big + n, j.small - n)
def reach_four(j: Jugs) -> bool:
    return j.big == 4
""",
    "js": """interface Jugs { big: int; small: int }
function start(): Jugs { return { big: 0, small: 0 } }
function fillBig(j: Jugs): Jugs { return { ...j, big: 5 } }
function fillSmall(j: Jugs): Jugs { return { ...j, small: 3 } }
function emptyBig(j: Jugs): Jugs { return { ...j, big: 0 } }
function emptySmall(j: Jugs): Jugs { return { ...j, small: 0 } }
function bigToSmall(j: Jugs): Jugs { const n = Math.min(j.big, 3 - j.small); return { big: j.big - n, small: j.small + n } }
function smallToBig(j: Jugs): Jugs { const n = Math.min(j.small, 5 - j.big); return { big: j.big + n, small: j.small - n } }
function reachFour(j: Jugs): boolean { return j.big === 4 }
""",
    "c": """typedef struct { int big; int small; } Jugs;
Jugs start(void) { Jugs j = {0, 0}; return j; }
void fill_big(Jugs *j) { j->big = 5; }
void fill_small(Jugs *j) { j->small = 3; }
void empty_big(Jugs *j) { j->big = 0; }
void empty_small(Jugs *j) { j->small = 0; }
Jugs big_to_small(Jugs j) { while (j.big > 0 && j.small < 3) { j.big--; j.small++; } return j; }
Jugs small_to_big(Jugs j) { while (j.small > 0 && j.big < 5) { j.small--; j.big++; } return j; }
bool reach_four(Jugs j) { return j.big == 4; }
""",
    "csharp": """static Jugs Start() { return new Jugs(0, 0); }
static Jugs FillBig(Jugs j) { return j with { Big = 5 }; }
static Jugs FillSmall(Jugs j) { return j with { Small = 3 }; }
static Jugs EmptyBig(Jugs j) { return j with { Big = 0 }; }
static Jugs EmptySmall(Jugs j) { return j with { Small = 0 }; }
static int Least(int a, int b) { return a < b ? a : b; }
static Jugs BigToSmall(Jugs j) { int n = Least(j.Big, 3 - j.Small); return new Jugs(j.Big - n, j.Small + n); }
static Jugs SmallToBig(Jugs j) { int n = Least(j.Small, 5 - j.Big); return new Jugs(j.Big + n, j.Small - n); }
static bool ReachFour(Jugs j) { return j.Big == 4; }
record struct Jugs(int Big, int Small);
"""}

P = HEAD["python"]
ONE = P + "@dataclass\nclass S:\n    n: int\ndef start() -> S:\n    return S(0)\n"

# (name, source, extra arguments, exit code, texts it must print, texts it must not print)
SURE = "every reachable state was checked"
CASES = [
    # ---- claims that are false, or that nobody can be sure of
    ("overflow", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S((s.n + 1) * 3074457345618258603 * 4)\n", [], 1, ["gets too big or too small in '*', after 1 step", "a.ulf:11: error"], [SURE]),
    ("c overflow", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {2147483646}; return s; }\nvoid up(S *s) { s->n++; }\n", [], 1, ["too big or too small", "after 2 steps"], [SURE]),
    ("c# wraps around", HEAD["csharp"] + "static S Start() { return new S(2147483646); }\n// requires: s.N > 0\nstatic S Up(S s) { return new S(s.N + 1); }\nstatic bool NeverNegative(S s) { return s.N < 0; }\nrecord S(int N);\n", [], 1, ["'NeverNegative' is true after 2 steps", "N = -2147483648"], [SURE]),
    ("byte wraps around", HEAD["c"] + "typedef struct { unsigned char n; } S;\nS start(void) { S s = {250}; return s; }\nvoid up(S *s) { s->n += 10; }\nbool reach_zero(S s) { return s.n == 0; }\nbool reach_all(S s) { return s.n == 1; }\n", [], 1, ["reached: reach_zero, after 103 steps", "no reachable state makes 'reach_all' true", SURE, "128 states"], []),
    ("division", ONE + "# requires: k >= 0 and k < 3\ndef d(s: S, k: int) -> S:\n    return S(6 // (2 - k))\n", [], 1, ["division by zero", "d(k = 2)", "after 1 step"], [SURE]),
    ("python rounds down", ONE + "def f(s: S) -> S:\n    return S(-7 // 2)\ndef reach_it(s: S) -> bool:\n    return s.n == -4\n", [], 0, ["reached: reach_it, after 1 step", SURE], []),
    ("c rounds to zero", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {-7}; return s; }\nvoid f(S *s) { s->n = s->n / 2; }\nbool reach_it(S s) { return s.n == -3; }\nbool never_four(S s) { return s.n == -4; }\n", [], 0, ["reached: reach_it, after 1 step", "4 states"], []),
    ("ensures of a step", ONE + "# requires: s.n < 5\n# ensures: result.n < 4\ndef up(s: S) -> S:\n    return S(s.n + 1)\n", [], 1, ["this 'ensures' does not hold, after 4 steps", "n = 4"], [SURE]),
    ("ensures with old", ONE + "# requires: s.n < 5\n# ensures: s.n == old(s.n) + 1\ndef up(s: S) -> None:\n    s.n += 1\n    if s.n == 3:\n        s.n = 5\n", [], 1, ["this 'ensures' does not hold, after 3 steps", "n = 5"], [SURE]),
    ("requires of a helper", ONE + "# requires: x < 3\ndef next_one(x: int) -> int:\n    return x + 1\n# requires: s.n < 9\ndef up(s: S) -> S:\n    return S(next_one(s.n))\n", [], 1, ["breaks a 'requires' of 'next_one' (line 9), after 4 steps"], [SURE]),
    ("assert", ONE + "# requires: s.n < 9\ndef up(s: S) -> S:\n    assert s.n != 2\n    return S(s.n + 1)\n", [], 1, ["this assert fails, after 3 steps"], [SURE]),
    ("invariant", ONE + "# requires: s.n < 4\ndef up(s: S) -> S:\n    i = 0\n    # invariant: i < 3\n    while i <= s.n:\n        i += 1\n    return S(i)\n", [], 1, ["this 'invariant' is false after a round, after 3 steps", "search only"], [SURE]),
    ("endless loop", ONE + "def f(s: S) -> S:\n    i = 0\n    while i < 5:\n        i += s.n\n    return S(i)\n", [], 1, ["this loop runs forever, after 1 step", "search only"], [SURE]),
    ("endless loop with a struct", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {0}; return s; }\n// requires: s->n < 5\nvoid up(S *s) { while (s->n < 5) { s->n++; } }\n", [], 0, [SURE, "2 states"], ["forever"]),
    ("rule function that stops", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S(s.n + 1)\ndef never_x(s: S) -> bool:\n    return 5 // (2 - s.n) > 9\n", [], 1, ["division by zero", "after 2 steps"], [SURE]),
    ("the start breaks the rule", P + "# always: n > 0\n@dataclass\nclass S:\n    n: int\n# requires: k >= 0 and k < 3\ndef start(k: int) -> S:\n    return S(k)\ndef f(s: S) -> S:\n    return S(s.n)\n", [], 1, ["breaks the 'always' rule of S (line 4), at the start", "start(k = 0)"], [SURE]),
    ("always_ function", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S(s.n + 1)\ndef always_small(s: S) -> bool:\n    return s.n < 3\n", [], 1, ["'always_small' is false after 3 steps"], [SURE]),
    ("never reached", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S(s.n + 1)\ndef reach_four(s: S) -> bool:\n    return s.n == 4\n", [], 1, ["no reachable state makes 'reach_four' true", SURE, "4 states"], []),
    # ---- limits: never sure, exit code 3
    ("limit on states", ONE + "def up(s: S) -> S:\n    return S(s.n + 1)\ndef never_far(s: S) -> bool:\n    return s.n == 500\n", ["--states", "500"], 3, ["NOT FINISHED", "after 500 different states", "500 states"], [SURE, "holds"]),
    ("exactly enough states", ONE + "# requires: s.n < 499\ndef up(s: S) -> S:\n    return S(s.n + 1)\n", ["--states", "500"], 0, [SURE, "500 states"], []),
    ("one state short", ONE + "# requires: s.n < 500\ndef up(s: S) -> S:\n    return S(s.n + 1)\ndef never_x(s: S) -> bool:\n    return s.n < 0\n", ["--states", "500"], 3, ["NOT FINISHED"], [SURE]),
    ("limit on time", ONE + "def up(s: S) -> S:\n    return S(s.n + 1)\ndef never_far(s: S) -> bool:\n    return s.n < 0\n", ["--seconds", "0.3", "--states", "100000000"], 3, ["NOT FINISHED", "0.3 seconds"], [SURE]),
    ("too many values", ONE + "def set_to(s: S, k: int) -> S:\n    return S(k)\ndef never_x(s: S) -> bool:\n    return s.n == 77\n", [], 3, ["NOT FINISHED", "'k' of 'set_to' has too many values", "k >= 0 and k < 4"], [SURE]),
    ("too much work", ONE + "# requires: s.n < 2\ndef f(s: S) -> S:\n    i = 0\n    while i < 1000000:\n        i += 1\n    return S(s.n + 1)\ndef never_x(s: S) -> bool:\n    return s.n == 9\n", [], 3, ["too much work"], [SURE]),
    ("nothing can start", P + "@dataclass\nclass S:\n    n: int\n# requires: k > 3 and k < 2\ndef start(k: int) -> S:\n    return S(k)\ndef f(s: S) -> S:\n    return S(1)\n", [], 3, ["no start function can run"], [SURE]),
    # ---- induction
    ("induction", P + "# always: a >= b\n@dataclass\nclass S:\n    a: int\n    b: int\ndef start() -> S:\n    return S(0, 0)\n# requires: s.a < 1000000000\ndef up(s: S) -> S:\n    return S(s.a + 1, s.b)\n# requires: s.a > s.b\ndef down(s: S) -> S:\n    return S(s.a, s.b + 1)\n", ["--states", "300"], 0, ["the search did not finish", "proved by induction", "proved     always"], [SURE]),
    ("induction with any input", P + "# always: a >= 0\n@dataclass\nclass S:\n    a: int\ndef start() -> S:\n    return S(0)\n# requires: k >= 0\ndef put(s: S, k: int) -> S:\n    return S(k)\n", [], 0, ["too many values", "proved by induction"], [SURE]),
    ("induction does not cover the functions", P + "# always: a >= 0\n@dataclass\nclass S:\n    a: int\ndef start() -> S:\n    return S(0)\n# requires: k >= 0\ndef put(s: S, k: int) -> S:\n    return S(k)\ndef never_x(s: S) -> bool:\n    return s.a == 77\n", [], 3, ["NOT FINISHED", "proved by induction", "not known  never_x"], [SURE]),
    ("induction fails", P + "# always: a != 90000\n@dataclass\nclass S:\n    a: int\ndef start() -> S:\n    return S(0)\n# requires: s.a < 100000\ndef up(s: S) -> S:\n    return S(s.a + 1)\n", ["--states", "300"], 3, ["NOT FINISHED", "induction does not help either: 'up' is not proved"], [SURE, "proved by"]),
    # ---- dead ends
    ("dead end", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S(s.n + 1)\n", [], 0, ["note: no step leads out of this state", "after 3 steps", SURE], []),
    ("strict dead end", ONE + "# requires: s.n < 3\ndef up(s: S) -> S:\n    return S(s.n + 1)\n", ["--strict"], 1, ["error: no step leads out of this state", "after 3 steps"], []),
    ("a step that changes nothing is no way out", ONE + "def up(s: S) -> S:\n    return S(min(s.n + 1, 3))\n", ["--strict"], 1, ["no step leads out", "after 3 steps"], []),
    ("no dead end", ONE + "def up(s: S) -> S:\n    return S((s.n + 1) % 3)\n", ["--strict"], 0, [SURE, "3 states"], ["no step leads"]),
    # ---- more kinds of values
    ("text and missing values", P + "@dataclass\nclass S:\n    owner: Optional[str]\ndef start() -> S:\n    return S(None)\n# requires: who == 'ann' or who == 'bob'\n# requires: s.owner is None\ndef take(s: S, who: str) -> S:\n    return S(who)\ndef free(s: S) -> S:\n    return S(None)\ndef reach_bob(s: S) -> bool:\n    return s.owner is not None and s.owner == 'bob'\n", [], 0, ["reached: reach_bob, after 1 step", "owner = none", 'take(who = "bob")', "3 states"], []),
    ("type with a rule as input", P + "# always: value >= 1 and value <= 3\nDoor = int\n@dataclass\nclass S:\n    d: Door\ndef start() -> S:\n    return S(1)\ndef go(s: S, d: Door) -> S:\n    return S(d)\n", [], 0, [SURE, "3 states, 9 steps"], []),
    ("methods", P + "@dataclass\nclass S:\n    n: int\n    # requires: self.n < 2\n    def up(self) -> None:\n        self.n += 1\n    def never_three(self) -> bool:\n        return self.n == 3\ndef start() -> S:\n    return S(0)\n", [], 0, ["steps: S.up", "3 states", "holds      S.never_three"], []),
    ("several starts", P + "@dataclass\nclass S:\n    n: int\ndef start_low() -> S:\n    return S(0)\ndef start_high() -> S:\n    return S(9)\n# requires: s.n > 0\ndef down(s: S) -> S:\n    return S(s.n - 1)\n", [], 0, ["starts with start_low, start_high", "10 states"], []),
    ("two languages", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {0}; return s; }\n// requires: s.n < 4\nS up(S s) { s.n = twice(s.n); return s; }\nuse python\ndef twice(n: int) -> int:\n    return n * 2 + 1\n", [], 0, [SURE, "4 states"], []),
    ("a copy of a struct", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {0}; return s; }\nS f(S s) { S t = s; t.n = 5; if (s.n == 5) t.n = 7; return t; }\nbool never_seven(S s) { return s.n == 7; }\n", [], 1, ["'never_seven' is true after 2 steps"], []),
    ("text in order", ONE.replace("n: int", "n: int\n    t: str").replace("S(0)", "S(0, 'b')") + "def f(s: S) -> S:\n    return S(1 if 'a' < s.t else 2, s.t + 'x' if len(s.t) < 3 else s.t)\ndef never_two(s: S) -> bool:\n    return s.n == 2 or s.t.startswith('bxxx')\ndef reach_end(s: S) -> bool:\n    return s.t == 'bxx'\n", [], 0, [SURE, "reached: reach_end, after 2 steps"], ["search only"]),
    ("helper", ONE + "def _bump(s: S) -> S:\n    return S(s.n + 1)\n# requires: s.n < 2\ndef up(s: S) -> S:\n    return _bump(s)\n", [], 0, ["'_bump' is not a step of its own", "3 states"], []),
    # ---- refused
    ("prints", ONE + "def f(s: S) -> S:\n    print('x')\n    return S(1)\ndef never_x(s: S) -> bool:\n    return False\n", [], 3, ["line 10: 'f' prints", "NOT FINISHED"], [SURE, "holds "]),
    ("reads a file", ONE + "def f(s: S) -> S:\n    with open('x') as g:\n        return S(len(g.read()))\n", [], 3, ["'f' uses files, JSON", "NOT FINISHED"], [SURE, "proved by"]),
    ("raises", ONE + "def f(s: S) -> S:\n    if s.n == 1:\n        raise ValueError('no')\n    return S(1)\n", [], 3, ["raises an error"], [SURE, "proved by"]),
    ("decimal numbers", "use js\ninterface S { n: number }\nfunction start(): S { return { n: 0 } }\nfunction up(s: S): S { return { n: s.n + 0.1 } }\nfunction neverTwo(s: S): boolean { return s.n === 2 }\n", [], 3, ["write int instead of number"], [SURE]),
    ("list in the state", P + "@dataclass\nclass S:\n    xs: list[int]\ndef start() -> S:\n    return S([1])\ndef f(s: S) -> S:\n    return S([2])\ndef never_x(s: S) -> bool:\n    return len(s.xs) == 2\n", [], 3, ["NOT FINISHED", "list[int]"], [SURE]),
    ("no machine", P + "def f(x: int) -> int:\n    return x\n", [], 1, ["there is no state machine"], []),
    ("no steps", ONE, [], 1, ["there are no steps for S"], []),
    ("rule function with a number", ONE + "def f(s: S) -> S:\n    return S(1)\ndef never_x(s: S) -> int:\n    return 1\n", [], 1, ["must answer true or false"], []),
    ("rule function with inputs", ONE + "def f(s: S) -> S:\n    return S(1)\ndef never_x(s: S, k: int) -> bool:\n    return s.n == k\n", [], 1, ["takes only the state"], []),
    ("maybe a state", ONE + "def f(s: S) -> Optional[S]:\n    if s.n == 1:\n        return None\n    return S(1)\n", [], 1, ["Say when it is possible with a 'requires'"], []),
    ("a list of states", ONE + "def f(s: S) -> S:\n    return S(1)\ndef more(s: S) -> list[S]:\n    return [S(1), S(2)]\n", [], 1, ["'more' returns several states"], []),
    ("changes a copy", HEAD["c"] + "typedef struct { int n; } S;\nS start(void) { S s = {0}; return s; }\nvoid up(S s) { s.n++; }\nS f(S s) { s.n = 1; return s; }\n", [], 0, ["note: 'up' is not a step", "steps: f\n"], []),
    ("two states", ONE + "def f(s: S, t: S) -> S:\n    return S(s.n + t.n)\n", [], 1, ["takes more than one S"], []),
]


def add(name, src, code, texts, never=(), args=()): CASES.append((name, src, list(args), code, texts, list(never)))


for lang in AIRLOCK:
    guard = {"python": "# requires: not a.inner\n", "js": "// requires: !a.inner\n", "c": "// requires: !a.inner\n", "csharp": "// requires: !a.Inner\n"}[lang]
    add(f"{lang}: airlock", HEAD[lang] + AIRLOCK[lang], 0, [SURE, "3 states", "at most 1 step ", "holds      always"], ["error"], ["--strict"])
    add(f"{lang}: airlock without a guard", HEAD[lang] + AIRLOCK[lang].replace(guard, ""), 1, ["breaks the 'always' rule of Airlock", "after 2 steps", "      2  "], [SURE, "search only"])
    add(f"{lang}: lock", HEAD[lang] + LOCK[lang].replace("TAKE", TAKE[lang]), 0, [SURE, "5 states", "holds "], ["error"], ["--strict"])
    add(f"{lang}: lock with the bug", HEAD[lang] + LOCK[lang].replace("TAKE", ""), 1, ["is true after 4 steps", "(who = 0)", "(who = 1)"], [SURE, "search only"])
    add(f"{lang}: jugs", HEAD[lang] + JUGS[lang], 0, ["reached: ", "after 6 steps", SURE, "16 states, 96 steps"], ["error", "search only"])


def ulf(*args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def case(c):
    name, src, args, code, texts, never = c
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        with open(p, "w") as f:
            f.write(src)
        got = ulf("model", p, *args)
    bad = [f"exit code {got[0]}, not {code}"] * (got[0] != code) + [f"missing: {t}" for t in texts if t not in got[1]] + [f"must not be there: {t}" for t in never if t in got[1]]
    return name, not bad, "\n".join(bad + [got[1]])


# ---- random machines. One description is written in a language for ulf, and also searched here, with the rules of that language written down a second time.

class Halt(Exception):
    pass


OPS = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b}
REL = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b, ">": lambda a, b: a > b}


class Random:
    def __init__(self, seed):
        r = self.r = random.Random(seed)
        self.lang = r.choice(["python", "js", "c", "csharp"])
        self.k = False
        self.always = self.cond(1, rule=True) if r.random() < 0.3 else None
        self.first = [r.randint(0, 3), r.randint(0, 3), r.random() < 0.5, r.choice("pq")]
        self.moves = []
        for n in range(r.randint(1, 4)):
            self.k = r.random() < 0.5
            guard = self.cond(2, rule=True) if r.random() < 0.7 else None
            limit = r.choice([0, 1, 3, "x"]) if self.k else None
            sets = [(f, self.value(f)) for f in r.sample("xybt", r.randint(1, 3))]
            change = self.always is None and r.random() < 0.5
            ensures = self.cond(1, rule=True, k=False) if r.random() < 0.15 and self.lang != "csharp" else None
            self.moves.append(dict(name=f"go{n}", k=self.k, guard=guard, limit=limit, sets=sets, change=change, ensures=ensures))
        self.k = False
        self.never = self.cond(2) if r.random() < 0.7 else None

    def num(self, deep, rule=False):
        r = self.r
        if deep <= 0 or r.random() < 0.3:
            return ("n", r.randint(0, 6)) if r.random() < 0.4 else ("v", r.choice("xyk" if self.k else "xy"))
        op = r.choice("+-*") if not rule else r.choice("+-")
        if not rule and r.random() < 0.25:
            a = self.num(deep - 1)
            if r.random() < 0.35 and self.lang != "js":
                return (r.choice("/%"), a, ("-", ("v", r.choice("xy")), ("n", r.randint(0, 4))))
            return (r.choice("/%"), a, ("n", r.randint(2, 5)))
        if not rule and r.random() < 0.1:
            return ("*", ("v", r.choice("xy")), ("n", 700000000))  # never two plain numbers: C# works those out while compiling, and refuses
        return (op, self.num(deep - 1, rule), self.num(deep - 1, rule))

    def cond(self, deep, rule=False, k=True):
        r, had = self.r, self.k
        self.k = self.k and k
        try:
            if deep > 0 and r.random() < 0.5:
                kind = r.choice(["and", "or", "not"])
                return (kind, self.cond(deep - 1, rule)) if kind == "not" else (kind, self.cond(deep - 1, rule), self.cond(deep - 1, rule))
            p = r.random()
            if p < 0.35 and rule and self.lang == "c":
                p = 0  # C rules cannot compare text
            return ("b",) if p < 0.2 else ("t", r.choice("pq")) if p < 0.35 else ("cmp", r.choice(list(REL)), self.num(1, rule), self.num(1, rule))
        finally:
            self.k = had

    def value(self, f):
        if f == "b":
            return self.cond(1)
        if f == "t":
            return ("pick", self.cond(1), self.r.choice("pq"), self.r.choice("pq"))
        return ("%", self.num(2), ("n", self.r.randint(2, 7)))  # so there are not many states

    # writing it

    def text(self, e, s):
        py, k, field = self.lang == "python", e[0], (lambda f: s + (f.upper() if self.lang == "csharp" else f))
        if k == "n":
            return str(e[1])
        if k == "v":
            return "k" if e[1] == "k" else field(e[1])
        if k == "b":
            return field("b")
        eq = "===" if self.lang == "js" else "=="
        if k == "t":
            return f'strcmp({field("t")}, "{e[1]}") == 0' if self.lang == "c" else f'{field("t")} {eq} "{e[1]}"'
        a = [self.text(i, s) for i in e[1:] if isinstance(i, tuple)]
        if k == "pick":
            return f'"{e[2]}" if {a[0]} else "{e[3]}"' if py else f'({a[0]}) ? "{e[2]}" : "{e[3]}"'
        if k in ("and", "or"):
            return f"({a[0]} {k if py else '&&' if k == 'and' else '||'} {a[1]})"
        if k == "not":
            return f"(not {a[0]})" if py else f"(!({a[0]}))"
        if k == "cmp":
            return f"({a[0]} {e[1].replace('==', eq).replace('!=', '!==' if self.lang == 'js' else '!=')} {a[1]})"
        if k == "/":
            return f"({a[0]} // {a[1]})" if py else f"Math.floor({a[0]} / {a[1]})" if self.lang == "js" else f"({a[0]} / {a[1]})"
        return f"({a[0]} {k} {a[1]})"

    def source(self):
        lang, py = self.lang, self.lang == "python"
        c, both = "#" if py else "//", " and " if py else " && "
        yes = lambda v: str(v) if py else str(v).lower()
        up = lambda f: f.upper() if lang == "csharp" else f
        first = f'{self.first[0]}, {self.first[1]}, {yes(self.first[2])}, "{self.first[3]}"'
        out = [HEAD[lang]]
        rule = f"{c} always: {self.text(self.always, '')}\n" if self.always else ""
        shape = {"python": "@dataclass\nclass S:\n    x: int\n    y: int\n    b: bool\n    t: str\n", "js": "interface S { x: int; y: int; b: boolean; t: string }\n",
                 "c": "typedef struct { int x; int y; bool b; const char *t; } S;\n", "csharp": "class S { public int X; public int Y; public bool B; public required string T; }\n"}[lang]
        if lang != "csharp":
            out += [rule + shape]
        make = {"python": lambda v: f"S({v[0]}, {v[1]}, {v[2]}, {v[3]})", "js": lambda v: f"{{ x: {v[0]}, y: {v[1]}, b: {v[2]}, t: {v[3]} }}",
                "c": lambda v: f"(S){{{v[0]}, {v[1]}, {v[2]}, {v[3]}}}", "csharp": lambda v: f"new S {{ X = {v[0]}, Y = {v[1]}, B = {v[2]}, T = {v[3]} }}"}[lang]
        head = {"python": lambda n, ps, ret: f"def {n}({ps}) -> {ret}:", "js": lambda n, ps, ret: f"function {n}({ps}): {ret} {{",
                "c": lambda n, ps, ret: f"{ret} {n}({ps}) {{", "csharp": lambda n, ps, ret: f"static {ret} {n}({ps}) {{"}[lang]
        names = {"python": ("None", "bool"), "js": ("void", "boolean")}.get(lang, ("void", "bool"))
        fun = lambda n, ps, ret, body: out.append(head(n, ps, ret) + "".join("\n    " + b + ("" if py else ";") for b in body) + ("\n" if py else "\n}\n"))
        par = lambda n, t: f"{n}: {t}" if lang in ("python", "js") else f"{t} {n}"
        fun("start", "", "S", ["return " + make(first.split(", "))])
        for m in self.moves:
            p = "s->" if lang == "c" and m["change"] else "s."
            rules = [self.text(m["guard"], p)] if m["guard"] else []
            if m["k"]:
                rules += [f"k >= 0{both}k <= {m['limit'] if m['limit'] != 'x' else p + up('x')}"]
            self.r.shuffle(rules)
            out += [f"{c} requires: {x}\n" for x in rules]
            if m["ensures"]:
                out.append(f"{c} ensures: {self.text(m['ensures'], p if m['change'] else 'result.')}\n")
            ps = par("s" if p == "s." else "*s", "S") + (", " + par("k", "int") if m["k"] else "")
            if m["change"]:
                fun(m["name"], ps, names[0], [f"{p}{up(f)} = {self.text(v, p)}" for f, v in m["sets"]])
            else:
                new = dict(m["sets"])
                fun(m["name"], ps, "S", ["return " + make([self.text(new[f], p) if f in new else p + up(f) for f in "xybt"])])
        if self.never:
            fun("never_so" if lang != "csharp" else "NeverSo", par("s", "S"), names[1], ["return " + self.text(self.never, "s.")])
        return "".join(out + ([rule + shape] if lang == "csharp" else []))

    # searching it. exact: rules use numbers of any size

    def work(self, e, s, exact=False):
        k = e[0]
        if k in ("n", "v"):
            return e[1] if k == "n" else s[e[1]]
        if k == "b":
            return s["b"]
        if k == "t":
            return s["t"] == e[1]
        if k in ("and", "or"):
            a = self.work(e[1], s, exact)
            return a if a == (k == "or") else self.work(e[2], s, exact)
        if k == "not":
            return not self.work(e[1], s, exact)
        if k == "pick":
            return e[2] if self.work(e[1], s, exact) else e[3]
        if k == "cmp":
            return REL[e[1]](self.work(e[2], s, exact), self.work(e[3], s, exact))
        a, b = self.work(e[1], s, exact), self.work(e[2], s, exact)
        if k in "/%":
            if b == 0:
                raise Halt
            down, near = a // b, abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            q = down if self.lang == "python" or self.lang == "js" and k == "/" else near
            v = q if k == "/" else a - b * q
        else:
            v = OPS[k](a, b)
        bits = 32 if self.lang in ("c", "csharp") else 64
        if exact or -(1 << bits - 1) <= v < 1 << bits - 1:
            return v
        if self.lang == "csharp":
            return (v + (1 << 31)) % (1 << 32) - (1 << 31)
        raise Halt

    def possible(self, m, s):
        for k in range(0, (s["x"] if m["limit"] == "x" else m["limit"]) + 1) if m["k"] else [None]:
            if m["guard"] is None or self.work(m["guard"], dict(s, k=k), True):
                yield k

    def go(self, m, s, k):
        """(next state, is something wrong)"""
        old = dict(s, k=k)
        now = dict(old)
        try:
            for f in [f for f, _ in m["sets"]] if m["change"] else sorted((f for f, _ in m["sets"]), key="xybt".index):
                now[f] = self.work(dict(m["sets"])[f], now if m["change"] else old)
        except Halt:
            return None, True
        del now["k"]
        return now, self.wrong(now) or bool(m["ensures"]) and not self.work(m["ensures"], now, True)

    def wrong(self, s):
        try:
            return bool(self.always and not self.work(self.always, s, True) or self.never and self.work(self.never, s))
        except Halt:
            return True

    def search(self):
        first = dict(zip("xybt", self.first))
        far, todo, tried, dead = {tuple(self.first): 0}, deque([first]), 0, 0
        if self.wrong(first):
            return dict(answer="broken", length=1)
        while todo:
            s = todo.popleft()
            key, out = tuple(s.values()), False
            for m in self.moves:
                for k in self.possible(m, s):
                    tried += 1
                    new, bad = self.go(m, s, k)
                    if bad:
                        return dict(answer="broken", length=far[key] + 2)
                    to = tuple(new[f] for f in "xybt")
                    out |= to != key
                    if to not in far:
                        far[to] = far[key] + 1
                        todo.append(new)
            dead += not out
        return dict(answer="every state checked", states=len(far), steps_tried=tried, longest_way=max(far.values()), dead_ends=dead)


def fuzz(seed):
    m = Random(seed)
    want, src = m.search(), m.source()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.ulf")
        with open(p, "w") as f:
            f.write(src)
        code, text = ulf("model", p, "--json")
    name = f"random machine {seed} ({m.lang})"
    fail = lambda why: (name, False, f"{why}\nwant {want}\n{src}\n{text[:3000]}")
    try:
        whole = json.loads(text)
    except ValueError:
        return fail("no JSON")
    if whole["answer"] == "error":  # known values that break a rule are refused before anything runs
        known = all(x["code"] == "rule" for x in whole["problems"])
        return (name, True, "refused") if known and want["answer"] == "broken" else fail("refused")
    got = whole["machines"][0]
    if got["answer"] != want["answer"] or code != (want["answer"] == "broken"):
        return fail("another answer")
    if want["answer"] != "broken":
        return (name, True, "checked") if all(got[k] == v for k, v in want.items() if k != "answer") else fail("other numbers")
    for x in got["problems"]:
        if len(x["way"]) != want["length"] or not x["confirmed"]:
            return fail("not the shortest way, or not confirmed")
        s, bad = dict(zip("xybt", m.first)), len(x["way"]) == 1
        for w in x["way"][1:]:  # follow it here
            v = next(v for v in m.moves if v["name"] == w["step"])
            k = w["inputs"].get("k")
            if bad or k not in list(m.possible(v, s)):
                return fail("a step that is not possible")
            s, bad = m.go(v, s, k)
            if s and w["state"] and list(w["state"].values()) != [s[f] for f in "xybt"]:
                return fail("another state")
        if not bad:
            return fail("nothing is wrong at the end of this way")
    return (name, True, "broken") if got["problems"] else fail("no way was shown")


def t_json(d):
    p = os.path.join(d, "a.ulf")
    with open(p, "w") as f:
        f.write(HEAD["c"] + LOCK["c"].replace("TAKE", ""))
    code, text = ulf("model", p, "--json")
    got = json.loads(text)
    m = got["machines"][0]
    x = m["problems"][0]
    assert code == 1 and not got["ok"] and got["answer"] == "broken" and not m["finished"], got
    assert x["confirmed"] and [w["step"] for w in x["way"]] == ["start", "look", "look", "enter", "enter"], x
    assert x["way"][3]["changed"] == {"a": 2, "busy": True} and x["way"][3]["inputs"] == {"who": 0} and x["way"][3]["line"] == 10, x


def t_other_file(d):
    with open(os.path.join(d, "doors.ulf"), "w") as f:
        f.write(HEAD["python"] + AIRLOCK["python"].replace("# requires: not a.inner\n", ""))
    with open(os.path.join(d, "a.ulf"), "w") as f:
        f.write("use python\nfrom doors import Airlock, start, open_inner, open_outer\nprint(1)\n")
    code, text = ulf("model", os.path.join(d, "a.ulf"))
    assert code == 1 and "doors.ulf:16: error" in text and "open_outer()" in text, text


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(d)
            return t.__name__[2:], True, ""
        except Exception:
            import traceback
            return t.__name__[2:], False, traceback.format_exc()


if __name__ == "__main__":
    many, seed = (int(a) for a in (sys.argv[1:] + ["60", "1"][len(sys.argv) - 1:])[:2])
    with ThreadPoolExecutor(2) as ex:
        res = list(ex.map(case, CASES)) + list(ex.map(one, [t for n, t in sorted(globals().items()) if n.startswith("t_")]))
        some = list(ex.map(fuzz, range(seed, seed + many)))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    for name, ok, text in some:
        if not ok:
            print("FAIL  " + name + "\n" + text)
    kinds = [text for _, ok, text in some if ok]
    print(f"random machines: {len(kinds)} of {len(some)} agree with the search in plain Python ({', '.join(f'{kinds.count(k)} {k}' for k in ('checked', 'broken', 'refused'))})")
    res += some
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} model checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
