"""Check and receipt reporting for mixed Python programs.

Only an exact match to a lowered Blood definition can acquire a proof.
A Python definition may rebind a name, so the name alone is insufficient.
"""
import json

from . import cli, receipt, touch
from .tree import TOUCHES, UlfError, shown


def key(entry):
    return ("main code" if entry["kind"] == "main" else entry["name"], entry["line"])


def rows(plan, results, src):
    """The same classifications for check and receipt, including skipped proofs."""
    results = results or []
    proofs = {(f["name"], f["line"]): dict(f, answer=r["answer"]["kind"])
              for f, r in zip(receipt.functions(results, src), results)}
    out = []
    for entry in plan.entries:
        native = entry["backend"] == "blood"
        proof = proofs.get(key(entry)) if native else None
        row = dict(status="open", ends=False, rules=[], not_proved=[], depends_on=[], answer="unknown")
        if proof:
            row.update(proof)
        row.update(entry)
        if row["status"] == "proved" and not row["ends"]:
            row["status"] = "open"
        row["classification"] = ("real Python, not proved" if entry["backend"] == "real" else
                                 "native, proved" if row["status"] == "proved" else "native, not proved")
        out.append(row)
    return out


def touches(plan, src):
    known = {(t["name"], t["line"]): t for t in touch.listed(*plan.program[:2], src)}
    out = []
    for entry in plan.entries:
        t = known.get(key(entry)) if entry["backend"] == "blood" else None
        out.append(dict(name=entry["name"], line=entry["line"],
                        touches=t["touches"] if t else list(TOUCHES),
                        allowed=t["allowed"] if t else None))
    return out


def cmd_check(a, src, plan):
    """Report errors without executing module code or importing its packages."""
    found, notes, effects, functions = [], [], [], []
    results = None
    try:
        if isinstance(plan, UlfError):
            raise plan
        if a.since:
            found.append(dict(line=1, severity="error", code="unsupported",
                              message="--since cannot compare mixed Python modules yet"))
        effects = touches(plan, src)
        notes.extend(cli.own_words(plan.program))
        if not a.types_only:
            if cli.z3_path():
                results = cli.verify(src, cli.open_cache(a), 3000, a.seconds, program=plan.program)
            elif plan.program[2]:
                found.append(dict(line=1, severity="warning", code="setup",
                                  message="rules were not proved: Z3 is missing. Run: ulf add z3"))
        functions = rows(plan, results, src)
        for f in functions:
            if a.native and f["backend"] == "real":
                found.append(dict(line=f["line"], severity="error", code="unsupported", function=f["name"],
                                  message=f"--native cannot run '{f['name']}' in real Python: {f['reason']}"))
            elif a.strict and f["status"] != "proved":
                found.append(dict(line=f["line"], severity="error", code="not_proved", function=f["name"],
                                  message=f"{f['name']} is not proved"))
    except UlfError as e:
        found += [dict(line=x.line, severity="error", code=x.code, message=x.msg)
                  for x in getattr(e, "errors", [e])]
    for r in results or []:
        name = "main code" if r["top"] else shown(r["name"])
        for i in r["items"]:
            rule = i["kind"] == "rule"
            found.append(dict(line=i["line"], severity="error" if rule else "warning",
                              code=("rule_" if rule else "may_stop_") + i["verdict"], function=name,
                              message=cli.message(i), what=i["what"], inputs=i["inputs"],
                              returned=i["returned"], hint=cli.hint(i, r)))
        if cli.loose(r):
            notes.append(f"{name}: {cli.loose(r)}")
        if r["raises"] or r["exits"]:
            notes.append(f"{name}: it can leave without returning a result")
        if not r["ends"]:
            notes.append(f"{name}: not proved that it ever ends")
    bad = any(f["severity"] == "error" or a.strict for f in found)
    if a.json:
        cli.number_problems(found, src)
        lines = src.split("\n")
        for f in found:
            n = f["line"]
            f["code_line"] = cli.hide(lines[n - 1].strip()) if 0 < n <= len(lines) else ""
        complete = bool(results) and not found and all(f["status"] == "proved" for f in functions)
        print(json.dumps(dict(file=a.file, ok=not bad, all_proved=complete, proofs_ran=bool(results),
                              rules_compared=False, problems=found, notes=notes, functions=functions,
                              touches=effects), indent=2, ensure_ascii=False))
    else:
        for f in found:
            cli.say(a.file, src, f["line"], f"{f['severity']}: {f['message']}")
            if f.get("hint"):
                print("  hint: " + f["hint"])
        for f in functions:
            why = f" ({f['reason']})" if f.get("reason") else ""
            print(f"{a.file}:{f['line']}: {f['name']}: {f['classification']}{why}")
        for t in effects:
            print(f"touches: {t['name']}: {', '.join(t['touches']) or 'nothing'}")
        for note in notes:
            print(f"note: {note}")
    return int(bad)
