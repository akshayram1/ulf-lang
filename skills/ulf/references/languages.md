# What works in each language

## Types

| Meaning | Python | JavaScript | C | C# | Java |
|---|---|---|---|---|---|
| 8-bit | | | `signed char`, `char`, `unsigned char`, `int8_t`, `uint8_t` | `sbyte`, `byte` | `byte` |
| 16-bit | | | `short`, `unsigned short`, `int16_t`, `uint16_t` | `short`, `ushort` | `short` |
| 32-bit | | | `int`, `unsigned`, `int32_t`, `uint32_t` | `int`, `uint` | `int` |
| 64-bit | `int` | `int`, `bigint` | `long`, `long long`, `size_t`, `int64_t`, `uint64_t`, ... | `long`, `ulong`, `nint`, `nuint` | `long` |
| decimal | `float` | `number`, `float` | `float`, `double` | `float`, `double` | `float`, `double` |
| true/false | `bool` | `boolean`, `bool` | `bool`, `_Bool` | `bool` | `boolean` |
| text | `str` | `string` | `const char *` | `string` | `String` |
| one character | | | `char` (a number) | `char` | `char` |
| nothing | `None` | `void` | `void` | `void` | `void` |
| list | `list[int]` | `int[]` | `int xs[]`, `int *xs` | `int[]`, `List<int>` | `int[]`, `List<Integer>` |
| dictionary | `dict[str, int]` | `Map<string, int>` | | `Dictionary<string, int>` | `Map<String, Integer>` |
| struct, object | `@dataclass` class | `interface`, `type` | `struct` | `class`, `struct`, `record` | `record`, `class` |

Lists, dictionaries and structs can hold each other, like `dict[str, list[Point]]`. Not there yet: `complex`, `bytes`, `decimal`, `long double`, `symbol`, `object`, sets, tuples.

## When a whole number is too big

| Language | What happens |
|---|---|
| Python, JS `int` and `bigint` | the program stops (real Python grows; real JS loses digits) |
| C signed | the program stops (in real C, anything can happen) |
| C unsigned, all C#, all Java | wraps around, like the real language (Java `Math.addExact`, `multiplyExact`, `toIntExact` stop) |

## Works everywhere

Functions, recursion, `if`, `while`, `for`, `break`, `continue`, choosing (`a if c else b`, `c ? a : b`), text joining, printing.

## Python

`range` with a plain step, `for x in ...` over a list or text, `len`, `append`, `[v] * n`, negative positions, `//`, `%`, `**` (whole numbers), `& | ^ ~ << >>`,
f-strings without format options, `abs`, `min`/`max` of two, `int()`, `float()`, `str()`.
- `math`: `sqrt floor ceil trunc fabs sin cos tan atan exp log log2 log10 pow gcd factorial isqrt pi e tau`. `gcd` takes two numbers. `factorial` goes up to 20. `sin`, `log` and the like come from the system's C library; a `requires` or `ensures` cannot call them.
- `time`: `sleep`, `time`, `perf_counter`, `monotonic`.
- `hashlib`: `sha256`, `sha1`, `md5`, written as `hashlib.sha256(text.encode()).hexdigest()`.
- `functools.reduce` with a lambda or a function name, on a line of its own: `total = reduce(lambda a, b: a + b, xs, 0)`.
- `asyncio`: `async def`, `await`, `asyncio.run`, `asyncio.sleep`, `asyncio.gather`. Tasks run one after another, so `gather` of functions that sleep is refused.
An `int` does not become a `float` by itself: write `x: float = 3.0`.

## JavaScript

`let`, `const`, `for (const x of xs)`, `do`, `.length`, `.push`, `new Array(n).fill(v)`, template text, `===`, `BigInt()`, `Number()`, `String()`,
`Math.sqrt/floor/ceil/trunc/abs/min/max/PI`. `/` always gives a decimal: use `Math.floor(a / b)` for whole division.
A plain `5` is an `int` and `5.0` is a decimal. No arrow functions, no `var`.

## C

