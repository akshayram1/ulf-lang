"""Draws the three ulf diagrams as SVG. Run: python3 draw.py"""
from html import escape
INK, SOFT, LINE = "#0D0D12", "#4C5160", "#0D0D12"
PY, JS, C, CS, OK, BAD = "#2340FF", "#FFD400", "#00A88F", "#7A3FF2", "#00A352", "#E8301A"
class Svg:
    def __init__(s, name, w, h, title, desc):
        s.name, s.o = name, [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{escape(desc)}" font-family="Helvetica,Arial,sans-serif">',
          f'<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10z" fill="{INK}"/></marker>'
          f'<marker id="r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10z" fill="{BAD}"/></marker></defs>',
          f'<rect width="{w}" height="{h}" fill="#fff"/>']
        s.text(60, 78, title, 44, INK, 800)
    def text(s, x, y, t, size=24, fill=INK, weight=400, anchor="start", mono=False):
        f = ' font-family="Menlo,Consolas,monospace"' if mono else ""
        s.o.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"{f}>{escape(t)}</text>')
    def box(s, x, y, w, h, title, lines=(), fill="#fff", ink=INK, stroke=INK, file=None):
        s.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{fill}" stroke="{stroke}" stroke-width="3"/>')
        n = 34 + 30 * len(lines) + (28 if file else 0); ty = y + (h - n) / 2 + 28
        s.text(x + w / 2, ty, title, 28, ink, 700, "middle")
        for l in lines: ty += 30; s.text(x + w / 2, ty, l, 21, ink if fill != "#fff" else SOFT, 400, "middle")
        if file: s.text(x + w / 2, ty + 32, file, 19, ink if fill != "#fff" else SOFT, 400, "middle", True)
    def line(s, d, bad=False):
        s.o.append(f'<path d="{d}" fill="none" stroke="{BAD if bad else LINE}" stroke-width="4" marker-end="url(#{"r" if bad else "a"})"/>')
    def save(s): open(s.name + ".svg", "w").write("\n".join(s.o + ["</svg>\n"]))

d = Svg("architecture", 1800, 1120, "How ulf works", "Code in four languages becomes one typed core. The core is proved by Z3 and built by Blood and Clang.")
d.o.append(f'<rect x="60" y="260" width="330" height="430" rx="18" fill="#F1F2F6" stroke="{INK}" stroke-width="3"/>')
d.text(225, 306, "app.ulf", 28, INK, 700, "middle")
for i, (n, col, ink) in enumerate((("Python", PY, "#fff"), ("JavaScript", JS, INK), ("C", C, "#fff"), ("C#", CS, "#fff"))):
    d.o.append(f'<rect x="95" y="{330 + i * 68}" width="260" height="56" rx="10" fill="{col}"/>'); d.text(225, 367 + i * 68, n, 25, ink, 700, "middle")
d.text(225, 636, "+ your rules, as comments", 21, SOFT, 400, "middle"); d.text(225, 666, "requires, ensures", 19, SOFT, 400, "middle", True)
d.line("M390 475H456"); d.box(460, 385, 260, 180, "Read", ("one reader for Python,", "one for the other three"), file="front.py")
d.line("M720 475H786"); d.box(790, 365, 280, 220, "One typed core", ("types, overflow, division,", "conversions: decided here,", "once"), INK, "#fff", file="lower.py")
d.line("M930 365V255H1096"); d.box(1100, 170, 270, 170, "Prove", ("asks the Z3 solver about", "every allowed input"), file="verify.py")
d.line("M930 585V695H1096"); d.box(1100, 610, 270, 170, "Build", ("writes Blood code; Blood", "and Clang compile it"), file="emit.py")
d.box(460, 650, 330, 150, "pip and npm packages", ("run in a real Python or Node,", "trusted, not proved"), file="pkglib.py"); d.line("M790 745H1096")
d.line("M1370 255H1430")
for i, (t, col) in enumerate((("proved", OK), ("broken, with an example", BAD), ("not proved", SOFT))):
    d.o.append(f'<rect x="1434" y="{170 + i * 60}" width="306" height="50" rx="10" fill="{col}"/>'); d.text(1587, 203 + i * 60, t, 23, "#fff", 700, "middle")
