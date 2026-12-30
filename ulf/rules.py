"""Did the rules change? Compares a file with an earlier version, so nobody passes a check by editing the rule."""
import re

from .fits import ruled_in
from .front import parse, where
from .touch import said
from .tree import ALIASES, RULED, UlfError, shown, tname

KINDS = ("requires", "ensures")  # an invariant is only a helper for the prover, so it may change freely


def fields_text(struct, lang):
    """The fields of a type, with their names in JSON where those differ: another name there is another promise."""
    return ", ".join(shown(a) + (f' ("{struct.in_json(a)}" in JSON)' if struct.labels.get(a, a) != a else "") + f": {tname(t, lang)}" for a, t, _ in struct.fields)


def promises(src):
    """{function: (how it is called, its line, {kind: [rule text]})}, even if the code has type mistakes."""
    lines, out = src.split("\n"), {}
    funcs, _, _, types = parse(src)
    for f in funcs:
        rules = {k: [] for k in KINDS}
        for kind, _, line in f.requires + f.ensures:
            text = re.sub(r"^\s*(#|//)\s*\w+\s*:", "", lines[line - 1])
            rules[kind].append(" ".join(text.split()))
        rules["always"] = [n for t in [t for _, t in f.params] + [f.ret] for n in ruled_in(t, types)]  # types with rules of their own
        rules["touches"] = f.touches and f.touches[0]
        params = ", ".join(f"{re.sub(r'__u[0-9]+$', '', p)}: {tname(t, f.lang)}" for p, t in f.params)
        used, todo = {}, [t for _, t in f.params] + [f.ret]
        while todo:  # the fields of a type are part of the promise too
            for name in re.findall(r"rec:(\w+)", todo.pop()):
                if name not in used:
                    used[name] = fields_text(types[name], f.lang)
                    todo += [t for _, t, _ in types[name].fields]
        params += "".join(f"; {shown(n)} has {v}" for n, v in sorted(used.items()))
        file = where(src, f.line)[0]
        out[(file and file + ": ") + shown(f.name)] = (f"{f.lang} ({params}) -> {tname(f.ret, f.lang)}", f.line, rules)
    return out


def type_rules(src):
    """{type: (its line, what it is made of, [text of its 'always' rules])}. A second name without rules is in it too."""
    lines, out = src.split("\n"), {}
    types = parse(src)[3]
    for core in list(ALIASES) + [n for n in types if n not in ALIASES]:
        r = RULED.get(core)
        texts = [" ".join(re.sub(r"^\s*(#|//)\s*\w+\s*:", "", lines[line - 1]).split()) for _, _, line in r.rules] if r else []
        file = where(src, r.line)[0] if r else None
        made = "" if not r else tname(r.base, r.lang) if r.base else fields_text(types[core], r.lang)
        if r and r.up:
            made += f" ({shown(r.up)})"
        out[core] = ((file and file + ": " or "") + shown(core), r.line if r else 0, made, texts)
    return out


def added(old_src, new_src):
    """[(function, rule)] for every rule the earlier version did not have. Fine, but the owner should see them."""
    old, new = promises(old_src), promises(new_src)
    was, now = type_rules(old_src), type_rules(new_src)
    return [(name, f"always: {t}") for core, (name, _, _, texts) in now.items() for t in texts if t not in (was[core][3] if core in was else [])] + [(name, f"{k}: {r}") for name, (_, _, rules) in new.items() for k in KINDS for r in rules[k]
            if r not in (old[name][2][k] if name in old else [])] + [
        (name, f"touches: {said(rules['touches'])}") for name, (_, _, rules) in new.items() if rules["touches"] is not None and (name not in old or rules["touches"] != old[name][2]["touches"])]


def changes(old_src, new_src):
    """[(line, message)] for every promise that is weaker or different than before. Added 'ensures' rules are fine."""
    try:
        old = promises(old_src)
    except UlfError as e:
        raise UlfError(f"the earlier version cannot be read: line {e.line}: {e.msg}", 0, "baseline")
    new, out = promises(new_src), []
    for name, (sig, _, rules) in old.items():
        if name not in new:
            if rules["touches"] is not None or any(rules.values()):
                out.append((0, f"'{name}' had rules, and is gone"))
            continue
        sig2, line, rules2 = new[name]
        if (any(v for k, v in rules.items() if k != "touches") or rules2["always"]) and sig2 != sig:
            out.append((line, f"'{name}' is called differently now: it was {sig}, and is {sig2}. Its rules may not mean the same"))
        may, may2 = rules["touches"], rules2["touches"]
        if may is not None and may2 is None:
            out.append((line, f"'{name}' lost a rule: touches: {said(may)}"))
        elif may is not None and may2 - may:
            out.append((line, f"'{name}' may touch more than before: {said(may2 - may)}. The rule was: touches: {said(may)}"))
        out += [(line, f"'{name}' lost a rule: ensures: {r}") for r in rules["ensures"] if r not in rules2["ensures"]]
        out += [(line, f"'{name}' accepts less than before: requires: {r}") for r in rules2["requires"] if r not in rules["requires"]]
    was, now = type_rules(old_src), type_rules(new_src)
    for core, (name, _, made, texts) in was.items():
        if core not in now:
            if texts:
                out.append((0, f"the type '{name}' had rules, and is gone"))
            continue
        _, line, made2, texts2 = now[core]
        out += [(line, f"the type '{name}' lost a rule: always: {t}") for t in texts if t not in texts2]
        out += [(line, f"the type '{name}' accepts less than before: always: {t}") for t in texts2 if t not in texts]
        if texts and texts2 and made != made2:
            out.append((line, f"the type '{name}' was made of {made}, and now of {made2}. Its rules may not mean the same"))
    return out
