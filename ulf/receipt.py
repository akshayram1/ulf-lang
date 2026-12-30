"""Proof receipts: APP.proof.json, written next to each built program.

A receipt says what was proved, what was not, and for exactly which source, program and tools. It is not signed: it shows
that things match, not who made them. So checking one proves the source again instead of believing the file.
"""
import json
import os
import platform
import re
import shutil
import subprocess

from . import __version__
from .cache import own_code, sha
from .front import where
from .tree import UlfError, shown

FORMAT = "ulf-proof-receipt"
ASSUMES = [
    "ulf, Z3, Blood and Clang work correctly",
    "'requires' rules are kept by anything outside this file that calls its functions (a library checks this itself, on every call)",
    "C# lists are not longer than .NET allows (the program still checks this)",
]
NOT_COVERED = [
    "functions with ends = false may run forever",
    "what a package does: a function that touches 'packages' can do anything",
    "running out of memory or stack",
    "whether the rules say what you really want",
    "that this program was built from this source: that part rests on trusting whoever ran the build",
]


def status(r):
    """One word for a function: broken, open, depends or proved."""
    if any(i["verdict"] == "broken" for i in r["items"]):
        return "broken"
    return "open" if r["items"] else "depends" if r["weak"] else "proved"


def functions(results, src):
    lines, out = src.split("\n"), []
    for r in results:
        file, line = where(src, r["line"])
        out.append({
            "name": "main code" if r["top"] else (file and file + ": ") + shown(r["name"]), "line": line, "status": status(r), "ends": r["ends"],
            "classification": "native, proved" if status(r) == "proved" and r["ends"] else "native, not proved",
            "rules": [re.sub(r"^\s*(#|//)\s*", "", lines[n - 1]).strip() for n in r["said"]],
            "not_proved": [{"line": where(src, i["line"])[1], "what": i["what"], "verdict": i["verdict"], "inputs": i["inputs"]} for i in r["items"]],
            "depends_on": [shown(n) for n in r["weak"]]})
    return out


def touched(src):
    """What each function can reach, see touch.py. This is worked out from the source, also when nothing was proved."""
    from .front import parse
    from .lower import lower
    from .touch import listed
    funcs, tops, _, types = parse(src)
    return [{"name": (t["file"] + ": " if "file" in t else "") + t["name"], "line": t["line"], "touches": t["touches"], "allowed": t["allowed"]} for t in listed(*lower(funcs, tops, types), src)]


def first_line(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True).stdout.split("\n")[0].split("(")[0].strip()
    except OSError:
        return "unknown"


def path_for(app):
    return app + ".proof.json"


def writable(path):
    """Refuse to replace a file that is not an ulf receipt."""
    if not os.path.lexists(path):
        return
    try:
        if not os.path.islink(path) and load(path):
            return
    except UlfError:
        pass
    raise UlfError(f"{path} exists and is not an ulf receipt, so it was not replaced", 0, "file")


def make(name, src, src_sha, app, app_sha, results, why, removed, trusted, blood, z3, library=None, plan=None):
    fs = functions(results, src) if results is not None else []
    if plan:
        from .hybrid_check import rows, touches
        fs = rows(plan,results,src)
    count = {k: sum(f["status"] == k for f in fs) for k in ("proved", "depends", "open", "broken")}
    return {
        "format": FORMAT, "version": 1,
        "note": "Not signed. It shows what matches, not who made it. Check it with: ulf receipt APP SOURCE",
        "source": {"name": os.path.basename(name), "sha256": src_sha},
        "app": {"name": os.path.basename(app), "sha256": app_sha},
        "tools": {"ulf": __version__, "ulf_code_sha256": own_code(), "blood": first_line([blood, "--version"]),
                  "z3": first_line([z3, "--version"]) if z3 else None,
                  "clang": first_line(["clang", "--version"]) if shutil.which("clang") else None,
                  "system": f"{platform.system()} {platform.machine()}"},
        "proofs_ran": results is not None, "why_not": why, "summary": count, "functions": fs, "touches": touches(plan,src) if plan else touched(src),
        "trust_proofs": trusted, "checks_removed": len(removed), "checks_removed_on_lines": sorted(set(removed)),
        "library": library, "assumes": ASSUMES, "not_covered": NOT_COVERED}


