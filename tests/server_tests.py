"""Native server vs FastAPI. FASTAPI_PYTHON=/path/to/python python3 tests/server_tests.py

Use an existing interpreter with fastapi, uvicorn and TestClient support. No installation.
Default 10,000 requests. --requests 20 for a smoke test, --crash-worker to test recovery.
"""
import argparse
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ULF = str(ROOT / "bin" / "ulf")
EXAMPLE = (ROOT / "examples" / "api.ulf").read_text()
HOST = "127.0.0.1"
EXTRA = '''
from pydantic import BaseModel
import uvicorn

class Address(BaseModel):
    number: int

class Basket(BaseModel):
    origin: Address
    prices: list[int]

@app.put("/baskets", status_code=201)
def receive(basket: Basket) -> dict[str, int]:
    return {"number": basket.origin.number, "count": len(basket.prices)}

@app.delete("/labels/{tag}")
def remove(tag: str, active: bool = False, limit: int = 8, ratio: float = 1.5) -> dict[str, str]:
    return {"tag": tag, "active": str(active), "limit": str(limit), "ratio": str(ratio)}

@app.get("/flags/{active}")
def flag(active: bool, search: str) -> dict[str, str]:
    return {"active": str(active), "search": search}

@app.get("/weight/{weight}")
def measure(weight: float) -> dict[str, float]:
    return {"weight": weight}

uvicorn.run(app, host="127.0.0.1", port=PORT)
'''
CASES = [
    ("GET", "/items/42", None),
    ("GET", "/items/-3?q=two+words%2B%26%3D", None),
    ("GET", "/items/0?q=first&q=%C3%A9%20%F0%9F%90%BA", None),
    ("GET", "/items/no", None),
    ("GET", "/not-a-route", None),
    ("POST", "/items/3", None),
    ("GET", "/discount", None),
    ("POST", "/discount", '{"price": 500, "off": 10}'),
    ("POST", "/discount", '{"price": 0, "off": 100}'),
    ("POST", "/discount", '{"price": 50, "off": 101}'),
    ("POST", "/discount", '{"price": -1, "off": 0}'),
    ("POST", "/discount", '{"price": 9}'),
    ("POST", "/discount", '{"price": "bad", "off": 10}'),
    ("POST", "/discount", '{"price": "50", "off": 10, "extra": 42}'),
    ("POST", "/discount", '{"price":'),
    ("POST", "/discount", None),
    ("PUT", "/baskets", '{"origin":{"number":7},"prices":[3,5]}'),
    ("PUT", "/baskets", '{"origin":{"number":2},"prices":[]}'),
    ("PUT", "/baskets", '{"origin":{"number":"bad"},"prices":[1]}'),
    ("PUT", "/baskets", '{"origin":{"number":3},"prices":[1,"bad"]}'),
    ("DELETE", "/labels/blue", None),
    ("DELETE", "/labels/dark%20blue?active=yes&limit=-3&ratio=1.25", None),
    ("DELETE", "/labels/x?active=invalid", None),
    ("DELETE", "/labels/x?limit=abc", None),
    ("DELETE", "/labels/x?ratio=abc", None),
    ("GET", "/flags/true?search=ok", None),
    ("GET", "/flags/off?search=a+b", None),
    ("GET", "/flags/nope?search=ok", None),
    ("GET", "/flags/true", None),
    ("GET", "/weight/2.75", None),
    ("GET", "/weight/x", None),
]

# The same file on both sides. Only suppress the launch of a real listening socket.
REFERENCE = r'''import json, sys
from unittest.mock import patch
from fastapi.testclient import TestClient

path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    src = f.read()
with patch("uvicorn.run"):
    exec(compile("\n" + src.split("\n", 1)[1], path, "exec"))
with TestClient(app) as client:
    for method, url, body in json.load(sys.stdin):
        r = client.request(method, url, content=body, headers={"content-type": "application/json"})
        print(json.dumps([r.status_code, r.json()]))'''


