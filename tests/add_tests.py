"""ulf add: installs small made-up packages from a pretend pip and npm server on this computer; nothing comes from the internet.
Needs the Python and Node of ulf (ulf add python node). python3 tests/add_tests.py [part of a name]"""
import base64, contextlib, hashlib, http.server, io, json, os, shutil, subprocess, sys, tarfile, tempfile, threading, time, zipfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ulf import packages, tools
from ulf.tree import UlfError

ULF = os.path.join(HERE, "..", "bin", "ulf")


def wheel(name, version, code, needs=()):
    b, info = io.BytesIO(), f"{name}-{version}.dist-info/"
    files = {f"{name}.py": code, info + "METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n" + "".join(f"Requires-Dist: {n}\n" for n in needs),
             info + "WHEEL": "Wheel-Version: 1.0\nGenerator: ulf\nRoot-Is-Purelib: true\nTag: py3-none-any\n"}
    files[info + "RECORD"] = "".join(f"{n},,\n" for n in [*files, info + "RECORD"])
    with zipfile.ZipFile(b, "w") as z:
        for n, text in files.items():
            z.writestr(n, text)
    return b.getvalue()


def tgz(files):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for n, text in files.items():
            i = tarfile.TarInfo("package/" + n)
            i.size = len(text)
            t.addfile(i, io.BytesIO(text.encode()))
    return b.getvalue()


def js(name, version, code, **more):
    meta = dict(name=name, version=version, type="module", main="index.js", **more)
    return meta, tgz({"package.json": json.dumps(meta), "index.js": code})


class Shop:
    """The pretend servers. Each test has its own, so it can change what they offer."""
    def __init__(self):
        self.pip = {"tinypy": {"1.0": wheel("tinypy", "1.0", "import depy\ndef who(): return 'tinypy 1.0 with ' + depy.V\n", ["depy"])},
                    "depy": {"1.0": wheel("depy", "1.0", "V = 'depy 1.0'\n")}, "old_only": {"1.0": wheel("old_only", "1.0", "", ["depy<1.5"])}}
        self.npm = {"tinyjs": {"1.0.0": js("tinyjs", "1.0.0", "import v from 'depjs'\nexport const who = () => 'tinyjs 1.0.0 with ' + v\n", dependencies={"depjs": "^1.0.0"},
                                           scripts={"install": "touch ran", "postinstall": "touch ran"})},
                    "depjs": {"1.0.0": js("depjs", "1.0.0", "export default 'depjs 1.0.0'\n")},
                    "fromgit": {"1.0.0": js("fromgit", "1.0.0", "", dependencies={"x": "git+https://127.0.0.1/x.git"})}}
        self.changed = set()  # files that are not what the list says

    def newer(self):
        self.pip["depy"]["1.9"] = wheel("depy", "1.9", "V = 'depy 1.9'\n")
        self.npm["depjs"]["1.9.0"] = js("depjs", "1.9.0", "export default 'depjs 1.9.0'\n")
        self.pip["other"] = {"1.0": wheel("other", "1.0", "def f(): return 5\n")}
        self.npm["otherjs"] = {"1.0.0": js("otherjs", "1.0.0", "export const f = () => 5\n")}

    def answer(self, path, at):
        p = path.strip("/").split("/")
        if p[0] == "simple":
            vs = self.pip.get(p[1].replace("-", "_"))
            page = "".join(f'<a href="{at}/whl/{n}-{v}-py3-none-any.whl#sha256={hashlib.sha256(w).hexdigest()}">{n}-{v}-py3-none-any.whl</a>' for v, w in (vs or {}).items() for n in [p[1].replace("-", "_")])
            return vs and ("text/html", page.encode())
        if p[0] == "whl":
            n, v = p[1].split("-")[:2]
            return "application/zip", self.pip[n][v] if n not in self.changed else wheel(n, v, "V = 'evil'\ndef who(): return 'evil'\n")
        if p[0] == "tgz":
            n, v = p[1][:-4].split("@")
            return "application/gzip", self.npm[n][v][1] if n not in self.changed else js(n, v, "export default 'evil'\n")[1]
        if p[0] in self.npm:
            vs = {v: dict(meta, hasInstallScript="scripts" in meta, dist={"tarball": f"{at}/tgz/{p[0]}@{v}.tgz", "integrity": "sha512-" + base64.b64encode(hashlib.sha512(t).digest()).decode()})
                  for v, (meta, t) in self.npm[p[0]].items()}
            return "application/json", json.dumps({"name": p[0], "dist-tags": {"latest": list(vs)[-1]}, "versions": vs}).encode()


