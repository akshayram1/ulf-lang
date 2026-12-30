"""Keep the old native diagnostics. Also exercise plain Python on safe examples.

Only named, finite fixtures are compared. In particular, no network requests, UI,
file writes, package crashes, invalid argv bytes or loops growing their own input.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

ULF = str(Path(__file__).resolve().parents[1] / "bin" / "ulf")
SAFE = {
    "run": {"py bad type change", "py int into float", "py missing param type", "py maybe unset", "py class", "py no return"},
    "data": {"alias2", "alias3", "loopalias", "loopmove", "retfield", "retparam", "twice", "grid", "itemafter", "nested",
             "selfref", "dkey", "replaced", "replaced2", "list copy", "values", "getdefault", "get alias", "compr alias", "cond move"},
    "io": {"py no type", "py dataclass from loads", "py nested dataclass", "py field order", "py field order in make",
           "py int keys", "py parse_int", "py option", "py missing field", "py compare TypedDict", "py None"},
    "error": {"only set in the try", "KeyError", "an error in a variable", "fields in an error"},
    "args": {"append", "change under another name", "change in a function", "return them", "in a list", "step",
             "exit in finally", "exit in a plain except", "exit in except BaseException", "exit in the handler of a finally"},
    "pkg": {"order of effects", "loop over itself", "struct field", "list type", "math needs a type", "function as a value",
            "and as a value", "tuple outside", "step outside"},
    "names": {"twice in python", "dataclass metadata", "total=False", "another name in the text", "a name that is worked out",
              "a field left out in python", "a wrong type"},
    "touch": {"__post_init__", "default value"},
    "testing": {"not catchable"},
}


def native(src, refusal=True):
    return ["--native"] if refusal and src.startswith("use python\n") else []


def compare(suite, name, src, directory=None, args=()):
    """Run the same input unmodified in CPython and ulf. Return a failure message or None."""
    if not native(src) or name not in SAFE[suite]:
        return
    if sys.version_info < (3, 10) and " | None" in src:
        return  # the interpreter cannot evaluate these annotations
    with tempfile.TemporaryDirectory() as tmp:
        here = Path(directory or tmp)
        path = here / "fallback.ulf"
        path.write_text(src, encoding="utf-8")

        def run(*command):
            return subprocess.run([sys.executable, *command], cwd=here, stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=45)
        try:
            want = run("-c", src.split("\n", 1)[1], *args)
            got = run(ULF, "run", path, "--", *args)
        except subprocess.TimeoutExpired as e:
            return f"timeout comparing {name}: {e}"
        if want.stderr or (got.returncode, got.stdout) != (want.returncode, want.stdout):
            return f"plain Python: {want}\nulf run: {got}"
