"""python3 bench/measure_coverage.py > bench/base.tsv  (repeat with phase name)."""
from coverage_cases import CASES
import subprocess, json, tempfile, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
assert len(CASES) == 100
print("function\tnative\tproved\tdetails")
with tempfile.TemporaryDirectory() as d:
    for sig, body, args in CASES:
        name = sig.split("(")[0]
        program = "def "+sig+":\n    "+body.replace("\n","\n    ")+"\nprint("+name+"("+args+"))\n"
        file = Path(d)/"sample.ulf"
        file.write_text("use python\n"+program)
        want = subprocess.check_output([sys.executable,"-c",program])
        r = subprocess.run([root/"bin/ulf","check","--native","--json",file],capture_output=True)
        report = json.loads(r.stdout)
        built = False
        detail = "; ".join(p["message"] for p in report["problems"] if p["severity"]=="error")
        if report["ok"]:
            got = subprocess.run([root/"bin/ulf","run","--native",file],capture_output=True)
            built = got.returncode==0 and want==got.stdout
            if not built: detail = got.stderr.decode() or repr((want,got.stdout))
        proved = built and any(f["name"]==name and f["status"]=="proved" and f["ends"] for f in report["functions"])
        print(name,int(built),int(proved)," ".join(detail.split()) or "-",sep="\t",flush=True)
