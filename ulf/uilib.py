"""A native window: labels, buttons, number and text fields, switches, rows and columns.

ulf_ui is a part of ulf. Python, JavaScript and C# have no module of that name, so these programs only run with ulf. The program has a state (an object), a
function that draws it, and handlers. Reading the program already turns that into ordinary code:

    ui.run("Shop", 400, 300, s, draw)     ->  open the window;  while uinext(): draw(s)
    v.button("Less", less)                ->  if uibutton("Less"): less(s); return
    v.number("Price", s.price, set_price) ->  if uinumber("Price", s.price): set_price(s, uigotnumber()); return
    part(s, v)                            ->  part(s); if uidone(): return

So the prover needs to know nothing about windows: whether a button was pressed and what somebody typed are answers from outside, and can be anything.
The 'return' is there because the state is new after a handler: the rest of the old screen must not be drawn from it.
A round of the loop either draws or tells the program what happened (see ui.c). That only works when drawing the same state gives the same screen, so
a function that draws cannot change the state, print, or read anything. check() below makes sure of it.
"""
import os
import re

from .tree import N, UlfError, is_opt, shown, walk

MODULE, VIEW, RUN = "ulf_ui", "ulf_ui.View", "ulf_ui.run"
UI_ONLY = "the window ('ulf_ui') works only in programs for macOS for now"
C_WHY = "a window can be written in the Python, JavaScript or C# part of a file. C functions can do the calculations for it"
WIDGETS = {"label": ("uilabel", 1), "button": ("uibutton", 1), "number": ("uinumber", 2), "text": ("uitext", 2), "switch": ("uiswitch", 2)}  # name: (function, values before the handler)
BOXES = {"row": 6, "column": 7}
GIVES = {"uinumber": "uigotnumber", "uitext": "uigottext", "uiswitch": "uigotswitch"}
SHAPE = {"label": 'label("text")', "button": 'button("text", handler)', "number": 'number("text", value, handler)', "text": 'text("text", value, handler)', "switch": 'switch("text", value, handler)'}
# name: (types of the values, type of the result, how it can stop: never)
UIS = {"uiopen": (["str", "i64", "i64"], "void", None), "uinext": ([], "bool", None), "uilabel": (["str"], "void", None), "uibutton": (["str"], "bool", None),
       "uinumber": (["str", "i64"], "bool", None), "uitext": (["str", "str"], "bool", None), "uiswitch": (["str", "bool"], "bool", None), "uibegin": (["i64"], "void", None),
       "uiend": ([], "void", None), "uidone": ([], "bool", None), "uigotnumber": ([], "i64", None), "uigottext": ([], "str", None), "uigotswitch": (["bool"], "bool", None)}


def no(what, line): raise UlfError(f"not supported yet: {what}", line, "unsupported")
def call(ln, fn, *args): return N("input", ln, fn=fn, args=list(args))
def whole(ln, v): return N("int", ln, v=v, ty="i64")


def name_of(lang, word): return word[0].upper() + word[1:] if lang == "csharp" else word


def widget_named(lang, name, ln):
    """label from label or Label, or an error that lists what there is."""
    known = {name_of(lang, w): w for w in (*WIDGETS, *BOXES)}
    if name not in known:
        raise UlfError(f"a View has no '{name}' (it has {', '.join(known)})", ln, "unsupported")
    return known[name]


def widget(ln, lang, state, name, args, handler, extra):
    """args: the values in front of the handler. handler: the name of a function, or None. extra: values that the handler gets between the state and the new value."""
    fn, count = WIDGETS[name]
    if len(args) != count or (handler is None) != (name == "label") or name == "label" and extra:
        raise UlfError(f"write this as v.{SHAPE[name].replace(name, name_of(lang, name), 1)}" + ("" if name == "label" else ", where handler is the name of a function"), ln, "type")
    look = call(ln, fn, *args)
    if name == "label":
        return [N("expr", ln, e=look)]
    new = [call(ln, GIVES[fn], *(args[1:] if fn == "uiswitch" else []))] if fn in GIVES else []
    does = N("call", ln, name=handler, args=[N("var", ln, name=state), *extra, *new], handler=True)
    return [N("if", ln, c=look, t=[N("expr", ln, e=does), back(ln)], f=[])]


def back(ln): return N("return", ln, value=None, own=True)


def box(ln, name, body):
    out = left(body)
    if out:
        no(f"'{out.k}' that leaves a row or a column (close the row first)", out.line)
    return [N("expr", ln, e=call(ln, "uibegin", whole(ln, BOXES[name])))] + body + [N("expr", ln, e=call(ln, "uiend"))]


def left(body, loop=False):
    """The first statement that would jump out of this code, or None."""
    for s in body:
        if s.k == "return" and not getattr(s, "own", False) or s.k in ("break", "continue") and not loop:
            return s
        for k, v in s.__dict__.items():
            if isinstance(v, list) and v and all(isinstance(x, N) for x in v):
                got = left(v, loop or s.k in ("while", "range", "each"))
                if got:
                    return got
    return None