Standard headers, `#define NAME value`, function declarations, `int xs[5] = {0}`, `calloc(n, sizeof(T))` with `free`, casts, `do`,
`printf` with `%d %u %ld %lu %lld %llu %zu %x %c %s %f %.2f`, `puts`, `putchar`, `sqrt`, `floor`, `ceil`, `trunc`, `fabs`, `abs`, `labs`, `INT_MAX` and friends.
No pointer arithmetic, no pointers inside structs except `const char *`, no `malloc` (use `calloc`), no `scanf` or `fgets`, no `switch`. Everything runs from `int main(void)`.

## C#

Loose main code plus `static` functions, `var`, `const`, `foreach`, `do`, arrays, `List<T>` with `Add` and `Count`, `Length`, casts,
`Console.WriteLine` and `Write` with one value, `$"{x}"` without format options, `ToString()`, `int.MaxValue`,
`Math.Sqrt/Floor/Ceiling/Truncate/Abs/Min/Max/PI`. No `=>` functions, no `switch`, no `decimal`.

## Java

- Write a normal file: `import` lines, `public class Main` with static functions, `static final` constants, records and classes inside it, and `public static void main(String[] args)`.
  Loose functions with `void main()` work too. `import` and `package` lines are read over.
- Works: `if`, `for`, `for (T x : xs)`, `while`, `do`, `switch` (with `->`, `yield`, or `break`), `?:`, `var`, `final`, text blocks, casts, `>>>`, `assert`.
- `System.out.print / println / printf`, `System.err`, `String.format` and `.formatted`: `%d %s %f %.2f %c %b %x %n %%`, with a width, `-`, `0`, `,` and `+`.
- `String`: `length charAt substring indexOf contains startsWith endsWith equals equalsIgnoreCase compareTo isEmpty isBlank trim strip toUpperCase toLowerCase replace repeat split toCharArray`,
  `String.valueOf`, `String.join`. `split` takes plain text or `"\\s+"`. Compare the answer of `compareTo` with 0. Case changes work for A to Z.
- `StringBuilder` as a local variable: `append`, `reverse`, `insert(0, x)`, `setLength`, `length`, `toString`.
- `List` and `ArrayList`: `add(x) set get size contains isEmpty`. Not: `remove`, `sort`, `add(i, x)`. `Map`, `HashMap`, `LinkedHashMap`: `put get getOrDefault containsKey remove putIfAbsent merge(k, n, Integer::sum) clear size isEmpty`,
  and loops over `entrySet()`, `keySet()`, `values()`.
- `Math`: `abs min max sqrt floor ceil round floorDiv floorMod addExact subtractExact multiplyExact toIntExact PI`. `Integer.parseInt`, `Long.parseLong`, `Double.parseDouble`, `Integer.MAX_VALUE`, `Character.isDigit` and similar.
- Input: one `Scanner(System.in)` (`hasNextLine`, `nextLine`) or one `BufferedReader` (`readLine`), made at the start of `main`.
- Files: `Files.readString readAllLines writeString exists delete deleteIfExists` with `Path.of(text)`.
- Records print as `P[x=1, y=2.0]`. A class needs its own `toString()` to be printed. A type can have static functions and constants.

ulf refuses what compiles in Java but quietly does something else than it seems:

| Refused | Write |
|---|---|
| `a == b` for `String`, or for two `Integer` | `a.equals(b)` |
| going over a `HashMap` or `Map.of` | `LinkedHashMap` |
| changing or handing on `List.of(...)`, `Arrays.asList(...)` | `new ArrayList<>(List.of(...))` |
| printing a list, a map or an array | a loop, or `String.join(", ", list)` |
| `catch (ArithmeticException e)`, `NullPointerException`, `IndexOutOfBoundsException` | check first with `if` |

Not there yet: lambdas, streams, interfaces, inheritance, enums, generics of your own, two functions with one name, `static` variables, labels, `x++` inside an expression, JSON, requests, windows, packages.

## Dictionaries

Keys are whole numbers, text or C# chars. Order is the same as in the real language. A missing key stops the program.

