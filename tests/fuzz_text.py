#!/usr/bin/env python3
"""Random text code, run by ulf and by the real language on nasty inputs:  tests/fuzz_text.py [seed] [programs]

For every expression and input there are three possible results:
  same      both give the same answer
  stopped   ulf stopped the program. That is allowed (and counted, with its reason), but never with a wrong answer.
  WRONG     ulf gave an answer that the real language does not give

The verifier is tested too. For every expression it gets two functions, and it must never prove
  that nothing can stop the program, when it did stop,
  or a rule that is false for a result that was really seen.
"""
import collections
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "../bin/ulf")
POOL = ["", " ", "a", "abc", "a,b,,c", "héllo", "日本語", "😀", "a😀b", "😀😀", " \t x \u00a0", "\u2003y\u3000", "x\x85", "\x1cz\x1f", "\ufeffq", "12", " -7 ", "+5", "1_000", "1__0", "_1", "0x1f",
        "12abc", "9223372036854775807", "9223372036854775808", "-9223372036854775808", "1.5", ".5", "5.", "1e3", "1E-2", "1e", "e5", "-", "+", "--1", "inf", "-Infinity", "NaN", "nan", "1.5.2", "0.1",
        "1,000", "$&", "$$", "a$1", "aaaa", "abab", "ABC xyz", "Zz", "\uffff", "\ue000", "ß", "İ", "ǆ", "e\u0301", "00012", "-0", "٣", "1 2", "a  b", "123456789012345678901234567890", "0.1e-400", "1e400", "\x00", "a\x00b", "{}", "\\n", "'\""]
CONST = ["", "a", "b", ",", " ", "ab", "é", "😀", "$", "x1", "日", "0", "-"]