def run(ln, args, draw, spare):
    """args: title, width, height, state. spare: a name for the state if it is not in a variable yet."""
    if len(args) != 4 or draw is None:
        raise UlfError("write this as run(\"title\", width, height, state, draw), where draw is the name of a function", ln, "type")
    title, w, h, state = args
    for x in (w, h):
        if x.k != "int" or not 100 <= x.v <= 4000:
            raise UlfError("the width and height of a window are plain numbers from 100 to 4000", ln, "type")
    out = []
    if state.k != "var":
        out, state = [N("assign", ln, name=spare, value=state, ty=None, decl=False)], N("var", ln, name=spare)
    size = [whole(ln, x.v) for x in (w, h)]
    again = N("call", ln, name=draw, args=[state, N("view", ln)], draws=True)
    return out + [N("expr", ln, e=call(ln, "uiopen", title, *size)), N("while", ln, c=call(ln, "uinext"), body=[N("expr", ln, e=again)], update=[], rules=[])]


def lists(body):
    """Every list of statements in this code."""
    yield body
    for s in body:
        for v in list(s.__dict__.values()):
            if isinstance(v, list) and v and all(isinstance(x, N) for x in v):
                yield from lists(v)


def views(funcs, tops):
    """Takes the View out of every call: only the reader of the code needs it. Any other use of it is an error."""
    drawing = {f.name for f in funcs if getattr(f, "view", None)}
    for f, body in [(f, [f.body, f.requires, f.ensures]) for f in funcs] + [(None, b) for _, b in tops if b]:
        view = f and getattr(f, "view", None)
        if view and f.ret != "void":
            raise UlfError(f"'{f.name}' draws, so it cannot return a value", f.line, "type")
        for part in lists(f.body) if view else ():
            for i in range(len(part) - 1, -1, -1):
                if part[i].k == "expr" and part[i].e.k == "call" and part[i].e.name in drawing:
                    part.insert(i + 1, N("if", part[i].line, c=call(part[i].line, "uidone"), t=[back(part[i].line)], f=[]))
        here = lambda n: n.k == "view" or view and n.k == "var" and n.name == view
        for n in list(walk(body)):
            if n.k == "call" and n.name in drawing:
                if getattr(n, "handler", False):
                    raise UlfError(f"'{n.name}' draws, so it cannot be a handler: a handler gets the state, and after it the new value", n.line, "type")
                if len(n.args) < 2 or not here(n.args[1]):
                    raise UlfError(f"'{n.name}' draws, so its second value must be the View", n.line, "type")
                n.args = n.args[:1] + n.args[2:]
            elif n.k == "call" and getattr(n, "draws", False) and n.name in {f.name for f in funcs}:
                raise UlfError(f"'{n.name}' does not draw: it needs the parameters (state, view: View)", n.line, "type")
        wrong = next((n for n in walk(body) if here(n)), None)
        if wrong:
            raise UlfError("a View can only be used like v.label(\"text\"), or given to a function that draws, as its second value", wrong.line, "unsupported")


def check(lo):
    """Drawing the same state must give the same screen, and must change nothing. lo: the Lower of this program."""
    every = [f for f in lo.funcs.values()]
    drawing = {f.name: f for f in every if getattr(f, "view", None)}
    calls = [n for f in every for n in walk(f.body) if n.k == "call" and getattr(n, "handler", False)]
    for f in drawing.values():
        ty = f.params[0][1]
        s = lo.types.get(ty[4:]) if ty[:4] == "rec:" and not is_opt(ty) else None
        if not s:
            raise UlfError(f"the state of a window is an object, so the first parameter of '{shown(f.name)}' must be a class of your own", f.line, "type")
        if s.value or s.frozen:
            raise UlfError("the state of a window must be a class whose fields can change" + (" (a struct or a record struct is copied, so the handlers would change only a copy)" if s.value else ""), f.line, "type")
    aside = calls + [n for f in every for n in walk(f.body) if n.k == "call" and n.name in drawing]  # what a handler does is fine, and other functions that draw are looked at themselves
    for n in aside:
        n.k = "handled"
    try:
        for f in drawing.values():
            draws(lo, f)
    finally:
        for n in aside:
            n.k = "call"
    handlers = set()
    todo = [n.name for n in calls]
    for n in calls:
        g = lo.funcs.get(n.name)
        if g and g.ret != "void":
            raise UlfError(f"the handler '{shown(n.name)}' returns a value, but nobody gets it. A handler changes the state", n.line, "type")
    while todo:
        fn = todo.pop()
        if fn in handlers or fn not in lo.funcs:
            continue
        handlers.add(fn)
        for n in walk(lo.funcs[fn].body):
            if n.k == "input" and n.fn == "uiopen":
                no("a handler that opens another window", n.line)
            todo += [g for g, _ in lo.callees(n)]


