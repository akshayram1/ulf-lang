"""Requests: programs that must do the same as the real language, what must be refused, what must stop, secrets, the C part, and
attempts to fool the prover. Everything talks to a server in this program, nothing leaves the computer. python3 tests/net_tests.py [part of a name]"""
import json, os, shutil, ssl, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import net_server  # noqa: E402

ULF, NET = os.path.join(HERE, "..", "bin", "ulf"), os.path.join(HERE, "..", "ulf", "net.c")
# Before 3.11, Python did not follow 308 and had another class for timeouts.
REAL = sys.executable if sys.version_info >= (3, 11) else next((p for p in map(shutil.which, ("python3.14", "python3.13", "python3.12", "python3.11")) if p), None)
PY = """use python
import json
import os
import time
import urllib.request
import urllib.error
import urllib.parse
import http.client
from typing import TypedDict
class Echo(TypedDict):
    method: str
    path: str
    body: str
    heads: str
B = "http://127.0.0.1:PORT"
C = "http://127.0.0.1:OTHER"
def show(req: urllib.request.Request) -> None:
    with urllib.request.urlopen(req, timeout=5) as r:
        e: Echo = json.loads(r.read())
        print(r.status, e["method"], e["path"], repr_(e["body"]), e["heads"])
def repr_(s: str) -> str:
    return "[" + s + "]"
def kind(path: str) -> None:
    try:
        with urllib.request.urlopen(path, timeout=0.7) as r:
            print(r.status, r.reason, repr_(r.read().decode()))
    except urllib.error.HTTPError as e:
        print("http", e.code, e.reason, e, repr_(e.read().decode()), e.headers.get("location"))
    except urllib.error.URLError as e:
        print("url", type(e).__name__)
    except (TimeoutError, ConnectionError) as e:
        print(type(e).__name__, e)
    except Exception as e:
        print("other", type(e).__name__)
"""
JS = """use js
interface Echo { method: string; path: string; body: string; heads: string }
const B = "http://127.0.0.1:PORT"
const C = "http://127.0.0.1:OTHER"
async function show(r: Response): Promise<void> {
  const e: Echo = await r.json()
  console.log(r.status, r.ok, e.method, e.path, JSON.stringify(e.body), e.heads, r.url)
}
async function kind(url: string): Promise<void> {
  try {
    const r = await fetch(url, { signal: AbortSignal.timeout(700) })
    console.log(r.status, r.statusText, r.ok, r.url)
    console.log(await r.text())
  } catch (e) {
    console.log(e instanceof TypeError, String(e))
  }
}
"""
CS = """use csharp
using System;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Threading.Tasks;
var B = "http://127.0.0.1:PORT";
var C = "http://127.0.0.1:OTHER";
using var http = new HttpClient();
"""
CS_END = """
static async Task Show(HttpResponseMessage r) {
    var e = JsonSerializer.Deserialize<Echo>(await r.Content.ReadAsStringAsync())!;
    Console.WriteLine($"{(int)r.StatusCode} {r.IsSuccessStatusCode} {e.method} {e.path} [{e.body}] {e.heads}");
}
static async Task Kind(string url) {
    using var http = new HttpClient { Timeout = TimeSpan.FromMilliseconds(700) };
    try {
        var r = await http.GetAsync(url);
        Console.WriteLine($"{(int)r.StatusCode} {r.ReasonPhrase} {r.IsSuccessStatusCode} [{await r.Content.ReadAsStringAsync()}]");
        r.EnsureSuccessStatusCode();
    } catch (TaskCanceledException e) {
        Console.WriteLine(e.Message);
    } catch (HttpRequestException e) {
        Console.WriteLine("request " + (e.Message.Contains("(") ? e.Message : ""));
    } catch (Exception e) {
        Console.WriteLine(e.GetType().Name);
    }
}
class Echo { public string method { get; set; } = ""; public string path { get; set; } = ""; public string body { get; set; } = ""; public string heads { get; set; } = ""; }
"""
KINDS = ["/status/200", "/status/201", "/status/400", "/status/404", "/status/500", "/status/503", "/status/204", "/slow", "/close", "/cut", "/garbage", "/chunks", "/early", "/reason", "/loop"]


def both(text, *more): return "".join(text % p for p in more)


