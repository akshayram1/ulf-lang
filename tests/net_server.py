"""A little server for net_tests.py and fuzz_net.py. It shows what it was sent, and misbehaves on request."""
import gzip, json, socket, sys, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        p, _, q = self.path.partition("?")
        q = dict(urllib.parse.parse_qsl(q))

        def send(code, data, *heads, reason=None):
            self.send_response_only(code, reason)
            for k, v in heads:
                self.send_header(k, v)
            if code not in (204, 304):
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD" and code not in (204, 304):
                self.wfile.write(data)

        def cut():
            self.wfile.flush()
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
        if p.startswith("/status/"):
            return send(int(p[8:]), b"body of " + p.encode())
        if p == "/go":
            return send(int(q["code"]), b"moved", ("Location", q["to"]))
        if p == "/loop":
            return send(302, b"", ("Location", "/loop"))
        if p == "/slow":
            time.sleep(1.5)
            return send(200, b"late")
        if p == "/drip":
            self.send_response_only(200)
            self.send_header("Content-Length", "6")
            self.end_headers()
            for c in b"abcdef":
                time.sleep(0.3)
                self.wfile.write(bytes([c]))
                self.wfile.flush()
            return None
        if p == "/close":
            return cut()
        if p == "/cut":
            self.send_response_only(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"part")
            return cut()
        if p == "/garbage":
            self.wfile.write(b"hello\r\n\r\n")
            return cut()
        if p == "/chunks":
            self.send_response_only(200)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            return self.wfile.write(b"5\r\nhello\r\n6\r\n \xc3\xa9\xe2\x82\xac\r\n0\r\n\r\n")
        if p == "/early":
            self.wfile.write(b"HTTP/1.1 103 Early Hints\r\nX-No: 1\r\n\r\n")
            return send(200, b"after", ("X-Yes", "1"))
        if p == "/bad":
            return send(200, b"\xff\xfeabc", ("Content-Type", "text/plain"))
        if p == "/latin":
            return send(200, "é".encode("latin-1"), ("Content-Type", "text/plain; charset=iso-8859-1"))
        if p == "/bom":
            return send(200, b"\xef\xbb\xbf[1]")
        if p == "/gzip":
            return send(200, gzip.compress(b"zip"), ("Content-Encoding", "gzip"))
        if p == "/heads":
            return send(200, b"h", ("X-One", "a"), ("x-one", "b"), ("X-Two", "  padded  "), ("X-Empty", ""), ("X-Latin", "caf\xe9"), ("X-Colon", "a: b"), ("Set-Cookie", "k=v"))
        if p == "/reason":
            return send(299, b"r", reason="All  Fine Here")
        if p == "/noreason":
            self.wfile.write(b"HTTP/1.1 200\r\nContent-Length: 2\r\n\r\nok")
            return None
        if p == "/big":
            return send(200, b"0123456789" * (int(q["n"]) // 10))
        if p == "/v1/messages":  # an AI model that is busy at first
            asked = json.loads(body)
            if self.headers.get("x-api-key") != "test":
                return send(401, b"wrong key")
            if self.server.busy > 0:
                self.server.busy -= 1
                return send(529, b"busy", reason="Overloaded")
            say = f"{asked['model']} heard: {asked['messages'][0]['content']}"
            return send(200, json.dumps({"id": "m1", "content": [{"type": "thinking", "thinking": "hm"}, {"type": "text", "text": say}], "usage": {"input_tokens": 5, "output_tokens": 7, "more": None}}).encode())
        if p == "/json":
            return send(200, q["v"].encode(), ("Content-Type", "application/json"))
        heads = {k.lower(): v for k, v in self.headers.items() if k.lower() not in ("host", "user-agent", "connection", "accept-encoding", "accept-language", "sec-fetch-mode", "accept")}
        out = {"method": self.command, "path": self.path, "body": body.decode("utf-8", "replace"), "heads": " | ".join(f"{k}={v}" for k, v in sorted(heads.items()))}
        return send(200, json.dumps(out).encode(), ("Content-Type", "application/json"))

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = answer


class Server(ThreadingHTTPServer):
    request_queue_size, busy = 128, 1
    daemon_threads = True

    def handle_error(self, request, address): pass


def start():
    """A server in this program; returns its port."""
    s = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s.server_port


if __name__ == "__main__":
    s = Server(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 0), Handler)
    print(s.server_port, flush=True)
    s.serve_forever()
