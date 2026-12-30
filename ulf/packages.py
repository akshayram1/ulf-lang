"""ulf add numpy, ulf add npm:semver: packages for one project, at exact versions.

ulf.lock (keep it with the source) says what the project uses, with checksums. ulf_packages/ (made again from ulf.lock at any time) holds the files:
python/ and node_modules/. pip and npm do the work; they come with the Python and Node in ~/.ulf/tools. No package may run code while it is installed."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile

from .tools import FILES, PROGRAM, add as add_tool
from .tree import UlfError

LOCK, DIR = "ulf.lock", "ulf_packages"
PIP = re.compile(r"(?:pip:)?([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)(?:==([A-Za-z0-9.!+]+))?")
NPM = re.compile(r"npm:((?:@[a-z0-9~-][a-z0-9._~-]*/)?[a-z0-9~-][a-z0-9._~-]*)(?:@([A-Za-z0-9.^~+-]+))?")
OTHER = {"cv2": "opencv-python", "sklearn": "scikit-learn", "PIL": "pillow", "yaml": "pyyaml", "bs4": "beautifulsoup4", "dotenv": "python-dotenv",
         "dateutil": "python-dateutil"}  # packages with another name than their import


def home(): return os.environ.get("ULF_HOME") or os.path.expanduser("~/.ulf")


def tool(name): return os.path.join(home(), "tools", name, *PROGRAM[name].split("/"))


def fail(text): raise UlfError(text, 0, "setup")


def plain(name): return re.sub(r"[-_.]+", "-", name).lower()


def project(folder):
    """The nearest folder with an ulf.lock, here or above."""
    at = os.path.abspath(folder)
    while not os.path.isfile(os.path.join(at, LOCK)):
        if at == os.path.dirname(at):
            return None
        at = os.path.dirname(at)
    return at


def load(root):
    try:
        with open(os.path.join(root, LOCK), encoding="utf-8") as f:
            lock = json.load(f)
        if lock["ulf_lock"] != 1:
            fail(f"{LOCK} was made by a newer ulf")
        for p in lock.get("python", {}).get("packages", []):  # these become a line for pip
            if not PIP.fullmatch(f"{p['name']}=={p['version']}") or not p["files"] or not all(re.fullmatch("[0-9a-f]{64}", h) for h in p["files"].values()):
                raise ValueError(p["name"])
        for at, p in lock.get("npm", {}).get("packages", {}).items():
            if at and not good(p):
                raise ValueError(at)
        return lock
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        fail(f"{os.path.join(root, LOCK)} is damaged ({e}). Take the version from before the change")


def good(p):
    """Does npm check this package against a checksum?"""
    return p.get("inBundle") or not p.get("link") and str(p.get("resolved", "")).startswith(("https://", "http://127.0.0.1:")) and p.get("integrity")


def mark(lock, part): return hashlib.sha256(json.dumps([lock[part], pyversion() if part == "python" else 0], sort_keys=True).encode()).hexdigest()


def pyversion(): return re.search(r"cpython-(\d+\.\d+)", next(v[0] for k, v in FILES.items() if k[0] == "python")).group(1)


def state(root):
    try:
        with open(os.path.join(root, DIR, "ulf.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def ready(folder, lang):
    """The folder with the packages that ulf installed for this project, or None if it has no ulf.lock with packages of this language."""
    root, part = project(folder), "python" if lang == "python" else "npm"
    lock = load(root) if root else {}
    if part not in lock:
        return None
    if state(root).get(part) != mark(lock, part) or not os.path.exists(tool("python" if part == "python" else "node")):
        raise UlfError(f"the packages in {LOCK} are not installed here, or it changed. Run 'ulf add' in {root}", 0, "import")
    return os.path.join(root, DIR, "python" if part == "python" else "node_modules")


def run(cmd, cwd, env=None, quiet=False):
    r = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, **(env or {})), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        said = [x for x in r.stderr.decode("utf-8", "replace").splitlines() if x.strip() and "A complete log" not in x and "[notice]" not in x]
        fail("the packages could not be installed; nothing was changed. " + os.path.basename(cmd[0]) + " says:\n  " + "\n  ".join(said[-12:]))
    return r.stdout.decode("utf-8", "replace")


def pip(d, *args):
    env = {"PYTHONPATH": "", "PYTHONNOUSERSITE": "1", "PIP_REQUIRE_VIRTUALENV": "0", "PIP_USER": "0"}
    return run([tool("python"), "-s", "-m", "pip", "install", "--quiet", "--no-input", "--disable-pip-version-check", "--ignore-installed", "--only-binary", ":all:", *args], d, env)


def npm(d, *args):
    cli = os.path.join(home(), "tools", "node", "lib", "node_modules", "npm", "bin", "npm-cli.js")
    path = os.path.dirname(tool("node")) + os.pathsep + os.environ.get("PATH", "")
    return run([tool("node"), cli, *args, "--ignore-scripts", "--allow-git=none", "--no-audit", "--no-fund", "--no-update-notifier", "--no-global", "--include=optional", "--install-strategy=hoisted"], d, {"PATH": path})


def wheels(name, version):
    """The files of this version for the other computers that ulf knows, so that one ulf.lock works for a whole team."""
    r = subprocess.run(["curl", "-fsSL", "--max-time", "30", "--proto", "=https", "--proto-redir", "=https", f"https://pypi.org/pypi/{plain(name)}/{version}/json"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        files = json.loads(r.stdout)["urls"]
    except (ValueError, KeyError):
        return {}
    tag = "cp" + pyversion().replace(".", "")
    fits = re.compile(rf"-(?:{tag}-{tag}|cp3\d+-abi3|(?:py2\.)?py3-none)-(?:any|macosx\w*(?:arm64|universal2)|[\w.]*manylinux[\w.]*(?:x86_64|aarch64)[\w.]*)\.whl$")
    return {f["filename"]: f["digests"]["sha256"] for f in files if fits.search(f["filename"])}


def solve_python(lock, new, d):
    """Choose versions. What is locked already stays as it is, unless it is named again."""
    old = lock.get("python", {"wanted": [], "packages": []})
    names = {plain(n) for n, _ in new}
    wanted = [w for w in old["wanted"] if plain(PIP.fullmatch(w).group(1)) not in names] + [n + (f"=={v}" if v else "") for n, v in new]
    keep = os.path.join(d, "keep.txt")
    with open(keep, "w", encoding="utf-8") as f:
        f.write("".join(f"{p['name']}=={p['version']}\n" for p in old["packages"] if plain(p["name"]) not in names))
    report = json.loads(pip(d, "--dry-run", "--report", "-", "-c", keep, "--", *wanted))
    before, packages = {(p["name"], p["version"]): p for p in old["packages"]}, []
    for x in report["install"]:
        name, version, info = plain(x["metadata"]["name"]), x["metadata"]["version"], x["download_info"]
        sha = info.get("archive_info", {}).get("hashes", {}).get("sha256")
        if not sha:
            fail(f"there is no checksum for {name}, so it was not used")
        from urllib.parse import unquote, urlsplit
        url = urlsplit(info["url"])
        files = dict((before.get((name, version)) or {}).get("files") or (wheels(name, version) if url.hostname == "files.pythonhosted.org" else {}))
        files[unquote(url.path.rsplit("/", 1)[1])] = sha
        needs = sorted({plain(re.match(r"[\w.-]+", r).group()) for r in x["metadata"].get("requires_dist", [])})
        packages.append({"name": name, "version": version, "needs": needs, "files": dict(sorted(files.items()))})
    have = {p["name"] for p in packages}
    for p in packages:
        p["needs"] = [n for n in p["needs"] if n in have]
    return {"wanted": sorted(wanted), "packages": sorted(packages, key=lambda p: p["name"])}


def get_python(part, d):
    need, to = os.path.join(d, "need.txt"), os.path.join(d, "python")
    with open(need, "w", encoding="utf-8") as f:
        for p in part["packages"]:
            f.write(f"{p['name']}=={p['version']}" + "".join(f" --hash=sha256:{h}" for h in p["files"].values()) + "\n")
    os.mkdir(to)
    pip(d, "--no-deps", "--require-hashes", "--target", to, "-r", need)


def get_npm(old, new, d):
    """With new packages, npm chooses versions and changes the list. Without, it installs exactly the list."""
    old = old or {"wanted": {}, "packages": {}}
    root = {"name": "ulf-packages", "private": True, "dependencies": old["wanted"]}
    with open(os.path.join(d, "package.json"), "w", encoding="utf-8") as f:
        json.dump(root, f)
    if old["packages"]:
        with open(os.path.join(d, "package-lock.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "ulf-packages", "lockfileVersion": 3, "requires": True, "packages": old["packages"]}, f)
    if new:
        npm(d, "install", "--save-exact", *[f"{n}@{v or 'latest'}" for n, v in new])
    else:
        npm(d, "ci")
    with open(os.path.join(d, "package-lock.json"), encoding="utf-8") as f:
        packages = json.load(f)["packages"]
    with open(os.path.join(d, "package.json"), encoding="utf-8") as f:
        wanted = json.load(f)["dependencies"]
    bad = [at for at, p in packages.items() if at and not good(p)]
    if bad:
        fail(f"there is no checksum for {bad[0].split('node_modules/')[-1]}, so it was not used")
    os.makedirs(os.path.join(d, "node_modules"), exist_ok=True)
    return {"wanted": wanted, "packages": packages}


def write(path, text):
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(path + ".new", path)


def shown(lock):
    out = {("pip", p["name"]): p["version"] for p in lock.get("python", {}).get("packages", [])}
    out.update({("npm", at.split("node_modules/")[-1]): p["version"] for at, p in lock.get("npm", {}).get("packages", {}).items() if at and "version" in p})
    return out


def install(specs, folder):
    """specs: what the user typed. None at all: everything in ulf.lock."""
    pips, npms = [], []
    for s in specs:
        m = NPM.fullmatch(s) if s.startswith("npm:") else PIP.fullmatch(s)
        if not m:
            fail(f"'{s}' is not a package name. Write it like numpy, numpy==2.6.0, npm:semver or npm:semver@7.8.6")
        (npms if s.startswith("npm:") else pips).append(m.groups())
    root = project(folder)
    if not root and not specs:
        fail(f"there is no {LOCK} here or above. Name a package, like: ulf add numpy")
    root = root or os.path.abspath(folder)
    lock = load(root) if os.path.exists(os.path.join(root, LOCK)) else {"ulf_lock": 1}
    base, now = os.path.join(root, DIR), state(root)
    if os.path.isdir(base) and not now and os.listdir(base):
        fail(f"{base} was not made by ulf, so it was left alone. Rename it first")
    todo = [(part, new) for part, new in (("python", pips), ("npm", npms)) if new or part in lock and now.get(part) != mark(lock, part)]
    for part, _ in todo:
        name = "python" if part == "python" else "node"
        if not os.path.exists(tool(name)):
            add_tool(name, home())
    if not todo:
        print("everything in ulf.lock is installed")
        return 0
    before, lock = shown(lock), dict(lock)
    os.makedirs(base, exist_ok=True)
    if not now:  # from here on the folder belongs to ulf
        write(os.path.join(base, "ulf.json"), '{"by": "ulf"}\n')
        write(os.path.join(base, ".gitignore"), "*\n")
    with tempfile.TemporaryDirectory(dir=base, prefix="new-") as d:
        made = []
        for part, new in todo:
            print(f"installing {'pip' if part == 'python' else 'npm'} packages into {base}", flush=True)
            at = os.path.join(d, part)
            os.mkdir(at)
            if part == "python":
                if new:
                    lock[part] = solve_python(lock, new, at)
                get_python(lock[part], at)
            else:
                lock[part] = get_npm(lock.get(part), new, at)
            made.append((part, os.path.join(at, "python" if part == "python" else "node_modules")))
        # All of it is there, so now it can take the place of the old one.
        for part, new_dir in made:
            final = os.path.join(base, os.path.basename(new_dir))
            marks = {k: v for k, v in state(root).items() if k != part}
            write(os.path.join(base, "ulf.json"), json.dumps(marks) + "\n")  # stopped in the middle: 'not installed'
            if os.path.exists(final):
                os.rename(final, os.path.join(d, "old-" + part))
            os.rename(new_dir, final)
        if specs:
            write(os.path.join(root, LOCK), json.dumps(lock, indent=1, sort_keys=True) + "\n")
        write(os.path.join(base, "ulf.json"), json.dumps(dict(state(root), by="ulf", **{part: mark(lock, part) for part, _ in made})) + "\n")
    after = shown(lock)
    for (kind, name), v in sorted(after.items()):
        was = before.get((kind, name))
        if was != v:
            print(f"  {kind} {name} {v}" + (f" (was {was})" if was else ""))
    for (kind, name), v in sorted(before.items()):
        if (kind, name) not in after:
            print(f"  {kind} {name} {v} is gone")
    scripts = sorted({at.split("node_modules/")[-1] for at, p in lock.get("npm", {}).get("packages", {}).items() if p.get("hasInstallScript")}) if npms else []
    if scripts:
        print(f"note: {', '.join(scripts)} wanted to run a script while it was installed. ulf does not allow that, so it may not work")
    print("done. Packages are trusted, not proved, and can do everything your user account can." + (f" Keep {LOCK} with your source." if specs else ""))
    return 0
