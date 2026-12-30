"""Several requests at the same time: programs that must do the same as the real language, that must really overlap, what must be refused, the C
part, and attempts to fool the prover. Everything talks to a server in this program. python3 tests/parallel_tests.py [part of a name]"""
import json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import net_server  # noqa: E402

ULF, NET = os.path.join(HERE, "..", "bin", "ulf"), os.path.join(HERE, "..", "ulf", "net.c")
REAL = sys.executable if sys.version_info >= (3, 11) else next((p for p in map(shutil.which, ("python3.14", "python3.13", "python3.12", "python3.11")) if p), None)


class Handler(net_server.Handler):
    """?wait=0.3 answers later. The server counts how many requests it has at the same time, and remembers what it was asked."""
    def answer(self):
        s, wait = self.server, float(dict(urllib.parse.parse_qsl(self.path.partition("?")[2])).get("wait", 0))
        with s.lock:
            s.now += 1
            s.peak = max(s.peak, s.now)
            s.seen.append(f"{self.command} {self.path}")
        time.sleep(wait)
        with s.lock:
            s.now -= 1
            s.done.append(f"{self.command} {self.path}")
        net_server.Handler.answer(self)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = answer


def start():
    s = net_server.Server(("127.0.0.1", 0), Handler)
    s.now, s.peak, s.seen, s.done, s.lock = 0, 0, [], [], threading.Lock()
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


PY = """use python
import json
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
B = "http://127.0.0.1:PORT"
def get(path: str) -> str:
    with urllib.request.urlopen("http://127.0.0.1:PORT" + path, timeout=5) as r:
        return r.read().decode()
def careful(path: str) -> str:
    try:
        with urllib.request.urlopen("http://127.0.0.1:PORT" + path, timeout=0.7) as r:
            return str(r.status) + " " + r.read().decode()
    except urllib.error.HTTPError as e:
        return "http " + str(e.code) + " " + e.read().decode()
    except Exception as e:
        return type(e).__name__
"""
JS = """use js
interface User { id: int; name: string }
const B = "http://127.0.0.1:PORT"
async function load(id: int): Promise<string> {
  const r = await fetch(`${B}/json?v=${id}&wait=0.3`)
  if (!r.ok) { throw new Error("bad") }
  return await r.text()
}
async function get(path: string): Promise<string> {
  const r = await fetch(B + path, { signal: AbortSignal.timeout(700) })
  if (!r.ok) { throw new Error("status " + String(r.status)) }
  return await r.text()
}
async function careful(path: string): Promise<string> {
  try { return await get(path) } catch (e) { return String(e) }
}
async function user(id: int): Promise<User> {
  const text = JSON.stringify({ id: id, name: "n" + String(id) })
  const r = await fetch(B + "/json?v=" + encodeURIComponent(text))
  return (await r.json()) as User
}
async function save(path: string, text: string): Promise<void> {
  const r = await fetch(B + path, { method: "POST", body: text })
  if (r.status !== 200) { throw new Error("not saved") }
}
"""
CS = """use csharp
using System;
using System.Linq;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Threading.Tasks;
var B = "http://127.0.0.1:PORT";
using var http = new HttpClient();
"""
CS_END = """
static async Task<string> Get(string path) {
    using var http = new HttpClient { Timeout = TimeSpan.FromMilliseconds(700) };
    return await http.GetStringAsync("http://127.0.0.1:PORT" + path);
}
static async Task<string> Careful(string path) {
    try { return await Get(path); } catch (TaskCanceledException e) { return e.Message; } catch (HttpRequestException) { return "request"; }
}
static async Task Save(string path, string text) {
    using var http = new HttpClient();
    var r = await http.PostAsync("http://127.0.0.1:PORT" + path, new StringContent(text));
    r.EnsureSuccessStatusCode();
}
class Api {
    public string Base { get; set; } = "";
    public async Task<int> Size(int n) {
        using var http = new HttpClient();
        var r = await http.GetAsync($"{Base}/big?n={n}");
        var s = await r.Content.ReadAsStringAsync();
        return s.Length;
    }
}
"""
PATHS = ["/status/200", "/status/404", "/status/500", "/slow", "/close", "/cut", "/garbage", "/chunks", "/loop", "/go?code=302&to=/json?v=5", "/noreason", "/bom"]


def listed(paths): return "[" + ", ".join(f'"{p}"' for p in paths) + "]"


