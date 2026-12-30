"""Draws docs/diagrams/speed.png from bench/results.txt (the output of bench.py). Needs Google Chrome. Run: python3 bench/chart.py"""
import os, re, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
TITLES = {"fib": ("FIBONACCI", "fib(39)"), "sieve": ("PRIME SIEVE", "count the primes"), "mandel": ("MANDELBROT", "floating-point loop")}
PAIRS = ((".ulf Python", "ulf (Python)", "Python", "CPython 3.14"), (".ulf C#", "ulf (C#)", "C# (.NET)", "C# · .NET 11"),
         (".ulf JS", "ulf (JavaScript)", "Node JS", "JS · Node.js 26"), (".ulf C", "ulf (C)", "C (clang -O3)", "C · Clang -O3"))

REST = (("Rust -O", "Rust · release"), ("Rust checked", "Rust · checked"), ("Go", "Go"))  # not languages of ulf: next to ulf from Python

results, name = {}, None
with open(os.path.join(HERE, "results.txt")) as f:
    for line in f:
        head = re.match(r"(\w+)\s+\(answer (\d+)", line)
        row = re.match(r"\s+(.+?)\s+(\d+) ms", line)
        if head:
            name = head[1]
            results[name] = (head[2], {})
        elif row:
            results[name][1][row[1]] = int(row[2])


def bar(label, ms, most, mine):
    cls = "mine" if mine else "other"
    return (f'<div class="row {cls}"><span class="who">{label}</span><span class="track"><i style="width:{ms / most * 100:.1f}%"></i></span>'
            f'<span class="ms">{ms} ms</span></div>')


body = ""
for key, (answer, ms) in results.items():
    title, what = TITLES[key]
    body += f'<section><h2>{title}</h2><p class="what">{what} → {answer}</p>'
    for a, mine, b, other in PAIRS:
        x, y = ms[a], ms[b]
        ratio = y / x
        text = f"{ratio:.0f}x" if ratio >= 10 else f"{ratio:.2f}x"
        body += (f'<div class="pair"><div>{bar(mine, x, max(x, y), True)}{bar(other, y, max(x, y), False)}</div>'
                 f'<div class="ratio">{text}<small>{"faster" if ratio >= 1 else "slower"}</small></div></div>')
    x = ms[".ulf Python"]
    most = max(x, *(ms[b] for b, _ in REST))
    body += f'<div class="pair"><div>{bar("ulf (Python)", x, most, True)}</div><div class="ratio"></div></div>'.replace('class="pair"', 'class="pair first"')
    for b, other in REST:
        ratio = ms[b] / x
        word = "faster" if ratio > 1 else "slower" if ratio < 1 else "same"
        body += f'<div class="pair tight"><div>{bar(other, ms[b], most, False)}</div><div class="ratio">{ratio:.2f}x <small>{word}</small></div></div>'
    body += "</section>"

page = f"""<!doctype html><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:940px;background:#000;color:#d7dbe3;font:14px "SF Mono",Menlo,monospace;padding:4px 20px}}
section{{padding:20px 0 6px}} section+section{{border-top:1px solid #23252b}}
h2{{display:inline-block;color:#fff;font-size:15px;border-bottom:2px solid #3982ff;padding-bottom:8px;margin-bottom:14px}}
.what{{color:#9098a7;margin-bottom:12px}}
.pair{{display:flex;align-items:center;margin-bottom:14px}} .pair>div:first-child{{flex:1}}
.row{{display:flex;align-items:center;height:28px}}
.who{{width:190px}} .mine .who,.mine .ms{{color:#5b9bff}}
.track{{width:450px;height:13px;background:repeating-linear-gradient(115deg,#1b1d22 0 3px,#0b0c0f 3px 6px)}}
i{{display:block;height:13px}}
.mine i{{background:radial-gradient(#8fbaff 1px,#3982ff 1.2px) 0 0/4px 4px}}
.other i{{background:repeating-linear-gradient(115deg,#747b88 0 3px,#3b4049 3px 6px)}}
.ms{{width:110px;text-align:right}}
.ratio{{width:150px;text-align:right;color:#5b9bff;font-weight:700;font-size:16px}}
.pair.first{{margin-bottom:0}} .pair.tight{{margin-bottom:0}} .tight .ratio{{font-size:14px}} .tight small{{display:inline}}
small{{display:block;color:#7d8492;font-weight:400;font-size:12px}}
footer{{border-top:1px solid #23252b;color:#7d8492;font-size:12px;padding:12px 0}}
</style>{body}<footer>Lower is better. Whole program, best of 7 runs (CPython: 1 run), Apple Silicon Mac. ulf and checked Rust stop on overflow; C and release Rust do not.</footer>"""

with tempfile.TemporaryDirectory() as d:
    p = os.path.join(d, "a.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write(page)
    out = os.path.join(HERE, "..", "docs", "diagrams", "speed.png")
    subprocess.run(["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "--headless", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=" + os.path.join(d, "chrome"),
                    "--force-device-scale-factor=2", "--window-size=940,1520", "--screenshot=" + os.path.abspath(out), "file://" + p],
                   check=True, capture_output=True, timeout=60)
