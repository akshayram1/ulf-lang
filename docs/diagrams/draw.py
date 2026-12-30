"""Draws two of the ulf diagrams as SVG (the third, how ulf works, is drawn by web.py). Run: python3 draw.py"""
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
