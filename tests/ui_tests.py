"""Windows: what a person does and what the screen shows then, what must be refused, and attempts to fool the prover. Nothing here comes on the screen.
Every program runs twice: with the screen as text (ULF_UI=text), and with the real controls in a window that stays hidden (ULF_UI=hidden, only on a Mac)."""
import os, re, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
MAC = sys.platform == "darwin"
PY = "use python\nfrom dataclasses import dataclass\nimport ulf_ui as ui\n\n@dataclass\nclass S:\n    n: int = 0\n    t: str = \"\"\n    on: bool = False\n\n"  # 10 lines
RUN = "\nui.run(\"T\", 300, 200, S(), draw)\n"
JS = "use js\nimport { run, View } from \"ulf_ui\"\ninterface S { n: int; t: string }\n"
CS = "use csharp\nusing System;\nusing UlfUi;\nvar s = new S();\nUi.Run(\"T\", 300, 200, s, Draw);\nclass S { public long N { get; set; } = 0; public string T { get; set; } = \"\"; }\n"
SETS = "def set_n(s: S, value: int) -> None:\n    s.n = value\n\ndef set_t(s: S, value: str) -> None:\n    s.t = value\n\ndef set_on(s: S, value: bool) -> None:\n    s.on = value\n\n"
ALL = PY + SETS + "def draw(s: S, v: ui.View) -> None:\n    v.number('N', s.n, set_n)\n    v.text('T', s.t, set_t)\n    v.switch('On', s.on, set_on)\n    v.label(f'{s.n} {len(s.t)} {s.on}')\n"

