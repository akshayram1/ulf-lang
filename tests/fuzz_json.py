"""Random types and random JSON, correct and broken: ulf must read and write it like real Python, Node and .NET, or stop.
python3 tests/fuzz_json.py [seed] [types]"""
import collections, json, os, random, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
NAMES = ["id", "name", "x", "value", "a", "b", "items", "text", "Zed", "kind"]
TEXTS = ["", "a", "Zoë €", "😀 ok", "q\"\\/", "line\nnext\t", "\u0000\u0001\u001f\u007f\u0080", "<a href='x'>&+`", "\u2028\ufeff", "null", "12", "\r\b\f"]
SCALARS = {"python": ["int", "float", "bool", "str"], "js": ["int", "number", "bool", "string"], "csharp": ["int", "long", "ulong", "byte", "short", "double", "bool", "string", "char"]}
RANGE = {"int": 2 ** 31 - 1, "long": 2 ** 63 - 1, "ulong": 2 ** 64 - 1, "byte": 255, "short": 2 ** 15 - 1}


class Make:
    def __init__(self, r, lang):
        self.r, self.lang, self.types = r, lang, []

    def type(self, depth):
        """("opt", T) is a T that can be null; ("gone", T) is a JavaScript field that can be missing."""
        r = self.r
        if r.random() < 0.15:
            return ("opt", self.solid(depth))
        return self.solid(depth)

    def solid(self, depth):
        r = self.r
        k = r.random()
        if depth and k < 0.25:
            return ("list", self.type(depth - 1))
        if depth and k < 0.4 and self.lang != "js":
            return ("dict", r.choice(["string", "int", "long"]) if self.lang == "csharp" else "str", self.type(depth - 1))
        if depth and k < 0.7:
            return self.struct(depth - 1)
        return r.choice(SCALARS[self.lang])

    def struct(self, depth):
        t = ("rec", f"T{len(self.types)}", [])
        self.types.append(t)
        for n in self.r.sample(NAMES, self.r.randint(1, 4)):
            t[2].append((n, ("gone", self.solid(depth)) if self.lang == "js" and self.r.random() < 0.15 else self.type(depth)))
        return t

    def name(self, t):
        if isinstance(t, str):
            return t
        if t[0] == "rec":
            return t[1]
        if t[0] in ("opt", "gone"):
            el = self.name(t[1])
            return el if t[0] == "gone" else {"python": f"Optional[{el}]", "js": f"{el} | null", "csharp": f"{el}?"}[self.lang]
        if t[0] == "list":
            el = self.name(t[1])
            el = f"({el})" if " | " in el else el
            return {"python": f"list[{el}]", "js": f"{el}[]", "csharp": f"List<{el}>"}[self.lang]
        return f"dict[str, {self.name(t[2])}]" if self.lang == "python" else f"Dictionary<{t[1]}, {self.name(t[2])}>"

    # ---- JSON texts

    def space(self): return self.r.choice(["", "", "", " ", "\n", "\t ", "\r\n"])

    def string(self, s):
        out = ""
        for ch in s:
            k = self.r.random()
            if ch in "\"\\" or ch < " " or k < 0.15:
                short = {"\n": "\\n", "\t": "\\t", '"': '\\"', "\\": "\\\\", "/": "\\/", "\r": "\\r", "\b": "\\b", "\f": "\\f"}
                if ch in short and k < 0.7:
                    out += short[ch]
                else:
                    u = ch.encode("utf-16-be")
                    out += "".join("\\u" + (u[i:i + 2].hex().upper() if k < 0.07 else u[i:i + 2].hex()) for i in range(0, len(u), 2))
            else:
                out += ch
        return f'"{out}"'

    def number(self, whole):
        r = self.r
        if whole:
            return str(r.choice([0, 1, -1, 7, 42, 255, 256, -129, 65536, 2 ** 31 - 1, 2 ** 31, -2 ** 31, 2 ** 53, r.randint(-10 ** 6, 10 ** 6), r.randint(-2 ** 63, 2 ** 63 - 1)]))
        return r.choice([repr(r.uniform(-100, 100)), repr(r.random() * 10 ** r.randint(-300, 300)), "0.1", "-0.0", "1e5", "1E+20", "123456789012345678.5", "5e-324", "1.7976931348623157e308",
                         "2.50", "1e21", "1e16", "1e15", "0.00001", "0.0001", "1.0", "3.0e0", f"{r.randint(0, 10 ** 17)}.{r.randint(0, 10 ** 17)}", "9007199254740993.0"])

    def value(self, t):
        r, sp = self.r, self.space
        if r.random() < 0.012:
            return r.choice(["null", "1", '"s"', "[]", "{}", "true", "1.5", "NaN", "-Infinity", "1e999", "-0", "01", "1.", ".5", "+1", "tru", "'a'", '"\\ud800"', '"\\x"', '"a\nb"', "", "-", "1e", "[1,]", "{\"a\":1,}", "/**/1"])
        if isinstance(t, str):
            if t in ("bool",):
                return r.choice(["true", "false"])
            if t in ("str", "string"):
                return self.string(r.choice(TEXTS))
            if t == "char":
                return self.string(r.choice("aé<\"\n"))
            if t in ("float", "number", "double"):
                return self.number(self.lang != "python" and r.random() < 0.3)
            if self.lang == "js" and r.random() < 0.2:
                return r.choice(["1.0", "2e3", "-5.00", "1.5", "-0", "-0.0", "-1e-400"])
            if r.random() < 0.03:
                return "-0"
            top = RANGE[t]
            return str(r.choice([0, 1, top, r.randint(0, top), r.randint(0, min(top, 1000))])) if r.random() < 0.8 or t == "ulong" else self.number(True)
        if t[0] == "opt":
            return "null" if r.random() < 0.3 else self.value(t[1])
        if t[0] == "gone":
            return self.value(t[1])
        if t[0] == "list":
            return "[" + sp() + ("," + sp()).join(self.value(t[1]) + sp() for _ in range(r.choice([0, 1, 2, 3]))) + "]"
        if t[0] == "dict":
            keys = [str(r.randint(-5, 300)) if t[1] in ("int", "long") else r.choice(TEXTS + ["10", "2", "01"]) for _ in range(r.choice([0, 1, 2, 4]))]
            if r.random() < 0.02:
                keys += ["01", "x"]
            return "{" + sp() + ("," + sp()).join(self.string(k) + sp() + ":" + sp() + self.value(t[2]) for k in keys) + "}"
        fields = [(n, self.value(ft)) for n, ft in t[2] if ft[0] != "gone" or r.random() < 0.6]
        k = r.random()
        if k < 0.04 and fields:
            fields.pop(r.randrange(len(fields)))
        elif k < 0.10:
            fields.insert(r.randint(0, len(fields)), (r.choice(["extra", "ID", "é"]), r.choice(['[1, {"a": [null, "\\u00e9"]}]', "null", "-1.5e3", '{"a": 1, "a": 2}', "[tru]"])))
        elif k < 0.13:
            r.shuffle(fields)
        elif k < 0.16:
            n, ft = r.choice(t[2])
            fields.append((n, self.value(ft)))
        return "{" + sp() + ("," + sp()).join(self.string(n) + sp() + ":" + sp() + v for n, v in fields) + sp() + "}"

    def text(self, t):
        s = self.space() + self.value(t) + self.space()
        k = self.r.random()
        if k < 0.05 and s:  # break it anywhere
            i = self.r.randrange(len(s))
            s = s[:i] + self.r.choice(["", ",", "}", "]", '"', "\\", " ", "0", "\ufeff"]) + s[i + 1:]
        return s.encode("utf-8", "replace")

    # ---- the program: show every part, then write the whole value again

    def show(self, t, v, ind, n=0):
        lang, pad = self.lang, "    " * ind
        out = {"python": f"{pad}print({v})\n", "js": f"{pad}console.log({v})\n", "csharp": f"{pad}Console.WriteLine({v});\n"}[lang]
        if t[0] in ("opt", "gone"):  # a list or a struct that can be empty shows itself in the JSON at the end
            return out if isinstance(t[1], str) else ""
        if isinstance(t, str):
            return out
        if t[0] == "rec":
            return "".join(self.show(ft, f'{v}["{f}"]' if lang == "python" else f"{v}.{f}", ind, n) for f, ft in t[2])
        self.loops = getattr(self, "loops", 0) + 1
        k = f"k{self.loops}"
        if t[0] == "list":
            head = {"python": f"{pad}for {k} in range(len({v})):\n", "js": f"{pad}for (let {k} = 0; {k} < {v}.length; {k}++) {{\n", "csharp": f"{pad}for (int {k} = 0; {k} < {v}.Count; {k}++) {{\n"}[lang]
            body = self.show(t[1], f"{v}[{k}]", ind + 1, n + 1)
            return head + (body or (f"{pad}    pass\n" if lang == "python" else "")) + ("" if lang == "python" else pad + "}\n")
        if lang == "python":
            return f"{pad}for {k} in {v}:\n{pad}    print({k})\n" + self.show(t[2], f"{v}[{k}]", ind + 1, n + 1)
        return f"{pad}foreach (var p{n} in {v}) {{\n{pad}    Console.WriteLine(p{n}.Key);\n" + self.show(t[2], f"p{n}.Value", ind + 1, n + 1) + pad + "}\n"

    def program(self):
        lang = self.lang
        t = self.type(3)
        top_map = lang == "js" and self.r.random() < 0.3
        name = f"Map<string, {self.name(t)}>" if top_map else self.name(t)
        shown = "" if top_map else self.show(t, "v", 0)
        if lang == "python":
            types = "".join(f"class {n}(TypedDict):\n" + "".join(f"    {f}: {self.name(ft)}\n" for f, ft in fs) + "\n" for _, n, fs in reversed(self.types))
            return t, "use python\nimport json\nimport sys\nfrom typing import Optional, TypedDict\n\n" + types + f"v: {name} = json.loads(sys.stdin.read())\n" + shown + \
                "print(json.dumps(v))\nprint(json.dumps(v, ensure_ascii=False))\nprint(json.dumps(v, indent=1))\nprint(json.dumps({'k': v, 'l': [v, None]}))\n".replace("'", '"')
        if lang == "js":
            types = "".join(f"interface {n} {{ " + "; ".join(f"{f}{'?' if ft[0] == 'gone' else ''}: {self.name(ft)}" for f, ft in fs) + " }\n" for _, n, fs in self.types)
            read = f'const v = new Map<string, {self.name(t)}>(Object.entries(JSON.parse(readFileSync(0, "utf8"))))\n' if top_map else f'const v: {name} = JSON.parse(readFileSync(0, "utf8"))\n'
            v = "Object.fromEntries(v)" if top_map else "v"
            return ("dict", "string", t) if top_map else t, 'use js\nimport { readFileSync } from "fs"\n' + types + read + shown + f"console.log(JSON.stringify({v}))\nconsole.log(JSON.stringify({v}, null, 3))\nconsole.log(JSON.stringify({{ k: {v}, l: [{v}, null] }}))\n"
        types = "".join((f"record {n}(" + ", ".join(f"{self.name(ft)} {f}" for f, ft in fs) + ");\n") if self.r.random() < 0.4 else
                        f"class {n} {{\n" + "".join(f"    public {self.name(ft)} {f} {{ get; set; }}" + (" = new();" if ft[0] in ("list", "dict") and self.r.random() < 0.5 else "") + "\n" for f, ft in fs) + "}\n"
                        for _, n, fs in self.types)
        return t, "use csharp\nusing System;\nusing System.Collections.Generic;\nusing System.Text.Json;\n\n" + f"var v = JsonSerializer.Deserialize<{name}>(Console.In.ReadToEnd()){'' if t[0] == 'opt' else '!'};\n" + shown + \
            "Console.WriteLine(JsonSerializer.Serialize(v));\nConsole.WriteLine(JsonSerializer.Serialize(v, new JsonSerializerOptions { WriteIndented = true }));\n" + \
            "Console.WriteLine(JsonSerializer.Serialize(new { k = v, n = 1 }));\n" + types


