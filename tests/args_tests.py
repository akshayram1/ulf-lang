"""Arguments of a program and ending it early: the same as real Python, Node, clang and .NET, what must be refused, and attempts to fool the prover."""
import json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY, JS, CS = "use python\nimport sys\n", "use js\n", "use csharp\nusing System;\n"
C = "use c\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n"
SOME = [[], ["a"], ["3", "4"], ["-v", "", "héé 😀", "x y"], ["--", "-v", "--help", "$HOME", "*", "a\nb"], ["\ufffd"]]
# (name, program, the arguments to try). Printed text and exit code must be those of the real language.
SAME = [
    ("py loop", PY + "print(len(sys.argv))\nfor a in sys.argv[1:]:\n    print('[' + a + ']')\nfor i, a in enumerate(sys.argv):\n    if i > 0:\n        print(i, a, len(a))\n", SOME),
    ("py from sys", "use python\nfrom sys import argv, exit\nn = 0\nfor a in argv:\n    n += 1\nprint(n, '-v' in argv, argv[-1] == argv[n - 1])\nif n > 2:\n    exit(n)\nprint('end')\n", SOME),
    ("py slices", PY + "for lo in range(-7, 8):\n    print(lo, len(sys.argv[lo:]), len(sys.argv[:lo]), len(sys.argv[lo:lo + 2]), len(sys.argv[2:lo]))\n", SOME),
    ("py numbers", PY + "def total(xs: list[int]) -> int:\n    t = 0\n    for x in xs:\n        t += x\n    return t\n\nif len(sys.argv) != 3:\n    sys.exit('usage: add A B')\nxs = [int(a) for a in sys.argv[1:]]\nprint(total(xs))\n", SOME[:3]),
    ("py in functions", PY + "def name(i: int) -> str:\n    if i < len(sys.argv):\n        return sys.argv[i]\n    return 'none'\n\ndef main() -> int:\n    print(name(1), name(2), name(9))\n    return len(sys.argv) + 255\n\nif __name__ == '__main__':\n    sys.exit(main())\n", SOME),
    ("py main without a result", PY + "def main(args: list[str]) -> None:\n    print(len(args))\n\nsys.exit(main(sys.argv))\n", SOME[:2]),
    ("py exit codes", PY + "n = int(sys.argv[1])\nif n == 77:\n    sys.exit()\nif n == 78:\n    sys.exit(None)\nsys.exit(n)\n", [["0"], ["1"], ["77"], ["78"], ["255"], ["256"], ["-1"], ["-257"], ["99999999999"]]),
    ("py exit writes files", PY + "import os\nf = open('t.txt', 'w')\nf.write('kept')\nif len(sys.argv) == 1:\n    f.close()\n    print(open('t.txt').read())\nsys.exit(4)\n", SOME[:2]),
    ("py exit in a handler", PY + "try:\n    n = int(sys.argv[1])\nexcept ValueError:\n    print('no number')\n    sys.exit(2)\nprint(n)\n", [["5"], ["x"]]),
    ("py exit passes except Exception", PY + "try:\n    print('in')\n    sys.exit(6)\nexcept Exception:\n    print('caught')\nprint('behind')\n", [[]]),
    ("py args as a copy", PY + "args = list(sys.argv)\nargs.append('more')\nrest = sys.argv[1:]\nrest.append('z')\nprint(len(args), len(rest), len(sys.argv))\n", SOME),
    ("py a second name", PY + "args = sys.argv\nprint(len(args))\nfor a in args:\n    print(len(a) > 0)\n", SOME),
    ("js slice", JS + "const args = process.argv.slice(2)\nconsole.log(args.length, process.argv.length)\nfor (const a of args) {\n  console.log(`[${a}]`, a.length)\n}\nconsole.log(process.argv.slice(-1).length, process.argv.slice(3, 1).length, process.argv.slice(1, -1).length, process.argv.slice().length)\n", SOME),
    ("js index", JS + "if (process.argv.length > 3) {\n  const n = parseInt(process.argv[2]) + parseInt(process.argv[3])\n  console.log(n)\n  process.exit(n)\n}\nconsole.log('usage')\nprocess.exit(1)\n", [[], ["a"], ["3", "4"], ["200", "100"]]),
    ("js a value for a missing one", JS + "const a = process.argv[2] ?? \"none\"\nconst b = process.argv[3] || 'empty'\nconsole.log(a, b, process.argv[9] ?? '')\nfunction f(): string {\n  return process.argv[4] ?? \"-\"\n}\nconsole.log(f())\n", SOME),
    ("js in a function", JS + "function has(flag: string): boolean {\n  for (const a of process.argv) {\n    if (a === flag) return true\n  }\n  return false\n}\nconsole.log(has('-v'), has('a'))\nif (has('a')) process.exit()\ntry { process.exit(-1) } finally { console.log('never') }\n", SOME),
    ("c echo", C + "int main(int argc, char **argv) {\n    printf(\"%d\\n\", argc);\n    for (int i = 1; i < argc; i++) {\n        printf(\"[%s] %zu\\n\", argv[i], strlen(argv[i]));\n    }\n    return argc;\n}\n", SOME),
    ("c numbers", C + "int main(int argc, char *argv[]) {\n    if (argc < 3) {\n        printf(\"usage\\n\");\n        exit(EXIT_FAILURE);\n    }\n    const char *first = argv[1];\n    long b = strtol(argv[2], NULL, 10);\n    printf(\"%ld\\n\", atoi(first) + b);\n    if (strcmp(argv[1], \"3\") == 0) exit(300);\n    argc = 9;\n    return argc;\n}\n", [[], ["3", "4"], ["5", "-6"], ["x", "7up"]]),
    ("c helper", C + "void show(int n, const char **names) {\n    for (int i = 1; i < n; i++) puts(names[i]);\n}\nint main(int argc, const char *argv[]) {\n    show(argc, argv);\n    if (argc > 1 && argv[1][0] == '-') return 2;\n    return 0;\n}\n", SOME),
    ("c without using them", C + "int main(int argc, char **argv) {\n    puts(\"x\");\n    return 0;\n}\n", SOME[:2]),
    ("cs echo", CS + "Console.WriteLine(args.Length);\nforeach (var a in args) {\n    Console.WriteLine($\"[{a}] {a.Length}\");\n}\nif (args.Length > 1) {\n    Console.WriteLine(args[0] + args[1]);\n    Environment.Exit(args.Length);\n}\nConsole.WriteLine(\"end\");\n", SOME[:4]),
    ("cs function", CS + "if (args.Length == 0) {\n    Console.WriteLine(\"usage\");\n    Environment.Exit(-1);\n}\nConsole.WriteLine(Sum(args));\n\nstatic int Sum(string[] xs) {\n    int t = 0;\n    foreach (string x in xs) { t += int.Parse(x); }\n    return t;\n}\n", [[], ["3", "4"]]),
]
# (name, program, arguments, text in the error, text that must be printed before it)
STOPS = [
    ("not UTF-8", PY + "print('first')\ndef f() -> int:\n    return len(sys.argv)\nprint(f())\n", ["a", b"x\xff"], ":5: stopped: argument 2 of the program is not UTF-8 text", "first\n"),
    ("not UTF-8, under a rule", PY + "i = 0\n# invariant: 0 <= i and i <= len(sys.argv)\nwhile i < len(sys.argv):\n    i += 1\n", [b"\xff"], ":5: stopped: argument 1 of the program is not UTF-8 text"),
    ("not UTF-8, js", JS + "console.log(process.argv[2])\n", [b"\xed\xa0\x80"], ":2: stopped: argument 1 of the program is not UTF-8 text"),
    ("not UTF-8, c", C + "int main(int argc, char **argv) {\n    return argc;\n}\n", [b"\xc3"], ":6: stopped: argument 1 of the program is not UTF-8 text"),
    ("not UTF-8, cs", CS + "Console.WriteLine(args.Length);\n", [b"\xc0\x80"], ":3: stopped: argument 1 of the program is not UTF-8 text"),
    ("missing", PY + "print(sys.argv[1])\n", [], ":3: stopped: a list position is outside the list"),
    ("missing, js", JS + "console.log(process.argv[2])\n", [], ":2: stopped: a list position is outside the list"),
    ("missing, c", C + "int main(int argc, char **argv) {\n    puts(argv[argc]);\n    return 0;\n}\n", ["a"], ":6: stopped: a list position is outside the list"),
    ("missing, cs", CS + "Console.WriteLine(args[0]);\n", [], ":3: stopped: a list position is outside the list"),
    ("change an item", PY + "sys.argv[0] = 'x'\n", [], "changing the arguments"),
    ("append", PY + "sys.argv.append('x')\n", [], "changing the arguments"),
    ("replace", PY + "sys.argv = ['x']\n", [], "cannot assign to this"),
    ("change under another name", PY + "def f() -> int:\n    return len(sys.argv)\nargs = sys.argv\nargs.append('x')\nprint(f())\n", [], "changing the arguments"),
    ("change in a function", PY + "def f(xs: list[str]) -> None:\n    xs.append('x')\nf(sys.argv)\n", [], "changing the arguments"),
    ("return them", PY + "def f() -> list[str]:\n    return sys.argv\nxs = f()\nxs.append('x')\nprint(len(sys.argv))\n", [], "changing the arguments"),
    ("in a list", PY + "xs = [sys.argv]\n", [], "changing the arguments"),
    ("js change", JS + "process.argv.push('x')\n", [], "changing the arguments"),
    ("c change", C + "int main(int argc, char **argv) {\n    argv[0] = \"x\";\n    return 0;\n}\n", [], "changing the arguments"),
    ("cs change", CS + "args[0] = \"x\";\n", [], "changing the arguments"),
    ("rule", PY + "# requires: len(sys.argv) > 1\ndef f() -> str:\n    return sys.argv[1]\n", [], "a rule cannot use the arguments"),
    ("rule on main", C + "// requires: argc > 1\nint main(int argc, char **argv) {\n    puts(argv[1]);\n    return 0;\n}\n", [], "a rule cannot use the arguments"),
    ("ensures on main", C + "// ensures: result < argc\nint main(int argc, char **argv) {\n    return 0;\n}\n", [], "a rule cannot use the arguments"),
    ("step", PY + "print(len(sys.argv[::2]))\n", [], "a step in a slice of sys.argv"),
    ("three values of main", C + "int main(int argc, char **argv, char **envp) {\n    return 0;\n}\n", [], "this main (write: int main(void), or"),
    ("?? behind a sum", JS + "console.log('x' + process.argv[2] ?? 'none')\n", [], "not supported yet"),
    ("?? before a sum", JS + "console.log(process.argv[2] ?? 'none' + '!')\n", [], "not supported yet"),
    ("exit in finally", PY + "try:\n    sys.exit(1)\nfinally:\n    print('x')\n", [], "sys.exit inside a 'try'"),
    ("exit in a plain except", PY + "def f() -> None:\n    sys.exit(1)\ndef g() -> None:\n    f()\ntry:\n    g()\nexcept:\n    print('x')\n", [], "sys.exit inside a 'try'"),
    ("exit in except BaseException", PY + "try:\n    sys.exit(1)\nexcept BaseException:\n    print('x')\n", [], "sys.exit inside a 'try'"),
    ("exit in the handler of a finally", PY + "try:\n    print(int('x'))\nexcept ValueError:\n    sys.exit(1)\nfinally:\n    print('x')\n", [], "sys.exit inside a 'try'"),
    ("exit with a float", PY + "sys.exit(1.5)\n", [], "the exit code is int"),
]
# (name, code, is it true?). True: nothing but the text of the arguments is open. False: a problem must be named here, because it is wrong.
CLAIMS = [
    ("py argv[1]", PY + "def f() -> str:\n    return sys.argv[1]\n", "outside the list"),
    ("py argv[1] behind the wrong check", PY + "def f() -> str:\n    if len(sys.argv) > 0:\n        return sys.argv[1]\n    return ''\n", "outside the list"),
    ("py argv[-2]", PY + "def f() -> str:\n    return sys.argv[-2]\n", "outside the list"),
    ("py argv[0]", PY + "def f() -> str:\n    return sys.argv[0]\n", True),
    ("py argv[-1]", PY + "def f() -> str:\n    return sys.argv[-1]\n", True),
    ("py checked", PY + "def f() -> str:\n    if len(sys.argv) < 3:\n        sys.exit('usage')\n    return sys.argv[2]\n", True),
    ("py checked, one too far", PY + "def f() -> str:\n    if len(sys.argv) < 3:\n        sys.exit('usage')\n    return sys.argv[3]\n", "outside the list"),
    ("py a fixed count", PY + "# ensures: result == 1\ndef f() -> int:\n    return len(sys.argv)\n", "'ensures'"),
    ("py a biggest count", PY + "# ensures: result < 1000000\ndef f() -> int:\n    return len(sys.argv)\n", "'ensures'"),
    ("py at least one", PY + "# ensures: result >= 1\ndef f() -> int:\n    return len(sys.argv)\n", True),
    ("py a fixed text", PY + "# ensures: result == ''\ndef f() -> str:\n    return sys.argv[0]\n", "'ensures'"),
    ("py a text that is not empty", PY + "# ensures: len(result) > 0\ndef f() -> str:\n    return sys.argv[0]\n", "'ensures'"),
    ("py two different ones", PY + "# ensures: result\ndef f() -> bool:\n    if len(sys.argv) < 3:\n        return True\n    return sys.argv[1] != sys.argv[2]\n", "'ensures'"),
    ("py a flag is there", PY + "# ensures: result\ndef f() -> bool:\n    return '-v' in sys.argv\n", "'ensures'"),
    ("py a flag is not there", PY + "# ensures: not result\ndef f() -> bool:\n    return '-v' in sys.argv\n", "'ensures'"),
    ("py a number", PY + "def f() -> int:\n    if len(sys.argv) < 2:\n        return 0\n    return int(sys.argv[1])\n", "whole number"),
    ("py the rest", PY + "# ensures: result >= 0\ndef f() -> int:\n    return len(sys.argv[1:])\n", True),
    ("py the rest is one shorter", PY + "# ensures: result\ndef f() -> bool:\n    return len(sys.argv[1:]) == len(sys.argv) - 1\n", True),
    ("py the rest from 2 is two shorter", PY + "# ensures: result\ndef f() -> bool:\n    return len(sys.argv[2:]) == len(sys.argv) - 2\n", "'ensures'"),
    ("py the rest has an item", PY + "def f() -> str:\n    args = sys.argv[1:]\n    return args[0]\n", "outside the list"),
    ("py the rest, checked", PY + "def f() -> str:\n    args = sys.argv[1:]\n    if len(args) == 0:\n        return ''\n    return args[0]\n", True),
    ("py the other slice", PY + "# ensures: result == 0\ndef f(a: int, b: int) -> int:\n    return len(sys.argv[a:b])\n", "'ensures'"),
    ("py in a loop", PY + "def f() -> int:\n    n = 0\n    for i in range(len(sys.argv)):\n        n = len(sys.argv[i])\n    return n\n", True),
    ("py in a loop, one too far", PY + "def f() -> int:\n    n = 0\n    for i in range(len(sys.argv)):\n        n = len(sys.argv[i + 1])\n    return n\n", "outside the list"),
    ("py exit does not prove what comes without it", PY + "# ensures: result > 0\ndef f(n: int) -> int:\n    if n > 100:\n        sys.exit(1)\n    return n\n", "'ensures'"),
    ("py exit leaves", PY + "# ensures: result > 0\ndef f(n: int) -> int:\n    if n <= 0:\n        sys.exit(1)\n    return n\n", True),
    ("py exit in a called function", PY + "def die() -> None:\n    sys.exit(1)\n# ensures: result > 0\ndef f(n: int) -> int:\n    if n <= 0:\n        die()\n    return n\n", "'ensures'"),
    ("js argv[2]", JS + "function f(): string {\n  return process.argv[2]\n}\n", "outside the list"),
    ("js argv[1]", JS + "function f(): string {\n  return process.argv[1]\n}\n", True),
    ("js ?? is safe", JS + "function f(): string {\n  return process.argv[2] ?? 'none'\n}\n", True),
    ("js three at least", JS + "// ensures: result >= 3\nfunction f(): int {\n  return process.argv.length\n}\n", "'ensures'"),
    ("js slice(2)", JS + "// ensures: result == true\nfunction f(): boolean {\n  return process.argv.slice(2).length == process.argv.length - 2\n}\n", True),
    ("js slice(2) has an item", JS + "function f(): string {\n  const args = process.argv.slice(2)\n  return args[0]\n}\n", "outside the list"),
    ("c argv[1]", C + "int main(int argc, char **argv) {\n    puts(argv[1]);\n    return 0;\n}\n", "outside the list"),
    ("c checked", C + "int main(int argc, char **argv) {\n    for (int i = 0; i < argc; i++) puts(argv[i]);\n    if (argc != 2) exit(1);\n    puts(argv[1]);\n    return 0;\n}\n", True),
    ("c argv[argc]", C + "int main(int argc, char **argv) {\n    puts(argv[argc]);\n    return 0;\n}\n", "outside the list"),
    ("c argc is 1", C + "// ensures: result == 1\nint main(int argc, char **argv) {\n    return argc;\n}\n", "'ensures'"),
    ("c argc changed", C + "int main(int argc, char **argv) {\n    argc = argc + 1;\n    puts(argv[argc - 1]);\n    return 0;\n}\n", "outside the list"),
    ("cs args[0]", CS + "Console.WriteLine(args[0]);\n", "outside the list"),
    ("cs checked", CS + "if (args.Length > 0) Console.WriteLine(args[0]);\n", True),
]


