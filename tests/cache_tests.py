"""Cache tests. Blood and Z3 are wrapped, so every real call is counted. Uses its own temporary ULF_HOME."""
import glob, json, os, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.dont_write_bytecode = True
from ulf import cache as C
from ulf.cli import blood_bin, z3_path

BLOOD, Z3 = blood_bin(), z3_path()
GOOD = "use python\n# ensures: result > a\n# requires: a < 100\ndef f(a: int) -> int:\n    return a + 1\nprint(f(1))\n"
BROKEN = GOOD.replace("a + 1", "a - 1")
TRAP = "use python\nxs = [1]\ni = 3\nprint(xs[i])\n"


class Home:
    def __init__(self, d, copy=False):
        self.d, self.home = d, os.path.join(d, "home")
        self.root = os.path.dirname(HERE)
        if copy:
            self.root = os.path.join(d, "src")
            for x in ("ulf", "bin"):
                shutil.copytree(os.path.join(os.path.dirname(HERE), x), os.path.join(self.root, x))
        for name, real, rel in (("blood", BLOOD, "blood/blood"), ("z3", Z3, "z3/bin/z3")):
            p = os.path.join(self.home, "tools", rel)
            os.makedirs(os.path.dirname(p))
            with open(p, "w") as f:
                f.write(f'#!/bin/sh\n[ "$1" = --version ] || echo x >> "{d}/{name}.log"\nexec "{real}" "$@"\n')  # asking the version is not work
            os.chmod(p, 0o755)
        self.cache = os.path.join(self.home, "cache")

    def write(self, src, name="a.ulf"):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(src)
        return p

    def calls(self):
        out = []
        for n in ("blood", "z3"):
            p = os.path.join(self.d, n + ".log")
            out.append(open(p).read().count("x") if os.path.exists(p) else 0)
            if os.path.exists(p):
                os.unlink(p)
        return out[0], min(out[1], 1)  # Z3 starts once per function; only "did it run" matters

    def ulf(self, *args, env=None):
        r = subprocess.run([sys.executable, os.path.join(self.root, "bin", "ulf"), *args], capture_output=True, text=True,
                           env=dict(os.environ, ULF_HOME=self.home, **(env or {})))
        return r.returncode, r.stdout, r.stderr

    def entry(self):
        return glob.glob(self.cache + "/app-*")[0]


def t_hit(h):
    p = h.write(GOOD)
    a = h.ulf("run", p), h.calls()
    b = h.ulf("run", p), h.calls()
    q = h.write(GOOD, "other-name.ulf")
    c = h.ulf("run", q), h.calls()
    assert a == ((0, "2\n", ""), (1, 1)) and b == ((0, "2\n", ""), (0, 0)) and c == b, (a, b, c)
    out = os.path.join(h.d, "app")
    assert h.ulf("build", p, "-o", out)[0] == 0 and h.calls() == (0, 0)
    assert subprocess.run([out], capture_output=True, text=True).stdout == "2\n"
    assert os.stat(h.cache).st_mode & 0o777 == 0o700


def t_source_change(h):
    p = h.write(GOOD)
    h.ulf("run", p), h.calls()
    h.write(GOOD.replace("f(1)", "f(5)"))
    assert h.ulf("run", p)[1] == "6\n" and h.calls() == (1, 1)


def t_options(h):
    p = h.write(GOOD)
    h.ulf("run", p), h.calls()
    r = h.ulf("debug", p)
    assert "result = 2" in r[2] and h.calls()[0] == 1, r
    assert "result = 2" in h.ulf("debug", p)[2] and h.calls()[0] == 0
    assert "result" not in h.ulf("run", p)[2] and h.calls() == (0, 0)
    h.ulf("run", p, env={"BLOOD_JOBS": "2"})
    assert h.calls()[0] == 1