| Language | Works |
|---|---|
| Python | `{"a": 1}`, `d[k]`, `d.get(k, 0)`, `k in d`, `len`, `del d[k]`, `d.pop(k)`, `d.pop(k, x)`, `.clear()`, `list(d)`, loops over `d`, `.items()`, `.keys()`, `.values()` |
| JavaScript | `new Map([["a", 1]])`, `.get(k)`, `.get(k) ?? 0`, `.get(k)!`, `.set`, `.has`, `.delete`, `.size`, `.clear`, `for (const [k, v] of m)`, `.keys()`, `.values()`, `.entries()` |
| C# | `new Dictionary<string, int> { ["a"] = 1 }`, `d[k]`, `Add` (stops if the key is there), `ContainsKey`, `if (d.TryGetValue(k, out var v))`, `GetValueOrDefault`, `Remove`, `Clear`, `Count`, `foreach` with `kv.Key`, `kv.Value` or `var (k, v)`, `.Keys`, `.Values` |

C has none. JavaScript objects as dictionaries (`Record`, `d["a"]`) are refused: use `Map`.
While a loop goes over a dictionary, its values may change, but no key may be removed, and a new key stops the program.
Printing a whole list, dictionary or object is not there yet: print its parts.

## Structs, objects and classes

| Language | Works |
|---|---|
| Python | `@dataclass` with typed fields, default values, `field(default_factory=list)`, functions with `self`, `==`, `replace(p, x=3)` |
| JavaScript | `interface P { x: int }`, `type P = { x: int }`, `{ x: 1 }` where the type is known, `{ ...p, x: 3 }`, `import { type P }` |
| C | `typedef struct { ... } P;`, `struct P { ... };`, `{1, 2}`, `{.x = 1}`, `(P){1, 2}`, `.`, `P *p` parameters with `p->x` and `&p`, arrays of structs |
| C# | `class`, `struct` and `record` with fields, `{ get; set; }` and functions, `new P { X = 1 }`, `new R(1, 2)` for records, `with`, `==` for records |

Not there: inheritance, constructors, static members, properties with code, a type that contains itself.
C structs, and C# structs without lists inside, are copied like in the real language.
Everything else has one name at a time: storing a variable somewhere moves it, and using the old name afterwards is an error that says so.
A type belongs to its language: Python code cannot use a C struct. Pass its fields instead.

Python also has `for i, x in enumerate(xs)` and list comprehensions with one `for`.

## Text and keyboard input

Text works like in the real language: Python counts characters, JS and C# count UTF-16 units, C counts bytes.
Where the real language would give half a character, `undefined`, `NaN` or `null`, ulf stops the program instead.

| Language | Text | Input |
|---|---|---|
| Python | `s[i]`, `s[a:b]`, `s[::-1]`, `in`, `.find .startswith .endswith .replace .split .join .strip .upper .lower .count`, `ord`, `chr`, `list(s)`, `print(sep=, end=)` | `input()`, `sys.stdin.read()` |
| JavaScript | `s[i]`, `.slice .substring .indexOf .includes .startsWith .endsWith .replace .replaceAll .split .join .trim .toUpperCase .toLowerCase .repeat .charCodeAt`, `parseInt`, `String.fromCharCode` | `readFileSync(0, "utf8")` from `fs` |
| C | `s[i]`, `strlen`, `strcmp`, `atoi`, `isdigit`, `isalpha`, `toupper` and friends | `getchar()` until `EOF` |
| C# | `s[i]`, `.Substring .IndexOf .Contains .StartsWith .EndsWith .Replace .Split .Trim .ToUpperInvariant .ToLowerInvariant`, `string.Join`, `string.CompareOrdinal`, `string.IsNullOrEmpty`, `char.IsDigit` and friends, `int.Parse`, `new string(...)` | `Console.ReadLine()`, `Console.In.ReadToEnd()` |

Not there: regular expressions, `padStart` and format options, `StringBuilder`, sorting, list slices, upper/lower case of
letters outside ASCII, looping over `sys.stdin`. C# calls that depend on the computer's language settings are refused, and the message says what to write instead.

Rules about text can use `==`, the length, joining, "contains", "starts with", "ends with", `find`, upper and lower case, and cutting off spaces. What a loop builds, or `replace`, `split` and slices give, is not known. "Not proved" can hide a real mistake: do not ignore it.
To test with input: `ulf run app.ulf < input.txt`.

## Files and JSON

