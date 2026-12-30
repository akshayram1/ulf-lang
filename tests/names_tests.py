"""Fields whose name in JSON is no name in the code: the same as real Python, Node and .NET, and everything that must be refused."""
import json, os, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import fallback_cases

HERE = os.path.dirname(os.path.abspath(__file__))
ULF = os.path.join(HERE, "..", "bin", "ulf")
PY = "use python\nimport json\nfrom typing import TypedDict\n"
JS = "use js\n"
CS = "use csharp\nusing System.Text.Json;\nusing System.Text.Json.Serialization;\n"
U = 'U = TypedDict("U", {"a-b": int, "c": int})\n'
IU = 'interface U { "a-b": int; c: int }\n'
CU = '\nclass U { [JsonPropertyName("a-b")] public int A { get; set; } public int C { get; set; } }'

# (name, program): 'ulf compare' runs it with the real language too, and the printed text must be the same
SAME = [
    ("python", r'''use python
import json
from typing import TypedDict, Optional, List, Dict

Address = TypedDict("Address", {"zip-code": str, "class": int})
# always: value["user-name"] != "" and id >= 0
User = TypedDict("User", {"user-name": str, "id": int, "e mail": Optional[str], "größe": float, "home": Address, "old homes": List[Address], "": bool, "a\"$b\\": Dict[str, int]})

def show(u: User) -> str:
    m = u["e mail"]
    if m is not None:
        return u["user-name"] + " " + m
    return u["user-name"]

t = '{"user-name": "Ann", "id": 3, "e mail": null, "größe": 1.5, "home": {"zip-code": "123", "class": 2}, "old homes": [{"zip-code": "9", "class": 1}], "": true, "a\\"$b\\\\": {"x-y": 1}}'
u: User = json.loads(t)
print(show(u), u["größe"], u["home"]["zip-code"], u["home"]["class"], len(u["old homes"]), u["old homes"][0]["class"], u[""], u["a\"$b\\"]["x-y"])
u["e mail"] = "a@b"
u["home"]["class"] += 5
print(show(u))
print(json.dumps(u))
print(json.dumps(u, indent=2, ensure_ascii=False))
a: Address = {"zip-code": "q", "class": 7}
print(json.dumps([a]))
'''),
    ("javascript", r'''use js
interface Address { "zip-code": string; "class"?: int }
// always: value["user-name"] !== "" && id >= 0
export interface User { "user-name": string, id: int; 'e mail': string | null; "größe": number; home: Address; "old homes": Address[]; "nick-name"?: string }
function show(u: User): string {
  if (u["e mail"] !== null) { return u["user-name"] + " " + u["e mail"] }
  return u["user-name"] + (u["nick-name"] ?? "-")
}
const t = '{"user-name": "Ann", "id": 3, "e mail": null, "größe": 1.5, "home": {"zip-code": "123", "class": 2}, "old homes": [{"zip-code": "9"}]}'
const u: User = JSON.parse(t)
console.log(show(u), u["größe"], u.home["zip-code"], u["home"].class ?? 0, u["old homes"].length)
u["e mail"] = "a@b"
u["home"]["class"] = 5
u["nick-name"] = "nn"
u["old homes"].push({ "zip-code": "77", class: 1 })
console.log(show(u))
console.log(JSON.stringify(u, null, 2))
const a: Address = { "zip-code": "q" }
const b: Address = { ...a, "zip-code": "r", "class": 3 }
console.log(JSON.stringify([a, b]))
'''),
    ("csharp", r'''use csharp
using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Text.Json.Serialization;

var t = "{\"user_name\": \"Ann\", \"UserName\": \"no\", \"id\": 3, \"größe\": 1.5, \"home\": {\"zip-code\": \"123\"}, \"old homes\": [{\"zip-code\": \"9\"}], \"Id\": 9}";
var u = JsonSerializer.Deserialize<User>(t)!;
Console.WriteLine(u.UserName + " " + u.Id + " " + u.Home.Zip + " " + u.Old.Count);
Console.WriteLine(u.Mail ?? "none");
u.UserName = "Bob";
Console.WriteLine(JsonSerializer.Serialize(u));
Console.WriteLine(JsonSerializer.Serialize(u, new JsonSerializerOptions { WriteIndented = true }));
var r = new Point(1, 2);
Console.WriteLine(JsonSerializer.Serialize(r with { X = 4 }));
var q = JsonSerializer.Deserialize<Point>("{\"x-pos\": 5, \"Y\": 6}")!;
Console.WriteLine(q.X + q.Y);

record Point([property: JsonPropertyName("x-pos")] int X, int Y);
class Address { [JsonPropertyName("zip-code")] public string Zip { get; set; } = ""; }
// always: Id >= 0
class User {
    [JsonPropertyName("user_name")]
    public string UserName { get; set; } = "";
    [JsonPropertyName("id")] public int Id { get; set; }
    [JsonPropertyName("größe")] public double Size { get; set; }
    [JsonPropertyName("home")] public required Address Home { get; set; }
    [JsonPropertyName("old homes")] public List<Address> Old { get; set; } = new();
    [JsonPropertyName("e<mail>")] public string? Mail { get; set; }
}
'''),
    ("python rules", PY + '# always: value["a-b"] <= value["c"] and c < 100\n' + U + 'def width(u: U) -> int:\n    return u["c"] - u["a-b"]\nus: list[U] = json.loads(\'[{"a-b": 1, "c": 5}]\')\nus.append({"a-b": 2, "c": 2})\nfor u in us:\n    print(width(u))'),
    ("python key words", PY + 'Mail = TypedDict("Mail", {"from": str, "to": str, "class": int, "None": int})\nm: Mail = {"from": "a", "to": "b", "class": 1, "None": 2}\nm["class"] += m["None"]\nprint(json.dumps(m))'),
    ("python optional and nested", PY + "from typing import Optional\n" + 'In = TypedDict("In", {"x-y": Optional[list[int]]})\nOut = TypedDict("Out", {"in-s": dict[str, In], "a b": Optional[In]})\no: Out = json.loads(\'{"in-s": {"k-1": {"x-y": [1, 2]}, "k": {"x-y": null}}, "a b": {"x-y": null}}\')\nprint(json.dumps(o))\no["a b"] = None\nprint(json.dumps(o), len(o["in-s"]))'),
    ("python lookalikes", PY + 'L = TypedDict("L", {"a-b": int, "a_b": int, "a b": int, "A-B": int})\nx: L = json.loads(\'{"A-B": 4, "a b": 3, "a_b": 2, "a-b": 1}\')\nprint(x["a-b"], x["a_b"], x["a b"], x["A-B"])'),
    ("javascript arrays", JS + IU + "const us: U[] = JSON.parse('[{\"a-b\": 1, \"c\": 2}, {\"a-b\": 3, \"c\": 4}]')\nlet t = 0\nfor (const u of us) t += u['a-b'] * u.c\nus[0]['a-b'] += t\nus[1][\"a-b\"]++\nconsole.log(t, JSON.stringify(us))"),
    ("javascript escapes", JS + "interface U { \"a\\\"b\": int; 'it\\'s': int; \"tab\\t\": int; \"$x\": int }\nconst u: U = { \"a\\\"b\": 1, \"it's\": 2, \"tab\\t\": 3, \"$x\": 4 }\nconsole.log(JSON.stringify(u), u[\"it's\"], u[\"$x\"])"),
    ("javascript type names", JS + "type Head = { 'content-type': string; \"class\"?: string }\nfunction f(h: Head): string { return h['content-type'] + (h.class ?? '-') }\nconsole.log(f({ 'content-type': 'a' }), f({ 'content-type': 'b', class: 'c' }))"),
    ("csharp list and rule", CS + "var us = JsonSerializer.Deserialize<List<U>>(\"[{\\\"a-b\\\": 4}, {\\\"C\\\": 2, \\\"a-b\\\": 1, \\\"A\\\": 9}]\")!;\nforeach (var u in us) Console.WriteLine(u.A * 10 + u.C);\nConsole.WriteLine(JsonSerializer.Serialize(us));\n// always: A >= 0" + CU),
    ("csharp names that swap", CS + 'var s = JsonSerializer.Deserialize<S>("{\\"A\\": 1, \\"B\\": 2}")!;\nConsole.WriteLine($"{s.A} {s.B} {JsonSerializer.Serialize(s)}");\nclass S { [JsonPropertyName("B")] public int A { get; set; } [JsonPropertyName("A")] public int B { get; set; } }'),
    ("csharp only case", CS + 'var s = JsonSerializer.Deserialize<S>("{\\"id\\": 1, \\"ID\\": 2}")!;\nConsole.WriteLine($"{s.A} {s.B}");\nclass S { [JsonPropertyName("id")] public int A { get; set; } [JsonPropertyName("ID")] public int B { get; set; } }'),
    ("csharp empty name", CS + 'var s = JsonSerializer.Deserialize<S>("{\\"\\": 1, \\"A\\": 2}")!;\nConsole.WriteLine(JsonSerializer.Serialize(s));\nclass S { [JsonPropertyName("")] public int A { get; set; } }'),
    ("csharp struct", CS + 'var s = new S { A = 3 };\nConsole.WriteLine(JsonSerializer.Serialize(s));\nstruct S { [JsonPropertyName("a-a")] public int A { get; set; } }'),
    ("csharp attribute lines", CS + 'Console.WriteLine(JsonSerializer.Serialize(new S { A = 1 }));\nclass S {\n    [property: JsonPropertyName("q")]\n    public int A { get; set; }\n    [JsonPropertyName("r")] public List<int> B { get; set; } = new();\n}'),
]

