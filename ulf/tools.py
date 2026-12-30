"""Downloads the few outside tools ulf uses, at exact versions, into ~/.ulf/tools."""
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from .tree import UlfError

BLOOD = "https://github.com/anomalyco/blood/releases/download/v0.0.21/"
Z3 = "https://github.com/Z3Prover/z3/releases/download/z3-5.5.0/"
NODE = "https://nodejs.org/dist/v26.15.1/"
PYTHON = "https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"  # Python for packages from pip
PROGRAM = {"blood": "blood", "z3": "bin/z3", "python": "bin/python3", "node": "bin/node"}  # where the program sits inside its package
# (tool, system, machine): (address, sha256, size in MB)
FILES = {
    ("blood", "Darwin", "arm64"): (BLOOD + "blood-0.0.21-macos-arm64.tar.gz", "6e9ab48ee402bbec2d22ac5fcf414ab01d2fe5faec5a52c6204df1d299245f5a", 128),
    ("blood", "Linux", "arm64"): (BLOOD + "blood-0.0.21-linux-arm64.tar.gz", "6b64e1616218c160e4d42788cf559bff881f454b457e60e7df96f60ffa298870", 129),
    ("blood", "Linux", "x86_64"): (BLOOD + "blood-0.0.21-linux-x86_64.tar.gz", "d04da5052614a835d88a8b8f8e6a49d1a0351bdb8d20b0428f71d397247ab53c", 132),
    ("z3", "Darwin", "arm64"): (Z3 + "z3-5.5.0-arm64-osx-13.3.zip", "ee0afc8a316653cf3b81a6aeb715d69fe910b761465d2e9f0d8d42de2e6bc44b", 56),
    ("z3", "Linux", "arm64"): (Z3 + "z3-5.5.0-arm64-glibc-2.38.zip", "ea6cab8160d549d7e558f82f3ab0465ce2abb5d3acb53b2b846c44c02f1b9461", 67),
    ("z3", "Linux", "x86_64"): (Z3 + "z3-5.5.0-x64-glibc-2.43.zip", "fad139a681b8cbf5bb3a26e910238235b4a7a6e4dff592e76dc15321f128740e", 80),
    ("node", "Darwin", "arm64"): (NODE + "node-v26.15.1-darwin-arm64.tar.xz", "6c0bb15defe2f5ce840456c1fbb47a9e53a5783ae6a6da0014b73bb81f0d2d20", 31),
    ("node", "Linux", "arm64"): (NODE + "node-v26.15.1-linux-arm64.tar.xz", "47740c479c839dec174bfffccda8207540211c4d33031759fa168472f2fa6420", 34),
    ("node", "Linux", "x86_64"): (NODE + "node-v26.15.1-linux-x64.tar.xz", "382e7f8a496c242fcfa2063d23d7904cb5b0629a6cb059e26548f047511e41ae", 35),
    ("python", "Darwin", "arm64"): (PYTHON + "cpython-3.14.11%2B20261215-aarch64-apple-darwin-install_only_stripped.tar.gz", "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c", 24),
    ("python", "Linux", "arm64"): (PYTHON + "cpython-3.14.11%2B20261215-aarch64-unknown-linux-gnu-install_only_stripped.tar.gz", "0d5e1d3b73331d78d11d2d8653f20fb6efb1ac2fac62845cd7fdd87dc2da2758", 28),
    ("python", "Linux", "x86_64"): (PYTHON + "cpython-3.14.11%2B20261215-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz", "af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19", 33),
}


def unpack(path, to):
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            check_names(z.namelist())
            z.extractall(to)
            for i in z.infolist():  # zip files keep the "can run" flag, but Python does not restore it
                if (i.external_attr >> 16) & 0o111 and not i.is_dir():
                    os.chmod(os.path.join(to, i.filename), 0o755)
    else:
        with tarfile.open(path) as t:
            check_names([m.name for m in t.getmembers()])
            for m in t.getmembers():  # a link may point to another place inside the package, never outside it
                if m.issym() or m.islnk():
                    check_names([m.linkname if m.islnk() or m.linkname.startswith("/") else os.path.normpath(os.path.join(os.path.dirname(m.name), m.linkname))])
            t.extractall(to)


def check_names(names):
    if any(n.startswith("/") or ".." in n.split("/") for n in names):
        raise UlfError("the downloaded file has unsafe paths, so it was not used", 0, "setup")


def add(tool, home):
    machine = {"aarch64": "arm64", "AMD64": "x86_64"}.get(platform.machine(), platform.machine())
    if (tool, platform.system(), machine) not in FILES:
        raise UlfError(f"there is no ready-made {tool} for {platform.system()} {machine} yet", 0, "setup")
    url, sha, size = FILES[(tool, platform.system(), machine)]
    if not shutil.which("curl"):
        raise UlfError("downloading needs curl", 0, "setup")
    tools = os.path.join(home, "tools")
    os.makedirs(tools, exist_ok=True)
    print(f"downloading {tool} ({size} MB) from {url.split('/releases')[0].split('/dist')[0]}", flush=True)
    with tempfile.TemporaryDirectory(dir=tools, prefix="new-") as d:
        got = os.path.join(d, url.rsplit("/", 1)[1])
        flags = "-fL#" if sys.stderr.isatty() else "-fsSL"
        if subprocess.run(["curl", flags, "--retry", "4", "--retry-all-errors", "--connect-timeout", "20", "--proto", "=https", "--proto-redir", "=https", "-o", got, url]).returncode:
            raise UlfError("the download failed; check your internet connection and try again", 0, "setup")
        h = hashlib.sha256()
        with open(got, "rb") as f:
            for part in iter(lambda: f.read(1 << 20), b""):
                h.update(part)
        if h.hexdigest() != sha:
            raise UlfError("the downloaded file is not the one ulf expects (checksum differs), so it was not used", 0, "setup")
        out = os.path.join(d, "out")
        os.mkdir(out)
        unpack(got, out)
        inside = PROGRAM[tool]
        root = next((r for r, _, _ in os.walk(out) if os.path.isfile(os.path.join(r, inside))), None)
        if not root:
            raise UlfError(f"the downloaded file has no {tool} program in it", 0, "setup")
        final = os.path.join(tools, tool)
        if os.path.exists(final):  # the old copy goes away together with the temporary folder
            os.rename(final, os.path.join(d, "old"))
        os.rename(root, final)
    r = subprocess.run([os.path.join(final, inside), "--version"], capture_output=True, text=True)
    if r.returncode:
        raise UlfError(f"{tool} was installed but does not start: {r.stderr[:300]}", 0, "setup")
    print(f"installed {r.stdout.splitlines()[0]}")
    return 0