def reference(src):
    command = [os.environ.get("FASTAPI_PYTHON", sys.executable), "-IB", "-c", REFERENCE, str(src)]
    r = subprocess.run(command, input=json.dumps(CASES), capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise AssertionError("Set FASTAPI_PYTHON to an existing FastAPI interpreter.\n" + r.stderr)
    rows = [json.loads(line) for line in r.stdout.splitlines()]
    assert len(rows) == len(CASES), rows
    return rows


def ulf(*args):
    return subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, timeout=60)


def failed(r):
    return r.stdout + r.stderr


def check(src):
    r = ulf("check", "--json", "--native", src)
    assert not r.returncode, failed(r)
    data = json.loads(r.stdout)
    assert data["ok"] and data["proofs_ran"], data
    states = {f["name"]: f["status"] for f in data["functions"]}
    for handler in re.findall(r"@app\.\w+\(.*?\)\ndef (\w+)", src.read_text()):
        assert states.get(handler) == "proved", (handler, states)


def build(src, exe):
    r = ulf("build", src, "-o", exe)
    assert not r.returncode, failed(r)
    # A script with an interpreter shebang cannot pass for a native program.
    with exe.open("rb") as f:
        assert f.read(4) in (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"), exe


def whole_app(src):
    # Both routes must stay on one side of the boundary.
    src.write_text("""use python
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient
from unittest.mock import patch
import uvicorn
app = FastAPI()
def key() -> int:
    return 42
@app.get("/plain")
def plain() -> int:
    return 7
@app.get("/custom")
def custom(k: int = Depends(key)) -> int:
    return k
with patch("uvicorn.run"):
    uvicorn.run(app)
with TestClient(app) as client:
    print(client.get("/plain").json(), client.get("/custom").json())
""")
    env = dict(os.environ, ULF_PYTHON=os.environ.get("FASTAPI_PYTHON",sys.executable))
    def run(*args):
        return subprocess.run([sys.executable, ULF, *args, src], env=env, text=True,
                              capture_output=True, timeout=40)
    assert run("check", "--native").returncode == 1
    checked = run("check","--json")
    data = json.loads(checked.stdout)
    assert data["ok"] and not data["all_proved"] and len(data["functions"]) == 4, data
    assert all(f["classification"]=="real Python, not proved" for f in data["functions"]), data
    r = run("run")
    assert r.returncode == 0 and r.stdout == "7 42\n" and "entire FastAPI" in r.stderr, r


def refused(src, body, unsafe):
    src.write_text("use python\nfrom fastapi import FastAPI\napp = FastAPI()\n" + body)
    commands = [["check", "--native", "--json"]]
    if unsafe:
        commands += [["check", "--json"], ["build"], ["build", "--no-verify"]]
    for cmd in commands:
        r = ulf(*cmd, src)
        why = failed(r)
        assert r.returncode == 1 and "Traceback" not in why and "bug in ulf" not in why, (cmd, why)
        if cmd[0] == "check":
            data = json.loads(r.stdout)
            errors = [p for p in data["problems"] if p["severity"] == "error" and p["line"]]
            assert not data["ok"] and not data["all_proved"] and errors, data
            if unsafe:
                assert any("attack" in (p.get("function") or "") + p["message"] for p in errors), data
                assert not any(f["name"] == "attack" and f["status"] == "proved" for f in data["functions"]), data
        elif "--no-verify" not in cmd:
            assert "attack" in why and re.search(r"\.ulf:\d+:", why), why


# These guards must survive even a request to skip the usual proof step.
UNSAFE = {
    "overflow": 'return {"answer": n + 1}',
    "division": 'return {"answer": 9 // n}',
    "index": 'xs = [1, 2]\n    return {"answer": xs[n]}',
    "key": 'd = {1: 2}\n    return {"answer": d[n]}',
}
UNSUPPORTED = {
    "Depends": """from fastapi import Depends
def get_value() -> int:
    return 1
@app.get("/")
def index(x: int = Depends(get_value)) -> int:
    return x
""",
    "websocket": """@app.websocket("/ws")
async def socket_route(ws):
    await ws.accept()
""",
    "file upload": """from fastapi import UploadFile
@app.post("/")
def upload(data: UploadFile) -> str:
    return data.filename
""",
    "middleware": """@app.middleware("http")
async def wrap(request, call_next):
    return await call_next(request)
""",
    "streaming": """from fastapi.responses import StreamingResponse
@app.get("/")
def stream():
    return StreamingResponse(iter(["hello"]))
""",
    "background tasks": """from fastapi import BackgroundTasks
@app.get("/")
def later(tasks: BackgroundTasks) -> int:
    return 1
""",
    "https": """import uvicorn
@app.get("/")
def ready() -> int:
    return 1
uvicorn.run(app, ssl_certfile="not-used.pem")
""",
}


def free_port():
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def request(port, method, path, body=None, raw=False):
    conn = http.client.HTTPConnection(HOST, port, timeout=8)
    try:
        conn.request(method, path, body=body, headers={"content-type": "application/json", "connection": "close"})
        response = conn.getresponse()
        data = response.read()
        if raw:
            return response.status, data
        try:
            return [response.status, json.loads(data)]
        except ValueError:
            raise AssertionError((response.status, data[:200]))
    finally:
        conn.close()


def compare(port, case, expected):
    got = request(port, *case)
    # JSON booleans and numbers must not compare equal just because True == 1.
    assert json.dumps(got, sort_keys=True) == json.dumps(expected, sort_keys=True), (case, expected, got)


def healthy(port):
    compare(port, CASES[0], [200, {"id": "42", "q": ""}])


def ready(proc, port, log):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline and proc.poll() is None:
        try:
            healthy(port)
            assert f"http://{HOST}:{port}" in log.read_text(errors="replace"), log.read_text(errors="replace")
            return
        except ConnectionRefusedError:
            time.sleep(0.05)
    raise AssertionError(f"server did not start, exit {proc.poll()}")


def too_large(port):
    for data in (b"GET /items/42 HTTP/1.1\r\nHost: localhost\r\nX: " + b"x" * 9000 + b"\r\n\r\n",
                 b"POST /discount HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
                 b"Content-Length: 1048577\r\n\r\n" + b" " * 1048577):
        with socket.create_connection((HOST, port), timeout=8) as s:
            try:
                s.sendall(data)
                response = s.recv(512)
                assert not response or re.match(rb"HTTP/1\.[01] 4\d\d ", response), response
            except (BrokenPipeError, ConnectionResetError):
                pass  # the HTTP reader can drop an oversized request before reading it all
        healthy(port)


def slow(port):
    with socket.create_connection((HOST, port), timeout=12) as s:
        s.sendall(b"GET /items/42 HTTP/1.1\r\nHost:")
        try:
            response = s.recv(512)
        except ConnectionResetError:
            response = b""
        assert not response or re.match(rb"HTTP/1\.[01] 4\d\d ", response), response
    healthy(port)


def huge(port):
    big = "9" * 100
    for method, url, data in [("GET", "/items/" + big, None),
                              ("POST", "/discount", '{"price":' + big + ',"off":10}')]:
        status, answer = request(port, method, url, data)
        assert status == 422 and isinstance(answer["detail"], list), (status, answer)
        healthy(port)


def memory(proc):
    """RSS in KiB. Only include the server we started and its direct child."""
    assert proc.poll() is None
    table = subprocess.check_output(["ps", "-ax", "-o", "pid=,ppid=,rss="], text=True, timeout=5)
    rows = [tuple(map(int, row.split())) for row in table.splitlines() if row.strip()]
    children = [(pid, rss) for pid, parent, rss in rows if parent == proc.pid]
    assert len(children) == 1 and proc.poll() is None, children
    pid, child = children[0]
    return pid, next(rss for p, _, rss in rows if p == proc.pid), child


def stress(proc, port, count):
    worker, parent, child = memory(proc)
    start = time.monotonic()
    for _ in range(count):
        healthy(port)
    elapsed = time.monotonic() - start
    new, p2, c2 = memory(proc)
    assert worker == new, "worker restarted during stress"
    print(f"{count} serial GETs in {elapsed:.3f}s, {count / elapsed:.1f} requests/s including the Python client")
    print(f"RSS KiB before/after: supervisor {parent}/{p2}, worker {child}/{c2}, total {parent + child}/{p2 + c2}")


def recovery(proc, port):
    pid = memory(proc)[0]
    assert pid == memory(proc)[0] and proc.poll() is None
    os.kill(pid, signal.SIGKILL)
    status, answer = request(port, *CASES[0], raw=True)
    assert status in (500, 200), (status, answer)
    healthy(port)
    assert memory(proc)[0] != pid


def stop(proc):
    assert proc.poll() is None, proc.returncode
    proc.send_signal(signal.SIGINT)
    try:
        code = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            worker = memory(proc)[0]
            if memory(proc)[0] == worker and proc.poll() is None:
                os.kill(worker, signal.SIGKILL)
        finally:
            proc.kill()
            proc.wait(timeout=5)
        raise
    assert code in (0, 130), code


def run(folder, args):
    total = bad = 0

    def test(label, fn, *values):
        nonlocal total, bad
        total += 1
        try:
            fn(*values)
            return True
        except Exception as problem:
            bad += 1
            print(f"FAIL {label}: {type(problem).__name__} {problem}", flush=True)
            return False

    attack = folder / "unsafe.ulf"
    for label, body in UNSAFE.items():
        code = '@app.get("/attack/{n}")\ndef attack(n: int) -> dict[str, int]:\n    ' + body + '\n'
        test("unsafe " + label, refused, attack, code, True)
    handler = '@app.get("/attack/{n}")\ndef attack(n: int) -> dict[str, int]:\n    '
    test("unsafe precondition", refused, attack, "# requires: n != 0\n" + handler + UNSAFE["division"] + "\n", True)
    helper = "def increment(x: int) -> int:\n    return x + 1\n"
    test("unsafe helper", refused, attack, helper + handler + 'return {"answer": increment(n)}\n', True)
    for label, body in UNSUPPORTED.items():
        test(label, refused, attack, body, False)

    test("entire app in real FastAPI", whole_app, attack)
    test("unmodified example", check, ROOT / "examples" / "api.ulf")
    port = free_port()
    src, exe = folder / "app.ulf", folder / "server"
    src.write_text(EXAMPLE + EXTRA.replace("PORT", str(port)))
    expected = []
    test("real FastAPI", lambda: expected.extend(reference(src)))
    test("proofs", check, src)
    if test("build", build, src, exe):
        # Run without the original source, PATH or access to an ulf Python helper.
        src.unlink()
        log = folder / "server.log"
        with log.open("wb") as out:
            proc = subprocess.Popen([exe], cwd=folder, env={"PATH": "", "ULF_PYTHON": "/nonexistent"},
                                    stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
            try:
                if test("startup", ready, proc, port, log):
                    for case, want in zip(CASES, expected):
                        test(f"{case[0]} {case[1]}", compare, port, case, want)
                    test("huge integers", huge, port)
                    test("oversized requests", too_large, port)
                    test("slow client", slow, port)
                    if args.requests:
                        test("stress", stress, proc, port, args.requests)
                    if args.crash_worker:
                        test("worker restart", recovery, proc, port)
            finally:
                test("Ctrl+C", stop, proc)
        if bad:
            print(log.read_text(errors="replace")[-2000:])
    print(f"{total - bad} of {total} server tests passed")
    return int(bool(bad))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requests", type=int, default=10000)
    parser.add_argument("--crash-worker", action="store_true")
    args = parser.parse_args()
    if args.requests < 0:
        parser.error("request count must be non-negative")
    with tempfile.TemporaryDirectory(prefix="ulf-server-") as directory:
        sys.exit(run(Path(directory), args))