def write(d, src):
    with open(os.path.join(d, "a.ulf"), "w", encoding="utf-8") as f:
        f.write(src)


def run(d, *args, exe=None):
    r = subprocess.run([sys.executable, ULF, *args] if exe is None else [exe, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=d, timeout=300)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def real(d, src):
    """The command that runs this program in its own language, or None if that is not installed."""
    lang, code = re.match(r"use (\w+)\n", src).group(1), src.split("\n", 1)[1]
    ext, tool = {"python": ("py", sys.executable), "js": ("ts", "node"), "c": ("c", "clang"), "csharp": ("cs", "dotnet")}[lang]
    if not shutil.which(tool):
        return None
    p = os.path.join(d, "real." + ext)
    if lang == "python":
        code = "from __future__ import annotations\n" + code
    if lang == "js":
        code = "type int = number\n" + code
    if lang == "csharp":
        code = "#:property PublishAot=false\n#pragma warning disable\n" + code
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    if lang == "c":
        subprocess.run(["clang", "-w", p, "-o", p + ".out"], check=True)
        return [p + ".out"]
    return [tool, "run", p, "--"] if lang == "csharp" else [tool, p] if lang == "python" else [tool, "--no-warnings", p]


def same(c):
    name, src, tries = c
    with tempfile.TemporaryDirectory() as d:
        write(d, src)
        code, out, err = run(d, "build", "a.ulf", "-o", "app", "--no-verify")
        if code:
            return "same: " + name, False, out + err
        cmd = real(d, src)
        if not cmd:
            return "same: " + name, None, "not compared: this language is not installed"
        for args in tries:
            got = run(d, *args, exe=os.path.join(d, "app"))
            r = subprocess.run(cmd + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=d, timeout=300, env=dict(os.environ, DOTNET_NOLOGO="1", DOTNET_CLI_TELEMETRY_OPTOUT="1"))
            want = r.returncode, r.stdout.decode()
            if got[:2] != want or "usage: add" in r.stderr.decode() and got[2] != r.stderr.decode():
                return "same: " + name, False, f"{args}: ulf {got}, real {want} {r.stderr.decode()[-300:]}"
        return "same: " + name, True, ""


def stop(c):
    name, src, args, want, before = (*c, "")[:5]
    with tempfile.TemporaryDirectory() as d:
        write(d, src)
        problem = fallback_cases.compare("args", name, src, d, args)
        if problem:
            return name, False, problem
        flags = fallback_cases.native(src, name in fallback_cases.SAFE["args"] or name in ("change an item", "replace", "rule", "exit with a float"))
        code, out, err = run(d, "run", *flags, "a.ulf", "--", *args)
        return "stop: " + name, code != 0 and want in err and out == before, out + err


def claim(c):
    name, src, true = c
    with tempfile.TemporaryDirectory() as d:
        write(d, src)
        out = run(d, "check", "--json", "--no-cache", "a.ulf")[1]
        try:
            info = json.loads(out)
            mine = [p["message"] for p in info["problems"] if p["function"] in ("f", "main", "main code")]
            other = [m for m in mine if "may not be UTF-8 text" not in m]
            ok = info["proofs_ran"] and (not other if true is True else any(true in m for m in other)) and not any("error" == p["code"] for p in info["problems"])
            return ("true: " if true is True else "false: ") + name, ok, out
        except (ValueError, KeyError):
            return "claim: " + name, False, out


def command_line(_):
    """How ulf hands arguments on, and that its own options stay its own."""
    bad = []
    with tempfile.TemporaryDirectory() as d:
        write(d, PY + "print(sys.argv[0], '|'.join(sys.argv[1:]))\n")

        def look(want, *args):
            code, out, err = run(d, *args)
            if want not in (out if want.startswith("a.ulf") else err) or (code == 0) != want.startswith("a.ulf"):
                bad.append(f"{args}: {code} {out} {err}")
        look("a.ulf \n", "run", "a.ulf")
        look("a.ulf x|y z\n", "run", "a.ulf", "x", "y z")
        look("a.ulf x|y\n", "run", "--no-cache", "a.ulf", "x", "y")
        look("a.ulf --no-cache|-h|--|\n", "run", "a.ulf", "--", "--no-cache", "-h", "--", "")
        look("a.ulf x|-v\n", "run", "a.ulf", "x", "--", "-v")
        look("a.ulf -v\n", "debug", "a.ulf", "--", "-v")
        look("behind --, like: ulf run app.ulf -- -v", "run", "a.ulf", "-v")
        look("unrecognized arguments: x", "check", "a.ulf", "x")
        look("unrecognized arguments", "build", "a.ulf", "--", "x")
        write(d, PY + "print('|'.join(sys.argv[1:]))\n")
        code, out, err = run(d, "compare", "a.ulf", "x", "--", "-v")
        if code or "same output" not in out:
            bad.append("compare: " + out + err)
        write(d, PY + "# ensures: result >= 1\ndef f() -> int:\n    return len(sys.argv)\n")
        code, out, err = run(d, "build", "a.ulf", "--lib", "--functions", "f")
        if code == 0 or "it reads input" not in out + err:
            bad.append("library: " + out + err)
    return "the command line", not bad, "\n".join(bad)


def packages(_):
    """argparse is a package for ulf: the real Python that runs it gets the same arguments."""
    with tempfile.TemporaryDirectory() as d:
        write(d, "use python\nimport argparse\nimport sys\np = argparse.ArgumentParser()\np.add_argument('name')\np.add_argument('-n', type=int, default=1)\na = p.parse_args()\n"
                 "name: str = a.name\nn: int = a.n\nprint(name, n, len(sys.argv))\n")
        code, out, err = run(d, "run", "a.ulf", "--", "bob", "-n", "4")
        if (code, out) == (0, "bob 4 4\n") and shutil.which("node"):
            write(d, "use js\nimport { parseArgs } from \"node:util\"\nconst got = parseArgs({ allowPositionals: true, options: { verbose: { type: \"boolean\", short: \"v\" } } })\n"
                     "const loud: boolean = got.values.verbose\nconst first: string = got.positionals[0]\nconsole.log(loud, first, process.argv.length)\n")
            code, out, err = run(d, "run", "a.ulf", "--", "-v", "bob")
            return "argparse and parseArgs get the arguments", (code, out) == (0, "true bob 4\n"), out + err
        return "argparse gets the arguments", (code, out) == (0, "bob 4 4\n"), out + err


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as ex:
        jobs = [ex.map(f, xs) for f, xs in ((same, SAME), (stop, STOPS), (claim, CLAIMS), (command_line, [0]), (packages, [0]))]
        res = [r for j in jobs for r in j]
    for name, ok, text in res:
        print(("ok    " if ok else "skip  " if ok is None else "FAIL  ") + name + ("\n" + text if not ok else ""))
    ran = [ok for _, ok, _ in res if ok is not None]
    print(f"{sum(ran)} of {len(ran)} argument checks passed")
    sys.exit(not all(ran))