| Language | Files | JSON |
|---|---|---|
| Python | `with open(p) as f` (modes `r`, `w`, `a`), `for line in f`, `.read .readline .readlines .write .close`, `print(..., file=f)`, `Path(p).read_text()` and `.write_text(s)`, `os.path.exists/isfile`, `os.remove` | `x: T = json.loads(s)`, `json.load(f)`, `json.dumps(x)`, `json.dump(x, f)`, `indent=`, `ensure_ascii=`, `parse_int=float`, `P(**json.loads(s))` and `asdict(p)` for a flat dataclass |
| JavaScript | `readFileSync(p, "utf8")`, `writeFileSync`, `appendFileSync`, `existsSync`, `unlinkSync` | `const x: T = JSON.parse(s)`, `JSON.parse(s) as T`, `JSON.stringify(x)`, `JSON.stringify(x, null, 2)`, `new Map(Object.entries(JSON.parse(s)))`, `Object.fromEntries(m)` |
| C | `FILE *f = fopen(p, "r")` (`r`, `w`, `a`), `fgetc`, `fputc`, `fputs`, `fprintf`, `fclose`, `remove` | |
| C# | `File.ReadAllText .ReadAllLines .WriteAllText .WriteAllLines .AppendAllText .Exists .Delete` | `JsonSerializer.Deserialize<T>(s)!`, `JsonSerializer.Serialize(x)`, with `WriteIndented = true`, `new { a = 1 }` inside `Serialize` |

- Types for JSON: Python `TypedDict`, JS `interface`, C# types where every field is `public` with `{ get; set; }`, or records. They can hold lists and each other, and in Python and C# dictionaries.
- A request body can be written in place: `json.dumps({"model": m, "messages": [{"role": "user", "content": q}]})`.
- Files are UTF-8 text. Close a file before opening it again: ulf stops the program otherwise.
- Not there: binary files, `fgets`, `fscanf`, listing or making folders, command-line arguments.

## API requests

| | Send | Answer | Errors |
|---|---|---|---|
| Python | `urllib.request.urlopen(url or Request, data=, timeout=)`, `Request(url, data=, headers=, method=)`, `.add_header` | `with ... as r`, `.status .reason .url`, `r.read().decode()`, `json.loads(r.read())`, `json.load(r)`, `r.headers.get("x")`, `r.getheader("x")` | `urllib.error.HTTPError` (`e.code`, `e.reason`, `e.read().decode()`), `URLError`, `TimeoutError`, `ConnectionError`, `http.client.HTTPException` |
| JavaScript | `await fetch(url, { method, headers, body, signal: AbortSignal.timeout(ms) })`, options written in place | `.ok .status .statusText .url`, `await r.text()`, `(await r.json()) as T`, `r.headers.get("x")`, `.has("x")` | `TypeError` (`fetch failed`); a timeout has `e.name === "TimeoutError"` |
| C# | `await http.GetAsync/PostAsync/PutAsync/PatchAsync/DeleteAsync/SendAsync/GetStringAsync`, `new HttpRequestMessage(HttpMethod.X, url) { Content = ... }`, `new StringContent(text, Encoding.UTF8, "application/json")`, `DefaultRequestHeaders.Add`, `.Authorization = new AuthenticationHeaderValue("Bearer", key)` | `(int)r.StatusCode`, `r.StatusCode == HttpStatusCode.OK`, `.IsSuccessStatusCode .ReasonPhrase .EnsureSuccessStatusCode()`, `await r.Content.ReadAsStringAsync()` | `HttpRequestException`, `TaskCanceledException` (timeout) |