def draws(lo, f):
    name = shown(f.name)
    why = f"'{name}' draws the window, and ulf calls it again and again. So it cannot "
    ui = lambda n: n.k == "input" and n.fn in UIS or n.k == "handled"
    for n in walk(f.body):
        if n.k == "try" and any(ui(x) for x in walk(n)):
            no("'try' around parts of a window", n.line)
        if n.k in ("print", "printf"):
            raise UlfError(why + "print. Do that in a handler", n.line, "unsupported")
        if n.k in ("exit", "pack", "pkgload") or n.k == "input" and n.fn not in UIS:
            raise UlfError(why + "read anything from outside, use packages or end the program. Do that in a handler, and keep the answer in the state", n.line, "unsupported")
        for g, _ in lo.callees(n):
            if g in lo.reads or g in lo.prints:
                raise UlfError(why + f"call '{shown(g)}', which prints or reads something from outside. Do that in a handler", n.line, "unsupported")
    changed = lo.touches(f.body)[0] & {p for p, _ in f.params}
    if changed:
        line = next((n.line for n in walk(f.body) if n.k not in ("if", "while", "range", "each", "try") and lo.touches([n])[0] & changed), f.line)
        raise UlfError(why + f"change '{re.sub('__u.*', '', sorted(changed)[0])}'. Do that in a handler", line, "unsupported")


def sources():
    """(file name, its text) of the C part."""
    here = os.path.dirname(os.path.abspath(__file__))
    out = []
    for n in ("ui.h", "ui.c", "ui_mac.m"):
        with open(os.path.join(here, n), encoding="utf-8") as f:
            out.append((n, f.read()))
    return out


BLOOD_UI = r'''
extern service UlfUi {
    fn open(title: [u8], w: i64, h: i64) -> i64 = "ulf_ui_open"
    fn next() -> i64 = "ulf_ui_next"
    fn label(s: [u8]) = "ulf_ui_label"
    fn button(s: [u8]) -> i64 = "ulf_ui_button"
    fn number(s: [u8], v: i64) -> i64 = "ulf_ui_number"
    fn text(s: [u8], v: [u8]) -> i64 = "ulf_ui_text"
    fn switch(s: [u8], on: i64) -> i64 = "ulf_ui_switch"
    fn begin(kind: i64) = "ulf_ui_begin"
    fn end() = "ulf_ui_end"
    fn done() -> i64 = "ulf_ui_done"
    fn gotnumber() -> i64 = "ulf_ui_gotnumber"
    fn gotsize() -> i64 = "ulf_ui_gotsize"
    fn got(mut out: [u8]) = "ulf_ui_got"
    fn leave() = "ulf_ui_leave"
}
fn ulf_in_uiopen(title: str, w: i64, h: i64, u: i64, line: i64, mut f: UlfIn) needs { std.sys.Stdio, UlfUi } {
    let got: i64 = UlfUi.open(std.bytes.of_str(title), w, h)
    if got == 1i64 { ulf_stop(line, "a window is open already, and ulf can show only one at a time") }
    if got == 2i64 { ulf_stop(line, "a window works only on macOS for now") }
}
fn ulf_in_uinext(u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.next() == 1i64 }
fn ulf_in_uilabel(s: str, u: i64, line: i64, mut f: UlfIn) needs { UlfUi } { UlfUi.label(std.bytes.of_str(s)) }
fn ulf_in_uibutton(s: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.button(std.bytes.of_str(s)) == 1i64 }
fn ulf_in_uinumber(s: str, v: i64, u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.number(std.bytes.of_str(s), v) == 1i64 }
fn ulf_in_uitext(s: str, v: str, u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.text(std.bytes.of_str(s), std.bytes.of_str(v)) == 1i64 }
fn ulf_in_uiswitch(s: str, on: bool, u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.switch(std.bytes.of_str(s), if on { 1i64 } else { 0i64 }) == 1i64 }
fn ulf_in_uibegin(kind: i64, u: i64, line: i64, mut f: UlfIn) needs { UlfUi } { UlfUi.begin(kind) }
fn ulf_in_uiend(u: i64, line: i64, mut f: UlfIn) needs { UlfUi } { UlfUi.end() }
fn ulf_in_uidone(u: i64, line: i64, mut f: UlfIn) -> bool needs { UlfUi } { UlfUi.done() == 1i64 }
fn ulf_in_uigotnumber(u: i64, line: i64, mut f: UlfIn) -> i64 needs { UlfUi } { UlfUi.gotnumber() }
fn ulf_in_uigotswitch(on: bool, u: i64, line: i64, mut f: UlfIn) -> bool { !on }
fn ulf_in_uigottext(u: i64, line: i64, mut f: UlfIn) -> str needs { UlfUi } {
    let out: Vec<u8> = []
    let n: i64 = UlfUi.gotsize()
    let i: i64 = 0i64
    while i < n { out.push(0u8)
        i = i + 1i64 }
    if n > 0i64 { UlfUi.got(mut out) }
    std.text.from_utf8(out) ?? "?"
}
'''