def job(a):
    seed, lang, texts = a
    m = Make(random.Random(f"{seed}{lang}"), lang)
    t, src = m.program()
    count, bad = collections.Counter(), []
    with tempfile.TemporaryDirectory() as d:
        p, exe = os.path.join(d, "a.ulf"), os.path.join(d, "a.exe")
        with open(p, "w", encoding="utf-8") as f:
            f.write(src)
        r = subprocess.run([sys.executable, ULF, "build", p, "-o", exe, "--no-verify"], capture_output=True, text=True)
        if r.returncode:
            return collections.Counter({"refused": 1}), [("NOT BUILT", seed, lang, src, r.stdout + r.stderr, "")]
        code = src.split("\n", 1)[1]
        real = os.path.join(d, {"python": "a.py", "js": "a.ts", "csharp": "a.cs"}[lang])
        with open(real, "w", encoding="utf-8") as f:
            f.write(("#:property PublishAot=false\n#pragma warning disable\n" if lang == "csharp" else "") + code)
        cmd = [sys.executable, "-I", real] if lang == "python" else ["node", "--no-warnings", real]
        if lang == "csharp":
            q = subprocess.run(["dotnet", "build", real, "-o", os.path.join(d, "out")], capture_output=True, text=True, env=dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1"))
            if q.returncode:
                return collections.Counter({"real did not build": 1}), [("REAL NOT BUILT", seed, lang, src, q.stdout[-600:], "")]
            cmd = ["dotnet", os.path.join(d, "out", "a.dll")]
        for _ in range(texts):
            given = m.text(t)
            u = subprocess.run([exe], input=given, capture_output=True, timeout=20)
            w = subprocess.run(cmd, input=given, capture_output=True, timeout=60)
            why = u.stderr.decode("utf-8", "replace").split("\n")[0].split(": ", 1)[-1]
            if u.returncode == 0 and w.returncode == 0:
                ok, label = u.stdout == w.stdout, "same"
            elif u.returncode == 0:
                ok, label = False, "ulf went on, the real one stopped"
            else:
                ok = w.stdout.startswith(u.stdout) and "stopped on line" in u.stderr.decode("utf-8", "replace")
                label = "both stopped" if w.returncode else "only ulf stopped: " + lang + ": " + " ".join(x for x in why.split(" (at")[0].replace("this JSON does not fit: ", "").split()[-6:])
            count[label] += 1
            if not ok:
                bad.append(("WRONG " + label, seed, lang, src, given.decode("utf-8", "replace"), f"ulf {u.returncode}: {u.stdout.decode('utf-8', 'replace')[-700:]}\n{why}\nreal {w.returncode}: {w.stdout.decode('utf-8', 'replace')[-700:]}{w.stderr.decode('utf-8', 'replace')[-300:]}"))
    return count, bad


if __name__ == "__main__":
    first, n = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    langs = [x for x, tool in (("python", None), ("js", "node"), ("csharp", "dotnet")) if not tool or shutil.which(tool)]
    total, wrong = collections.Counter(), []
    with ThreadPoolExecutor(6) as ex:
        for count, bad in ex.map(job, [(first + i, lang, 40) for i in range(n) for lang in langs]):
            total += count
            wrong += bad
    for kind, seed, lang, src, given, text in wrong[:6]:
        print(f"{kind}: seed {seed} {lang}\n{src}\n--- input\n{given}\n--- result\n{text}\n")
    print(f"{len(wrong)} problem(s)")
    for k, v in total.most_common():
        print(f"{v:6} {k}")
    sys.exit(bool(wrong))