class Gen:
    def __init__(self, r, lang):
        self.r, self.lang, self.kinds = r, lang, {}

    def quote(self, s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def i(self, d):
        r, n = self.r, str(self.r.choice([-9, -3, -2, -1, 0, 0, 1, 1, 2, 3, 5, 40]))
        if d <= 0 or r.random() < 0.3:
            return n
        a, b = self.s(d - 1), self.s(d - 1)
        return r.choice({
            "python": [f"len({a})", f"{a}.find({b})", f"{a}.count({b})", f"int({a})", f"ord({a})", f"len({a}.split())", f"len({a}.split({b}))", f"(len({a}) - {n.strip('-')})"],
            "js": [f"{a}.length", f"{a}.indexOf({b})", f"parseInt({a})", f"{a}.charCodeAt({self.i(d - 1)})", f"{a}.split({b}).length", f"({a}.length - 1)"],
            "csharp": [f"{a}.Length", f"{a}.IndexOf({b}, StringComparison.Ordinal)", f"int.Parse({a})", f"(int){a}[{self.i(d - 1)}]", f"{a}.Split({b}).Length", f"({a}.Length - 1)"]}[self.lang])

    def b(self, d):
        a, b, op = self.s(d - 1), self.s(d - 1), self.r.choice(["<", "<=", ">", ">=", "==", "!="])
        return self.r.choice({
            "python": [f"({a} in {b})", f"{a}.startswith({b})", f"{a}.endswith({b})", f"({a} {op} {b})", f"{a}.isspace()", f"{a}.isdigit()", f"{a}.isalpha()", f"({a} in {b}.split({a}))", f"({a} not in {b}.split())"],
            "js": [f"{a}.includes({b})", f"{a}.startsWith({b})", f"{a}.endsWith({b})", f"({a} {op.replace('==', '===').replace('!=', '!==')} {b})", f"{a}.split({b}).includes({a})"],
            "csharp": [f"{a}.Contains({b})", f"{a}.StartsWith({b}, StringComparison.Ordinal)", f"{a}.EndsWith({b}, StringComparison.Ordinal)", f"(string.CompareOrdinal({a}, {b}) {op} 0)",
                       f"({a} == {b})", f"string.IsNullOrEmpty({a})", f"char.IsWhiteSpace({a}[0])", f"char.IsDigit({a}[0])", f"char.IsLetter({a}[0])"]}[self.lang])

    def f(self, d):
        a = self.s(d - 1)
        return {"python": f"float({a})", "js": f"Number({a})", "csharp": f"double.Parse({a}, CultureInfo.InvariantCulture)"}[self.lang]

    def s(self, d):
        r = self.r
        if d <= 0 or r.random() < 0.25:
            return r.choice(["s", "s", "t", self.quote(r.choice(CONST))])
        a, b, c, i, j = self.s(d - 1), self.s(d - 1), self.s(d - 1), self.i(d - 1), self.i(d - 1)
        few = str(r.choice([0, 1, 2, 3, -1]))
        return r.choice({
            "python": [f"({a} + {b})", f"{a}[{i}]", f"{a}[{i}:{j}]", f"{a}[{i}:]", f"{a}[:{j}]", f"{a}[::-1]", f"{a}.strip()", f"{a}.upper()", f"{a}.lower()", f"{a}.replace({b}, {c})",
                       f"({a} * {few})", f"{a}.join({b}.split({c}))", f"{a}.join({b}.split())", f"{b}.split({c})[{few}]", f"chr({i})", f"{a}.join(list({b}))"],
            "js": [f"({a} + {b})", f"{a}[{i}]", f"{a}.slice({i}, {j})", f"{a}.slice({i})", f"{a}.substring({i}, {j})", f"{a}.substring({i})", f"{a}.charAt({i})", f"{a}.trim()", f"{a}.toUpperCase()",
                   f"{a}.toLowerCase()", f"{a}.replace({b}, {c})", f"{a}.replaceAll({b}, {c})", f"{a}.repeat({few})", f"{a}.split({b}).join({c})", f"{b}.split({c})[{few}]", f"String.fromCharCode({i})"],
            "csharp": [f"({a} + {b})", f"{a}[{i}].ToString()", f"{a}.Substring({i}, {j})", f"{a}.Substring({i})", f"{a}.Trim()", f"{a}.ToUpperInvariant()", f"{a}.ToLowerInvariant()",
                       f"{a}.Replace({b}, {c})", f"string.Join({a}, {b}.Split({c}))", f"{b}.Split({c})[{few}]", f"new string({a}.ToCharArray())", f"new string('x', {few})"]}[self.lang])

    def any(self, d):
        k = self.r.random()
        kind, e = ("s", self.s(d)) if k < 0.55 else ("i", self.i(d)) if k < 0.75 else ("b", self.b(d)) if k < 0.92 else ("f", self.f(d))
        self.kinds[e] = kind
        return e


def programs(lang, exprs):
    """The ulf program runs one expression, chosen by its first input line. The real one runs them all on all inputs."""
    n = range(len(exprs))
    if lang == "python":
        ulf = "use python\nk = int(input())\ns = input()\nt = input()\n" + "".join(f"if k == {i}:\n    print({exprs[i]})\n" for i in n)
        real = "import sys\nlines = sys.stdin.read().split('\\n')\nfor c in range(0, len(lines) - 1, 2):\n    s, t = lines[c], lines[c + 1]\n    for f in (" + \
            ", ".join(f"lambda s, t: {e}" for e in exprs) + ",):\n        try:\n            v = str(f(s, t))\n            v.encode()\n            print(v.encode())\n        except Exception:\n            print('stop')\n"
    elif lang == "js":
        ulf = 'use js\nconst [EMPTY]\n'.replace("const [EMPTY]\n", "") + 'const input = require("fs").readFileSync(0, "utf8").split("\\n")\nconst k = parseInt(input[0])\nconst s = input[1]\nconst t = input[2]\n' + \
            "".join(f"if (k === {i}) {{ console.log({exprs[i]}) }}\n" for i in n)
        real = 'const lines = require("fs").readFileSync(0, "utf8").split("\\n")\nfor (let c = 0; c + 1 < lines.length; c += 2) {\n  for (const f of [' + \
            ", ".join(f"(s, t) => {e}" for e in exprs) + ']) {\n    let v\n    try { v = f(lines[c], lines[c + 1]) } catch (e) { v = undefined }\n' \
            '    if (v === undefined || typeof v === "string" && (v.includes("undefined") || !v.isWellFormed())) console.log("stop")\n    else console.log(Buffer.from(Object.is(v, -0) ? "-0" : String(v)).toString("hex"))\n  }\n}\n'
    else:
        head = "#pragma warning disable\nusing System;\nusing System.Globalization;\n"
        ulf = "use csharp\n" + head.split("\n", 1)[1] + "int k = int.Parse(Console.ReadLine()!);\nstring s = Console.ReadLine()!;\nstring t = Console.ReadLine()!;\n" + \
            "".join(f"if (k == {i}) {{ Console.WriteLine({exprs[i]}); }}\n" for i in n)
        real = head + "using System.Linq;\nvar lines = Console.In.ReadToEnd().Split('\\n');\nvar fs = new Func<string, string, object>[] {" + ", ".join(f"(s, t) => {e}" for e in exprs) + \
            "};\nfor (int c = 0; c + 1 < lines.Length; c += 2) foreach (var f in fs) {\n  string v; try { v = Convert.ToString(f(lines[c], lines[c + 1]), CultureInfo.InvariantCulture)!; " \
            "new System.Text.UTF8Encoding(false, true).GetBytes(v); v = Convert.ToHexString(System.Text.Encoding.UTF8.GetBytes(v)).ToLowerInvariant(); } catch (Exception) { v = \"stop\"; }\n  Console.WriteLine(v);\n}\n"
    return ulf, real


def claims(lang, exprs, kinds, seen):
    """Functions with a rule that a real run has shown to be false: the length, number or truth that was seen is said to be impossible."""
    out, false = "use " + lang + "\n" + ("using System;\nusing System.Globalization;\n" if lang == "csharp" else ""), {}
    types = {"python": {"s": "str", "i": "int", "b": "bool", "f": "float"}, "js": {"s": "string", "i": "int", "b": "bool", "f": "float"},
             "csharp": {"s": "string", "i": "int", "b": "bool", "f": "double"}}[lang]
    for i, e in enumerate(exprs):
        ty, rule, mark = types[kinds[e]], None, "#" if lang == "python" else "//"
        if i in seen and kinds[e] in "sib":
            v = seen[i].decode()
            size = len(v) if lang == "python" else len(v.encode("utf-16-le")) // 2
            rule = {"s": {"python": f"len(result) != {size}", "js": f"result.length !== {size}", "csharp": f"result.Length != {size}"}[lang],
                    "i": f"result != {v}", "b": f"result == {str(v != 'True' if lang != 'js' else v != 'true')}"}[kinds[e]]
            rule = rule.lower() if kinds[e] == "b" and lang != "python" else rule
        lines = [f"{mark} ensures: {rule}"] if rule else []
        lines.append({"python": f"def f{i}(s: str, t: str) -> {ty}:\n    return {e}", "js": f"function f{i}(s: string, t: string): {ty} {{\n  return {e}\n}}",
                      "csharp": f"static {ty} f{i}(string s, string t) {{\n  return {e};\n}}"}[lang])
        out += "\n".join(lines) + "\n"
    return out


def one(job):
    seed, lang = job
    r = random.Random(seed)
    g = Gen(r, lang)
    exprs = [g.any(r.choice([1, 2, 2, 3])) for _ in range(40)]
    cases = [(r.choice(POOL), r.choice(POOL)) for _ in range(10)]
    count, wrong, stops, seen = collections.Counter(), [], {}, {}
    with tempfile.TemporaryDirectory() as d:
        real_file = os.path.join(d, "real." + {"python": "py", "js": "js", "csharp": "cs"}[lang])
        path, exe = os.path.join(d, "a.ulf"), os.path.join(d, "a")
        while True:  # leave out expressions that ulf refuses to translate
            ulf, real = programs(lang, exprs)
            with open(path, "w", encoding="utf-8") as f:
                f.write(ulf)
            b = subprocess.run([sys.executable, ULF, "build", "--no-verify", "--no-cache", path, "-o", exe], capture_output=True, text=True)
            if b.returncode == 0:
                break
            bad = {int(x.split(":")[1]) for x in b.stderr.splitlines() if x.startswith(path + ":")}
            lines = ulf.split("\n")
            keep = [e for i, e in enumerate(exprs) if not any(e in lines[n - 1] and (f"== {i})" in lines[n - 1] or lang == "python" and f"== {i}:" in lines[n - 2]) for n in bad if n > 1)]
            count["refused while translating"] += len(exprs) - len(keep)
            if len(keep) == len(exprs) or not keep:
                return count, [f"seed {seed} {lang}: ulf cannot build it\n{b.stdout}{b.stderr}"[:1500]]
            exprs = keep
        with open(real_file, "w", encoding="utf-8") as f:
            f.write(real)
        cmd = {"python": [sys.executable, "-I"], "js": ["node"], "csharp": ["dotnet", "run"]}[lang] + [real_file]
        env = dict(os.environ, DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1", PYTHONUTF8="1")
        q = subprocess.run(cmd, input="\n".join(x for c in cases for x in c).encode() + (b"\n" if lang == "python" else b""), capture_output=True, env=env)
        want = q.stdout.decode().splitlines()
        if len(want) != len(cases) * len(exprs):
            return count, [f"seed {seed} {lang}: the real program failed, {len(want)} lines instead of {len(cases) * len(exprs)}\n" + (q.stdout[-300:] + q.stderr).decode()[-1500:]]
        for c, (s, t) in enumerate(cases):
            for i, e in enumerate(exprs):
                w = want[c * len(exprs) + i]
                w = None if w == "stop" else eval(w) if lang == "python" else bytes.fromhex(w)
                p = subprocess.run([exe], input=f"{i}\n{s}\n{t}" .encode() + (b"\n" if lang != "js" else b""), capture_output=True)
                if p.returncode:
                    stops[i] = (s, t, p.stderr.decode().split("\n")[0])
                    why = p.stderr.decode().split("\n")[0].split("ulfapp.")[-1].split(" at ")[0]
                    count["both stopped" if w is None else f"only ulf stopped: {lang} {why}"] += 1
                elif w is not None and p.stdout.replace("∞".encode(), b"Infinity") == w + b"\n":
                    count["same"] += 1
                    seen.setdefault(i, w)
                else:
                    count["WRONG"] += 1
                    wrong.append(f"seed {seed} {lang}: {e}   with s = {s!r}, t = {t!r}\n   real: {w!r}\n   ulf:  {p.stdout!r}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(claims(lang, exprs, g.kinds, seen))
        p = subprocess.run([sys.executable, ULF, "check", "--json", "--no-cache", path], capture_output=True, text=True)
        try:
            info = json.loads(p.stdout)
            assert info["proofs_ran"]
        except (ValueError, KeyError, AssertionError):
            return count, wrong + [f"seed {seed} {lang}: check failed\n{p.stdout[-600:]}{p.stderr[-900:]}"]
        for i, fn in enumerate(info["functions"]):
            mine = [x for x in info["problems"] if x["function"] == fn["name"]]
            count["functions checked"] += 1
            if not any(x["code"].startswith("may_stop") for x in mine):
                count["functions said to be safe"] += 1
                if i in stops:
                    wrong.append(f"seed {seed} {lang}: UNSOUND, it can stop: {exprs[i]}   {stops[i]}")
            if i in seen and g.kinds[exprs[i]] in "sib" and not any(x["code"].startswith("rule") for x in mine):
                wrong.append(f"seed {seed} {lang}: UNSOUND, a false rule was proved: {exprs[i]}   seen {seen[i]!r}")
    return count, wrong


if __name__ == "__main__":
    seed, n = int(sys.argv[1]) if len(sys.argv) > 1 else 1, int(sys.argv[2]) if len(sys.argv) > 2 else 12
    langs = [x for x, tool in (("python", None), ("js", "node"), ("csharp", "dotnet")) if not tool or shutil.which(tool)]
    total, wrong = collections.Counter(), []
    with ThreadPoolExecutor(6) as ex:
        for c, w in ex.map(one, [(seed + i, langs[i % len(langs)]) for i in range(n)]):
            total += c
            wrong += w
    for w in wrong[:12]:
        print(w)
    for k, v in sorted(total.items(), key=lambda x: -x[1]):
        print(f"{v:6} {k}")
    sys.exit(bool(wrong))