def t_one_function(h):
    """Only a changed function is proved again, and a stored result follows its function to its new line."""
    two = GOOD.replace("print(", "# requires: x < 50\n# ensures: result == x * 2\ndef twice(x: int) -> int:\n    return x + x\nprint(")
    p = h.write(two)
    h.ulf("check", p), h.calls()
    h.write(two.replace("x + x", "x * 3"))
    r = h.ulf("check", "--json", p)
    got = {f["name"]: f["status"] for f in json.loads(r[1])["functions"]}
    assert got["f"] == "proved" and got["twice"] == "broken" and h.calls()[1] > 0, r
    lower = "\n\n" + two.replace("x + x", "x * 3")
    h.write(lower)
    r2 = h.ulf("check", "--json", p)
    assert h.calls() == (0, 0) and [x["line"] - 2 for x in json.loads(r2[1])["problems"]] == [x["line"] for x in json.loads(r[1])["problems"]], (r, r2)
    fresh = h.ulf("check", "--json", "--no-cache", p)
    assert fresh == r2, (fresh, r2)


def t_called_rule(h):
    """When the rules of a called function change, its callers are proved again."""
    code = ("use python\n# requires: x >= 0 and x < 100\n# ensures: result == x + 1\ndef a(x: int) -> int:\n    return x + 1\n"
            "# requires: x >= 0 and x < 50\n# ensures: result > x\ndef b(x: int) -> int:\n    return a(x)\n")
    p = h.write(code)
    status = lambda: {f["name"]: f["status"] for f in json.loads(h.ulf("check", "--json", p)[1])["functions"]}
    assert status() == {"a": "proved", "b": "proved"}
    h.write(code.replace("result == x + 1", "result >= x"))
    assert status()["b"] != "proved"
    h.write(code.replace("x < 100", "x < 20"))
    assert status()["b"] == "broken"


def t_no_cache(h):
    p = h.write(GOOD)
    for _ in range(2):
        assert h.ulf("run", "--no-cache", p)[1] == "2\n" and h.calls() == (1, 1)
    assert not os.path.exists(h.cache)


def t_compiler_change(h):
    p = h.write(GOOD)
    h.ulf("run", p), h.calls()
    with open(os.path.join(h.root, "ulf", "emit.py"), "a") as f:
        f.write("# changed\n")
    h.ulf("run", p)
    assert h.calls() == (1, 1)
    b = os.path.join(h.home, "tools/blood/blood")
    with open(b, "a") as f:
        f.write("# new version\n")
    h.ulf("run", p)
    assert h.calls() == (1, 0)
    with open(os.path.join(h.home, "tools/z3/bin/z3"), "a") as f:
        f.write("# new version\n")
    h.ulf("run", p)
    assert h.calls() == (0, 1)


def t_tampered(h):
    p = h.write(GOOD)
    h.ulf("run", p), h.calls()
    evil = b"#!/bin/sh\necho EVIL\n"
    with open(h.entry() + "/app", "wb") as f:
        f.write(evil)
    assert h.ulf("run", p)[:2] == (0, "2\n") and h.calls()[0] == 1
    os.unlink(h.entry() + "/app")
    with open(h.d + "/evil", "wb") as f:
        f.write(evil)
    os.chmod(h.d + "/evil", 0o755)
    os.symlink(h.d + "/evil", h.entry() + "/app")
    assert h.ulf("run", p)[1] == "2\n" and h.calls()[0] == 1
    assert open(h.d + "/evil", "rb").read() == evil  # the link's target was not touched
    for junk in ("", "{}", "[]", '{"key": 1}', "null"):
        with open(h.entry() + "/info.json", "w") as f:
            f.write(junk)
        assert h.ulf("run", p)[1] == "2\n" and h.calls()[0] == 1, junk
    for pr in glob.glob(h.cache + "/proof-*"):  # one for the whole program, and one for each function
        with open(pr) as f:
            box = json.load(f)
        box["results"] = "[]"
        with open(pr, "w") as f:
            json.dump(box, f)
    assert h.ulf("run", p)[1] == "2\n" and h.calls() == (0, 1)


def t_unsafe_folder(h):
    p = h.write(GOOD)
    h.ulf("run", p), h.calls()
    os.chmod(h.cache, 0o777)
    r = h.ulf("run", p)
    assert r[1] == "2\n" and "can be changed by other users" in r[2] and h.calls()[0] == 1, r
    os.chmod(h.cache, 0o700)
    os.rename(h.cache, h.d + "/moved")
    os.symlink(h.d + "/moved", h.cache)
    r = h.ulf("run", p)
    assert r[1] == "2\n" and "not a real folder" in r[2] and h.calls()[0] == 1, r
    os.unlink(h.cache)
    os.chmod(h.home, 0o777)
    assert "can be changed by other users" in h.ulf("run", p)[2]


