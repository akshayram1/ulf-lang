"""Remembers finished programs and proofs in ~/.ulf/cache, so unchanged code is not built or proved again.

A name in the cache is a SHA-256 of everything that can change the result, so a change can never find an old entry.
Every file is checked against its stored SHA-256 before use. That catches damage. It cannot stop someone who already
controls your account, because they could change ulf itself too.
"""
import hashlib
import json
import os
import platform
import re
import stat
import sys
import tempfile
import time

LIMIT = 200 * 1024 * 1024  # bytes; the least recently used entries go first
ENTRY = re.compile(r"(app-[0-9a-f]{64}|proof-[0-9a-f]{64}\.json)")
LEFTOVER = re.compile(r"new-\w+")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def identity(path):
    """Which exact file this is, without running or reading it."""
    if not path:
        return None
    real = os.path.realpath(path)
    s = os.stat(real)
    return [real, s.st_size, s.st_mtime_ns, s.st_ino]


def own_code():
    here, h = os.path.dirname(os.path.abspath(__file__)), hashlib.sha256()
    for name in sorted(os.listdir(here)):
        if name.endswith((".py", ".c", ".h", ".m", ".mjs")):
            with open(os.path.join(here, name), "rb") as f:
                h.update(f"{name}\0{sha(f.read())}\0".encode())
    return h.hexdigest()


def make_key(kind, src, **parts):
    parts.update(kind=kind, src=sha(src.encode()), ulf=own_code())
    return sha(json.dumps(parts, sort_keys=True).encode())


def build_key(src, blood, clang, check, trace, trust=None, lib=None, target=None):
    env = {k: v for k, v in os.environ.items() if k.startswith("BLOOD_") or k in ("SDKROOT", "MACOSX_DEPLOYMENT_TARGET", "DEVELOPER_DIR")}
    return make_key("app", src, blood=identity(blood), clang=identity(clang), check=check, trace=trace, trust=trust, lib=lib, target=target, env=env,
                    system=[platform.system(), platform.release(), platform.machine()])


def proof_key(src, z3, ms, budget):
    return make_key("proof", src, z3=identity(z3), ms=ms, budget=budget)


def private(path):
    """Why this folder is not safe to trust, or None."""
    s = os.lstat(path)
    if stat.S_ISLNK(s.st_mode) or not stat.S_ISDIR(s.st_mode):
        return "is not a real folder"
    if s.st_uid != os.geteuid():
        return "belongs to another user"
    if s.st_mode & 0o022:
        return "can be changed by other users"
    return None


def read_file(path):
    """A regular file's bytes; never follows a link."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file")
        return f.read()


class Cache:
    def __init__(self, home):
        self.dir = None
        d = os.path.join(home, "cache")
        try:
            os.makedirs(home, mode=0o755, exist_ok=True)
            try:
                os.mkdir(d, 0o700)
            except FileExistsError:
                pass
            for p in (os.path.realpath(home), d):
                why = private(p)
                if why:
                    print(f"ulf: note: not using the cache, because {p} {why}", file=sys.stderr)
                    return
            self.dir = d
        except OSError as e:
            print(f"ulf: note: not using the cache ({e.strerror})", file=sys.stderr)

    # ---- programs: app-KEY/app and app-KEY/info.json

    def find_app(self, key):
        """(path, info) of a stored, undamaged program, or None."""
        if not self.dir:
            return None
        d = os.path.join(self.dir, "app-" + key)
        try:
            if private(d):
                raise ValueError
            info = json.loads(read_file(os.path.join(d, "info.json")))
            if info["key"] != key or sha(read_file(os.path.join(d, "app"))) != info["sha"]:
                raise ValueError
            info["lines"] = {int(k): int(v) for k, v in info["lines"].items()}
            info["rules"] = bool(info["rules"])
            info["empty"] = bool(info["empty"])
            info["removed"] = [int(n) for n in info["removed"]]
            os.utime(d)
            return os.path.join(d, "app"), info
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def app(self, key, make):
        """Find the program or build it with make(path) -> (has rules, line map, lines of removed checks, has no main code). Safe when two ulfs run at once."""
        got = self.find_app(key)
        if got:
            return got
        d = tempfile.mkdtemp(dir=self.dir, prefix="new-")
        try:
            exe = os.path.join(d, "app")
            rules, lines, removed, empty = make(exe)
            with open(exe, "rb") as f:
                info = {"key": key, "sha": sha(f.read()), "rules": rules, "lines": lines, "removed": removed, "empty": empty}
            with open(os.path.join(d, "info.json"), "w") as f:
                json.dump(info, f)
            final = os.path.join(self.dir, "app-" + key)
            for _ in range(3):
                try:
                    os.rename(d, final)  # all or nothing: nobody sees half an entry
                    break
                except OSError:
                    got = self.find_app(key)
                    if got:  # another ulf finished first
                        return got
                    self.drop(final)
            got = self.find_app(key)
            if not got:
                raise OSError("the cache entry could not be stored")
            self.tidy(keep=os.path.basename(final))
            return got
        finally:
            self.drop(d)

    # ---- proofs: proof-KEY.json

    def find_proof(self, key):
        if not self.dir:
            return None
        path = os.path.join(self.dir, f"proof-{key}.json")
        try:
            box = json.loads(read_file(path))
            if box["key"] != key or sha(box["results"].encode()) != box["sha"]:
                return None
            os.utime(path)
            return json.loads(box["results"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def store_proof(self, key, results, tidy=False):
        """tidy: look at all entries and remove old ones, if there are too many. That takes time, so it is done once, not for every function."""
        if not self.dir:
            return
        text = json.dumps(results)
        try:
            fd, tmp = tempfile.mkstemp(dir=self.dir, prefix="new-")
            with os.fdopen(fd, "w") as f:
                json.dump({"key": key, "sha": sha(text.encode()), "results": text}, f)
            os.replace(tmp, os.path.join(self.dir, f"proof-{key}.json"))
            if tidy:
                self.tidy(keep=f"proof-{key}.json")
        except OSError:
            pass  # a full disk must not break a finished check

    # ---- cleaning up. Only touches names ulf itself makes, and never follows links.

    def drop(self, path):
        name = os.path.basename(path)
        if os.path.dirname(path) != self.dir or not (ENTRY.fullmatch(name) or LEFTOVER.fullmatch(name)):
            return
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                for f in ("app", "info.json"):
                    try:
                        os.unlink(os.path.join(path, f))
                    except FileNotFoundError:
                        pass
                os.rmdir(path)
            else:
                os.unlink(path)
        except OSError:
            pass

    def tidy(self, keep=None):
        entries, now = [], time.time()
        try:
            every = list(os.scandir(self.dir))
        except OSError:
            return
        for e in every:
            try:
                s = e.stat(follow_symlinks=False)
                if LEFTOVER.fullmatch(e.name):
                    if now - s.st_mtime > 86400:  # left behind by a run that was killed
                        self.drop(e.path)
                elif ENTRY.fullmatch(e.name) and e.name != keep:
                    size = s.st_size
                    if e.is_dir(follow_symlinks=False):
                        size = sum(f.stat(follow_symlinks=False).st_size for f in os.scandir(e.path))
                    entries.append((s.st_mtime, size, e.path))
            except OSError:
                continue
        total = sum(size for _, size, _ in entries)
        for _, size, path in sorted(entries):
            if total <= LIMIT:
                break
            self.drop(path)
            total -= size