SAME = [
    ("js requests and their answers", JS + "const [a, b] = await Promise.all([fetch(B + '/json?v=1&wait=0.2'), fetch(B + '/status/404')])\nconsole.log(a.status, b.status, b.ok, b.statusText, await b.text(), await a.text(), a.headers.get('content-type'), b.url)\n"
     "const rs = await Promise.all([1, 2, 3].map(n => fetch(`${B}/json?v=${n}`)))\nconst texts = await Promise.all(rs.map(r => r.text()))\nconsole.log(texts.join(','), rs.length)\n"
     "const u = '%7B%22id%22:1,%22name%22:%22x%22%7D'\nconst one: User[] = await Promise.all((await Promise.all([fetch(B + '/json?v=' + u)])).map(r => r.json()))\nconst got = await Promise.all([fetch(B + '/json?v=' + u), fetch(B + '/json?v=' + u)])\n"
     "const two = await Promise.all(got.map(r => r.json())) as User[]\nconsole.log(one[0].name, two[1].id, two.length, (await Promise.all([load(1), load(2)])).join('-'))\n"),
    ("js what is sent", JS + "const h = new Map<string, string>([['X-A', '1']])\nconst rs = await Promise.all([fetch(B + '/p', { method: 'POST', body: 'one', headers: h }), fetch(B + '/p', { method: 'PUT', body: 'two \u00e9' }), fetch(B + '/p', { method: 'DELETE' }), fetch(B + '/go?code=303&to=/e', { method: 'POST', body: 'x', headers: { 'X-B': '2' } })])\nfor (const r of rs) { console.log(r.status, await r.text()) }\n"),
    ("js own functions", JS + "const all = await Promise.all([1, 22, 333].map(id => load(id)))\nconsole.log(all.join(' '))\nconst [u, t] = await Promise.all([user(4), load(5)])\nconsole.log(u.id, u.name, t)\nconst us = await Promise.all([1, 2].map(user))\nfor (const x of us) { console.log(x.name) }\n"
     "const more = await Promise.all(['a', 'b'].map(async (p, i) => await careful('/json?v=' + String(i) + p)))\nconsole.log(more.length, more[1])\n"),
    ("js functions of many shapes", JS + """async function text(path: string): Promise<string> {
  const r = await fetch(B + path)
  if (r.status === 404) { throw new RangeError("no " + path) }
  return (await r.text()) + "!"
}
async function pick(n: int, xs: int[]): Promise<string> {
  let k = 0
  for (const x of xs) { k += x * n }
  if (n > 90) { return "none" }
  if (n > 80) { throw new Error("too big") }
  let s = "?"
  try {
    if (n < 0) { throw new RangeError("below") }
    s = await text(n === 7 ? "/status/404" : "/json?v=" + String(k))
    s = s + "/" + String(k)
  } catch (e) {
    if (e instanceof RangeError) { s = "range " + e.message } else { throw e }
  } finally {
    k = k + 1
  }
  if (s.length > 100) { return "long" }
  return s + String(k)
}
async function one(id: int): Promise<User | null> {
  const r = await fetch(B + "/json?v=" + (id > 1 ? "null" : "%7B%22id%22:1,%22name%22:%22x%22%7D"))
  const t = await r.text()
  if (t === "null") { return null }
  return JSON.parse(t) as User
}
const xs = [1, 2, 3]
console.log((await Promise.all([1, 7, -1, 95, 4].map(n => pick(n, xs)))).join(" "))
for (const n of [1, 85]) {
  try { const [a, b] = await Promise.all([pick(n, xs), pick(2, xs)]); console.log(a, b) } catch (e) { console.log(String(e)) }
}
const [u, v] = await Promise.all([one(1), one(2)])
console.log(u === null, v === null)
if (u !== null) { console.log(u.name) }
"""),
    ("js functions that return nothing", JS + "await Promise.all([save('/a', '1'), save('/b', '2')])\nawait Promise.all(['/c', '/d'].map(p => save(p, 'x')))\ntry { await Promise.all([save('/a', '1'), save('/status/500', '2')]) } catch (e) { console.log(String(e)) }\n"),
    ("js inside a function", JS + "async function both(a: int, b: int): Promise<string> {\n  const xs = await Promise.all([load(a), load(b)])\n  return xs.join('+')\n}\nasync function list(n: int): Promise<string[]> {\n  const ids: int[] = []\n  for (let i = 0; i < n; i++) { ids.push(i) }\n  return await Promise.all(ids.map(i => load(i)))\n}\nconsole.log(await both(1, 2))\nconst xs = await list(4)\nconsole.log(xs.join(','))\nconst none = await list(0)\nconsole.log(none.length)\n"),
    ("js every kind of answer", JS + f"const xs = await Promise.all({listed(p for p in PATHS if p != '/slow')}.map(p => careful(p)))\nfor (const x of xs) {{ console.log(x) }}\nconsole.log(await careful('/slow'))\nconst ys = await Promise.all([careful('/slow'), careful('/json?v=1')])\nconsole.log(ys[0], ys[1])\n"),
    ("js errors", JS + "for (const p of ['/close', '/garbage', '/loop']) {\n  try {\n    const [a, b] = await Promise.all([fetch(B + '/json?v=1'), fetch(B + p)])\n    console.log(a.status, b.status)\n  } catch (e) { console.log(e instanceof TypeError, String(e)) }\n}\n"
     "try { const xs = await Promise.all([get('/json?v=1'), get('/status/503')])\nconsole.log(xs.length) } catch (e) { console.log(String(e)) }\ntry { const xs = await Promise.all([fetch(B), fetch('nonsense')])\nconsole.log(xs.length) } catch (e) { console.log(String(e)) }\n"
     "try { const xs = await Promise.all([fetch(B + '/json?v=1&wait=0.5'), fetch(B + '/json?v=1&wait=2', { signal: AbortSignal.timeout(300) })])\nconsole.log(xs.length) } catch (e) { if (e instanceof Error) { console.log(e.name, e.message) } }\n"
     "const [c, d] = await Promise.all([fetch(B + '/cut'), fetch(B + '/json?v=2')])\nconsole.log(await d.text())\ntry { console.log(await c.text()) } catch (e) { console.log(String(e)) }\n"),
    ("js the first error in time wins", JS + "try { const xs = await Promise.all([fetch(B + '/json?v=1&wait=3', { signal: AbortSignal.timeout(900) }), fetch(B + '/close')])\nconsole.log(xs.length) } catch (e) { console.log(String(e)) }\n"),
    ("js arguments come first", JS + "function say(n: int): int { console.log('say', n); return n }\nconst [a, b] = await Promise.all([load(say(1)), load(say(2))])\nconsole.log(a, b)\n"),
    ("js more than fit at the same time", JS + "const ids: int[] = []\nfor (let i = 0; i < 100; i++) { ids.push(i) }\nconst rs = await Promise.all(ids.map(i => fetch(`${B}/json?v=${i}`)))\nlet s = ''\nfor (const r of rs) { s += await r.text() + ' ' }\nconsole.log(s)\n"),
    ("cs text", CS + "var ts = await Task.WhenAll(http.GetStringAsync(B + \"/json?v=1&wait=0.2\"), http.GetStringAsync(B + \"/chunks\"));\nConsole.WriteLine(ts[0] + ts[1] + ts.Length);\nstring[] urls = { B + \"/json?v=1\", B + \"/json?v=2\" };\nvar us = await Task.WhenAll(urls.Select(u => http.GetStringAsync(u)));\nConsole.WriteLine(string.Join(\",\", us));\n" + CS_END),
    ("cs answers", CS + "var paths = new[] { \"/status/404\", \"/json?v=2\", \"/go?code=301&to=/json?v=3\" };\nvar rs = await Task.WhenAll(paths.Select(p => http.GetAsync(\"http://127.0.0.1:PORT\" + p)));\nforeach (var r in rs) { Console.WriteLine($\"{(int)r.StatusCode} {r.ReasonPhrase} {await r.Content.ReadAsStringAsync()}\"); }\n"
     "var posts = await Task.WhenAll(http.PostAsync(B + \"/p\", new StringContent(\"a\")), http.DeleteAsync(B + \"/p\"));\nvar bodies = await Task.WhenAll(posts.Select(r => r.Content.ReadAsStringAsync()));\nforeach (var b in bodies) { Console.WriteLine(b); }\n" + CS_END),
    ("cs own functions", CS + "var xs = await Task.WhenAll(Get(\"/json?v=1\"), Get(\"/json?v=22&wait=0.2\"));\nConsole.WriteLine(xs[0] + xs[1]);\nvar api = new Api { Base = B };\nvar ns = await Task.WhenAll(api.Size(100), api.Size(20));\nConsole.WriteLine(ns[0] + ns[1]);\nawait Task.WhenAll(Save(\"/a\", \"1\"), Save(\"/b\", \"2\"));\n"
     f"var all = new[] {{ {', '.join(chr(34) + p + chr(34) for p in PATHS if p != '/loop')} }};\nvar cs = await Task.WhenAll(all.Select(p => Careful(p)));\nforeach (var c in cs) {{ Console.WriteLine(c); }}\n" + CS_END),
    ("cs errors", CS + "try { await Task.WhenAll(Get(\"/slow\"), Get(\"/status/404\"), Get(\"/status/500\")); } catch (Exception e) { Console.WriteLine(e.Message); }\ntry { await Task.WhenAll(Get(\"/json?v=1\"), Get(\"/slow\")); } catch (Exception e) { Console.WriteLine(e.Message); }\n"
     "try { await Task.WhenAll(http.GetStringAsync(B + \"/status/400\"), http.GetStringAsync(B + \"/status/401\")); } catch (HttpRequestException e) { Console.WriteLine(e.Message); }\nvar ps = new[] { \"/slow\", \"/status/500\" };\ntry { var ys = await Task.WhenAll(ps.Select(p => Get(p))); Console.WriteLine(ys.Length); } catch (Exception e) { Console.WriteLine(e.Message); }\n" + CS_END),
    ("py threads", PY + "with ThreadPoolExecutor(max_workers=8) as pool:\n    xs = list(pool.map(get, ['/json?v=1&wait=0.2', '/json?v=2', '/chunks']))\nfor x in xs:\n    print(x)\nys = list(ThreadPoolExecutor().map(lambda n: get('/json?v=' + str(n)), [7, 8]))\nprint(ys[0], ys[1])\n"
     "empty: list[str] = []\nwith ThreadPoolExecutor(4) as pool:\n    zs = list(pool.map(get, empty))\nprint(len(zs))\n"),
    ("py every kind of answer", PY + f"def main() -> None:\n    with ThreadPoolExecutor() as pool:\n        for x in list(pool.map(careful, {listed(PATHS)})):\n            print(x)\nmain()\n"),
    ("py errors", PY + "for ps in [['/json?v=1', '/status/404', '/status/500'], ['/status/503&wait=0.4'.replace('&', '?'), '/status/404'], ['/json?v=1', '/bad']]:\n    try:\n        with ThreadPoolExecutor() as pool:\n            xs = list(pool.map(get, ps))\n        print(len(xs))\n    except urllib.error.HTTPError as e:\n        print(e.code, e.reason, e.read().decode())\n    except ValueError as e:\n        print(type(e).__name__)\n"),
    ("py module name", "use python\nimport concurrent.futures\nimport urllib.request\ndef size(n: int) -> int:\n    r = urllib.request.urlopen('http://127.0.0.1:PORT/big?n=' + str(n))\n    return len(r.read().decode())\nwith concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:\n    print(sum_(list(ex.map(size, [10, 200, 3000]))))\n".replace("with concurrent", "def sum_(xs: list[int]) -> int:\n    n = 0\n    for x in xs:\n        n += x\n    return n\nwith concurrent")),
]
FIVE = "[1, 2, 3, 4, 5]"
# name, program, seconds it takes at least and at most, how many requests at the same time at most, what it prints
TIMES = [
    ("js fetch", JS + f"const rs = await Promise.all({FIVE}.map(n => fetch(`${{B}}/json?v=${{n}}&wait=0.3`)))\nconsole.log(rs.length)\n", 0.3, 0.9, 5, "5\n"),
    ("js own functions", JS + "const [a, b, c, d, e] = await Promise.all([load(1), load(2), load(3), load(4), load(5)])\nconsole.log(a + b + c + d + e)\n", 0.3, 0.9, 5, "12345\n"),
    ("cs text", CS + "var xs = await Task.WhenAll(new[] { 1, 2, 3, 4, 5 }.Select(n => http.GetStringAsync($\"http://127.0.0.1:PORT/json?v={n}&wait=0.3\")));\nConsole.WriteLine(string.Join(\"\", xs));\n" + CS_END, 0.3, 0.9, 5, "12345\n"),
    ("py threads", PY + f"def one(n: int) -> str:\n    return get('/json?v=' + str(n) + '&wait=0.3')\nxs = list(ThreadPoolExecutor(max_workers=5).map(one, {FIVE}))\nprint(''.join(xs))\n", 0.3, 0.9, 5, "12345\n"),
    ("py two workers", PY + "xs = list(ThreadPoolExecutor(max_workers=2).map(get, ['/json?v=1&wait=0.3', '/json?v=2&wait=0.3', '/json?v=3&wait=0.3', '/json?v=4&wait=0.3']))\nprint(''.join(xs))\n", 0.6, 1.1, 2, "1234\n"),
    ("never more than 32", JS + "const ids: int[] = []\nfor (let i = 0; i < 40; i++) { ids.push(i) }\nconst rs = await Promise.all(ids.map(i => fetch(`${B}/json?v=${i}&wait=0.3`)))\nconsole.log(rs.length)\n", 0.6, 1.4, 32, "40\n"),
    ("an error does not wait for the others", JS + "try { await Promise.all([fetch(B + '/json?v=1&wait=3'), fetch(B + '/close')]) } catch (e) { console.log(String(e)) }\n", 0, 0.8, 2, "TypeError: fetch failed\n"),
    ("each has its own time limit", JS + "const xs = await Promise.all([careful('/json?v=1&wait=2'), careful('/json?v=2&wait=0.4')])\nconsole.log(xs.join(' '))\n", 0.6, 1.3, 2, "TimeoutError: The operation was aborted due to timeout 2\n"),
]
LATER = "await Promise.all([load(1), %s])\n"
CASES = [
    ("refused: printing", JS + "async function f(n: int): Promise<string> { const t = await load(n); console.log(t); return t }\nawait Promise.all([f(1), f(2)])\n", "it prints"),
    ("refused: printing in a function below", JS + "function say(s: string): void { console.log(s) }\nasync function f(n: int): Promise<string> { const t = await load(n); say(t); return t }\nawait Promise.all([f(1), f(2)])\n", "it prints"),
    ("refused: a loop of requests", JS + "async function f(n: int): Promise<int> { let k = 0; for (let i = 0; i < n; i++) { const t = await load(i); k += t.length } return k }\nawait Promise.all([f(1), f(2)])\n", "in a loop"),
    ("refused: two requests", JS + "async function f(n: int): Promise<string> { const a = await load(n); const b = await load(n + 1); return a + b }\nawait Promise.all([f(1), f(2)])\n", "more than one request"),
    ("refused: a pause", JS + "async function f(n: int): Promise<string> { await new Promise(resolve => setTimeout(resolve, 5)); return await load(n) }\nawait Promise.all([f(1), f(2)])\n", "a pause"),
    ("refused: no request", JS + "async function f(n: int): Promise<int> { return n }\nawait Promise.all([f(1), f(2)])\n", "no request"),
    ("refused: a function that calls itself", JS + "async function f(n: int): Promise<string> { if (n > 0) { return await f(n - 1) } return 'x' }\nawait Promise.all([f(1), f(2)])\n", ""),
    ("refused: changing what was given", JS + "async function f(xs: int[]): Promise<string> { xs.push(1); return await load(xs.length) }\nconst a: int[] = [1]\nconst b: int[] = [2]\nawait Promise.all([f(a), f(b)])\n", "changes a list"),
    ("refused: an answer as a parameter", JS + "async function f(r: Response): Promise<string> { const s = await r.text(); return await load(s.length) }\nconst r = await fetch(B)\nawait Promise.all([f(r), load(1)])\n", "answer of another request"),
    ("refused: groups in groups", JS + "async function f(n: int): Promise<int> { const xs = await Promise.all([load(n), load(n)]); return xs.length }\nawait Promise.all([f(1), f(2)])\n", "several things itself"),
    ("refused: await inside", JS + LATER % "await load(2)", "leave it out"),
    ("refused: then", JS + LATER % "fetch(B).then(r => r.text())", "supported"),
    ("refused: a list of promises", JS + "const ps = [load(1), load(2)]\nawait Promise.all(ps)\n", "supported"),
    ("refused: a body in map", JS + "const xs = await Promise.all([1, 2].map(async n => { const t = await load(n); return t }))\n", "write an async function above"),
    ("refused: race", JS + "const r = await Promise.race([fetch(B), fetch(B)])\n", "Promise.race"),
    ("refused: any", JS + "const r = await Promise.any([fetch(B), fetch(B)])\n", "Promise.any"),
    ("refused: allSettled", JS + "const r = await Promise.allSettled([fetch(B), fetch(B)])\n", "Promise.allSettled"),
    ("refused: no await", JS + "const r = Promise.all([load(1), load(2)])\n", "await"),
    ("refused: too few names", JS + "const [a] = await Promise.all([load(1), load(2)])\n", "1 names for 2 results"),
    ("refused: different types in one list", JS + "const xs = await Promise.all([load(1), user(2)])\nconsole.log(xs.length)\n", "const [a, b]"),
    ("refused: a plain function", JS + "function f(n: int): int { return n }\nawait Promise.all([f(1), load(2)])\n", "not an async function"),
    ("refused: map somewhere else", JS + "const xs = [1, 2].map(n => n + 1)\n", "supported"),
    ("refused: a call that changes a list beside others", JS + "function grow(xs: int[]): int { xs.push(1); return xs.length }\nconst a: int[] = [1]\nawait Promise.all([load(a.length), load(grow(a))])\n", "variable first"),
    ("refused: a printing argument in map", JS + "function say(n: int): int { console.log(n); return n }\nawait Promise.all([1, 2].map(n => load(say(n))))\n", "variable first"),
    ("refused: cs WhenAny", CS + "var r = await Task.WhenAny(Get(\"/\"), Get(\"/\"));\n" + CS_END, "Task.WhenAny"),
    ("refused: cs printing", CS + "await Task.WhenAll(Loud(\"/\"), Loud(\"/\"));\n" + CS_END + "static async Task Loud(string p) { Console.WriteLine(await Get(p)); }\n", "it prints"),
    ("refused: py printing", PY + "def f(p: str) -> str:\n    print(p)\n    return get(p)\nxs = list(ThreadPoolExecutor().map(f, ['/a']))\n", "it prints"),
    ("refused: py submit", PY + "with ThreadPoolExecutor() as pool:\n    f = pool.submit(get, '/a')\n", "list(pool.map"),
    ("refused: py map without list", PY + "with ThreadPoolExecutor() as pool:\n    for x in pool.map(get, ['/a']):\n        print(x)\n", "list(pool.map"),
    ("refused: py retries", PY + "def f(p: str) -> str:\n    for i in range(3):\n        try:\n            return get(p)\n        except Exception:\n            time.sleep(0.1)\n    return ''\nxs = list(ThreadPoolExecutor().map(f, ['/a']))\n", "in a loop"),
    ("refused: py a file", PY + "def f(p: str) -> str:\n    t = get(p)\n    with open('x', 'w') as g:\n        g.write(t)\n    return t\nxs = list(ThreadPoolExecutor().map(f, ['/a']))\n", "a file"),
    ("stop: uncaught", JS + "const xs = await Promise.all([fetch(B + '/json?v=1'), fetch(B + '/close')])\nconsole.log(xs.length)\n", "closed the connection"),
    ("stop: uncaught in own functions", JS.replace('try { return await get(path) } catch (e) { return String(e) }', "return await get(path)") + "const xs = await Promise.all([load(1), get('/status/404')])\nconsole.log(xs.length)\n", "status 404"),
    ("stop: other addresses", JS + "const xs = await Promise.all([fetch(B), fetch('file:///etc/passwd')])\n", "only addresses that start with http"),
    ("stop: redirect to a file", JS + "try { await Promise.all([fetch(B), fetch(B + '/go?code=302&to=file:///etc/passwd')]) } catch (e) { console.log('caught') }\n", "not safe"),
    ("stop: not text", JS + "const xs = await Promise.all([get('/bad'), get('/json?v=1')])\n", "not UTF-8"),
]
CLAIMS = [
    ("nothing is known about the texts", "// ensures: result == 0\nasync function f(): Promise<int> {\n  const [a, b] = await Promise.all([load(1), load(1)])\n  return a.length - b.length\n}\n", False),
    ("the promise of a function holds for each", "// ensures: result >= 0\nasync function g(n: int): Promise<int> {\n  const t = await load(n)\n  if (t.length > 5) { return 5 }\n  return 0\n}\n// ensures: result >= 0\nasync function f(): Promise<int> {\n  const [a, b] = await Promise.all([g(1), g(2)])\n  if (a > b) { return a }\n  return b\n}\n", "rule"),
    ("and nothing more", "// ensures: result >= 0\nasync function g(n: int): Promise<int> {\n  const t = await load(n)\n  if (t.length > 5) { return 5 }\n  return 0\n}\n// ensures: result <= 4\nasync function f(): Promise<int> {\n  const [a, b] = await Promise.all([g(1), g(2)])\n  if (a > b) { return a }\n  return b\n}\n", False),
    ("the handler can run", "// ensures: result == 1\nasync function f(): Promise<int> {\n  let n = 1\n  try { const [a, b] = await Promise.all([load(1), load(2)]) } catch (e) { n = 2 }\n  return n\n}\n", False),
    ("a rule of a function is asked for", "// requires: n > 0\nasync function g(n: int): Promise<string> { return await load(n) }\n// ensures: result == 0\nasync function f(): Promise<int> {\n  const [a, b] = await Promise.all([g(1), g(0)])\n  return 0\n}\n", None),
    ("a status can be an error", "// ensures: result < 400\nasync function f(): Promise<int> {\n  const rs = await Promise.all([fetch('http://127.0.0.1:1/'), fetch('http://127.0.0.1:1/')])\n  return rs[1].status\n}\n", False),
    ("the size of a list", "// ensures: result == 2\nasync function f(): Promise<int> {\n  const rs = await Promise.all([load(1), load(2)])\n  return rs.length\n}\n", "rule"),
]
TRY_C = r'''
#include <assert.h>
#include NET
#define S(x) (const uint8_t *)(x), strlen(x)
static char url[300];
static int64_t ask(const char *port, const char *method, const char *path, int64_t ms, int64_t u, int64_t first) {
    snprintf(url, sizeof url, "http://127.0.0.1:%s%s", port, path);
    return ulf_net_start(S(method), S(url), S("X-A: 1\nAuthorization: x\nX-Empty;\nContent-Type: a/b\n"), S("body"), !strcmp(method, "POST"), ms, u, first);
}
static void look(int64_t id) {
    for (int64_t w = -2; w < 12; w++) { int64_t n = ulf_net_num(id, w); if (w >= 0 && w < 5 && n > 0) { uint8_t *b = malloc((size_t)n); ulf_net_copy(id, w, b, (size_t)n); free(b); } }
}
int main(int argc, char **argv) {
    const char *paths[] = {"/a", "/status/404", "/heads", "/cut", "/close", "/garbage", "/chunks", "/early", "/loop", "/go?code=307&to=/e", "/go?code=302&to=/e", "/big?n=300000", "/noreason", "/slow", "/status/204"};
    const char *methods[] = {"GET", "POST", "HEAD"};
    size_t kinds = sizeof paths / sizeof *paths;
    char *port = argv[1];
    for (int round = 0; round < 6; round++) {  /* every kind of answer at once, more than fit */
        int64_t ids[200], u = round % 3 == 2 ? 3 : round % 3;
        size_t n = 0;
        ulf_net_begin();
        for (size_t p = 0; p < kinds; p++) for (size_t m = 0; m < 3; m++) ids[n++] = ask(port, methods[m], paths[p], 700, u, round >= 3 && u == 1);
        int64_t r = ulf_net_together(round == 1 ? 1000 : 32);
        assert(!queued && (round >= 3 && u == 1 ? r > 0 && ulf_net_num(r, 5) > 0 : r < 0));
        if (round != 2) for (size_t i = 0; i < n; i++) look(ids[i]);  /* sometimes nobody reads the answers */
        int64_t alone = ulf_net_go(S("GET"), S(url), S(""), S(""), 0, 700, u);
        assert(ulf_net_num(alone, 6) == 204);
    }
    ulf_net_begin();
    for (int i = 0; i < 50; i++) ask(port, "POST", "/a", 700, 0, 0);  /* never sent: an error came first */
    ulf_net_begin();
    assert(!queued && ulf_net_together(5) == 0);
    int64_t a = ask(port, "GET", "/json?v=12&wait=0.2", -1, 1, 1), b = ask(port, "GET", "/json?v=345", -1, 1, 1);
    assert(ulf_net_together(0) == 0 && ulf_net_num(a, 3) == 2 && ulf_net_num(b, 3) == 3);
    ulf_net_begin();
    assert(ulf_net_num(a, 3) == 0);  /* nobody wanted it, so its text is gone */
    puts("fine");
    return argc - 2;
}
'''


