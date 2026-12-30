"""Random requests in Python, JavaScript and C#: what the server gets, and what the program sees, must be the same as with the real language.
python3 tests/fuzz_net.py [how many programs] [seed]. The server runs in this program."""
import json, os, random, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import net_server  # noqa: E402
import net_tests as t  # noqa: E402

WORDS = ["a", "b c", "1&2=3", "\u00e9", "\u20ac/x", "~_-.", "%20", "+", "'q'", '{"k": [1]}', "\U0001F600", "", "x\ty", "l1\nl2", "100%", "a?b#c", "\\"]
HEADS = ["X-A", "x-b", "X-Long-Name", "X_c", "Content-Type", "Accept-Language2", "Authorization"]
VALUES = ["1", "a b", "text/plain", "k=v; w=\"q\"", "a,b", "*/*", "~!@#$%^&()", " lead", "trail ", "in  side"]
PATHS = ["/p", "/p?a=1&b=2", "/p?q=%C3%A9", "/a/b.c/d_e", "/p?x=(1)*!", "/p;v=1,2", "/p?a=b?c", "/%2F/x", "/p?"]


def program(r, lang):
    out, n = [], r.randint(3, 6)
    q = lambda s: json.dumps(s, ensure_ascii=False)
    for _ in range(n):
        heads = {k: r.choice(VALUES) for k in r.sample(HEADS, r.randint(0, 3))}
        body, path = r.choice(WORDS) + r.choice(WORDS), r.choice(PATHS)
        verb = r.choice(["GET", "POST", "PUT", "DELETE", "PATCH"])
        send = verb not in ("GET", "DELETE")
        enc = r.random() < 0.4
        if r.random() < 0.3 and not enc:
            path = f"/go?code={r.choice([301, 302, 303] if lang == 'py' else t.CODES)}&to=/e?z"
            if lang == "py" and verb not in ("GET", "POST"):
                verb, send = "GET", False
        if lang == "py":
            url = f"B + {q(path)}" + (f" + urllib.parse.quote({q(r.choice(WORDS))}, safe='')" if enc else "")
            out.append(f"show(urllib.request.Request({url}, headers={q(heads)}, method='{verb}'" + (f", data={q(body)}.encode()" if send else "") + "))")
        elif lang == "js":
            url = f"B + {q(path)}" + (f" + encodeURIComponent({q(r.choice(WORDS))})" if enc else "")
            out.append(f"await show(await fetch({url}, {{ method: '{verb}', headers: {q(heads)}" + (f", body: {q(body)}" if send else "") + " }))")
        else:
            url = f"B + {q(path)}" + (f" + Uri.EscapeDataString({q(r.choice(WORDS))})" if enc else "")
            out.append(f"var q{len(out)} = new HttpRequestMessage(HttpMethod.{verb.title()}, {url});")
            me = f"q{len(out) - 1}"
            out += [f"{me}.Headers.Add({q(k)}, {q(v)});" for k, v in heads.items() if k in ("X-A", "x-b", "X-Long-Name", "X_c")]
            if send:
                out.append(f"{me}.Content = new StringContent({q(body)}, Encoding.UTF8, \"{r.choice(['application/json', 'text/plain'])}\");")
            out.append(f"await Show(await http.SendAsync({me}));")
    text = "\n".join(out) + "\n"
    return t.PY + text if lang == "py" else t.JS + text if lang == "js" else t.CS + text + t.CS_END


if __name__ == "__main__":
    count, seed = int(sys.argv[1]) if len(sys.argv) > 1 else 30, int(sys.argv[2]) if len(sys.argv) > 2 else random.randrange(10**6)
    t.PORT, t.OTHER = net_server.start(), net_server.start()
    t.ENV = dict(os.environ, NO_PROXY="*", no_proxy="*")

    def one(i):  # about a second each
        lang = ("py", "js", "cs")[i % 3]
        if lang == "py" and not t.REAL:
            return None
        src = program(random.Random(seed + i), lang)
        _, ok, text = t.same((lang, src))
        return None if ok else (seed + i, lang, src, text)
    with ThreadPoolExecutor(5) as ex:
        bad = [b for b in ex.map(one, range(count)) if b]
    for s, lang, src, text in bad:
        print(f"seed {s} ({lang})\n{text}")
    print(f"{count} programs, {len(bad)} different (first seed {seed})")
    sys.exit(bool(bad))
