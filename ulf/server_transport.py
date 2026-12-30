"""Build an offline Blood http executable. The C supervisor never parses HTTP."""
import ipaddress
import os
from pathlib import Path
import subprocess
import tempfile

from .tree import UlfError

PACKAGE = '''Package {
    name: "ulfapp"
    entry: "ulfapp.main"
    deps: [Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
    ffi: Ffi { symbols: ["ulf_server_*"], common: Link { c_sources: ["server.c"], c_flags: ["-O2"] } }
}
'''

TRANSPORT = r'''
extern service UlfServer {
    fn start(address: [u8], port: i64) -> i64 = "ulf_server_start"
    fn read(mut buf: [u8]) -> i64 = "ulf_server_read"
    fn send(buf: [u8], more: i64) = "ulf_server_send"
    fn now() -> i64 = "ulf_server_now"
}

struct UlfHttp {}
impl http.Handler for UlfHttp {
    fn check_head(mut h: Self, head: http.RequestHead, rx: [u8], date: [u8], mut tx: std.bytes.Bytes) -> bool {
        true
    }

    fn handle(mut h: Self, req: http.WireRequest, rx: [u8], date: [u8], close: bool, mut tx: std.bytes.Bytes) {
        let start = req.body.off.to_u64()
        let raw = rx[start..start + req.body.len.to_u64()]
        let text: str = try { std.text.from_utf8_slice(raw)? } catch {
            std.Malformed { .. } => {
                http.write_bytes_response(mut tx, 400, "application/json", b"{\"detail\":\"There was an error parsing the body\"}", date, true)
                return
            }
        }
        let r = ulf_dispatch(http.method_name(req.head.method), http.target(rx, req.head), text)
        let reply = http.Response.text(r.status.to_u16(), r.body.clone()).with_content_type("application/json")
        if r.allow.len() > 0 { reply = reply.with_header("Allow", r.allow) }
        http.write_response(mut tx, move reply, date, true, http.BodyMode.Full)
    }
}

fn ulf_http_worker() -> u8 needs { UlfServer } {
    let cfg = http.Config { max_body: 1048576, max_requests: 1 }
    let buf: [u8; 16384] = [0u8; 16384]
    let handler = UlfHttp {}
    loop {
        let conn = http.Conn.open(cfg, 0)
        loop {
            let n = UlfServer.read(mut buf)
            if n < 0i64 { return 0u8 }
            if n == 0i64 { break }
            conn.rx.push_bytes(buf[0..n.to_u64()])
            let now = http.Now { ms: 0, date: http.date_header(std.time.Timestamp { ns: UlfServer.now() }) }
            http.received_with(mut conn, mut handler, cfg, now)
            if conn.phase() is http.Phase.Writing { keep, .. } {
                UlfServer.send(conn.tx.view_of(), if keep { 1i64 } else { 0i64 })
                if !keep { break }
                http.wrote(mut conn, conn.tx.len(), cfg, 0)
            } else {
                UlfServer.send([], 1i64)
            }
        }
    }
}

pub fn main() -> u8 {
    provide { UlfServer } {
        let role = UlfServer.start(b"@HOST@", @PORT@i64)
        if role == 1i64 { ulf_http_worker() } else { if role == 0i64 { 0u8 } else { 1u8 } }
    }
}
'''


def build(code, out, host="127.0.0.1", port=8000):
    from .cli import blood_bin
    try:
        addr = str(ipaddress.IPv4Address("127.0.0.1" if host == "localhost" else host))
    except ValueError:
        raise UlfError("native servers need a literal IPv4 address or localhost", 0, "unsupported")
    if type(port) is not int or not 0 <= port <= 65535:
        raise UlfError("port must be an integer from 0 to 65535")
    env = dict(os.environ, BLOOD_OFFLINE="1", BLOOD_TOOLCHAIN_AUTO="0")
    with tempfile.TemporaryDirectory(prefix="ulf-http-") as d:
        root = Path(d)
        (root / "package.blood").write_text(PACKAGE)
        (root / "server.c").write_bytes(Path(__file__).with_name("server.c").read_bytes())
        (root / "main.blood").write_text(code + "\n" + TRANSPORT.replace("@HOST@", addr).replace("@PORT@", str(port)))
        for args in (["pkg", "lock", "--offline"], ["build", "ulfapp.main", "--opt", "3", "-o", os.path.abspath(out)]):
            r = subprocess.run([blood_bin(), *args], cwd=d, env=env, capture_output=True, text=True)
            if r.returncode:
                why = ("Blood's http package is unavailable offline" if args[0] == "pkg"
                       else "Blood could not build the native server")
                raise UlfError(why + ":\n" + (r.stdout + r.stderr)[:3000], 0, "setup" if args[0] == "pkg" else "internal")