def load(path):
    try:
        with open(path, "rb") as f:
            data = json.loads(f.read(20_000_000))
    except (OSError, ValueError, RecursionError) as e:
        raise UlfError(f"cannot read the receipt {path} ({e.__class__.__name__})", 0, "receipt")
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise UlfError(f"{path} is not an ulf receipt", 0, "receipt")
    if data.get("version") != 1:
        raise UlfError("this receipt was made by a different ulf version", 0, "receipt")
    return data


def compare(got, app_sha, src, src_sha, results, removable, plan=None):
    """Everything in the receipt that is not true, as a list of sentences. Nothing in the file is believed."""
    def part(key):
        v = got.get(key)
        return v if isinstance(v, dict) else {}
    bad = []
    if part("app").get("sha256") != app_sha:
        bad.append("the program is not the one this receipt describes")
    if part("source").get("sha256") != src_sha:
        bad.append("the source is not the one this receipt describes")
        return bad
    if got.get("assumes") != ASSUMES or got.get("not_covered") != NOT_COVERED:
        bad.append("the list of limits was changed, or comes from another ulf version")
    if got.get("trust_proofs") is not True and (got.get("trust_proofs") is not False or got.get("checks_removed") != 0
                                                or got.get("checks_removed_on_lines") != []):
        bad.append("the part about removed checks does not add up")
    if plan:
        from .hybrid_check import rows, touches
        now = rows(plan,results,src)
        if (got.get("functions") != now or got.get("proofs_ran") is not (results is not None)
                or got.get("library") is not None or got.get("trust_proofs") is not False):
            bad.append("the native proofs or real Python classifications differ")
        if got.get("touches") != touches(plan,src):
            bad.append("the list of what the functions touch is different")
        if got.get("summary") != {k: sum(f["status"] == k for f in now) for k in ("proved","depends","open","broken")}:
            bad.append("the totals are wrong")
        return bad
    if got.get("touches") != touched(src):
        bad.append("the list of what the functions touch is different" if "touches" in got else "it does not say what the functions touch (an older ulf made it)")
    if results is None:
        return bad
    if got.get("proofs_ran") is not True:
        if got.get("functions") != [] or any(part("summary").values()):
            bad.append("it says no proofs ran, but still lists results")
        return bad
    now = functions(results, src)
    if got.get("functions") != now:
        claimed = got.get("functions") if isinstance(got.get("functions"), list) else []
        for i, f in enumerate(now):
            c = claimed[i] if i < len(claimed) else None
            if c != f:
                was = c.get("status") if isinstance(c, dict) and c.get("status") in ("proved", "depends", "open", "broken") else "something else"
                bad.append(f"'{f['name']}' is {f['status']} when proved again; the receipt " + (
                    f"says {was}" if was != f["status"] else "gives different details"))
        if len(claimed) != len(now):
            bad.append("the list of functions is different")
    if part("summary") != {k: sum(f["status"] == k for f in now) for k in ("proved", "depends", "open", "broken")}:
        bad.append("the totals are wrong")
    if got.get("trust_proofs") is True and (got.get("checks_removed_on_lines") != sorted(set(removable)) or got.get("checks_removed") != len(removable)):
        bad.append("the list of removed checks is different")
    return bad


def compare_library(got, folder, names):
    """The same for the files that belong to a library."""
    lib, bad = got.get("library"), []
    if lib is None:
        return bad
    if not isinstance(lib, dict) or not isinstance(lib.get("files"), dict) or not isinstance(lib.get("functions"), list):
        return ["the part about the library is damaged"]
    if not lib["functions"] or not all(isinstance(n, str) and n in names for n in lib["functions"]):
        bad.append("the list of library functions is wrong")
    for name, want in sorted(lib["files"].items()):
        if os.path.basename(name) != name or name in (".", ".."):
            bad.append("a file name in the receipt is not allowed")
        elif not os.path.isfile(os.path.join(folder, name)) or file_sha(os.path.join(folder, name)) != want:
            bad.append(f"{name} is not the file this receipt describes")
    return bad


def file_sha(path):
    try:
        with open(path, "rb") as f:
            return sha(f.read())
    except OSError as e:
        raise UlfError(f"cannot read {path} ({e.strerror})", 0, "file")
