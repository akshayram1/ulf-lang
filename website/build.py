"""Refresh demos, real command output and the source download. Run with Python 3.9+."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from urllib.parse import urlsplit

# Set it to the public address before deploying, so shared links get their picture.
SITE_URL = os.environ.get("SITE_URL", "https://ulf.akshaychame2.workers.dev")

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
EXAMPLES = SITE / "examples"
WASM = SITE / "wasm"


def asset_version(filename):
    return hashlib.sha256((SITE / filename).read_bytes()).hexdigest()[:12]


def render_html(site_url):
    if site_url:
        url = urlsplit(site_url)
        if (url.scheme not in ("https", "http") or not url.hostname or url.username
                or url.query or url.fragment or any(c.isspace() or c in '<>"&' for c in site_url)):
            raise ValueError("SITE_URL must be a full HTTP(S) base URL")
        site_url = site_url.rstrip("/") + "/"
    # Keep the tab content and its recordings together, even on a cold first load.
    files = [SITE / name for name in ("cli.json", "benchmarks.txt", "bench-code.json",
                                     "wasm/arcade.wasm.proof.json")]
    files.extend(sorted(EXAMPLES.glob("*.ulf")))
    data = {str(p.relative_to(SITE)): p.read_text() for p in files}
    payload = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    args = [ROOT / "bin/ulf", "run", "site.ulf", "--", site_url,
            asset_version("style.css"), asset_version("app.js"), payload, asset_version("panels.mjs")]
    result = subprocess.run(args, cwd=SITE, stdout=subprocess.PIPE, check=True)
    if not result.stdout.startswith(b"<!doctype html>") or not result.stdout.rstrip().endswith(b"</html>"):
        raise ValueError("site.ulf did not render a complete page")
    return result.stdout


def render_site():
    report = subprocess.run([ROOT / "bin/ulf", "check", "--json", "site.ulf"], cwd=SITE,
                            stdout=subprocess.PIPE, check=True)
    checks = json.loads(report.stdout)
    # The compiler cannot prove that external argv bytes are UTF-8.
    if (not checks["ok"] or not checks["proofs_ran"]
            or any(f["status"] != "proved" for f in checks["functions"])
            or any(p["function"] != "main code" or "UTF-8" not in p["message"]
                   for p in checks["problems"])):
        raise ValueError("Review the unproved checks in site.ulf")
    (SITE / "index.html").write_bytes(render_html(SITE_URL))
    (SITE / "site-check.json").write_bytes(report.stdout)

    assets = ["index.html", "site.ulf", "app.js", "panels.mjs", "style.css", "icon.svg", "wolf.webp",
              "wolf-cursor.png", "wolf-pointer.png", "social.png", "bill-ui.jpg",
              "bench-code.json", "benchmarks.txt", "cli.json", "llms.txt", "languages.txt",
              "proofs.txt", "site-check.json", "ulf-0.1.0.tar.gz"]
    assets.extend(str(path.relative_to(SITE)) for folder in (WASM, EXAMPLES)
                  for path in sorted(folder.glob("*")) if path.is_file() and not path.name.startswith("."))
    with zipfile.ZipFile(SITE / "ulf-website.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
        for name in assets:
            bundle.write(SITE / name, name)
        bundle.write(ROOT / "LICENSE", "LICENSE")
        bundle.writestr("README.txt", "Run python3 -m http.server 4173 --bind 127.0.0.1 in this folder.\n"
                        "Open http://127.0.0.1:4173/ in your browser.\n"
                        "With ulf installed, edit site.ulf and run ulf run site.ulf > index.html.\n"
                        "Refresh the report with ulf check --json site.ulf > site-check.json.\n"
                        "Keep a copy of ulf-website.zip here to offer the same download.\n")

    # Only what the site serves goes online: upload this folder, not website/.
    dist = SITE / "dist"
    shutil.rmtree(dist, ignore_errors=True)
    for name in assets + ["ulf-website.zip"]:
        (dist / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SITE / name, dist / name)
    shutil.copyfile(ROOT / "LICENSE", dist / "LICENSE")


def benchmark_sources():
    """Mirror bench/bench.py's source preparation, including Node's typed input."""
    sys.path.insert(0, str(ROOT))
    from ulf.front import split
    sources = {}
    for name in ("fib", "sieve", "mandel"):
        for lang, ext in (("py", "py"), ("cs", "cs"), ("js", "ts"), ("c", "c")):
            filename = f"{name}_{lang}.ulf"
            text = (ROOT / "bench" / filename).read_text()
            sources[filename] = text
            sources[f"{name}_src.{ext}"] = split(text)[0][1]
        for ext in ("rs", "go", "blood"):
            filename = f"{name}.{ext}"
            text = (ROOT / "bench" / filename).read_text()
            if ext == "blood":
                text = f"namespace b{name}\n" + text
            sources[filename] = text
    (SITE / "bench-code.json").write_text(json.dumps(sources, indent=2) + "\n")


def ulf(command, *, fails=False):
    p = subprocess.run([ROOT / "bin/ulf", *command.split()], cwd=EXAMPLES, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if p.returncode != int(fails) or "Traceback" in p.stdout:
        raise RuntimeError((command, p.returncode, p.stdout))
    return p.stdout.strip()


def demos(folder):
    for name in ("fractal", "arcade", "checkout", "snake", "game"):
        lib = Path(folder) / (name + "_lib")
        exports = " --functions can_play,won,full,best_move" if name == "game" else ""
        ulf(f"build {name}.ulf --lib --target browser{exports} -o {lib}")
        assert "proofs were repeated" in ulf(f"receipt {lib}/{name}.wasm {name}.ulf")
        for path in lib.iterdir():
            if name in ("arcade", "game") or path.suffix in (".js", ".wasm"):
                shutil.copyfile(path, WASM / path.name)
    assert "proofs were repeated" in ulf("receipt ../wasm/arcade.wasm arcade.ulf")
    assert ulf("run arcade.ulf") == "150"
    ulf("check snake.ulf")
    ulf("run snake.ulf")
    assert "leave the answer open" in ulf("check max_fixed.ulf")
    assert "note:" not in ulf("check exact.ulf")
    assert "DIFFERENT" in ulf("same translate_bug.ulf old_double new_double", fails=True)
    assert "same answer" in ulf("same translate.ulf old_double new_double")
    for name, value in (("loop", "42"), ("json", "no saved score"), ("data", "2")):
        assert ulf(f"run {name}.ulf") == value

    commands = {
        "ulf check max.ulf": ulf("check max.ulf", fails=True),
        "ulf model order.ulf": ulf("model order.ulf", fails=True),
        "ulf check touches.ulf": ulf("check touches.ulf", fails=True),
        "ulf test calendar_test.ulf --seed 7 --runs 200": ulf("test calendar_test.ulf --seed 7 --runs 200", fails=True),
        "ulf check month.ulf": ulf("check month.ulf"),
        "ulf run month.ulf": ulf("run month.ulf"),
        "ulf run app.ulf -- --name value": ulf("run app.ulf -- --name value"),
        "ulf compare month.ulf": ulf("compare month.ulf"),
    }
    assert "Example:" in commands["ulf check max.ulf"]
    assert "'always_paid' is false after 4 steps" in commands["ulf model order.ulf"]
    assert "preview calls save" in commands["ulf check touches.ulf"]
    assert "m = 12" in commands["ulf test calendar_test.ulf --seed 7 --runs 200"]
    assert commands["ulf run month.ulf"] == "1"
    assert commands["ulf run app.ulf -- --name value"] == "--name value"
    for cmd in ("debug arcade.ulf", "check max.ulf --json", "check weak.ulf --since exact.ulf", "emit arcade.ulf"):
        value = ulf(cmd, fails=cmd.startswith("check"))
        if cmd.startswith("emit"):
            value = value[value.index("fn f_points("):]
        commands["ulf " + cmd] = value
    (SITE / "cli.json").write_text(json.dumps(commands, indent=2) + "\n")


def source_archive():
    def clean(info):
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        return info

    paths = [ROOT / file for file in ("LICENSE", "README.md", "install.sh", "bin/ulf", "docs/guide.md")]
    for folder in ("ulf", "examples", "skills/ulf", "bench", "docs/examples"):
        paths.extend((ROOT / folder).rglob("*"))
    # The two apps are not part of the compiler download: they hold built programs.
    apps = (ROOT / "examples/smart-bill", ROOT / "examples/tic-tac-toe")
    paths = [p for p in paths if not any(app in p.parents for app in apps)]
    paths.extend((ROOT / "docs/diagrams").glob("*.svg"))
    paths.append(ROOT / "docs/diagrams/architecture.png")
    with tarfile.open(SITE / "ulf-0.1.0.tar.gz", "w:gz") as archive:
        for path in sorted(paths):
            if path.is_file() and not path.name.startswith(".") and path.suffix != ".pyc":
                archive.add(path, Path("ulf-0.1.0") / path.relative_to(ROOT), filter=clean)
        for path in sorted(EXAMPLES.glob("*.ulf")):
            if (ROOT / "examples" / path.name).exists():
                # The compiler examples already include bill_ui.ulf and snake.ulf.
                assert path.read_bytes() == (ROOT / "examples" / path.name).read_bytes()
                continue
            archive.add(path, "ulf-0.1.0/examples/" + path.name, filter=clean)


if __name__ == "__main__":
    if sys.argv[1:] == ["--page"]:
        render_site()
        sys.exit()
    # Keep bench-code.json paired with the existing measurements until the next benchmark run.
    shutil.copyfile(ROOT / "examples/smart-bill/bill.ulf", EXAMPLES / "checkout.ulf")
    shutil.copyfile(ROOT / "examples/tic-tac-toe/game.ulf", EXAMPLES / "game.ulf")
    for name in ("bill_ui.ulf", "snake.ulf"):
        shutil.copyfile(ROOT / "examples" / name, EXAMPLES / name)
    with tempfile.TemporaryDirectory() as tmp:
        demos(tmp)
    for src, dst in (("SKILL.md", "llms.txt"), ("references/languages.md", "languages.txt"),
                     ("references/proofs.md", "proofs.txt")):
        data = (ROOT / "skills/ulf" / src).read_text()
        (SITE / dst).write_text(data.replace("(references/languages.md)", "(languages.txt)")
                               .replace("(references/proofs.md)", "(proofs.txt)"))
    source_archive()
    render_site()
    print("Checked examples, built the Wasm demos and packaged ulf.")