# (name, program or file, steps, text that the output must have, in this order)
SCREENS = [
    ("the example", "../examples/bill_ui.ulf", ["show", "set Price in paise = 19999", "press +", "press +", "set Coupon = SAVE10", "show", "set Quantity = 1001", "show", "press Clear", "show"],
     ["Rs 295.00", "= 19999", "Rs 637.18", "The quantity must be", "Rs 637.18", '"Coupon" = ""', "Rs 0.00"]),
    ("js", "ui/shop_js.ulf", ["show", "press Open", "set Name = Tea", "press Add", "set Name = Ca$fé 😀", "press Add", "press More #2", "show", "press Drop", "show", "press Open", "show"],
     ["The shop is closed", "Tea: 1", "Ca$fé 😀: 2", "2 things", "Tea: 1", "1 things", "The shop is closed", "sold: 1"]),
    ("cs", "ui/counter_cs.ulf", ["press Less", "press Big steps", "press More", "press More", "set Note = x", "show", "set Count = 101", "set Count = 007", "show"],
     ["= 24", '"Note" = "x"', "= on", "24 of 100", "7 of 100", "last: 7 x"]),
    ("any number", ALL + RUN, ["set N = 9223372036854775807", "show", "set N = 9223372036854775808", "show", "set N = -9223372036854775808", "show", "set N = -9223372036854775809", "show", "set N = 0", "show",
                               "set N =  12 ", "show"] + [x for bad in ("", " ", "-", "1.5", "1e3", "abc", "--1", "+1", "1\\n2", "٣", "0x10") for x in ("set N = " + bad, "show")],
     ["9223372036854775807 0"] * 2 + ["-9223372036854775808 0"] * 2 + ['"0 0 False"'] + ['"12 0 False"'] * 12),
    ("any text", ALL + RUN, ["set T = a\\nb", "show", "set T = ", "show", "set T = \"$x\" 😀é", "show", "set T = " + "é" * 9000, "show", "set T = " + "a" * 20000, "show"],
     ['"T" = "a b"', '"0 3 False"', '"0 0 False"', '"0 7 False"', '"0 5000 False"', '"0 10000 False"']),
    ("steps", ALL + RUN, ["press Nope", "press On", "press N", "set On = 1", "press On #2", "what", "set N", "# a comment", "", "show"],
     ['no button or switch "Nope"', 'no button or switch "N"', 'no field "On"', 'no button or switch "On"', "unknown step: what", "write: set LABEL = VALUE", '"0 0 True"']),
    ("a list that gets shorter while it is drawn", PY.replace("    n: int = 0", "    xs: list[int]\n    n: int = 0") +
     "def drop(s: S, i: int) -> None:\n    out: list[int] = []\n    for k in range(len(s.xs)):\n        if k != i:\n            out.append(s.xs[k])\n    s.xs = out\n\n"
     "def part(s: S, v: ui.View, i: int) -> None:\n    if i >= 0 and i < len(s.xs):\n        v.button(f'x{s.xs[i]}', drop, i)\n\n"
     "def draw(s: S, v: ui.View) -> None:\n    n = len(s.xs)\n    for i in range(n):\n        with v.row():\n            part(s, v, i)\n            v.label(str(s.xs[i]))\n            v.button('Drop', drop, i)\n    v.label(f'{len(s.xs)} left')\n\n"
     "ui.run('T', 300, 200, S([7, 8, 9]), draw)\n", ["press Drop", "show", "press x9", "press Drop", "show"], ["2 left", "0 left"]),
    ("two windows, one after the other, and the state behind them", ALL + "\ns = S(5)\nui.run('One', 300, 200, s, draw)\nprint('between', s.n)\nui.run('Two', 300, 200, s, draw)\nprint('end', s.n)\n",
     ["set N = 6", "show", "close", "show"], ["[One]", '"6 0 False"', "between 6", "[Two]", '"6 0 False"', "end 6"]),
    ("a handler ends the program", PY + "import sys\n\ndef stop(s: S) -> None:\n    print('bye')\n    sys.exit(3)\n\ndef draw(s: S, v: ui.View) -> None:\n    v.button('Quit', stop)\n" + RUN + "print('never')\n",
     ["press Quit", "show"], ["bye", "exit 3"]),
    ("an error in a handler is caught there", PY + "def read(s: S) -> None:\n    try:\n        with open('/nope/nothing') as f:\n            s.t = f.read()\n    except FileNotFoundError:\n        s.t = 'no file'\n\n"
     "def draw(s: S, v: ui.View) -> None:\n    v.button('Read', read)\n    v.label(s.t)\n" + RUN, ["press Read", "show"], ['label "no file"']),
    ("other languages do the work", "use c\n// requires: n >= 0 && n <= 1000\n// ensures: result == 2 * n\nlong twice(long n) { return 2 * n; }\n" + PY + "def set_n(s: S, value: int) -> None:\n    if value >= 0 and value <= 1000:\n        s.n = twice(value)\n\n"
     "def draw(s: S, v: ui.View) -> None:\n    v.number('N', s.n, set_n)\n    v.label(f'is {s.n}')\n" + RUN, ["set N = 21", "show", "set N = 5000", "show"], ['"is 42"', '"is 42"']),
    ("empty screen", PY + "def draw(s: S, v: ui.View) -> None:\n    if s.on:\n        v.label('x')\n" + RUN, ["show", "press x"], ["[T]", "no button"]),
]
# (name, program, the steps, text of the error). They build, and stop while they run: with a message and the line.
STOPS = [
    ("overflow in a handler", PY + "def more(s: S) -> None:\n    s.n = s.n * 9223372036854775807 + 7\n\ndef draw(s: S, v: ui.View) -> None:\n    v.button('More', more)\n    v.label(str(s.n))\n" + RUN,
     ["press More", "press More", "show"], ":12: stopped: a whole number got too big"),
    ("a value that breaks the rule of its type", PY.replace("@dataclass", "# always: value >= 0\nSize = int\n\n@dataclass").replace("n: int", "n: Size") + SETS + "def draw(s: S, v: ui.View) -> None:\n    v.number('N', s.n, set_n)\n" + RUN,
     ["set N = 5", "set N = -5"], "stopped: this value breaks the 'always' rule"),
    ("an error that nobody catches", PY + "def fail(s: S) -> None:\n    raise ValueError('oh no')\n\ndef draw(s: S, v: ui.View) -> None:\n    v.button('Fail', fail)\n" + RUN, ["press Fail"], ":12: stopped: ValueError: oh no"),
]
D = "def draw(s: S, v: ui.View) -> None:\n"
H = "def go(s: S) -> None:\n    s.n = 1\n\n"
# (name, program, text of the error, its line or 0)
REFUSED = [
    ("draw changes the state", PY + D + "    s.n = 1\n" + RUN, "cannot change 's'", 12),
    ("draw changes it through a function", PY + H + D + "    go(s)\n" + RUN, "cannot change 's'", 15),
    ("draw prints", PY + D + "    print(s.n)\n" + RUN, "cannot print", 12),
    ("draw prints through a function", PY + "def f() -> int:\n    print(1)\n    return 1\n\n" + D + "    v.label(str(f()))\n" + RUN, "call 'f', which prints", 16),
    ("draw reads a file", PY + D + "    v.label(open('x').read())\n" + RUN, "cannot read anything", 12),
    ("draw reads the arguments", PY + "import sys\n" + D + "    v.label(sys.argv[0])\n" + RUN, "cannot read anything", 0),
    ("draw ends the program", PY + "import sys\n" + D + "    sys.exit(1)\n" + RUN, "end the program", 13),
    ("a handler with a result", PY + "def go(s: S) -> int:\n    return 1\n\n" + D + "    v.button('x', go)\n" + RUN, "returns a value, but nobody gets it", 15),
    ("a handler with too few values", PY + "def go() -> None:\n    pass\n\n" + D + "    v.button('x', go)\n" + RUN, "'go' takes 0 value(s), but got 1", 15),
    ("a handler with another type", PY + "def go(s: S, x: str) -> None:\n    s.t = x\n\n" + D + "    v.number('x', s.n, go)\n" + RUN, "'x'", 15),
    ("a handler that does not exist", PY + D + "    v.button('x', nope)\n" + RUN, "'nope' does not exist", 12),
    ("a handler that is called", PY + H + D + "    v.button('x', go(s))\n" + RUN, "without brackets", 15),
    ("a lambda", PY + D + "    v.button('x', lambda: 1)\n" + RUN, "name of a function", 12),
    ("no handler", PY + D + "    v.button('x')\n" + RUN, "v.button(\"text\", handler)", 12),
    ("a number as a label", PY + D + "    v.label(s.n)\n" + RUN, "this needs text, not int", 12),
    ("text in a number field", PY + SETS + D + "    v.number('x', s.t, set_n)\n" + RUN, "this needs a whole number, not str", 0),
    ("a decimal in a number field", PY + SETS + D + "    v.number('x', 1.5, set_n)\n" + RUN, "this needs a whole number, not float", 0),
    ("another widget", PY + D + "    v.slider('x')\n" + RUN, "a View has no 'slider' (it has label, button, number, text, switch, row, column)", 12),
    ("return in a row", PY + D + "    with v.row():\n        if s.on:\n            return\n" + RUN, "'return' that leaves a row", 14),
    ("break in a row", PY + D + "    for i in range(3):\n        with v.row():\n            break\n" + RUN, "'break' that leaves a row", 14),
    ("try around a widget", PY + D + "    try:\n        v.label('x')\n    except ValueError:\n        v.label('y')\n" + RUN, "'try' around parts of a window", 12),
    ("a View in a variable", PY + D + "    w = v\n" + RUN, "a View can only be used like", 12),
    ("a View first", PY + "def draw(v: ui.View, s: S) -> None:\n    v.label('x')\n" + RUN, "second parameter", 11),
    ("a View in a class", PY + "@dataclass\nclass T:\n    v: ui.View\n\n" + D + "    v.label('x')\n" + RUN, "", 0),
    ("a View as a handler", PY + D + "    v.button('x', draw)\n" + RUN, "'draw' draws, so it cannot be a handler", 12),
    ("not a View", PY + D + "    part(s, 1)\n\ndef part(s: S, v: ui.View) -> None:\n    v.label('x')\n" + RUN, "its second value must be the View", 12),
    ("draw gives something back", PY + "def draw(s: S, v: ui.View) -> int:\n    return 1\n" + RUN, "cannot return a value", 11),
    ("run without draw", PY + H + "ui.run('T', 300, 200, S(), go)\n", "'go' does not draw", 14),
    ("a number as the state", PY + "def draw(n: int, v: ui.View) -> None:\n    v.label('x')\n\nui.run('T', 300, 200, 5, draw)\n", "must be a class of your own", 11),
    ("a frozen state", PY.replace("@dataclass\n", "@dataclass(frozen=True)\n") + D + "    v.label('x')\n" + RUN, "whose fields can change", 11),
    ("a huge window", PY + D + "    v.label('x')\nui.run('T', 300, 99999, S(), draw)\n", "from 100 to 4000", 13),
    ("a window from a handler", PY + "def again(s: S) -> None:\n    ui.run('U', 300, 200, s, other)\n\ndef other(s: S, v: ui.View) -> None:\n    v.label('x')\n\n" + D + "    v.button('x', again)\n" + RUN, "opens another window", 12),
    ("something else from ulf_ui", PY + "from ulf_ui import Slider\n" + D + "    v.label('x')\n" + RUN, "Slider from ulf_ui", 11),
    ("c", "use c\n#include \"ulf_ui.h\"\nint main(void) { return 0; }\n", "Python, JavaScript or C#", 2),
    ("js arrow handler", JS + "function draw(s: S, v: View): void { v.button(\"x\", () => { s.n = 1 }) }\nrun(\"T\", 300, 200, { n: 0, t: \"\" }, draw)\n", "without a name as a handler", 4),
    ("js row without a function", JS + "function draw(s: S, v: View): void { v.row() }\nconst s: S = { n: 0, t: \"\" }\nrun(\"T\", 300, 200, s, draw)\n", "v.row(() => { ... })", 4),
    ("js draw changes the state", JS + "function draw(s: S, v: View): void { s.n += 1 }\nconst s: S = { n: 0, t: \"\" }\nrun(\"T\", 300, 200, s, draw)\n", "cannot change 's'", 4),
    ("js default import", "use js\nimport ui from \"ulf_ui\"\n", "import { run, View }", 2),
    ("cs struct state", CS.replace("class S", "struct S") + "static void Draw(S s, View v) { v.Label(\"x\"); }\n", "must be a class", 7),
    ("cs row", CS + "static void Draw(S s, View v) { v.Row(); }\n", "using (v.Row())", 7),
    ("cs lower case", CS + "static void Draw(S s, View v) { v.label(\"x\"); }\n", "a View has no 'label' (it has Label,", 7),
    ("cs a type called View", CS + "static void Draw(S s, View v) { v.Label(\"x\"); }\nclass View { public int X { get; set; } = 0; }\n", "'View' has a meaning of its own", 0),
]
# (name, program, what must be said, what must not). The prover may not rely on what a person types, or on which button is pressed.
FOOL = [
    ("a number field gives any number", PY + "# requires: value >= 0\ndef go(s: S, value: int) -> None:\n    s.n = value\n\n" + D + "    v.number('x', 5, go)\n" + RUN, "could not prove that this call never breaks a 'requires' of 'go'"),
    ("even the smallest", PY + "def go(s: S, value: int) -> None:\n    s.n = -value\n\n" + D + "    v.number('x', 5, go)\n" + RUN, "overflow"),
    ("a text field gives any text", PY + "# requires: len(value) < 10\ndef go(s: S, value: str) -> None:\n    s.t = value\n\n" + D + "    v.text('x', 'a', go)\n" + RUN, "could not prove that this call never breaks a 'requires' of 'go'"),
    ("a button can be pressed again", PY + "# requires: s.n < 3\ndef go(s: S) -> None:\n    s.n += 1\n\n" + D + "    v.button('x', go)\n" + RUN, "could not prove that this call never breaks a 'requires' of 'go'"),
    ("the state after the window", PY + SETS + "# ensures: result == 1\ndef f() -> int:\n    s = S(1)\n    ui.run('T', 300, 200, s, draw)\n    return s.n\n\n" + D + "    v.number('x', s.n, set_n)\nprint(f())\n", "could not prove that this 'ensures' always holds"),
    ("the state after a part", PY + H + "def part(s: S, v: ui.View) -> None:\n    v.button('x', go)\n\n# requires: s.n == 0\n# ensures: s.n == 0\ndef draw(s: S, v: ui.View) -> None:\n    part(s, v)\n    v.label('y')\n" + RUN, "could not prove that this 'ensures' always holds"),
    ("a switch gives the other value, or any", PY + "# requires: not value\ndef go(s: S, value: bool) -> None:\n    s.on = value\n\n" + D + "    v.switch('x', False, go)\n" + RUN, "could not prove that this call never breaks a 'requires' of 'go'"),
]
PROVED = [
    ("a condition around a button counts", PY + "# requires: s.n < 3\ndef go(s: S) -> None:\n    s.n += 1\n\n" + D + "    if s.n < 3:\n        v.button('x', go)\n" + RUN),
    ("checked by the handler", PY + "# ensures: s.n >= 0 or value < 0\ndef go(s: S, value: int) -> None:\n    if value >= 0:\n        s.n = value\n\n" + D + "    v.number('x', s.n, go)\n" + RUN),
]