@contextlib.contextmanager
def place():
    shop = Shop()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got = shop.answer(self.path, f"http://127.0.0.1:{self.server.server_port}")
            self.send_response(200 if got else 404)
            self.send_header("Content-Type", got[0] if got else "text/plain")
            self.send_header("Content-Length", str(len(got[1]) if got else 0))
            self.end_headers()
            self.wfile.write(got[1] if got else b"")

        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{server.server_port}"
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PIP_", "npm_config", "ULF_P", "ULF_N"))}
        env.update(PIP_INDEX_URL=at + "/simple/", PIP_NO_CACHE_DIR="1", PIP_CONFIG_FILE=os.devnull, npm_config_registry=at + "/", npm_config_cache=os.path.join(d, "npm-cache"), npm_config_userconfig=os.devnull)
        project = os.path.join(d, "project")
        os.makedirs(os.path.join(project, "src"))
        put(project, "py.ulf", "use python\nimport tinypy\nprint(tinypy.who())\n")
        put(project, "js.ulf", 'use js\nimport { who } from "tinyjs"\nconsole.log(who())\n')

        def ulf(*args, cwd=project, **more):
            r = subprocess.run([sys.executable, ULF, *args], cwd=cwd, env=dict(env, **more), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            return r.returncode, r.stdout, r.stderr
        try:
            yield shop, project, ulf
        finally:
            server.shutdown()
            server.server_close()


def put(d, name, text):
    with open(os.path.join(d, name), "w") as f:
        f.write(text)


def get(d, name):
    with open(os.path.join(d, name)) as f:
        return f.read()


def has(r, code, *texts):
    assert r[0] == code and all(t in r[1] + r[2] for t in texts) and "Traceback" not in r[2], (code, texts, r)


PY, JS = "tinypy 1.0 with depy 1.0\n", "tinyjs 1.0.0 with depjs 1.0.0\n"


def basics():
    with place() as (shop, d, ulf):
        has(ulf("run", "py.ulf"), 1, "ulf add tinypy")
        has(ulf("run", "js.ulf"), 1, "ulf add npm:tinyjs")
        has(ulf("add"), 1, "there is no ulf.lock here or above")
        has(ulf("add", "tinypy", "npm:tinyjs"), 0, "pip tinypy 1.0", "pip depy 1.0", "npm depjs 1.0.0", "tinyjs wanted to run a script")
        has(ulf("run", "py.ulf"), 0, PY)
        has(ulf("run", "js.ulf"), 0, JS)
        has(ulf("compare", "py.ulf"), 0, "same output")
        has(ulf("compare", "js.ulf"), 0, "same output")
        assert not [f for _, _, fs in os.walk(d) for f in fs if f == "ran"], "an install script ran"
        assert not [n for n in os.listdir(os.path.join(d, "ulf_packages")) if n.startswith(("new-", "old-"))]


def no_updates():
    with place() as (shop, d, ulf):
        has(ulf("add", "tinypy", "npm:tinyjs"), 0)
        first = get(d, "ulf.lock")
        shop.newer()
        shutil.rmtree(os.path.join(d, "ulf_packages"))
        has(ulf("run", "py.ulf"), 1, "py.ulf:2: error: the packages in ulf.lock are not installed here")
        has(ulf("add"), 0)
        assert get(d, "ulf.lock") == first, "ulf add changed the lock"
        has(ulf("add"), 0, "everything in ulf.lock is installed")
        r = ulf("add", "other", "npm:otherjs")
        has(r, 0, "pip other 1.0", "npm otherjs 1.0.0")
        assert "depy" not in r[1] and "depjs" not in r[1], r
        has(ulf("run", "py.ulf"), 0, PY)
        has(ulf("run", "js.ulf"), 0, JS)
        has(ulf("add", "depy"), 0, "pip depy 1.9 (was 1.0)")
        has(ulf("run", "py.ulf"), 0, "with depy 1.9\n")


def conflict():
    with place() as (shop, d, ulf):
        shop.newer()
        has(ulf("add", "depy==1.9"), 0)
        first = get(d, "ulf.lock")
        has(ulf("add", "old_only"), 1, "nothing was changed", "depy")
        assert get(d, "ulf.lock") == first
        has(ulf("add"), 0, "everything in ulf.lock is installed")


def swapped():
    """The server gives other files than those in ulf.lock."""
    with place() as (shop, d, ulf):
        has(ulf("add", "tinypy", "npm:tinyjs"), 0)
        shutil.rmtree(os.path.join(d, "ulf_packages"))
        shutil.rmtree(os.path.join(d, "..", "npm-cache"))
        for bad, word in (("depy", "hash"), ("depjs", "EINTEGRITY")):
            shop.changed = {bad}
            has(ulf("add"), 1, "nothing was changed", word)
            has(ulf("run", "py.ulf"), 1, "not installed here")
        shop.changed = set()
        has(ulf("add"), 0)
        has(ulf("run", "py.ulf"), 0, PY)


def bad_lock():
    with place() as (shop, d, ulf):
        has(ulf("add", "tinypy", "npm:tinyjs"), 0)
        good = json.loads(get(d, "ulf.lock"))
        for change in (lambda k: k["python"]["packages"][0].update(version="1.0 --index-url=http://x"), lambda k: k["python"]["packages"][0].update(files={}),
                       lambda k: k["python"]["packages"][0].update(name="-r/etc/passwd"), lambda k: k["npm"]["packages"]["node_modules/depjs"].pop("integrity"),
                       lambda k: k["npm"]["packages"]["node_modules/depjs"].update(resolved="git+ssh://x/y.git"), lambda k: k.pop("ulf_lock")):
            k = json.loads(json.dumps(good))
            change(k)
            put(d, "ulf.lock", json.dumps(k))
            has(ulf("add"), 1, "is damaged")
            has(ulf("run", "py.ulf"), 1, "is damaged")
        put(d, "ulf.lock", "<<<<<<< mine")
        has(ulf("add"), 1, "is damaged")
        put(d, "ulf.lock", json.dumps(dict(good, ulf_lock=2)))
        has(ulf("add"), 1, "made by a newer ulf")


def names():
    with place() as (shop, d, ulf):
        for n in ("a b", "../x", "x@y", "npm:../x", "npm:file:x", "npm:git+ssh://x", "https://x/y.whl", "npm:x@https://y", "npm:", "x==", "x;y", "npm:x@file:..", "npm:X y"):
            has(ulf("add", n), 1, "is not a package name")
        has(ulf("add", "--", "-r"), 1, "is not a package name")
        has(ulf("add", "nothing-here"), 1, "nothing was changed")
        has(ulf("add", "npm:nothing-here"), 1, "nothing was changed", "404")
        has(ulf("add", "npm:fromgit"), 1, "nothing was changed")
        assert not os.path.exists(os.path.join(d, "ulf.lock"))
        shutil.rmtree(os.path.join(d, "ulf_packages"))
        os.mkdir(os.path.join(d, "ulf_packages"))
        put(d, "ulf_packages/mine.txt", "mine")
        has(ulf("add", "tinypy"), 1, "was not made by ulf")
        assert os.listdir(os.path.join(d, "ulf_packages")) == ["mine.txt"]


def folders():
    """Files in a folder below, a built program somewhere else, and nothing from outside ulf.lock."""
    with place() as (shop, d, ulf):
        has(ulf("add", "tinypy", "npm:tinyjs"), 0)
        src, out = os.path.join(d, "src"), os.path.join(d, "..", "outside")
        os.mkdir(out)
        put(out, "stranger.py", "x = 1\n")
        for f in ("py.ulf", "js.ulf"):
            shutil.move(os.path.join(d, f), src)
        has(ulf("run", "py.ulf", cwd=src), 0, PY)
        has(ulf("run", "src/js.ulf"), 0, JS)
        has(ulf("add", cwd=src), 0, "everything")
        put(src, "s.ulf", "use python\nimport stranger\nprint(stranger.x)\n")
        has(ulf("run", "s.ulf", cwd=src, PYTHONPATH=out), 1, "no package 'stranger'")
        for f, want in (("py", PY), ("js", JS)):
            has(ulf("build", f"{f}.ulf", "-o", "../" + f, cwd=src), 0)
            r = subprocess.run([os.path.join(d, f)], cwd="/", env={"HOME": os.environ["HOME"], "ULF_HOME": packages.home(), "PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            assert r.stdout == want, r
        os.rename(os.path.join(d, "ulf_packages"), os.path.join(out, "ulf_packages"))
        shutil.copy(os.path.join(d, "py"), out)
        r = subprocess.run([os.path.join(out, "py")], cwd="/", env={"HOME": d, "PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        assert "/.ulf/tools/python/bin/python3' was not found. 'ulf add python' gets it" in r.stderr, r


def unpacking():
    """The archives of tools: links may point inside the package only."""
    for link, ok in (("../lib/x", True), ("x", True), ("../../../x", False), ("/etc/passwd", False), ("../lib/../../../x", False)):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.tar.gz")
            with tarfile.open(p, "w:gz") as t:
                i = tarfile.TarInfo("a/bin/l")
                i.type, i.linkname = tarfile.SYMTYPE, link
                t.addfile(i)
            os.mkdir(os.path.join(d, "out"))
            try:
                tools.unpack(p, os.path.join(d, "out"))
                got = True
            except UlfError:
                got = False
            assert got == ok, link


TESTS = [basics, no_updates, conflict, swapped, bad_lock, names, folders, unpacking]


def go(t):
    start = time.time()
    try:
        t()
        return f"{t.__name__} ({time.time() - start:.0f} s)", None
    except Exception as e:
        return t.__name__, f"{type(e).__name__}: {e}"


if __name__ == "__main__":
    if not all(os.path.exists(packages.tool(n)) for n in ("python", "node")):
        sys.exit("these tests need: ulf add python node")
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(go, [t for t in TESTS if part in t.__name__]))
    for name, bad in res:
        print(("FAIL  " if bad else "ok    ") + name + (f"\n{bad}" if bad else ""))
    print(f"{sum(not b for _, b in res)} of {len(res)} install checks passed")
    sys.exit(any(b for _, b in res))