# (name, program, exit code of 'ulf run', texts in what it prints)
RUN = [
    ("twice in csharp", CS + 'class S { [JsonPropertyName("id")] public int A { get; set; } public int id { get; set; } }\n', 1, ["'A' and 'id' have the same name in JSON: \"id\""]),
    ("twice in a record", CS + 'record S([property: JsonPropertyName("x")] int A, [property: JsonPropertyName("x")] int B);\n', 1, ["same name in JSON"]),
    ("twice in python", PY + 'S = TypedDict("S", {"a-b": int, "a-b": str})', 1, ["a.ulf:4", "twice"]),
    ("twice in javascript", JS + 'interface S { a: int; "a": string }', 1, ["a.ulf:2", "twice"]),
    ("no using", 'use csharp\nclass S { [JsonPropertyName("id")] public int A { get; set; } }', 1, ["a.ulf:2", "using System.Text.Json.Serialization;"]),
    ("record without property", CS + 'record S([JsonPropertyName("id")] int A);', 1, ["[property: JsonPropertyName"]),
    ("another attribute", CS + "class S { [JsonIgnore] public int A { get; set; } }", 1, ["this attribute"]),
    ("two attributes", CS + 'class S { [JsonPropertyName("a")] [JsonPropertyName("b")] public int A { get; set; } }', 1, ["two names in JSON"]),
    ("above a method", CS + 'class S { public int A; [JsonPropertyName("a")] public int F() { return 1; } }', 1, ["above a function"]),
    ("not text", CS + 'class S { [JsonPropertyName(nameof(A))] public int A { get; set; } }', 1, ["this attribute"]),
    ("above a class", CS + '[JsonPropertyName("a")]\nclass S { public int A { get; set; } }', 1, ["error"]),
    ("dataclass metadata", PY + 'from dataclasses import dataclass, field\n@dataclass\nclass S:\n    a: str = field(metadata={"json": "a-b"})', 1, ["a.ulf:7", "Python's json does not look at it", "TypedDict"]),
    ("total=False", PY + 'S = TypedDict("S", {"a-b": int}, total=False)', 1, ["a.ulf:4", "this TypedDict"]),
    ("another name in the text", PY + 'S = TypedDict("T", {"a-b": int})', 1, ["this TypedDict"]),
    ("a name that is worked out", PY + 'k = "a-b"\nS = TypedDict("S", {k: int})', 1, ["this TypedDict"]),
    ("a wrong key", PY + U + 'u: U = {"a-b": 1, "c": 2}\nprint(u["a_b"])', 1, ["a.ulf:6", "a_b"]),
    ("a wrong key in javascript", JS + IU + 'const u: U = { "a-b": 1, c: 2 }\nconsole.log(u["a_b"])', 1, ["a.ulf:4", "a_b"]),
    ("a field left out", JS + IU + "const u: U = { c: 1 }", 1, ["a.ulf:3", "a-b"]),
    ("a field left out in python", PY + U + 'u: U = {"c": 1}', 1, ["a.ulf:5", "a-b"]),
    ("a wrong type", PY + U + 'u: U = {"a-b": "x", "c": 2}', 1, ["a.ulf:5"]),
    ("a key that is worked out", JS + IU + 'const u: U = { "a-b": 1, c: 2 }\nconst k = "c"\nconsole.log(u[k])', 1, ["a.ulf:5"]),
    ("the inner name", JS + "interface S { key__k61_: int }", 1, ["a.ulf:2"]),
    ("the inner name as text", PY + 'S = TypedDict("S", {"key__k61_": int, "a": int})\ns: S = {"key__k61_": 1, "a": 2}\nprint(s["key__k61_"], json.dumps(s))', 0, ['1 {"key__k61_": 1, "a": 2}']),
    ("__proto__", JS + 'interface S { "__proto__": int }', 1, ["__proto__"]),
    ("a number", JS + 'interface S { "b": int; "12": int }', 1, ["a number as a field name"]),
    ("missing in JSON", PY + U + "u: U = json.loads('{\"a_b\": 1, \"c\": 2}')\nprint(u['a-b'])", 101, ["a.ulf:5", "a-b"]),
    ("the name in the code does not count", CS + 'var u = JsonSerializer.Deserialize<S>("{\\"A\\": 1}")!;\nConsole.WriteLine("bad");\nclass S { [JsonPropertyName("a-b")] public required int A { get; set; } }', 101, ["a-b"]),
    ("a wrong type in JSON", JS + IU + "const u: U = JSON.parse('{\"a-b\": \"x\", \"c\": 1}')\nconsole.log('bad')", 101, ["a.ulf:3", "a-b"]),
    ("csharp any case", CS + 'var o = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };\nvar u = JsonSerializer.Deserialize<U>("{\\"A-B\\": 1, \\"c\\": 2}", o)!;\nConsole.WriteLine(u.A + u.C);' + CU, 1, ["error"]),
    ("csharp camel case", CS + 'var o = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };\nConsole.WriteLine(JsonSerializer.Serialize(new S { A = 1, B = 2 }, o));\nclass S { [JsonPropertyName("Big")] public int A { get; set; } public int B { get; set; } }', 1, ["error"]),
    ("csharp field", CS + 'var s = JsonSerializer.Deserialize<S>("{\\"a\\": 1, \\"B\\": 2}")!;\nConsole.WriteLine(JsonSerializer.Serialize(s) + s.A);\nclass S { [JsonPropertyName("a")] public int A; public int B { get; set; } }', 1, ["JSON leaves out 'A' of S"]),
    ("csharp private", CS + 'var s = JsonSerializer.Deserialize<S>("{\\"a\\": 1, \\"B\\": 2}")!;\nConsole.WriteLine(JsonSerializer.Serialize(s));\nclass S { [JsonPropertyName("a")] private int A { get; set; } public int B { get; set; } }', 1, ["JSON leaves out 'A' of S"]),
    ("past a rule", JS + '// always: value["a-b"] > 0\n' + IU + "const u: U = JSON.parse('{\"a-b\": 0, \"c\": 1}')\nconsole.log('bad')", 101, ["breaks the 'always' rule"]),
    ("past a rule in csharp", CS + 'var u = JsonSerializer.Deserialize<U>("{\\"a-b\\": -1, \\"A\\": 5}")!;\nConsole.WriteLine("bad");\n// always: A >= 0' + CU, 101, ["breaks the 'always' rule"]),
    ("a known value that breaks a rule", PY + '# always: value["a-b"] > 0\n' + U + 'u: U = {"a-b": 0, "c": 1}', 1, ["a.ulf:6", "break its rule on line 4"]),
    ("changing a ruled field", PY + '# always: value["a-b"] > 0\n' + U + 'u: U = {"a-b": 1, "c": 1}\nu["a-b"] = 0', 1, ["'a-b' cannot change on its own"]),
    ("a rule about no field", PY + '# always: value["a_b"] > 0\n' + U, 1, ["a.ulf:4"]),
]


