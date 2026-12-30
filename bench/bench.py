"""The same program, many ways. Builds first, then times one program at a time (whole program, best run). Python is slow and steady, so it runs once."""
import os, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from ulf.cli import blood_bin, compile_blood
from ulf.front import split
PY = shutil.which("python3.14") or sys.executable
ROUNDS, SLOW = 7, 1


def quiet(cmd, **kw):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, **kw)


def prep(name, d):
    e = lambda x: os.path.join(d, f"{name}_{x}")
    src = {}
    for lang, ext in (("py", "py"), ("js", "ts"), ("c", "c"), ("cs", "cs")):
        with open(f"{HERE}/{name}_{lang}.ulf") as f:
            text = f.read()
        compile_blood(text, e("ulf" + lang))
        src[lang] = f"{e('src')}.{ext}"
        with open(src[lang], "w") as f:
            f.write(split(text)[0][1])
    runs = [(".ulf Python", [e("ulfpy")]), (".ulf JS", [e("ulfjs")]), (".ulf C", [e("ulfc")]), (".ulf C#", [e("ulfcs")])]
    p = e("pkg")
    os.mkdir(p)
    with open(f"{HERE}/{name}.blood") as f, open(f"{p}/main.blood", "w") as g:
        g.write(f"namespace b{name}\n" + f.read())
    with open(f"{p}/package.blood", "w") as g:
        g.write(f'Package {{\n    name: "b{name}"\n    version: "0.1.0"\n    entry: "b{name}.main"\n}}\n')
    quiet([blood_bin(), "build", f"b{name}.main", "--opt", "3", "-o", e("blood")], cwd=p)
    runs.append(("Blood by hand", [e("blood")]))
    quiet(["clang", "-O3", src["c"], "-o", e("c")])
    runs.append(("C (clang -O3)", [e("c")]))
    rustc = shutil.which("rustc") or os.path.expanduser("~/.cargo/bin/rustc")
    if os.path.exists(rustc):
        # Plain -O wraps on overflow, like a normal Rust release build. "checked" stops on overflow, like ulf does.
        for label, out, checks in (("Rust -O", "rust", "no"), ("Rust checked", "rustsafe", "yes")):
            quiet([rustc, "-C", "opt-level=3", "-C", f"overflow-checks={checks}", f"{HERE}/{name}.rs", "-o", e(out)])
            runs.append((label, [e(out)]))
    if shutil.which("go"):
        quiet(["go", "build", "-o", e("go"), f"{HERE}/{name}.go"])
        runs.append(("Go", [e("go")]))
    if shutil.which("dotnet"):
        # An old-style project: a normal Release build, run by .NET's just-in-time compiler.
        q = e("cs")
        os.mkdir(q)
        shutil.copy(src["cs"], q + "/app.cs")
        with open(q + "/app.csproj", "w") as g:
            g.write('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                    '<TargetFramework>net11.0</TargetFramework></PropertyGroup></Project>')
        quiet(["dotnet", "build", "-c", "Release", "-o", q + "/out", q])
        runs.append(("C# (.NET)", ["dotnet", q + "/out/app.dll"]))
    if shutil.which("node"):
        runs.append(("Node JS", ["node", "--no-warnings", src["js"]]))
    return runs + [("Python", [PY, src["py"]])]


with tempfile.TemporaryDirectory() as d:
    names = ["fib", "sieve", "mandel"]
    with ThreadPoolExecutor(3) as ex:
        jobs = list(ex.map(lambda n: prep(n, d), names))
    for name, runs in zip(names, jobs):
        times, outs = {}, set()
        for r in range(ROUNDS):  # taking turns, so a slow moment does not hit one language only
            for label, cmd in runs:
                if r < SLOW or label != "Python":
                    t = time.perf_counter()
                    outs.add(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
                    times.setdefault(label, []).append(time.perf_counter() - t)
        assert len(outs) == 1, outs
        print(f"\n{name}  (answer {outs.pop().strip()}, the same everywhere)")
        for label, ts in times.items():
            ts.sort()
            print(f"  {label:14} {ts[0] * 1000:6.0f} ms   (middle run {ts[len(ts) // 2] * 1000:.0f})")