def run(d, *args, python=sys.executable):
    r = subprocess.run([python, ULF, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, cwd=d, env=ENV)
    return r.returncode, r.stdout, r.stderr


def write(d, src, port):
    with open(os.path.join(d, "a.ulf"), "w", encoding="utf-8") as f:
        f.write(src.replace("PORT", str(port)))


def with_file(src, *args, port=None, **kw):
    with tempfile.TemporaryDirectory() as d:
        write(d, src, port or SERVER.server_port)
        return run(d, *args, "a.ulf", **kw)


def same(c):
    need = {"py": REAL, "js": shutil.which("node"), "cs": shutil.which("dotnet")}[c[0][:2]]
    if not need:
        return "SKIPPED (the real language is not installed): " + c[0], True, ""
    code, out, err = with_file(c[1], "compare", "--twice", python=REAL if c[0].startswith("py") else sys.executable)
    return "same: " + c[0], code == 0, out + err


def case(c):
    name, src, want = c
    code, out, err = with_file(src, "run", *fallback_cases.native(src, name.startswith("refused:")))
    return name, code != 0 and want in out + err and out == "" and not any(w in err for w in ("internal", "bug", "Traceback")), out + err


def claim(c):
    """False: the 'ensures' must not be proved. "rule": it must be. None: something else must be wrong."""
    name, src, true = c
    out = with_file(JS + src, "check", "--json", "--no-cache")[1]
    try:
        info = json.loads(out)
        mine = [p for p in info["problems"] if p["function"] == "f"]
        rules = [p for p in mine if p["code"].startswith("rule")]
        good = bool(rules) == (true is False) if true is not None else any("requires" in json.dumps(p) or "n > 0" in json.dumps(p) for p in mine)
        return f"{true}: {name}", info["proofs_ran"] and good and not info["all_proved"], out
    except (ValueError, KeyError):
        return name, False, out


def timed(c):
    """The requests are really on their way at the same time. Every program has a server of its own, that counts."""
    name, src, low, high, peak, want = c
    s = start()
    with tempfile.TemporaryDirectory() as d:
        write(d, src, s.server_port)
        made = run(d, "build", "a.ulf", "-o", "app")
        if made[0]:
            return name, False, made[2]
        best = None
        for _ in range(3):  # the computer may be busy
            t = time.time()
            r = subprocess.run([os.path.join(d, "app")], capture_output=True, text=True, env=ENV)
            took = time.time() - t
            best = min(best or took, took)
            if r.stdout != want or r.returncode or took < low:
                return name, False, f"{took}\n{r}"
            if took <= high:
                break
    s.shutdown()
    return f"time: {name} ({best:.2f} s, {s.peak} at the same time)", best <= high and s.peak == peak, f"{best} {s.peak}"


def order(_):
    """Arguments and sending go in order. When one fails, requests that only read are given up, but one that changes something is sent to its end, as in Node."""
    s = start()
    out = with_file(JS + "const xs = await Promise.all([1, 2, 3].map(n => fetch(`${B}/json?v=${n}&wait=0.2`)))\ntry {\n  await Promise.all([fetch(B + '/read?wait=1'), fetch(B + '/order?wait=0.5', { method: 'POST', body: 'x' }), fetch(B + '/close')])\n} catch (e) { console.log(String(e), xs.length) }\n", "run", port=s.server_port)
    done = list(s.done)
    s.shutdown()
    return "what still happens after an error", out[1] == "TypeError: fetch failed 3\n" and "POST /order?wait=0.5" in done and "GET /read?wait=1" not in done, f"{out}\n{done}"


def modes(_):
    """Rules that are checked while running, and the trace, show each line once."""
    src = JS + "// requires: n > 0\n// ensures: result > 0\nasync function g(n: int): Promise<int> {\n  const k = n + 1\n  const t = await load(k)\n  return t.length\n}\nconst [a, b] = await Promise.all([g(1), g(20)])\nconsole.log(a, b)\n"
    a, b = with_file(src, "run"), with_file(src, "debug")
    return "rules and trace while running", a[:2] == (0, "1 2\n") and b[:2] == (0, "1 2\n") and b[2].count("k = 2\n") == 1 and b[2].count("k = 21\n") == 1, f"{a}\n{b}"


def c_part(_):
    """No memory mistakes, also when some answers never come, and nothing is left behind."""
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "t.c"), "w") as f:
            f.write(TRY_C)
        exe = os.path.join(d, "t")
        r = subprocess.run(["clang", "-g", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", f'-DNET="{NET}"', os.path.join(d, "t.c"), "-o", exe], capture_output=True, text=True)
        if r.returncode:
            return "the C part", False, r.stderr
        r = subprocess.run([exe, str(SERVER.server_port)], capture_output=True, text=True, env=ENV)
    return "the C part", r.returncode == 0 and r.stdout == "fine\n", r.stdout + r.stderr


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    SERVER, ENV = start(), dict(os.environ, NO_PROXY="*", no_proxy="*")
    jobs = [(fn, (fn.__name__,)) for fn in (c_part, order, modes)] + [(fn, c) for fn, cs in ((same, SAME), (case, CASES), (claim, CLAIMS)) for c in cs]
    pick = lambda js: [j for j in js if part in j[1][0]]
    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(lambda j: j[0](j[1]), pick(jobs)))
    res += [timed(c) for _, c in pick([(timed, c) for c in TIMES])]  # one by one, or they would disturb each other
    for name, ok, text in res:
        print(("ok    " if ok else "FAIL  ") + name + ("\n" + text if not ok else ""))
    print(f"{sum(ok for _, ok, _ in res)} of {len(res)} parallel checks passed")
    sys.exit(not all(ok for _, ok, _ in res))