def ulf(*args):
    r = subprocess.run([sys.executable, ULF, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout + r.stderr


def put(d, src, name="a.ulf"):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(src + "\n")
    return p


def same(case):
    name, src = case
    with tempfile.TemporaryDirectory() as d:
        got = ulf("compare", put(d, src))
        return "same: " + name, got[0] == 0 and "same output" in got[1], str(got)


def run(case):
    name, src, code, texts = case
    with tempfile.TemporaryDirectory() as d:
        problem = fallback_cases.compare("names", name, src, d)
        if problem:
            return name, False, problem
        got = ulf("run", *fallback_cases.native(src, code == 1), put(d, src))
        return name, got[0] == code and all(t in got[1] for t in texts) and "bad\n" not in got[1] and "Traceback" not in got[1] and "key__k" not in got[1].replace("key__k61_", ""), str(got)


def t_since(d):
    """Another name in JSON is another promise."""
    src = CS + "// ensures: result == u.A\nint F(U u) { return u.A; }\nConsole.WriteLine(1);" + CU
    old, new = put(d, src, "old.ulf"), put(d, src.replace("a-b", "a_b"))
    assert ulf("check", old, "--since", old)[0] == 0
    got = ulf("check", new, "--since", old)
    assert got[0] == 1 and '"a_b" in JSON' in got[1] and '"a-b" in JSON' in got[1], got


def t_prove(d):
    src = PY + '# always: value["a-b"] <= c\n' + U + '# ensures: result >= 0 or u["a-b"] < 0\ndef f(u: U) -> int:\n    return u["c"]\n# ensures: result > 5\ndef g(u: U) -> int:\n    return u["a-b"]'
    got = ulf("check", put(d, src))
    assert got[0] == 1 and "proved: f" in got[1] and "proved: g:" not in got[1] and "a.ulf:9: error" in got[1] and "key__" not in got[1] and 'u["a-b"] = ' in got[1], got


def t_files(d):
    """A type from another file."""
    put(d, JS + 'export interface U { "a-b": int; c: int }\nexport function f(u: U): int { return u["a-b"] + u.c }', "b.ulf")
    got = ulf("run", put(d, JS + 'import { f, U } from "./b.ulf"\nconst u: U = JSON.parse(\'{"a-b": 1, "c": 2}\')\nconsole.log(f(u), JSON.stringify(u))'))
    assert got == (0, '3 {"a-b":1,"c":2}\n'), got


def t_answer(d):
    """The answer of a request."""
    import http.server, threading

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            b = b'{"user_name": "Ann", "e-mails": [{"is-main": true}]}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{s.server_port}/"
    try:
        got = ulf("run", put(d, JS + 'interface M { "is-main": boolean }\ninterface U { "user_name": string; "e-mails": M[] }\nconst r = await fetch("' + at + '")\nconst u: U = await r.json()\nconsole.log(u.user_name, u["e-mails"][0]["is-main"])'))
        assert got == (0, "Ann true\n"), got
        got = ulf("run", put(d, CS + 'using System.Net.Http;\nusing System.Net.Http.Json;\nvar c = new HttpClient();\nvar u = JsonSerializer.Deserialize<U>(await c.GetStringAsync("' + at + '"));\nConsole.WriteLine(u!.Name + u.Mails[0].Main);\nclass M { [JsonPropertyName("is-main")] public bool Main { get; set; } }\nclass U { [JsonPropertyName("user_name")] public string Name { get; set; } = ""; [JsonPropertyName("e-mails")] public List<M> Mails { get; set; } = new(); }'))
        assert got == (0, "AnnTrue\n"), got
    finally:
        s.shutdown()
        s.server_close()


def test(f):
    with tempfile.TemporaryDirectory() as d:
        try:
            f(d)
            return f.__name__, True, ""
        except AssertionError as e:
            return f.__name__, False, str(e)


def main():
    only = sys.argv[1:]
    jobs = [(same, c, c[0]) for c in SAME] + [(run, c, c[0]) for c in RUN] + [(test, f, n) for n, f in sorted(globals().items()) if n.startswith("t_")]
    jobs = [j for j in jobs if not only or any(o in j[2] for o in only)]
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda j: j[0](j[1]), jobs))
    for name, ok, why in got:
        if not ok:
            print(f"FAIL {name}: {why}")
    print(f"{sum(ok for _, ok, _ in got)} of {len(got)} passed")
    sys.exit(0 if all(ok for _, ok, _ in got) else 1)


if __name__ == "__main__":
    main()