def ulf(*args, given=None, env=None):
    r = subprocess.run([sys.executable, ULF, *args], input=given, capture_output=True, text=True, timeout=600, env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout, r.stderr


def put(d, name, text):
    if text.endswith(".ulf"):
        return os.path.normpath(os.path.join(HERE, text))
    p = os.path.join(d, re.sub(r"\W+", "_", name) + ".ulf")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def in_order(out, texts):
    at = 0
    for t in texts:
        at = out.find(t, at) + len(t)
        if at < len(t):
            return t
    return None


def screens(d, name, text, steps, want):
    app = os.path.join(d, re.sub(r"\W+", "_", name) + "_app")
    code, out, err = ulf("build", put(d, name, text), "-o", app)
    if code:
        return f"not built: {err}"
    seen = {}
    for mode in ("text", "hidden") if MAC else ("text",):
        r = subprocess.run([app], input="\n".join(steps + ["close", ""]), capture_output=True, text=True, timeout=60, env=dict(os.environ, ULF_UI=mode))
        out = r.stdout + f"exit {r.returncode}"
        gone = in_order(out, want)
        if gone is not None or r.stderr:
            return f"{mode}: missing {gone!r} in:\n{out[:1500]}\n{r.stderr}"
        if r.returncode and "exit " not in "".join(want):
            return f"{mode}: exit code {r.returncode}"
        seen[mode] = out
    if MAC and name in ("the example", "js", "cs"):  # both show the same, apart from what only a real field has
        plain = re.sub(r"  \((typing here|red: .*?)\)|\n  tab order: .*", "", seen["hidden"])
        same = lambda s: re.sub(r'number ".*', "", s)  # a real field keeps what is typed until the person leaves it
        if same(plain) != same(seen["text"]):
            return f"text and hidden differ:\n{seen['text']}\n---\n{plain}"
    return None


def stops(d, name, text, steps, want):
    for mode in ("text", "hidden") if MAC else ("text",):
        code, out, err = ulf("run", "--no-verify", put(d, name, text), given="\n".join(steps + [""]), env=dict(ULF_UI=mode))
        if not code or want not in err:
            return f"{mode}: exit {code}, {err}"
    return None


def refused(d, name, text, want, line):
    code, _, err = ulf("check", *fallback_cases.native(text), put(d, name, text))
    if not code or want not in err or "internal" in err or "Traceback" in err or line and f".ulf:{line}: " not in err:
        return f"exit {code}, {err}"
    return None


def fool(d, name, text, want):
    code, out, err = ulf("check", put(d, name, text))
    return None if want in err else f"{out}{err}"


def proved(d, name, text):
    code, out, err = ulf("check", "--strict", put(d, name, text))
    return None if not code else f"{out}{err}"


def others(d):
    """What does not go together with a window, and what must be the same everywhere."""
    p, bad = put(d, "all", ALL + RUN), []

    def must(name, got, want, fails=True):
        if bool(got[0]) != fails or want not in got[1] + got[2]:
            bad.append((name, f"exit {got[0]}, {got[1]}{got[2]}"))
    for t in ("linux-x64", "linux-arm64"):
        must(t, ulf("build", p, "-o", os.path.join(d, "x"), "--target", t), "works only in programs for macOS")
    must("compare", ulf("compare", p), "cannot be compared")
    must("library", ulf("build", p, "--lib", "-o", os.path.join(d, "x_lib")), "")
    must("rules before windows", ulf("build", put(d, "rule", PY + "# ensures: s.n == 2\n" + H + D + "    v.button('x', go)\n" + RUN), "-o", os.path.join(d, "x")), "not built, because a rule is broken")
    must("ulf test", ulf("test", put(d, "t", ALL + "\ndef test_set():\n    s = S()\n    set_n(s, 4)\n    assert s.n == 4\n" + RUN)), "test_set", False)
    must("debug", ulf("debug", p, given="set N = 4\nclose\n", env=dict(ULF_UI="text")), "4", False)
    if MAC:
        app = os.path.join(d, "keys")
        ulf("build", p, "-o", app)
        r = subprocess.run([app], input="set N = 1\nset N = x\nshow\npress On\nshow\nset N = 2\nset T = a\nshow\nclose\n", capture_output=True, text=True, timeout=60, env=dict(os.environ, ULF_UI="hidden"))
        for want in (["= x  (typing here)  (red: This is not a whole number, so it is not used)", "= 1", '"1 0 True"', '= 2\n', '= "a"  (typing here)'], ["tab order: N, T, On"]):
            if in_order(r.stdout, want):
                bad.append(("a real field", r.stdout))
    text = open(os.path.join(HERE, "..", "ulf", "ui.c"), encoding="utf-8").read()
    if "__APPLE__" not in text or "return 2" not in text:
        bad.append(("other systems", "ui.c must refuse to open a window there"))
    return bad


def main():
    wrong, count = 0, 0
    kinds = [("screen", screens, SCREENS), ("stops", stops, STOPS), ("refused", refused, REFUSED), ("fool", fool, FOOL), ("proved", proved, PROVED)]
    with tempfile.TemporaryDirectory(prefix="ulf-ui-") as d, ThreadPoolExecutor(2) as pool:
        jobs = [(f"{kind}: {c[0]}", pool.submit(fn, d, *c)) for kind, fn, cs in kinds for c in cs if not sys.argv[1:] or sys.argv[1] in f"{kind}: {c[0]}"]
        for name, j in jobs:
            count += 1
            try:
                bad = j.result()
            except Exception as e:
                bad = repr(e)
            if bad:
                wrong += 1
                print(f"FAIL {name}\n{bad}\n")
        if not sys.argv[1:]:
            for name, bad in others(d):
                wrong += 1
                print(f"FAIL {name}\n{bad}\n")
    print(f"ui: {count} programs and the rest, {wrong} wrong")
    return int(wrong > 0)


if __name__ == "__main__":
    sys.exit(main())