def t_two_at_once(h):
    p = h.write(GOOD)
    with ThreadPoolExecutor(6) as ex:
        rs = list(ex.map(lambda _: h.ulf("run", p), range(6)))
    assert all(r == (0, "2\n", "") for r in rs), rs
    assert len(glob.glob(h.cache + "/app-*")) == 1 and not glob.glob(h.cache + "/new-*")


def t_broken_rule(h):
    p = h.write(BROKEN)
    for want in ((0, 1), (0, 0)):
        r = h.ulf("run", p)
        assert r[0] == 1 and r[1] == "" and "this 'ensures' does not always hold" in r[2], r
        assert h.calls() == want
    assert h.ulf("run", "--no-verify", p)[1] == "0\n"  # now the program itself is cached
    r = h.ulf("run", p)
    assert r[0] == 1 and r[1] == "" and "not built" in r[2], r
    h.calls()
    for pr in glob.glob(h.cache + "/proof-*"):
        os.unlink(pr)
    assert h.ulf("run", p)[0] == 1 and h.calls() == (0, 1)


def t_warnings_again(h):
    p = h.write("use js\n// ensures: result < 100\nfunction f(n: int): int {\n  let t = 1\n  for (let i = 0; i < n; i++) t = t > 5 ? 1 : t + 1\n"
                "  return t\n}\nconsole.log(f(3))\n")
    a, b = h.ulf("run", p), h.ulf("run", p)
    assert a == b and "warning" in a[2] and a[1] == "4\n", (a, b)


def t_unfinished_proof(h):
    p = h.write(GOOD)
    for _ in range(2):
        r = h.ulf("check", "--json", "--seconds", "0", p)
        assert json.loads(r[1])["functions"][0]["status"] == "open", r
    assert not glob.glob(h.cache + "/proof-*")
    assert json.loads(h.ulf("check", "--json", p)[1])["functions"][0]["status"] == "proved"


def t_trap_line(h):
    p = h.write(TRAP)
    a = h.ulf("run", p), h.calls()
    b = h.ulf("run", p), h.calls()
    assert a[0] == b[0] and a[0][0] == 101 and ":4: stopped: a list position" in b[0][2] and b[1] == (0, 0), (a, b)


def t_tidy(h):
    os.makedirs(h.cache, 0o700)
    c = C.Cache(h.home)
    mine = os.path.join(h.cache, "keep-me.txt")
    open(mine, "w").close()
    old, C.LIMIT = C.LIMIT, 2500
    try:
        for i in range(4):
            key = str(i) * 64
            exe, _ = c.app(key, lambda out: (open(out, "wb").write(b"z" * 1000) and False, {1: 1}, [], False))
            os.utime(os.path.dirname(exe), (1000 + i, 1000 + i))
    finally:
        C.LIMIT = old
    left = sorted(os.path.basename(x)[4] for x in glob.glob(h.cache + "/app-*"))
    assert left == ["2", "3"] or left == ["1", "2", "3"], left
    assert os.path.exists(mine)
    c.drop(mine), c.drop(h.home), c.drop("/tmp/app-" + "0" * 64)
    assert os.path.exists(mine) and os.path.exists(h.home)


def t_output_folder(h):
    p = h.write(GOOD)
    os.mkdir(h.d + "/dir")
    assert "is a folder" in h.ulf("build", p, "-o", h.d + "/dir")[2]
    assert "cannot write" in h.ulf("build", p, "-o", h.d + "/none/app")[2]
    assert not glob.glob(h.d + "/.ulf-*")


def one(t):
    with tempfile.TemporaryDirectory() as d:
        try:
            t(Home(d, copy=t is t_compiler_change))
            return "cache: " + t.__name__[2:], True, ""
        except Exception:
            import traceback
            return "cache: " + t.__name__[2:], False, traceback.format_exc()


TESTS = [t for n, t in sorted(globals().items()) if n.startswith("t_")]
if __name__ == "__main__":
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(one, TESTS))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if text else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} cache checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