- Around it: `urllib.parse.quote/quote_plus/urlencode`, `encodeURIComponent`, `Uri.EscapeDataString`; `os.environ`, `os.getenv`, `process.env.K`, `Environment.GetEnvironmentVariable`; `time.sleep`, `await new Promise(r => setTimeout(r, ms))`, `await Task.Delay(ms)`.
- Types for parameters: `http.client.HTTPResponse`, `Response`, `HttpResponseMessage`, `HttpClient`. Async functions return `Promise<T>` or `Task<T>`.
- In Python, `text.encode()` and `r.read()` give bytes: send them, decode them or give them to `json.loads`, nothing else.
- ulf stops the program for: addresses other than http and https, `user:password@`, a line end or `{}` in an address, `/../` (JS, C#), headers that are not ASCII or that ulf sets itself (`Host`, `Content-Length`), compressed answers, and (JS, C#) answers that are not UTF-8.
- Not there: response headers and `BaseAddress` in C#, `FormData`, `URL` and `Headers` objects, `requests`, `aiohttp`, `axios`, anything in C.

## Errors

| Language | Write | Kinds you can catch |
|---|---|---|
| Python | `try except else finally`, `raise X("text")`, `raise`, `raise X("t") from e`, `except (A, B) as e`, `str(e)`, `type(e).__name__`, `isinstance(e, A)` | `Exception OSError FileNotFoundError PermissionError IsADirectoryError NotADirectoryError ValueError UnicodeDecodeError json.JSONDecodeError RuntimeError NotImplementedError TypeError`, your own |
| JavaScript | `try catch finally`, `throw new X("text")`, `throw e`, `e instanceof X`, `(e as Error).message`, `e.name`, `String(e)` | `Error TypeError RangeError SyntaxError`, your own |
| C# | `try catch finally`, `throw new X("text")`, `throw;`, `e is X`, `e.Message`, `e.GetType().Name` | `Exception SystemException IOException FileNotFoundException DirectoryNotFoundException UnauthorizedAccessException ArgumentException FormatException ArithmeticException OverflowException InvalidOperationException NotSupportedException NotImplementedException JsonException`, your own |

- Raised by ulf itself: missing or refused files, broken JSON, text that is no number (Python, C#). Everything else that goes wrong stops the program, also inside a `try`.
- `catch` in one language can catch an error from another one with `except Exception`, `catch (e)` or `catch (Exception e)`.
- Not there: errors with fields, `catch ... when`, `return`/`break`/`continue` inside `finally`, an error raised inside `finally`, printing the list of calls, C#'s `using` blocks.

## Values that can be empty

| Language | Type | Use |
|---|---|---|
| Python | `T \| None`, `Optional[T]` | `x is None`, `x is not None`, `if x:`, `d.get(k)` |
| JavaScript | `T \| null`, `T \| undefined`, `name?: T` | `x === null`, `x == null`, `x ?? y`, `x?.f`, `x!` |
| C# | `T?` | `x == null`, `x is null`, `x is not null`, `x ?? y`, `x?.F`, `x.Value`, `x.HasValue`, `string? s = Console.ReadLine()` |

- One type and one "nothing". `string | null | undefined` and `name?: string | null` are refused.
- `x!` is checked while running: on an empty value the program stops, where real JavaScript and C# go on.
- `name?: T` is left out of the JSON when it is `undefined`; `null` is written as `null`.

## Several files

Use functions and constants of another `.ulf` file the way the language does it:

| In | Write |
|---|---|
| Python | `from shop.money import total, tax as vat`, `import config`, `from .helpers import trim` |
| JavaScript | `import { total } from "./shop/money.ulf"`, `import * as cfg from "./config.ulf"` |
| C | `#include "shop/money.ulf"` (`.h` also finds the `.ulf` file) |
| C#, or to reach another language | `use "shop/money.ulf"` on a line of its own, which brings in every function and constant |

- Keep all files in the folder of the main file, or in folders below it. `ulf run`, `check` and `build` take only the main file and find the rest.
- A used file holds functions and constants (`RATE = 20`, `const RATE = 20`, `#define RATE 20`), no main code. Other outside variables are not shared.
- No file can use the main file back. Put what both need into a file of its own.
- A function sees only its own file and what that file imports, so two files can have private functions with the same name.
- Rules work across files: a caller must keep the `requires`, and can rely on the `ensures`. Messages, receipts and `--since` name the file.
- Only functions that changed, or whose called functions changed their rules, are proved again.
- A library offers the functions of the main file only.
- Packages from pip and npm (`ulf add`) work in Python and JavaScript ([guide](../../../docs/guide.md), section 14). Packages from NuGet and C libraries do not.

## Lists

- Passing a list to a function lets that function change it.
- One list cannot have two names (`b = a`), and a function cannot return a list it was given. Return a new list.

## Between languages

A whole number passed to another language's function is checked: the program stops if it does not fit. Lists must have the same item size:
Python `list[int]` and JS `int[]` match C `long *` and C# `long[]`, not `int`.