CODES = (301, 302, 303, 307, 308)
# Not compared: Python takes 103 (early hints) for the answer, ulf waits for the real one; and Node sometimes loses the text of a 301
# that names no new address, ulf returns it.
SAME = [
    ("py answers", PY + both("kind(B + '%s')\n", *(k for k in KINDS if k != "/early"), "/noreason", "/status/304", "/status/301", "/bad", "/latin") + "kind('abc')\nkind('')\nkind(B + '/a b')\nkind('http://127.0.0.1:1/')\n"),
    ("py slow drops are fine", PY + "with urllib.request.urlopen(B + '/drip', timeout=1) as r:\n    print(r.read().decode())\n"),
    ("py what is sent", PY + "R = urllib.request.Request\nshow(R(B + '/a?b=1#c'))\n".replace("R = urllib.request.Request\n", "").replace("R(", "urllib.request.Request(") +
     "data = json.dumps({'q': 'h\u00e9 \\n'}).encode()\nreq = urllib.request.Request(B + '/p', data=data, headers={'Content-Type': 'application/json'})\nreq.add_header('X-Later', '1')\nshow(req)\n"
     "show(urllib.request.Request(B + '/p', data=b'x', method='PUT'))\nshow(urllib.request.Request(B + '/p', method='DELETE'))\nshow(urllib.request.Request(B + '/p', method='POST'))\n"
     "show(urllib.request.Request(B + '/p', data=urllib.parse.urlencode({'a b': '1&2', '\u00e9': '~/x'}).encode('utf-8')))\nshow(urllib.request.Request(B + '/p', data=b'', headers={'X-E': ''}))\n"
     "with urllib.request.urlopen(B + '/q', b'a=1', 5) as r:\n    print(r.getcode(), r.read().decode())\n"),
    ("py redirects", PY + both("show(urllib.request.Request(B + '/go?code=%d&to=/e', headers={'X-A': '1', 'Authorization': 's'}))\n", *CODES) +
     both("show(urllib.request.Request(B + '/go?code=%d&to=/e', headers={'Content-Type': 'a/b', 'Content-Language': 'en'}))\n", *CODES) +
     both("show(urllib.request.Request(B + '/go?code=%d&to=/e', data=b'd', headers={'X-A': '1', 'Content-Language': 'en'}))\n", 301, 302, 303) +
     both("try:\n    show(urllib.request.Request(B + '/go?code=%d&to=/e', data=b'd'))\nexcept urllib.error.HTTPError as e:\n    print(e.code, e)\n", 307, 308) +
     "try:\n    show(urllib.request.Request(B + '/go?code=302&to=/e', method='PUT', data=b'd'))\nexcept urllib.error.HTTPError as e:\n    print(e.code, e)\n"
     "with urllib.request.urlopen(B + '/go?code=302&to=' + urllib.parse.quote(C + '/x?y=1', safe='')) as r:\n    print(r.url == C + '/x?y=1', r.geturl() == r.url)\n"),
    ("py headers of an answer", PY + "r = urllib.request.urlopen(B + '/heads')\nfor n in ['x-one', 'X-TWO', 'x-empty', 'x-latin', 'x-colon', 'nope', 'set-cookie']:\n    print(n, r.headers.get(n), r.getheader(n), r.headers.get(n, 'd'), r.getheader(n, 'd'), r.headers[n])\nr.close()\n"),
    ("py text helpers", PY + "for s in ['a b/c?d=e&f', '\u00e9\u20ac\U0001F600~_-.', '', '%41+', \"!*'()\"]:\n    print(urllib.parse.quote(s), urllib.parse.quote(s, safe=''), urllib.parse.quote_plus(s))\nprint(urllib.parse.urlencode({'q': 'a b', 'x': '\u00e9/+'}))\n"),
    ("py environment", PY + "print(os.environ['ULF_T_KEY'], os.environ.get('ULF_T_NO'), os.getenv('ULF_T_NO', 'd'), os.environ.get('ULF_T_EMPTY', 'd') == '', 'ULF_T_KEY' in os.environ, 'ULF_T_NO' not in os.environ)\n"
     "k = os.environ.get('ULF_T_KEY')\nif k is not None:\n    print(len(k))\nif not os.environ.get('ULF_T_EMPTY'):\n    print('empty')\ntime.sleep(0.01)\ntime.sleep(0)\n"),
    ("py from import", "use python\nfrom urllib.request import urlopen, Request\nfrom urllib.error import HTTPError, URLError\nfrom urllib.parse import quote\nfrom time import sleep\nfrom os import environ, getenv\n"
     "def get(u: str) -> int:\n    try:\n        with urlopen(Request(u, headers={'X': environ['ULF_T_KEY']}), timeout=3) as r:\n            return r.status\n    except HTTPError as e:\n        return -e.code\n    except URLError:\n        return 0\n"
     "sleep(0.01)\nprint(get('http://127.0.0.1:PORT/' + quote('a b')), get('http://127.0.0.1:PORT/status/418'), get('http://127.0.0.1:1/'), getenv('ULF_T_NO'))\n"),
    ("py bytes in a variable", PY + "def f(p: str) -> str:\n    with urllib.request.urlopen(B + p, timeout=3) as r:\n        raw = r.read()\n    return raw.decode('utf-8')\nprint(f('/chunks'))\nwith urllib.request.urlopen(B + '/json?v=[1,2]') as r:\n    body = r.read()\nxs: list[int] = json.loads(body)\nprint(len(xs), xs[1])\nwith urllib.request.urlopen(B + '/json?v=[3]') as r:\n    ys: list[int] = json.load(r)\nprint(ys[0])\n"),
    ("py broken json", PY + "for v in ['{', '1', '[1]', 'nul']:\n    try:\n        with urllib.request.urlopen(B + '/json?v=' + urllib.parse.quote(v)) as r:\n            xs: list[int] = json.loads(r.read())\n            print(len(xs))\n    except json.JSONDecodeError:\n        print('broken', v)\n".replace("'1', ", "")),
    ("py retries", PY + "def get(p: str, tries: int) -> str | None:\n    for i in range(tries):\n        try:\n            with urllib.request.urlopen(B + p, timeout=1) as r:\n                return r.read().decode()\n        except urllib.error.HTTPError as e:\n            if e.code < 500:\n                return None\n            print('again', i, e.code)\n            time.sleep(0.01 * i)\n    return None\nfor p in ['/status/503', '/status/404', '/chunks']:\n    got = get(p, 3)\n    print(got)\n"),
    ("py a line end in a header", PY + "for v in ['a\\nX-Evil: 1', 'key\\n', 'a\\rb']:\n    try:\n        show(urllib.request.Request(B + '/p', headers={'X-A': v}))\n    except ValueError as e:\n        print(type(e).__name__)\n"),
    ("py big", PY + "with urllib.request.urlopen(B + '/big?n=5000000') as r:\n    s = r.read().decode()\nprint(len(s), s[4999990:])\nshow_len = 'x' \nreq = urllib.request.Request(B + '/p', data=s.encode())\nwith urllib.request.urlopen(req) as r:\n    print(len(r.read().decode()) > 5000000)\n".replace("show_len = 'x' \n", "")),
    ("py an answer goes through functions", PY + "def ask(p: str) -> http.client.HTTPResponse:\n    return urllib.request.urlopen(B + p, timeout=3)\ndef read(r: http.client.HTTPResponse) -> str:\n    return r.read().decode()\na = ask('/json?v=1')\nb = ask('/json?v=2')\nprint(read(b), read(a), a.status)\n"),
    ("js answers", JS + both("await kind(B + '%s')\n", *KINDS, "/noreason", "/status/304", "/bom") + "await kind('abc')\nawait kind('')\nawait kind(B + '/a b?c d\\'e')\nawait kind(B + '/\u00e9/\u20ac')\nawait kind('http://127.0.0.1:1/')\nawait kind(B + '/x#y')\nawait kind(B + '/a.b/..c?x=/../y')\n"),
    ("js time covers the whole answer", JS + "try {\n  const r = await fetch(B + '/drip', { signal: AbortSignal.timeout(900) })\n  console.log(r.status)\n  console.log(await r.text())\n} catch (e) {\n  if (e instanceof Error) { console.log(e.name, e.message) }\n}\n"),
    ("js what is sent", JS + "await show(await fetch(B + '/a?b=1#c'))\nawait show(await fetch(B + '/p', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-A': ' trimmed\\n' }, body: JSON.stringify({ q: 'h\u00e9 \\n' }) }))\n"
     "await show(await fetch(B + '/p', { method: 'put', body: 'x' }))\nawait show(await fetch(B + '/p', { method: 'DELETE' }))\nawait show(await fetch(B + '/p', { method: 'POST' }))\nawait show(await fetch(B + '/p', { method: 'PATCH', body: '' }))\nconst h = new Map<string, string>([['X-B', '2']])\nawait show(await fetch(B + '/p', { headers: h }))\n"
     "try { await fetch(B + '/p', { method: 'GET', body: 'x' }) } catch (e) { console.log(String(e)) }\nconst head = await fetch(B + '/p', { method: 'HEAD' })\nconsole.log(head.status, (await head.text()).length)\n"),
    ("js redirects", JS + both("await show(await fetch(B + '/go?code=%d&to=/e', { headers: { 'X-A': '1', Authorization: 's' } }))\n", *CODES) +
     both("await show(await fetch(B + '/go?code=%d&to=/e', { method: 'POST', body: 'd', headers: { 'X-A': '1', 'Content-Language': 'en', 'Content-Type': 'a/b' } }))\n", *CODES) + both("await show(await fetch(B + '/go?code=%d&to=/e', { method: 'PUT', body: 'd' }))\n", *CODES) +
     "await show(await fetch(B + '/go?code=302&to=' + encodeURIComponent(C + '/x?y=1'), { headers: { 'X-A': '1', Authorization: 's', Cookie: 'c=1' } }))\n"),
    ("js headers of an answer", JS + "const r = await fetch(B + '/heads')\nfor (const n of ['x-one', 'X-TWO', 'x-empty', 'x-latin', 'x-colon', 'nope']) {\n  console.log(n, JSON.stringify(r.headers.get(n)), r.headers.has(n), r.headers.get(n) ?? 'd')\n}\n"),
    ("js environment and text", JS + "console.log(process.env.ULF_T_KEY, process.env.ULF_T_NO, process.env['ULF_T_NO'] ?? 'd', process.env.ULF_T_EMPTY ?? 'd', process.env.ULF_T_EMPTY || '', process.env.ULF_T_KEY!.length)\nconst k = process.env.ULF_T_KEY\nif (k !== undefined) { console.log(k.length) }\n"
     "for (const s of ['a b/c?d=e&f', '\u00e9\u20ac\U0001F600~_-.', '', '%41+', \"!*'()\"]) { console.log(encodeURIComponent(s)) }\nawait new Promise(resolve => setTimeout(resolve, 10))\nawait new Promise((done) => setTimeout(done, 1))\n"),
    ("js read twice", JS + "const r = await fetch(B + '/chunks')\nconsole.log(await r.text())\ntry { console.log(await r.text()) } catch (e) { console.log(String(e)) }\n"),
    ("js main without await", JS + "async function main(): Promise<void> {\n  const r = await fetch(B + '/json?v=[1,2]')\n  const xs = (await r.json()) as int[]\n  console.log(xs.length)\n}\nmain()\n"),
    ("js json errors", JS + "for (const v of ['{', '[1]']) {\n  try {\n    const r = await fetch(B + '/json?v=' + encodeURIComponent(v))\n    const xs = await r.json() as int[]\n    console.log(xs.length)\n  } catch (e) {\n    console.log(e instanceof SyntaxError)\n  }\n}\n"),
    ("js a line end in a header", JS + "for (const v of ['a\\nX-Evil: 1', 'a\\rb']) {\n  try { await show(await fetch(B + '/p', { headers: { 'X-A': v } })) } catch (e) { console.log(e instanceof TypeError) }\n}\n"),
    ("cs answers", CS + both("await Kind(B + \"%s\");\n", *(k for k in KINDS if k not in ("/loop", "/early")), "/bom", "/status/304") + "await Kind(\"abc\");\nawait Kind(B + \"/a b\");\nawait Kind(B + \"/\u00e9\");\nawait Kind(B + \"/drip\");\n" + CS_END),
    ("cs what is sent", CS + "http.DefaultRequestHeaders.Add(\"X-D\", \"1\");\nhttp.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue(\"Bearer\", \"k\");\nawait Show(await http.GetAsync(B + \"/a?b=1#c\"));\n"
     "await Show(await http.PostAsync(B + \"/p\", new StringContent(JsonSerializer.Serialize(new { q = \"h\u00e9\" }), Encoding.UTF8, \"application/json\")));\nvar text = new StringContent(\"plain\");\nawait Show(await http.PutAsync(B + \"/p\", text));\nawait Show(await http.PostAsync(B + \"/p\", null));\nawait Show(await http.DeleteAsync(B + \"/p\"));\n"
     "var req = new HttpRequestMessage(HttpMethod.Patch, B + \"/p\");\nreq.Headers.Add(\"X-D\", \"2\");\nreq.Headers.Add(\"X-E\", \"3\");\nreq.Content = new StringContent(\"c\", Encoding.UTF8);\nawait Show(await http.SendAsync(req));\n" + CS_END),
    ("cs redirects", CS + "http.DefaultRequestHeaders.Add(\"X-D\", \"1\");\nhttp.DefaultRequestHeaders.Add(\"Authorization\", \"s\");\n" + both("await Show(await http.GetAsync(B + \"/go?code=%d&to=/e\"));\n", *CODES) + both("await Show(await http.PostAsync(B + \"/go?code=%d&to=/e\", new StringContent(\"d\")));\n", *CODES) +
     both("await Show(await http.PutAsync(B + \"/go?code=%d&to=/e\", new StringContent(\"d\")));\n", *CODES) + CS_END),
    ("cs statuses and text", CS + "var r = await http.GetAsync(B + \"/status/429\");\nif (r.StatusCode == HttpStatusCode.TooManyRequests) { Console.WriteLine(\"wait\"); }\nConsole.WriteLine(r.StatusCode != HttpStatusCode.OK);\nConsole.WriteLine((int)r.StatusCode >= 400);\nConsole.WriteLine(await http.GetStringAsync(B + \"/chunks\"));\n"
     "try { Console.WriteLine(await http.GetStringAsync(B + \"/status/404\")); } catch (HttpRequestException e) { Console.WriteLine(e.Message); }\nConsole.WriteLine(Uri.EscapeDataString(\"a b/c?d=e&f\u00e9~!*'()\"));\nvar k = Environment.GetEnvironmentVariable(\"ULF_T_KEY\");\nif (k != null) { Console.WriteLine(k.Length); }\n"
     "Console.WriteLine(Environment.GetEnvironmentVariable(\"ULF_T_NO\") ?? \"d\");\nConsole.WriteLine(Environment.GetEnvironmentVariable(\"ULF_T_KEY\")!);\nawait Task.Delay(5);\n" + CS_END),
    ("cs a line end in a header", CS + "try { http.DefaultRequestHeaders.Add(\"X-A\", \"a\\nX-Evil: 1\"); await Show(await http.GetAsync(B + \"/p\")); } catch (FormatException) { Console.WriteLine(\"format\"); }\n" + CS_END),
]
FETCH = "with urllib.request.urlopen(%s, timeout=3) as r:\n    print(r.read().decode())\n"
CASES = [
    ("stop: other kinds of addresses", PY + FETCH % "'file:///etc/passwd'", "only addresses that start with http"),
    ("stop: ftp", PY + FETCH % "'ftp://127.0.0.1/x'", "only addresses that start with http"),
    ("stop: a line end in an address", PY + FETCH % "B + '/a\\nHost: evil'", "control character"),
    ("stop: a null in an address", PY + FETCH % "B + '/a\\0b'", "control character"),
    ("stop: user and password in an address", PY + FETCH % "'http://a:b@127.0.0.1:PORT/'", "the name of the server"),
    ("stop: a backslash in an address", JS + "await fetch('http://127.0.0.1:PORT\\\\@evil/')\n", "the name of the server"),
    ("stop: characters that must be encoded", PY + FETCH % "B + '/{x}'", "%7B"),
    ("stop: steps up in an address", JS + "await fetch(B + '/files/%2E./secret')\n", "/../"),
    ("stop: redirect to a file", PY + FETCH % "B + '/go?code=302&to=file:///etc/passwd'", "not safe"),
    ("stop: a header twice", PY + "req = urllib.request.Request(B, headers={'X-A': '1', 'x-a': '2'})\n" + FETCH % "req", "twice"),
    ("stop: a header that ulf sets", PY + "req = urllib.request.Request(B, headers={'Content-Length': '1'})\n" + FETCH % "req", "sets the header"),
    ("stop: a bad header name", PY + "req = urllib.request.Request(B, headers={'X A': '1'})\n" + FETCH % "req", "header name"),
    ("stop: a header that is not ASCII", PY + "req = urllib.request.Request(B, headers={'X-A': '\u00e9'})\n" + FETCH % "req", "plain ASCII"),
    ("stop: a bad method", PY + "req = urllib.request.Request(B, method='GET /x')\n" + FETCH % "req", "method"),
    ("stop: a missing variable", PY + "print(os.environ['ULF_T_NO'])\n", "'ULF_T_NO' is not set"),
    ("stop: a missing variable in js", JS + "console.log(process.env.ULF_T_NO!.length)\n", "'ULF_T_NO' is not set"),
    ("stop: compressed", PY + FETCH % "B + '/gzip'", "compressed"),
    ("stop: read twice", PY + "r = urllib.request.urlopen(B + '/json?v=1')\nprint(len(r.read().decode()))\nprint(len(r.read().decode()))\n", "already read", "1\n"),
    ("stop: read after with", PY + "with urllib.request.urlopen(B + '/json?v=1') as r:\n    print(r.status)\nprint(r.read().decode())\n", "already read or closed", "200\n"),
    ("stop: another charset", CS + "Console.WriteLine(await http.GetStringAsync(B + \"/latin\"));\n" + CS_END, "not UTF-8"),
    ("stop: not text in js", JS + "console.log(await (await fetch(B + '/bad')).text())\n", "not UTF-8"),
    ("stop: wrong shape", PY + "with urllib.request.urlopen(B + '/json?v={}') as r:\n    e: Echo = json.loads(r.read())\n    print(e['path'])\n", "stopped"),
    ("stop: sleeping backwards", PY + "x = -1.0\ntime.sleep(x)\n", "waiting time"),
    ("uncaught status", PY + FETCH % "B + '/status/404'", "HTTP Error 404: Not Found"[:0] + "404 Not Found"),
    ("uncaught in js", JS + "await fetch('http://127.0.0.1:1/')\n", "no connection to the server"),
    ("refused: no await", JS + "const r = fetch(B)\nconsole.log(1)\n", "await"),
    ("refused: no await on text", JS + "const r = await fetch(B)\nconsole.log(r.text())\n", "await"),
    ("refused: async call without await", JS + "async function f(): Promise<int> { return 1 }\nf()\nconsole.log(2)\n", "write 'await'"),
    ("refused: a promise in a variable", JS + "async function f(): Promise<int> { return 1 }\nconst p = f()\nconsole.log(await f())\n", "write 'await'"),
    ("refused: await of a plain function", JS + "function f(): int { return 1 }\nconsole.log(await f())\n", "not an async function"),
    ("refused: await in a plain function", JS + "function f(): int { const r = await fetch(B); return r.status }\nconsole.log(f())\n", "async"),
    ("refused: Promise.all", JS + "await Promise.all([kind(B), kind(B)])\n", "one after another"),
    ("refused: a class that js does not have", JS + "try { await kind(B) } catch (e) { console.log(e instanceof TimeoutError) }\n", "e.name"),
    ("refused: cs no await", CS + "var r = http.GetAsync(B);\n" + CS_END, "await"),
    ("refused: cs async call without await", CS + "Kind(B);\n" + CS_END, "write 'await'"),
    ("refused: printing a cs status", CS + "var r = await http.GetAsync(B);\nConsole.WriteLine(r.StatusCode);\n" + CS_END, "(int)r.StatusCode"),
    ("refused: printing bytes", PY + "r = urllib.request.urlopen(B)\nprint(r.read())\n", "decode"),
    ("refused: using bytes as text", PY + "d = 'x'.encode()\nprint(d)\n", "bytes"),
    ("refused: bytes and text in one name", PY + "d = 'x'\nd = d.encode()\nprint(1)\n", "another name"),
    ("refused: text as data", PY + "r = urllib.request.urlopen(B, 'x')\nprint(r.status)\n", "encode"),
    ("refused: numbers in headers", PY + "r = urllib.request.Request(B, headers={'X': 1})\n", "this value is int"),
    ("refused: raising HTTPError", PY + "raise urllib.error.HTTPError('x')\n", "raising"),
    ("refused: the code of another error", PY + "try:\n    kind(B)\nexcept urllib.error.URLError as e:\n    print(e.code)\n", "HTTPError"),
    ("refused: an answer as JSON", JS + "const r = await fetch(B)\nconsole.log(JSON.stringify(r))\n", ""),
    ("refused: an answer printed", JS + "const r = await fetch(B)\nconsole.log(r)\n", ""),
    ("refused: hidden fields", JS + "const r = await fetch(B)\nconsole.log(r.id)\n", "supported"),
    ("refused: a secret key in the code", PY + "KEY = 'sk-ant-api03-" + "a1B2" * 8 + "'\nprint(1)\n", "secret key"),
    ("refused: a secret key in a comment", JS + "// ghp_" + "a1B2" * 9 + "\nconsole.log(1)\n", "secret key"),
]
CLAIMS = [
    ("nothing is known about the text", "# ensures: result == 'a'\ndef f(u: str) -> str:\n    with urllib.request.urlopen(u, timeout=3) as r:\n        return r.read().decode()\n", False),
    ("two requests can differ", "# ensures: result == 0\ndef f(u: str) -> int:\n    a = urllib.request.urlopen(u, timeout=3)\n    b = urllib.request.urlopen(u, timeout=3)\n    return a.status - b.status\n", False),
    ("the status of an answer in Python", "# ensures: result >= 200 and result <= 299\ndef f(u: str) -> int:\n    r = urllib.request.urlopen(u, timeout=3)\n    return r.status\n", "rule"),
    ("a status that is too narrow", "# ensures: result == 200\ndef f(u: str) -> int:\n    r = urllib.request.urlopen(u, timeout=3)\n    return r.status\n", False),
    ("the code of an error", "# ensures: result >= 0 and result <= 999\ndef f(u: str) -> int:\n    try:\n        r = urllib.request.urlopen(u, timeout=3)\n        return r.status\n    except urllib.error.HTTPError as e:\n        return e.code\n    except Exception:\n        return 0\n", "rule"),
    ("an error status is possible", "# ensures: result < 400\ndef f(u: str) -> int:\n    try:\n        r = urllib.request.urlopen(u, timeout=3)\n        return r.status\n    except urllib.error.HTTPError as e:\n        return e.code\n    except Exception:\n        return 0\n", False),
    ("the handler can run", "# ensures: result == 1\ndef f(u: str) -> int:\n    n = 1\n    try:\n        urllib.request.urlopen(u, timeout=3).close()\n    except Exception:\n        n = 2\n    return n\n".replace("urllib.request.urlopen(u, timeout=3).close()", "r = urllib.request.urlopen(u, timeout=3)"), False),
    ("an environment variable can be missing", "# ensures: result == 1\ndef f(k: str) -> int:\n    v = os.environ.get(k)\n    if v is None:\n        return 0\n    return 1\n", False),
    ("a header can be missing", "# ensures: result == 1\ndef f(u: str) -> int:\n    r = urllib.request.urlopen(u, timeout=3)\n    if r.headers.get('x') is None:\n        return 0\n    return 1\n", False),
    ("a calculation beside a request", "# requires: n >= 0 and n < 100\n# ensures: result == n * 2\ndef f(u: str, n: int) -> int:\n    r = urllib.request.urlopen(u, timeout=3)\n    return n + n\n", "rule"),
]
TRY_C = r'''
#include <assert.h>
#include <curl/curl.h>
#include NET
#define S(x) (const uint8_t *)(x), strlen(x)
int main(int argc, char **argv) {
    assert(O_WRITEDATA == CURLOPT_WRITEDATA && O_URL == CURLOPT_URL && O_ERRORBUFFER == CURLOPT_ERRORBUFFER && O_POSTFIELDS == CURLOPT_POSTFIELDS);
    assert(O_HTTPHEADER == CURLOPT_HTTPHEADER && O_HEADERDATA == CURLOPT_HEADERDATA && O_CUSTOMREQUEST == CURLOPT_CUSTOMREQUEST && O_NOBODY == CURLOPT_NOBODY);
    assert(O_POST == CURLOPT_POST && O_HTTPGET == CURLOPT_HTTPGET && O_HTTP_VERSION == CURLOPT_HTTP_VERSION && O_PROTOCOLS == 181 && O_PATH_AS_IS == CURLOPT_PATH_AS_IS);
    assert(O_WRITEFUNCTION == CURLOPT_WRITEFUNCTION && O_HEADERFUNCTION == CURLOPT_HEADERFUNCTION && O_POSTFIELDSIZE_LARGE == CURLOPT_POSTFIELDSIZE_LARGE);
    assert(I_REDIRECT_URL == CURLINFO_REDIRECT_URL && I_OS_ERRNO == CURLINFO_OS_ERRNO && I_SIZE_UPLOAD_T == CURLINFO_SIZE_UPLOAD_T && I_PRETRANSFER == CURLINFO_PRETRANSFER_TIME);
    assert(V_HTTP_1_1 == CURL_HTTP_VERSION_1_1 && P_HTTP_HTTPS == (CURLPROTO_HTTP | CURLPROTO_HTTPS) && sizeof(cmsg) == sizeof(CURLMsg) && CURLMSG_DONE == 1);
    const char *paths[] = {"/a", "/status/404", "/heads", "/cut", "/close", "/garbage", "/chunks", "/early", "/loop", "/go?code=307&to=/e", "/go?code=302&to=/e", "/big?n=300000", "/noreason", "/slow", "/go?code=302&to=//", "/status/204"};
    const char *methods[] = {"GET", "POST", "PUT", "HEAD", "DELETE"};
    uint8_t out[8];
    for (int round = 0; round < 3; round++)
        for (size_t p = 0; p < sizeof paths / sizeof *paths; p++)
            for (size_t m = 0; m < 5; m++) {
                if (!strcmp(paths[p], "/slow") && (m || round)) continue;
                char url[300];
                snprintf(url, sizeof url, "http://127.0.0.1:%s%s", argv[1], paths[p]);
                int64_t u = round == 2 ? 3 : round, id = ulf_net_go(S(methods[m]), S(url), S("X-A: 1\nAuthorization: x\nX-Empty;\nContent-Type: a/b\n"), S("body"), m == 1 || m == 2, 700, u);
                for (int64_t w = -2; w < 12; w++) { int64_t n = ulf_net_num(id, w); if (w >= 0 && w < 5 && n > 0) { uint8_t *b = malloc((size_t)n); ulf_net_copy(id, w, b, (size_t)n); free(b); } }
                ulf_net_copy(id, 3, out, 8);
                assert(ulf_net_num(id, 3) == 0 && ulf_net_num(id, 8) == 1);
            }
    assert(ulf_net_num(0, 1) == -1 && ulf_net_num(1 << 30, 1) == -1 && ulf_net_env(S("ULF_T_NO")) == -1 && ulf_net_env(S("ULF_T_KEY")) == 5);
    puts("fine");
    return argc - 2;
}
'''