d.line("M1235 340V606", True); d.text(1256, 462, "a broken rule", 23, BAD, 700); d.text(1256, 492, "stops the build", 23, BAD, 700)
d.line("M1370 695H1430"); d.box(1434, 560, 306, 86, "Native program", ("for macOS and Linux",)); d.box(1434, 656, 306, 86, "Library", ("for Python, Node, C#, C",)); d.box(1434, 752, 306, 86, "Web page", ("WebAssembly",))
d.text(930, 230, "same core", 21, SOFT, 400, "middle"); d.text(1012, 680, "same core", 21, SOFT, 400, "middle")
d.o.append(f'<path d="M60 880H1740" stroke="#C9CCD6" stroke-width="2"/>')
for i, (f, t) in enumerate((("cache.py", "skips unchanged work"), ("receipt.py", "what was proved, for which files"), ("same.py", "do two functions always agree?"), ("rules.py", "was a rule removed or weakened?"),
                            ("testing.py", "tries random inputs"), ("model.py", "tries every order of steps"), ("touch.py", "what may a function reach?"), ("iolib.py, netlib.py", "files, JSON, web requests"))):
    x, y = 60 + i % 4 * 425, 932 + i // 4 * 100; d.text(x, y, f, 23, INK, 700, mono=True); d.text(x, y + 34, t, 21, SOFT)
d.save()

d = Svg("ai-loop", 1500, 640, "The AI proof loop", "AI writes code, ulf checks it, a failing input goes back to the AI until the rules are proved, then a person reads the rules.")
d.box(60, 230, 270, 160, "You", ("say what you want", "and agree the rules")); d.line("M330 310H406")
d.box(410, 230, 270, 160, "AI", ("writes the code", "and fixes it"), PY, "#fff"); d.line("M680 310H756")
d.box(760, 230, 290, 160, "ulf check --json", ("tests the rules against", "every allowed input"), INK, "#fff"); d.line("M1050 310H1126")
d.box(1130, 230, 310, 160, "Proved", ("you read the rules,", "then build"), OK, "#fff", OK)
d.line("M905 390V500H545V394", True); d.text(725, 538, "broken: a = -1, b = 0 gives result = -1", 23, BAD, 700, "middle")
d.text(905, 190, "--since old.ulf: fails if the AI", 21, SOFT, 400, "middle"); d.text(905, 218, "removed or weakened a rule", 21, SOFT, 400, "middle")
d.save()

d = Svg("in-your-app", 1500, 700, "ulf inside your own app", "A normal app keeps its framework and packages and calls one ulf library for the important logic.")
d.o.append(f'<rect x="60" y="150" width="800" height="470" rx="18" fill="#F1F2F6" stroke="{INK}" stroke-width="3"/>'); d.text(460, 200, "Your app: Python, Node or C#", 28, INK, 700, "middle")
for i, (t, l) in enumerate((("Screens", "your framework"), ("Database", "your packages"), ("Network", "your packages"))): d.box(95 + i * 250, 235, 230, 120, t, (l,))
d.box(95, 440, 730, 130, "discount(500, 110)", ("a normal function call",))
d.line("M825 485H1016"); d.text(920, 468, "call", 21, SOFT, 400, "middle"); d.line("M1020 535H829", True); d.text(925, 574, "Refused", 23, BAD, 700, "middle")
d.box(1020, 330, 420, 290, "price_lib", ("made by ulf build --lib", "", "rules are checked before the build,", "and requires is checked again", "on every call"), INK, "#fff")
d.text(1230, 296, "percent must be 100 or less", 22, SOFT, 400, "middle")
d.save()
