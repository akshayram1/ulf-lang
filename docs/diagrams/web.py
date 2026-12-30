"""Draws architecture.png, the diagram of how ulf works, in white, blue and black. Needs Google Chrome. Run: python3 web.py"""
import os, subprocess, tempfile
langs = [("Python", "def"), ("JavaScript", "function"), ("C", "int"), ("C#", "static"), ("Java", "record")]
logo = ('<svg viewBox="0 0 176 56" width="188" fill="#1f6bff"><path d="M12 3h19v6H12zM4 14h27v6H4zM0 25h31v6H0zM13 36h18v6H13z"/>'
        '<path d="M35 3h14v37h15V3h14v43h-6v6H41v-6h-6zM85 3h14v37h26v12H85zM131 3h42v12h-28v8h23v12h-23v17h-14z"/></svg>')

def box(x, y, w, h, title, lines, cls=""):
    body = "".join(f"<p>{l}</p>" for l in lines)
    return f'<div class="box {cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px"><h2>{title}</h2>{body}</div>'

def line(d, cls=""):
    return f'<path class="{cls}" d="{d}" marker-end="url(#{cls or "a"})"/>'

lang_rows = "".join(f'<div class="lang"><b>{n}</b><i>{k}</i></div>' for n, k in langs)
head = lambda i, c: f'<marker id="{i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
wires = (f'<svg class="wires" width="1440" height="820"><defs>{head("a", "#1f6bff")}{head("bad", "#000")}</defs>'
         + line("M320 440H350") + line("M590 440H620") + line("M760 325V270H900") + line("M760 555V640H900") + line("M640 705H900")
         + line("M1200 270H1230") + line("M1200 640H1230") + line("M1050 355V547", "bad") + "</svg>")

page = f'''<!doctype html><meta charset="utf-8"><title>How ulf works</title><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1440px;height:820px;background:#fff;color:#000;font:19px/1.55 "SF Mono",Menlo,Consolas,monospace;position:relative;overflow:hidden}}
div,svg.wires{{position:absolute}}
.logo{{left:40px;top:44px}}
h1{{position:absolute;left:260px;top:40px;font-size:34px;line-height:1.35}}
h1 mark{{background:#1f6bff;color:#fff;padding:0 8px}}
h1 span{{display:block;font-size:19px;font-weight:400;margin-top:8px}}
.wires path{{fill:none;stroke:#1f6bff;stroke-width:4}} .wires path.bad{{stroke:#000;stroke-dasharray:9 7}} .wires marker path{{stroke:none;stroke-dasharray:none}}
.wires #a path{{fill:#1f6bff}} .wires #bad path{{fill:#000}}
.box{{background:#fff;border:3px solid #000;border-radius:10px;padding:16px 18px;display:flex;flex-direction:column;justify-content:center}}
h2{{font-size:22px;margin-bottom:10px}}
p{{font-size:17px}}
.small{{padding:4px 14px;border-color:#1f6bff}} .small h2{{margin:0;font-size:19px}} .small p{{font-size:15px}}
.core{{background:#1f6bff;border-color:#1f6bff;color:#fff}} .core p{{font-weight:600}}
.lang{{position:static;display:flex;justify-content:space-between;border-bottom:2px solid #dbe6ff;padding:8px 0}}
.lang b{{color:#1f6bff;font-size:22px}} .lang i{{font-style:normal;font-size:16px}}
.src{{justify-content:flex-start}} .src .file{{position:static;font-weight:700;font-size:20px;padding-bottom:10px;border-bottom:3px solid #000}}
.src .rule{{position:static;margin-top:20px;font-size:16px;border-left:4px solid #1f6bff;padding-left:12px}} .rule b{{color:#1f6bff;display:block}}
.tag{{left:1230px;width:180px;height:44px;line-height:38px;text-align:center;font-size:17px;font-weight:700;border:3px solid #000;border-radius:8px}}
.bad-note{{left:1068px;font-size:17px;font-weight:700}}
.note{{font-size:16px;left:770px}}
</style>
<div class="logo">{logo}</div>
<h1><mark>How it works.</mark> Five languages. One binary.<span>Write functions, set rules as comments, prove them, build one native program.</span></h1>
{wires}
<div class="box src" style="left:40px;top:225px;width:280px;height:450px"><div class="file">app.ulf</div>{lang_rows}<div class="rule">your rules, as comments<b># requires: a &gt;= 0<br># ensures: result &gt;= a</b></div></div>
{box(350, 345, 240, 190, "Read", ["each language", "keeps its own", "number and text", "rules"])}
{box(620, 325, 280, 230, "One typed core", ["types, overflow,", "division,", "conversions:", "decided once"], "core")}
{box(900, 185, 300, 170, "Prove", ["asks the Z3 solver", "about every", "allowed input"])}
{box(900, 550, 300, 180, "Build", ["writes Blood code;", "Blood and Clang", "compile it"])}
{box(350, 650, 290, 120, "pip and npm", ["real Python or Node,", "trusted, not proved"])}
<div class="tag" style="top:198px;background:#1f6bff;border-color:#1f6bff;color:#fff">proved</div>
<div class="tag" style="top:248px;background:#000;color:#fff">broken</div>
<div class="tag" style="top:298px">not proved</div>
{box(1230, 530, 180, 70, "Native app", ["macOS, Linux"], "small")}
{box(1230, 608, 180, 70, "Library", ["Python Node C# C"], "small")}
{box(1230, 686, 180, 70, "Web page", ["WebAssembly"], "small")}
<div class="bad-note" style="top:420px">a broken rule<br>stops the build</div>
<div class="note" style="top:238px">same core</div><div class="note" style="top:606px">same core</div>
'''
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "a.html")
    with open(p, "w") as f:
        f.write(page)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "architecture.png")
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "--headless", "--disable-gpu", "--user-data-dir=" + os.path.join(d, "chrome"),
                    "--force-device-scale-factor=2", "--window-size=1440,820", "--screenshot=" + out, "file://" + p], check=True, capture_output=True, timeout=60)