def run(d, *args, python=sys.executable):
    r = subprocess.run([python, ULF, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, cwd=d, env=ENV)
    return r.returncode, r.stdout, r.stderr


def with_file(src, *args, **kw):
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w", encoding="utf-8") as f:
            f.write(src.replace("PORT", str(PORT)).replace("OTHER", str(OTHER)))
        return run(d, *args, "a.ulf", **kw)


def same(c):
    if c[0].startswith("py") and not REAL:
        return "SKIPPED (needs Python 3.11 or newer): " + c[0], True, ""
    code, out, err = with_file(c[1], "compare", "--twice", python=REAL if c[0].startswith("py") else sys.executable)
    return "same: " + c[0], code == 0, out + err


def case(c):
    name, src, want, before = (*c, "")[:4]
    code, out, err = with_file(src, "run", *fallback_cases.native(src, name.startswith("refused:")))
    return name, code != 0 and want in out + err and "internal" not in err and "bug" not in err and "Traceback" not in err and "api03-a1" not in err and (not name.startswith("stop") or out == before), out + err


def claim(c):
    """False: the 'ensures' must not be proved. "rule": it must be, although the request itself never can."""
    name, src, true = c
    out = with_file(PY + src, "check", "--json", "--no-cache")[1]
    try:
        info = json.loads(out)
        rules = [p for p in info["problems"] if p["function"] == "f" and p["code"].startswith("rule")]
        return f"{true}: {name}", info["proofs_ran"] and any(f["name"] == "f" for f in info["functions"]) and bool(rules) == (true is False) and not info["all_proved"], out
    except (ValueError, KeyError):
        return name, False, out


def c_part(_):
    """The numbers in net.c are those of curl, and it makes no memory mistakes, also when the server misbehaves."""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(TRY_C)
        exe = os.path.join(d, "t")
        r = subprocess.run(["clang", "-g", "-Wall", "-Wextra", "-Werror", "-Wno-deprecated-declarations", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", f'-DNET="{NET}"', os.path.join(d, "t.c"), "-o", exe], capture_output=True, text=True)
        if r.returncode:
            return "the C part", False, r.stderr
        r = subprocess.run([exe, str(PORT)], capture_output=True, text=True, env=ENV)
    return "the C part", r.returncode == 0 and r.stdout == "fine\n", r.stdout + r.stderr


def secrets(_):
    """Keys do not travel to another server, tests do not send twice by accident, and reports do not show a key."""
    go = "/go?code=307&to=http%3A%2F%2F127.0.0.1%3AOTHER%2Fe"
    a = with_file(PY + f"show(urllib.request.Request(B + '{go}', headers={{'Authorization': 'Bearer s', 'x-api-key': 's', 'Cookie': 's', 'X-Auth-Token': 's', 'X-Plain': 'p'}}))\n", "run")
    b = with_file(PY + "kind(B)\n", "compare")
    c = with_file(PY + "K = 'sk-proj-" + "a1B2" * 8 + "'\n", "check", "--json")
    ok = a[1].split() == "200 GET /e [] x-plain=p".split() and b[0] == 1 and "--twice" in b[2] and "a1B2" not in c[1] + c[2] and "secret key" in c[1]
    return "secrets", ok, f"{a}\n{b}\n{c}"


def example(_):
    """examples/ask_ai.ulf against a pretend AI model: busy once, then an answer; and a wrong key."""
    def ask(key):
        env = dict(ENV, AI_URL=f"http://127.0.0.1:{PORT}/v1/messages", AI_MODEL="tiny", ANTHROPIC_API_KEY=key)
        return subprocess.run([sys.executable, ULF, "run", os.path.join(HERE, "..", "examples", "ask_ai.ulf")], input='two "words" \u00e9\n', capture_output=True, text=True, env=env)
    a, b = ask("test"), ask("other")
    ok = a.stdout == 'The server is busy (529)\n(5 tokens in, 7 out)\ntiny heard: two "words" \u00e9\n' and b.stdout == "The server refused (401): wrong key\n"
    return "the AI example", ok, f"{a}\n{b}"


def tls(_):
    """A server that cannot prove who it is gets nothing, in all three languages."""
    with tempfile.TemporaryDirectory() as d:
        made = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "k.pem", "-out", "c.pem", "-days", "2", "-subj", "/CN=localhost"], capture_output=True, cwd=d)
        if made.returncode:
            return "SKIPPED (no openssl): https", True, ""
        s, seen = net_server.Server(("127.0.0.1", 0), net_server.Handler), []
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(os.path.join(d, "c.pem"), os.path.join(d, "k.pem"))
        s.socket = ctx.wrap_socket(s.socket, server_side=True, do_handshake_on_connect=False)
        s.RequestHandlerClass = type("H", (net_server.Handler,), {"handle_one_request": lambda h: (net_server.Handler.handle_one_request(h), seen.append(getattr(h, "path", "")))})
        threading.Thread(target=s.serve_forever, daemon=True).start()
        u = f"https://localhost:{s.server_port}/secret"
        a = with_file(PY + f"kind('{u}')\n", "run")
        b = with_file(JS + f"await kind('{u}')\n", "run")
        c = with_file(CS + f'await Kind("{u}");\n' + CS_END, "run")
        s.shutdown()
    return "https without a trusted certificate", a[1] == "url URLError\n" and b[1] == "true TypeError: fetch failed\n" and c[1].startswith("request") and not any(seen), f"{a}\n{b}\n{c}\n{seen}"


def library(_):
    """Functions that use the network stay out of a library, and do not get in the way of the others."""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "a.ulf"), "w") as f:
            f.write("use python\nimport urllib.request\ndef get(u: int) -> int:\n    try:\n        return urllib.request.urlopen('http://127.0.0.1:1/', timeout=1).status\n    except Exception:\n        return 0\ndef twice(n: int) -> int:\n    return n * 2\n")
        r = run(d, "build", "--lib", "a.ulf", "-o", "x_lib")
        c = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'x_lib'); import x as m; print(m.twice(4), hasattr(m, 'get'))"], capture_output=True, text=True, cwd=d)
    return "libraries", c.stdout == "8 False\n", f"{r}\n{c}"


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    PORT, OTHER = net_server.start(), net_server.start()
    ENV = dict(os.environ, ULF_T_KEY="k-1 2", ULF_T_EMPTY="", NO_PROXY="*", no_proxy="*")
    ENV.pop("ULF_T_NO", None)
    jobs = [(c_part, None), (secrets, None), (library, None), (tls, None), (example, None)] if not part else []
    jobs += [(fn, c) for fn, cs in ((same, SAME), (case, CASES), (claim, CLAIMS)) for c in cs if part in c[0]]
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda j: j[0](j[1]), jobs))
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} network checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
