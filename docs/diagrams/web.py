"""Draws architecture.png, the diagram of how ulf works, in the look of the website. Needs Google Chrome. Run: python3 web.py"""
import os, subprocess, tempfile
langs = [("Python", "def"), ("JavaScript", "function"), ("C", "int"), ("C#", "static")]
logo = ('<svg viewBox="0 0 176 56" width="188" fill="#3982ff"><path d="M12 3h19v6H12zM4 14h27v6H4zM0 25h31v6H0zM13 36h18v6H13z"/>'
        '<path d="M35 3h14v37h15V3h14v43h-6v6H41v-6h-6zM85 3h14v37h26v12H85zM131 3h42v12h-28v8h23v12h-23v17h-14z"/></svg>')

def box(x, y, w, h, title, lines, cls=""):
    body = "".join(f"<p>{l}</p>" for l in lines)
    return f'<div class="box {cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px"><h2>{title}</h2>{body}</div>'

def line(d, cls=""):
    return f'<path class="{cls}" d="{d}" marker-end="url(#{cls or "a"})"/>'

lang_rows = "".join(f'<div class="lang"><b>{n}</b><i>{k}</i></div>' for n, k in langs)
head = lambda i, c: f'<marker id="{i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="{c}"/></marker>'
wires = (f'<svg class="wires" width="1600" height="820"><defs>{head("a", "#3982ff")}{head("bad", "#ff5a47")}</defs>'
         + line("M340 440H390") + line("M650 440H700") + line("M840 325V275H1000") + line("M840 555V645H1000") + line("M680 700H1000")
         + line("M1290 275H1340") + line("M1290 645H1340") + line("M1145 360V556", "bad") + "</svg>")

page = f'''<!doctype html><meta charset="utf-8"><title>How ulf works</title><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1600px;height:820px;background:#000;color:#f4f5fa;font:16px/1.6 "SF Mono",Menlo,Consolas,monospace;position:relative;overflow:hidden}}
body:before{{content:"";position:absolute;inset:0;background:radial-gradient(ellipse 55% 40% at 50% 55%,#0a368e55,transparent 70%),radial-gradient(#162540 1px,transparent 1px) 0 0/11px 11px}}
div,svg.wires{{position:absolute}}
.logo{{left:60px;top:52px}}
h1{{position:absolute;left:290px;top:52px;font-size:30px;line-height:1.35}}
h1 mark{{background:#559aff;color:#000;padding:0 8px}}
h1 span{{display:block;color:#9098a7;font-size:17px;font-weight:400;margin-top:8px}}
.wires path{{fill:none;stroke:#3982ff;stroke-width:3}} .wires path.bad{{stroke:#ff5a47;stroke-dasharray:8 6}} .wires marker path{{stroke:none;stroke-dasharray:none}}
.wires #a path{{fill:#3982ff}} .wires #bad path{{fill:#ff5a47}}
.box{{background:#0b0d11;border:1px solid #23262c;border-top:3px solid #3982ff;padding:18px 20px;display:flex;flex-direction:column;justify-content:center}}
h2{{font-size:17px;text-transform:uppercase;letter-spacing:.04em;margin-bottom:10px}}
p{{color:#bdc3cf;font-size:14px}}
.small{{padding:6px 14px}} .small h2{{margin:0;font-size:15px}} .small p{{font-size:12px}}
.core{{background:#3982ff;border-color:#b9d5ff}} .core h2,.core p{{color:#000}} .core p{{font-weight:600}}
.lang{{position:static;display:flex;justify-content:space-between;border-bottom:1px solid #23262c;padding:11px 0}}
.lang b{{color:#559aff;font-weight:700}} .lang i{{color:#9098a7;font-style:normal;font-size:13px}}
.src{{justify-content:flex-start}} .src .file{{position:static;color:#dce1eb;font-size:14px;padding-bottom:10px;border-bottom:1px solid #23262c}}
.src .rule{{position:static;margin-top:20px;font-size:13px;color:#939aaa;border-left:2px solid #3982ff;padding-left:12px}} .rule b{{color:#b9d5ff;font-weight:400;display:block}}
.tag{{left:1340px;width:200px;padding:9px 0;text-align:center;font-size:14px;font-weight:700;text-transform:uppercase;border:1px solid}}
.bad-note{{left:1162px;color:#ff5a47;font-size:15px;font-weight:700}}
.note{{color:#9098a7;font-size:13px}}
</style>
<div class="logo">{logo}</div>
<h1><mark>How it works.</mark> Four languages. One binary.<span>Write functions, set rules as comments, prove them, build one native program.</span></h1>
{wires}
<div class="box src" style="left:60px;top:250px;width:280px;height:380px"><div class="file">&#9670; app.ulf</div>{lang_rows}<div class="rule">your rules, as comments<b># requires: a &gt;= 0<br># ensures: result &gt;= a</b></div></div>
{box(390, 340, 260, 200, "Read", ["each language keeps", "its own rules for", "numbers and text"])}
{box(700, 325, 280, 230, "One typed core", ["types, overflow, division,", "conversions:", "decided here, once"], "core")}
{box(1000, 190, 290, 170, "Prove", ["asks the Z3 solver about", "every allowed input"])}
{box(1000, 560, 290, 170, "Build", ["writes Blood code; Blood", "and Clang compile it"])}
{box(390, 635, 290, 130, "pip and npm", ["real Python or Node,", "trusted, not proved"])}
<div class="tag" style="top:210px;color:#4be38f">proved</div>
<div class="tag" style="top:254px;color:#000;background:#ff5a47;border-color:#ff5a47">broken + example</div>
<div class="tag" style="top:298px;color:#9098a7">not proved</div>
{box(1340, 540, 200, 76, "Native app", ["macOS, Linux"], "small")}
{box(1340, 624, 200, 76, "Library", ["Python Node C# C"], "small")}
{box(1340, 708, 200, 76, "Web page", ["WebAssembly"], "small")}
<div class="bad-note" style="top:445px">a broken rule<br>stops the build</div>
<div class="note" style="left:845px;top:245px">same core</div><div class="note" style="left:845px;top:615px">same core</div>
'''
with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "a.html")
    with open(p, "w") as f:
        f.write(page)
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "architecture.png")
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "--headless", "--disable-gpu", "--user-data-dir=" + os.path.join(d, "chrome"),
                    "--force-device-scale-factor=2", "--window-size=1600,820", "--screenshot=" + out, "file://" + p], check=True, capture_output=True, timeout=60)
