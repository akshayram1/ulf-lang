"""Build first, then measure whole programs (including startup), one process at a time."""
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import json, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ".measure"
OUT.mkdir(exist_ok=True)
ULF = ROOT / "bin/ulf"


def measure(commands):
    times = [[], []]
    wanted = subprocess.check_output(commands[0])
    assert subprocess.check_output(commands[1]) == wanted, commands
    for i in range(5):
        for j in (i % 2, 1 - i % 2):
            start = perf_counter_ns()
            actual = subprocess.check_output(commands[j])
            times[j].append((perf_counter_ns() - start) / 1e6)
            assert actual == wanted, commands
    return [round(median(t), 3) for t in times]


def prepare():
    for src in sorted((ROOT / "bench/python").glob("*.py")):
        path = OUT / (src.stem + ".ulf")
        path.write_text("use python\n" + src.read_text())
        exe = OUT / src.stem
        subprocess.run([ULF,"build","--native",path,"-o",exe],check=True)
    # Rebuild both revisions from source, without a checkout in the user's tree.
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        revision = sys.argv[1] if len(sys.argv) > 1 else "f4626d8"
        files = subprocess.check_output(["git","ls-tree","-r","--name-only",revision,"ulf","bin"], cwd=ROOT, text=True)
        for name in files.splitlines():
            (base / name).parent.mkdir(parents=True, exist_ok=True)
            (base / name).write_bytes(subprocess.check_output(["git","show",revision+":"+name], cwd=ROOT))
        for src in sorted((ROOT / "bench").glob("*_*.ulf")):
            for stage, compiler in [("before",base / "bin/ulf"),("after",ULF)]:
                target = OUT / stage / src.stem
                target.parent.mkdir(exist_ok=True)
                subprocess.run([sys.executable,compiler,"build",src,"-o",target,"--no-verify"],check=True)


def report():
    print("program\tpython_ms\tulf_ms\tmode\tproof")
    for src in sorted((ROOT / "bench/python").glob("*.py")):
        exe = OUT / src.stem
        result = json.loads(exe.with_suffix(".proof.json").read_text())
        ok = result["proofs_ran"] and all(f["status"] == "proved" and f["ends"] for f in result["functions"])
        print(src.stem, *measure([[sys.executable,src],[exe]]), "native", "proved" if ok else "open", sep="\t", flush=True)
    print("program\tbase_ms\tphase2_ms\tchange_percent")
    for src in sorted((ROOT / "bench").glob("*_*.ulf")):
        a,b = measure([[OUT / d / src.stem] for d in ("before","after")])
        print(src.stem, a, b, round(100*(b/a-1),2),sep="\t",flush=True)


if __name__ == "__main__":
    if "--measure" in sys.argv:
        report()
    else:
        prepare()
