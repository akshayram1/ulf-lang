# The ulf guide

From install to your first proved program. Every example here is in [examples/](examples/), and every output was copied from a real run
of ulf 0.1.0 on an Apple Silicon Mac, 29 December 2026.

**Contents:** [What it is](#1-what-ulf-is) · [Install](#2-install) · [First program](#3-your-first-program) · [Rules](#4-add-a-rule-and-let-ulf-prove-it) ·
[Tests](#5-test-your-code) · [Mixing languages](#6-mix-languages-in-one-file) · [Debug](#7-debug) · [Build](#8-build-a-program-and-its-receipt) · [Libraries](#9-use-it-inside-your-own-app) ·
[Translation](#10-move-old-code-safely) · [AI](#11-use-it-with-an-ai) · [Errors](#12-errors-and-empty-values) · [Requests](#13-api-requests-and-ai-models) ·
[Packages](#14-packages-from-pip-and-npm) · [Native Python](#native-python) · [Real Python](#real-python) · [HTTP server](#native-http-server) · [Limits](#16-what-it-cannot-do-yet) · [Problems](#17-when-something-goes-wrong)

## 1. What ulf is

You write Python, JavaScript, C, C# or Java in a `.ulf` file, or let an AI write it. You add rules as comments. ulf then:

1. **proves** each rule for every allowed input, **shows an input that breaks it**, or says **"not proved"**
2. builds a native program when supported. A Python-only module may also run parts in a Python process. Check the execution mode with `ulf check`.

![How ulf works: five languages become one typed core, which is proved and built](diagrams/architecture.png)

**Good for today:** calculations, list work, and checking an important function such as a discount or a limit.
**Not for:** production apps, websites or databases. ulf is an early version.

## 2. Install

You need a Mac with Apple Silicon and macOS 15 or newer. The Linux version is written but not tested. From the ulf folder:

```sh
./install.sh
```

It downloads about 185 MB into `~/.ulf`. At the end it prints one line that makes the `ulf` command available; run that line. Then check:

```sh
ulf doctor
```

```text
ulf 0.1.0  (Python 3.9.6, Darwin arm64)
  ok       blood 0.0.21
  ok       clang (Blood uses it for the last step)
  ok       z3 (proves rules)
```

You do not need Node, .NET or a JDK, not even to write JavaScript, C# or Java.
To try ulf without installing it, write `bin/ulf` instead of `ulf`, from the ulf folder. Blood and Z3 must already be on the computer.

## 3. Your first program

Save this as `add.ulf`:

```text
use python

# requires: a >= 0 and a <= 1000
# requires: b >= 0 and b <= 1000
# ensures: result == a + b
def add(a: int, b: int) -> int:
    return a + b

print(add(5, 3))
```

```sh
ulf run add.ulf
```

```text
8
```

`use python` says which language follows. The others are `use js`, `use c`, `use csharp` and `use java`.
To get a starter file, run `ulf new hello.ulf csharp`.

### Input from the command line

```sh
ulf run app.ulf a.txt           # fine for arguments that do not start with -
ulf run app.ulf -- a.txt -v     # everything behind -- goes to the program
./app a.txt -v                  # a built program gets them directly
```

| Language | The arguments | End early |
|---|---|---|
| Python | `sys.argv`, `sys.argv[1:]` | `sys.exit(n)`, `sys.exit("message")` |
| JavaScript | `process.argv.slice(2)`, `process.argv[2] ?? "none"` | `process.exit(n)` |
| C | `int main(int argc, char **argv)` | `exit(n)` |
| C# | `args` in top-level code | `Environment.Exit(n)` |
| Java | `args` in `main` | `System.exit(n)` |

Check the length first: after `if len(sys.argv) < 2: sys.exit("usage: ...")`, ulf knows that `sys.argv[1]` is there. Rules cannot be about the arguments,
so give the values to a function and write the rules there. Arguments cannot be changed; take a copy. An argument that is not UTF-8 stops the program.

## 4. Add a rule and let ulf prove it

| Rule | Meaning | Where |
|---|---|---|
| `requires:` | what the caller must guarantee | above the function |
| `ensures:` | what the function promises; `result` is its answer | above the function |
| `invariant:` | what stays true in every round of a loop | on the loop |

The spelling matters: `# ensure:`, a missing `:` or a rule behind a line of code would not be read, so ulf stops with an error and says how to write it.

Use `#` in Python and `//` in the others. Write the rule in the same language as the function.

Here is a function with a bug. `biggest(5, 3)` prints 5, so a quick test passes:

```text
use python

# ensures: result >= a and result >= b
def biggest(a: int, b: int) -> int:
    return a

print(biggest(5, 3))
```

```sh
ulf check max.ulf
```

```text
max.ulf:3: error: this 'ensures' does not always hold  Example: a = -1, b = 0 gives result = -1
```

Change the last line of the function to `return a if a > b else b` and check again:

```text
proved: biggest: 1 rule(s) hold and it cannot stop on overflow, division or list positions
  note: the rules leave the answer open: for a = 0, b = 0 they allow 0 and 1
```

**Read the notes.** This one says the rule is true but loose: it would also accept an answer that is neither `a` nor `b`.
A proof is only as good as the rule. Adding `and (result == a or result == b)` says what you really mean.

| Answer | What to do |
|---|---|
| `proved` | Nothing. It holds for every allowed input. |
| `error` with an example | Follow the example through the code. Either the code or the rule is wrong. |
| `warning`, "not proved" | It may be fine. The program checks overflow and list positions while running, and stops if they go wrong. |

### A rule on a type

Write a rule once, above a type, and it is true for every value of that type:

```text
use python

# always: value >= 1 and value <= 12
Month = int

def next_month(m: Month) -> Month:
    return 1 if m == 12 else m + 1

print(next_month(12))
```

JavaScript: `type Month = int`. C: `typedef int Month;`. C#: `using Month = int;`. `value` is the value itself: a number, true/false, or text (`len(value) > 0`).

- The prover knows that every parameter, result, field and list item of this type follows the rule.
- A constant that breaks the rule is an error: `m: Month = 13`.
- Any other value is checked when it is stored. If ulf cannot prove that it fits, `ulf check` warns. A value that does not fit stops the program.
- Above a class or struct, use its fields: `# always: low <= high`. Such fields cannot change one at a time. Build a new value instead.
- A loop counter that ends one past the limit (`m <= 12; m++`) must be a plain `int`.

## 5. Test your code

A test is a function whose name starts with `test_`. JavaScript and C# also accept `testName` and `TestName`.

```text
use python

def add(a: int, b: int) -> int:
    return a + b

def test_add():
    assert add(2, 3) == 5, "wrong sum"

# requires: n >= 0 and n <= 1000
def test_one_more(n: int):
    assert add(n, 1) == n + 1
```

`ulf test app.ulf` runs every test in the file, but not the main code. A test with parameters runs with about 200 inputs that its `requires` allows: the edges first
(0, 1, -1, the limits, empty text), then random ones. When one fails, ulf looks for a simpler input that fails too, and prints it: `FAIL     test_vault  n = 81`.

- Java has `assert c : "text";`, and ulf always checks it. C needs `#include <assert.h>`, C# uses `Debug.Assert` with `using System.Diagnostics;`, JavaScript `import assert from "node:assert"`.
- `--runs N` tries more inputs, `--seed N` repeats an earlier run, `--seconds N` is the time limit for one input, `--json` is for AI tools.
- The exit code is 1 when a test failed or could not run. ulf makes numbers, true/false, text, and lists of these; a test with other parameters is "not run".
- `ulf check` also tries to **prove** every `assert`, for all inputs, and shows an example when one can fail.
- A failed `assert` always stops the program. `except` and `catch` cannot hide it, and ulf never switches asserts off.

### Try every order of steps

Some mistakes only appear when things happen in an unlucky order. Write the steps as functions, and `ulf model` tries every order:

```text
use python
from dataclasses import dataclass, replace

@dataclass
class Order:
    price: int
    paid: int
    shipped: bool

def start() -> Order:
    return Order(2, 0, False)

# requires: o.paid < o.price
def pay(o: Order) -> Order:
    return replace(o, paid=o.paid + 1)

# requires: o.paid >= o.price
def ship(o: Order) -> Order:
    return replace(o, shipped=True)

def refund(o: Order) -> Order:
    return replace(o, paid=0)

def always_paid(o: Order) -> bool:
    return not o.shipped or o.paid >= o.price
```

`ulf model order.ulf` shows the shortest way to the mistake: pay, pay, ship, refund. Put `# requires: not o.shipped` above `refund`, and it says
`every reachable state was checked`.

- **State:** a type with whole numbers, true/false and text. **Start:** a function called `start` or `start_...`. **Steps:** every function that takes the state and
  returns the next one, or changes it. `requires` says when a step is possible.
- A step can have more inputs, if `requires` limits them: `# requires: who >= 0 and who <= 1`. ulf tries each value. A helper that is not a step gets a name that starts with `_`.
- **Rules:** `always:` above the type, `ensures` and `assert` in the steps, and functions that take the state and return true or false: `always_...`, `never_...` and
  `reach_...` (this must be possible; ulf shows the shortest way).
- A state that no step leads out of is shown as a note. With `--strict` it is a failure.
- `NOT FINISHED` (exit code 3) means that nothing is sure: there were more than `--states` 100000 states or `--seconds` 60, or a step does something ulf cannot follow.
  Make the numbers smaller, or put the rule in `always:` above the type. Then ulf also tries to prove that every step keeps it, for any number of states.
- A step can only calculate: no printing, files, requests, packages or errors. No lists or decimals in the state yet.

### What a function touches

`ulf check` lists what each function can reach, also through the functions it calls. A comment above a function limits it:

```text
# touches: read files, network
def load(p: str) -> str:
```

More than that is an error that shows the line and the calls that lead there. `ulf check --since OLD` reports a `touches` rule that was removed or allows more than before.

| Word | Meaning |
|---|---|
| `nothing` | only calculates |
| `read files`, `write files`, `files` | files; `files` is both. Asking whether a file exists is reading, deleting is writing |
| `network`, `environment`, `clock` | requests, environment variables, waiting |
| `packages` | uses a Python or npm package, which can do anything |
| `input`, `arguments`, `print` | the keyboard, the arguments of the program, any output |
| `window` | draws a window or reads it |
| `exit` | can end the program on purpose. Stopping because of a mistake is not in the list |
| `parameters` | changes a list, dictionary or object that the caller gave it |

## 6. Mix languages in one file

[examples/bill.ulf](examples/bill.ulf) works out a shop bill. JavaScript calls Python, and Python calls C and C#:

```text
use c

// requires: price >= 0 && price <= 100000000
// requires: percent >= 0 && percent <= 100
// ensures: result >= 0 && result <= price
long discount(long price, long percent) {
    return price - price * percent / 100;
}

use csharp

// requires: amount >= 0 && amount <= 100000000
// ensures: result >= amount
static long AddTax(long amount) {
    return amount + amount * 18 / 100;
}

use python

# requires: price >= 0 and price <= 100000000
# ensures: result >= 0
def final_price(price: int, is_member: bool) -> int:
    percent = 0
    if is_member:
        percent = 10
    return AddTax(discount(price, percent))

use js

const prices: int[] = [500, 1200, 300]
let total = 0
for (const p of prices) {
  const pay = final_price(p, true)
  console.log(`price ${p} -> pay ${pay}`)
  total += pay
}
console.log("total:", total)
```

```text
price 500 -> pay 531
price 1200 -> pay 1274
price 300 -> pay 318
total: 2123
```

Rules are checked across languages. If the Python code says `percent = 110` by mistake, it breaks the rule on the C function,
and ulf refuses to build:

```text
bill_bug.ulf:26: error: this call can break a 'requires' of 'discount'  Example: price = 0, is_member = true
    return AddTax(discount(price, percent))
```

Whole numbers are checked when they cross between languages: the program stops if one does not fit. Lists need the same item size on both sides:
Python `list[int]` and JavaScript `int[]` match C `long *`, C# `long[]` and Java `long[]`.

A Java section can hold a normal file with `public class Main`: its static functions are then known to the other languages by their plain names.
[examples/wallet.ulf](../examples/wallet.ulf) is a complete Java program with a proved rule.

## 7. Debug

```sh
ulf debug max_fixed.ulf
```

```text
5
  line 5: biggest(...) result = 5
```

This prints each change with its line number, and checks every rule while the program runs.

## 8. Build a program and its receipt

```sh
ulf build bill.ulf -o bill
```

You get `bill`, a native program (165 KB here), and `bill.proof.json`, its receipt. Whoever runs the program does not need ulf, Python, Node or .NET.
It only works on the kind of system it was built on.

The receipt lists what was proved, what was not, and the exact source and tools. To check it:

```sh
ulf receipt bill bill.ulf
```

```text
the receipt matches this program and this source, and its proofs were repeated
  proved   discount
  proved   AddTax
  proved   final_price
  open     main code
It is not signed: this does not show who built the program, or that it was really built from this source.
```

(The notes about loose rules are left out here.) `open` means "not proved": ulf could not show that the running total never overflows.

## 9. Use it inside your own app

Keep your Django, Node or C# app, and hand one important function to ulf:

```sh
ulf build price.ulf --lib
```

This makes a folder `price_lib`. With that folder on Python's path:

```python
import price

price.discount(500, 10)    # 450
price.discount(500, 110)   # raises price.Refused, because percent must be 100 or less
```

![A normal app calls one ulf library](diagrams/in-your-app.svg)

Your `requires` rules are checked on every call, because the outside app can pass anything.
Python, Node and web pages can pass numbers, true/false, text, lists, and types with such fields. C and C# get only the functions with numbers and true/false. More: [../notes/library.md](../notes/library.md).

## 10. Move old code safely

Put the old function and the new one in one file, then ask if they always agree:

```sh
ulf same translate.ulf old_double new_double
```

```text
same: old_double and new_double give the same answer for every input
  covers: inputs that fit n: long and the 'requires' of old_double
```

With a mistake in the new one:

```text
DIFFERENT: n = 0
  old_double: 0
  new_double: 1
```

Whole-number functions only, for now. More: [../notes/translation.md](../notes/translation.md).

## 11. Use it with an AI

For Claude Code, from the ulf folder:

```sh
cp -R skills/ulf ~/.claude/skills/
```

Then ask in your own words, for example:

> Write a ulf function that gives a discount. The price must never go below zero or above the original. Prove it.

The AI writes the code, runs `ulf check --json`, gets the failing input, fixes the code and tries again.

![The AI proof loop](diagrams/ai-loop.svg)

**You still have one job: read the rules.** A wrong rule can be proved too. To make sure the AI did not weaken a rule to pass, keep the old file and run:

```sh
ulf check new.ulf --since old.ulf
```

It fails if a rule was removed or weakened.

## 12. Errors and empty values

```
use python
import json
from dataclasses import dataclass

class ConfigError(Exception):
    pass

@dataclass
class Config:
    host: str
    note: str | None = None

def load(path: str) -> Config:
    try:
        with open(path) as f:
            return Config(**json.loads(f.read()))
    except FileNotFoundError:
        raise ConfigError(f"no file {path}")
    except json.JSONDecodeError:
        raise ConfigError("this is not JSON")

try:
    c = load("app.json")
    if c.note is not None:
        print(c.note.upper())
except ConfigError as e:
    print("using defaults:", e)
```

JavaScript has `try / catch / finally`, `throw new Error("...")` and `class NotFound extends Error {}`. C# has `try / catch (IOException e) / finally`, `throw` and `class NotFound : Exception`.
Java has `try / catch (IOException e) / finally`, `throw` and `class NotFound extends RuntimeException { NotFound(String m) { super(m); } }`.
C has no errors, so there a file still gives `NULL`. An error can go from a function in one language to a `try` in another.

A type says when a value can be empty: `str | None` or `Optional[str]`, `string | null` or `name?: string`, `string?` or `int?`. Java does not say it in the type of a `String` or an object: ulf sees that a
name is compared with `null`, or gets `null`, and treats it as one that can be empty. `Integer` and the like always can. Behind a check like `if x is not None`, ulf treats it as a normal value.

`try` does not catch mistakes like a position outside a list or an overflow. Those stop the program, as everywhere in ulf.
`ulf check` says which errors nothing catches, and where the program can still stop inside a `try`.

### Names in JSON

JSON often uses names that are no names in your code. Write them the way each language already does:

- C#: `[JsonPropertyName("user_name")]` above the property, with `using System.Text.Json.Serialization;`. In a record: `record P([property: JsonPropertyName("x-pos")] int X);`
- Python: `User = TypedDict("User", {"user-name": str})`, then `u["user-name"]`.
- JavaScript: `interface User { "user-name": string }`, then `u["user-name"]`.

In an `always` rule, write `value["user-name"]` for such a field in Python and JavaScript, and the C# name in C#. Python and JavaScript have no way to give a field
another name in JSON without a package, so ulf has none either.

## 13. API requests and AI models

You write requests as you would in the language itself, and ulf needs nothing extra: it uses the `libcurl` that macOS has (on Linux, install `libcurl4`).

| Language | Write |
|---|---|
| Python | `urllib.request.urlopen(Request(url, data=json.dumps(x).encode(), headers={...}), timeout=30)` |
| JavaScript | `await fetch(url, { method: "POST", headers: {...}, body: JSON.stringify(x), signal: AbortSignal.timeout(30000) })` |
| C# | `await http.PostAsync(url, new StringContent(json, Encoding.UTF8, "application/json"))` |

[examples/ask_ai.ulf](../examples/ask_ai.ulf) asks an AI model a question, waits when the server is busy, and reads the answer:

```bash
echo "What is a prime number?" | ulf run examples/ask_ai.ulf
```

**Several requests at the same time**

| Language | Example |
|---|---|
| JavaScript | `const [a, b] = await Promise.all([fetch(x), fetch(y)])`, `await Promise.all(urls.map(u => load(u)))` |
| C# | `await Task.WhenAll(urls.Select(u => http.GetStringAsync(u)))` |
| Python | `with ThreadPoolExecutor(max_workers=8) as pool:` and in it `pages = list(pool.map(load, urls))` |

The results have the order of the list. At most 32 requests run at the same time, the rest wait. If one fails, catch the error as for a single request.
A function of your own can have one request in it. It cannot print, pause, use files or packages, or change what it was given: return the value and use it after the wait.
Not there yet: `Promise.race`, `any`, `allSettled`, `Task.WhenAny`, `pool.submit`.

**Keys** come from an environment variable, never from the file: `os.environ["MY_KEY"]`, `process.env.MY_KEY`, `Environment.GetEnvironmentVariable("MY_KEY")`. ulf refuses a file that contains something that looks like a real key.

**What ulf proves.** Never what a server answers. It treats the answer as unknown and warns where a request can stop the program. Keep calculations in functions of their own; those can be proved.

**What to know**

- `ulf compare` runs a program twice, so it refuses programs that send requests. Add `--twice` if sending them two times is fine.
- Write `await` right where the request is. No streaming, no cookies kept between requests, only `http` and `https`, and answers up to 1 GB of UTF-8 text.
- When a server sends a request on to another server, ulf leaves out headers that look secret (`Authorization`, `x-api-key`, `Cookie` and similar). The real languages keep more of them (Python keeps all).
- Proxies (`HTTPS_PROXY` and similar) were not tested.
- The server sees `User-Agent: ulf` unless you set another one.
- Every C# client has its own time limit of 100 seconds, as in .NET. In Python, set `timeout=`; without it a request can wait forever.

## 14. Packages from pip and npm

A program can use real packages, such as numpy. You install nothing yourself:

```bash
ulf add numpy
ulf add npm:semver
```

- The first pip package also downloads a Python for ulf (24 MB), and the first npm package a Node (31 MB). They go into `~/.ulf` (about 300 MB together) and do not touch your own Python or Node.
- `ulf add numpy==2.6.0` and `ulf add npm:semver@7.8.6` choose a version. Adding a package again takes its newest version.
- **`ulf.lock`** says which packages the project uses, with exact versions and checksums. Keep it with your source.
- `ulf_packages/` holds the files. Leave it out of git; a plain `ulf add` makes it again from `ulf.lock`, with the same versions.
- Nothing updates by itself, and no package may run a script while it is installed. A pip package that has no ready-made file (wheel) is refused.
- Check the name before you add a package: a wrong name can be somebody else's package, and `cv2` is called `opencv-python`.

```python
use python
import numpy as np

def mean(xs: list[float]) -> float:
    m: float = np.mean(xs)
    return m

a = np.arange(6).reshape((2, 3))
print(mean([1.0, 2.5, 4.0]), a[0, 1:], (a * 2).tolist())
```

```js
use js
import semver, { valid } from "semver"

const newest: string[] = semver.rsort(["1.2.3", "1.10.0"])
console.log(newest[0], valid("a.b"))
```

**Where ulf looks**

| | Program that runs the package | Where the package must be |
|---|---|---|
| With `ulf add` | the Python or Node of ulf | `ulf_packages`, next to the `.ulf` file or in a folder above |
| Python without it | your `python3` | installed for that Python, or a `.py` file next to the `.ulf` file |
| JavaScript without it | your `node` | `node_modules` next to the `.ulf` file, or in a folder above |

`ULF_PYTHON` and `ULF_NODE` choose another Python or Node.

A built program looks for `ulf_packages` next to itself and above. Set `ULF_PACKAGES` to use another folder. **Another computer** needs `ulf_packages` next to the program, and ulf with `ulf add python` or `ulf add node`: they are not inside the program yet.

**How it works.** The package runs in a separate Python or Node. Numbers, text, lists and dictionaries are copied to it. Other things, like an array, stay there and your program holds a handle.
If the package crashes, your program stops with a message and the line.

**What ulf proves.** Never what a package answers: that is trusted, not proved, and `ulf check` says so. Rules about your own code hold for every answer. Check an answer with an `if`, and your rule can be proved. The function itself stays `open`, because the package can still stop the program. See [examples/use_numpy.ulf](../examples/use_numpy.ulf).

**Speed.** One call costs about 0.03 ms, so 20,000 tiny calls took 0.6 s (Python alone: 0.14 s). Big work inside the package, like multiplying large arrays, takes about as long as in Python. A list of a million numbers takes noticeably longer to hand over.

**What to know**

- Give an answer a type when you use it as a normal value: `n: int = np.argmax(xs)`, `const n: int = f()`. Another type stops the program.
- The package gets a copy of a list or dictionary. If it changes one, the program stops: pass `list(xs)` or `[...xs]` yourself. If it keeps one, it does not see later changes.
- Values of a package can be variables, parameters and results. Not yet: inside a list, dictionary or struct, or together with `None`.
- Do not give your file the name of the package: `numpy.ulf` cannot import numpy.
- Not yet: giving your own function (`lambda`, `x => ...`) to a package, `import *`, and packages in C, C# or Java.
- An error of a class that ulf does not know counts as the nearest one it knows, and `type(e).__name__` shows that name.
- A package can do everything your user account can: read files, use the network. Use only packages you trust.

## 15. A window (macOS only for now)

`ulf_ui` is a part of ulf. Real Python, Node and .NET do not have it, so `ulf compare` refuses such a program.
You write a class for the state, handlers that change it, and one function that draws it. ulf draws again after every handler.

| | Python | JavaScript | C# |
|---|---|---|---|
| Import | `import ulf_ui as ui` | `import * as ui from "ulf_ui"` | `using UlfUi;` |
| Text | `v.label("Hi")` | `v.label("Hi")` | `v.Label("Hi");` |
| Button | `v.button("Add", add)` | `v.button("Add", add)` | `v.Button("Add", Add);` |
| Whole number | `v.number("Price", s.price, set_price)` | `v.number("Price", s.price, setPrice)` | `v.Number("Price", s.Price, SetPrice);` |
| Text field | `v.text("Name", s.name, set_name)` | `v.text("Name", s.name, setName)` | `v.Text("Name", s.Name, SetName);` |
| Switch | `v.switch("On", s.on, set_on)` | `v.switch("On", s.on, setOn)` | `v.Switch("On", s.On, SetOn);` |
| Row (column is the same) | `with v.row():` | `v.row(() => { ... })` | `using (v.Row()) { ... }` |
| Open | `ui.run("Title", 440, 320, state, draw)` | `ui.run("Title", 440, 320, state, draw)` | `Ui.Run("Title", 440, 320, state, Draw);` |

- A handler gets the state, then your extra values, then the new value: `v.button("+", change, 1)` calls `change(state, 1)`.
- A person can type any whole number, so test it in the handler: `if 0 <= value <= 1000:`. A `requires` that is not proved is only a warning; `ulf check --strict` makes it an error.
- The function that draws cannot change the state, print or read files. Do that in a handler.
- Test without a window: `ULF_UI=text ./app` reads steps from the input: `show`, `press Add`, `press Add #2`, `set Price = 250`, `close`. `ULF_UI=hidden` does the same with the real controls, out of sight.
- Not yet: decimal fields, menus, images, colours, timers, more than one window.

Complete example: [../examples/bill_ui.ulf](../examples/bill_ui.ulf).

### Native Python

Use the ordinary `use python` header. Run `bin/ulf compare examples/native_python.ulf` for a small example.
Use `--native` on check, run and build to refuse automatic Python fallback. Explicit pip imports can still require the separate package helper described in section 14.
`--legacy-python` also checks whether the source fits the earlier native subset.

- Functions may omit parameter and result annotations when direct calls in the same section or the body determine a unique type per version.
  Each function can have up to eight native versions. Give parameters explicit types at public boundaries, across sections, for indirect calls or when inference is ambiguous.
- Use immutable literal defaults and keyword calls. Keep expressions that have effects in parameter order. Native f-strings accept formats such as `{x:.2f}`, `{n:>5}` and `{n:,}`.
- Use `sorted(xs)` or `xs.sort()` on scalar lists. Sorting is stable, including with `reverse=True`. Keys include `len`, `abs`, `str.lower`, `str.upper` and simple lambdas. NaN keys stop the program.
- Tuples have fixed scalar fields. Return several values, unpack them, or use a constant index. Printing collections containing strings currently requires ASCII.
- Sets hold integers or strings. Use membership, add, remove, discard, clear, comparisons, union, intersection, difference and symmetric difference. Use `sorted(s)` before printing or looping over a set. A key that could leave ties is refused.
- Two stable names may refer to one list, dictionary or object when ulf can replace one name throughout the remaining scope. Rebinding or sharing part of a container can still be refused.
- A direct lambda, a known function argument, a local closure with known captures or a simple wrapper decorator can be compiled. A generator used directly by a loop can have one loop, an optional filter and one yield. The generator cannot escape the loop.
- Standard library: `math` (`sqrt`, `floor`, `ceil`, `trunc`, `fabs`, `sin`, `cos`, `tan`, `atan`, `exp`, `log`, `log2`, `log10`, `pow`, `gcd` of two numbers, `factorial` up to 20, `isqrt`, `pi`, `e`, `tau`), `time` (`sleep`, `time`, `perf_counter`, `monotonic`), `hashlib` (`sha256`, `sha1`, `md5`, written as `hashlib.sha256(text.encode()).hexdigest()`) and `functools.reduce` on a line of its own.
  `sin`, `log`, `pow` and the like call the system's C library, so they give the same numbers as Python. A proof knows nothing about their answers, and a rule cannot call them. They do not work with `--lib` yet.
- `async def`, `await`, `asyncio.run`, `asyncio.sleep` and `asyncio.gather` compile, and run one after another. `gather` of functions that sleep is refused, because asyncio would let them wait at the same time; without `--native` such a program runs in real Python.
- A class can have one base. A typed initializer assigns its arguments directly to fields in order, optionally forwarding base fields to `super().__init__` first. Read-only properties, literal match cases and simple context managers that never suppress errors are supported. Python 3.9 reads single-line match headers. Comparing them needs Python 3.10 or later.

These forms lower to the same checked operations as ordinary code. `check --json` reports generated functions too.
An open helper leaves safety of the whole program open. A proof of safety alone does not establish sorting order or correctness of a result.
The verifier proposes bounds on counters and running sums and checks the initial state and every loop step before using them.
Native integers are signed 64-bit. Overflow stops execution where Python would keep going.

### Real Python

Use the same `use python` header. A single Python module that does not fit the native subset can run with CPython. Try [full_python.ulf](../examples/full_python.ulf).

```sh
bin/ulf check --json examples/full_python.ulf
bin/ulf compare examples/full_python.ulf
bin/ulf build examples/full_python.ulf -o mixed
bin/ulf receipt mixed examples/full_python.ulf
```

Read the classification for each definition and the module code.

| Classification | What it covers |
|---|---|
| `native, proved` | Blood code with a successful proof and termination check. With no result rule this establishes safety only. |
| `native, not proved` | An unresolved native check or a compiled callback that can call Python. |
| `real Python, not proved` | CPython runs this code. The report includes a reason. |

The helper executes top-level statements in order in one namespace. Dynamic decorators, async functions, generators and shared state can stay there. Closed typed functions can run through a Blood library. A native callback can use live Python objects and call back into the module. For proof and effects reporting, Python and callbacks can reach everything. Keep rules on isolated, typed native calculations. A rejected contract or unsafe native route must be fixed.

A mixed build is an executable Python archive with source and any native libraries. It needs a compatible local Python and access to its packages. Use `ulf add` for extras and keep `ulf_packages` beside the program or above it. Native calls check types and reject integers outside the signed 64-bit range. Python-only calculations can use larger integers. Calling an exported function before its native dependencies are bound, or after rebinding them, can fail. Wildcard imports, mixed-language fallback, cross-compilation, `--lib`, `--since` and `--trust-proofs` are outside this mode.

`compare` runs both programs. Use test inputs without external side effects. It checks exit status and stdout, plus the final stderr line on failure for a mixed program. It does not prove equivalence.

### Native HTTP server

[api.ulf](../examples/api.ulf) uses FastAPI syntax. Build locally with Z3 and Blood’s cached `http` package. The native executable needs neither Python nor a FastAPI installation.

```sh
bin/ulf check --native examples/api.ulf
bin/ulf build --native examples/api.ulf -o api
./api
```

Or use `bin/ulf run --native examples/api.ulf`. The server prints its address and listens on `127.0.0.1:8000` by default. Try these requests in another terminal, then press Ctrl+C in the server terminal.

```sh
curl 'http://127.0.0.1:8000/items/7?q=red'
curl -H 'Content-Type: application/json' -d '{"price":500,"off":10}' http://127.0.0.1:8000/discount
```

Handlers receive unknown request values. Check ranges, indexes, divisors and dictionary membership before use. A route cannot assume a `requires` clause. Put such a rule on a helper and guard the call, as the discount example does. Building requires a safety and termination proof for each route and its callees. Keep external effects and mutation of the request out of handlers. The proof covers the checked code. The HTTP parser, validation, response encoding, process supervision, memory and stack limits remain outside it.

#### Differences from FastAPI

- One module, one `app = FastAPI()`, synchronous `get`, `post`, `put` and `delete` handlers. The optional final `uvicorn.run(app, host=..., port=...)` selects a literal IPv4 address or `localhost` and a port from 1 to 65535. No ASGI lifecycle, generated OpenAPI or docs endpoints.
- Match paths exactly, including trailing slashes. Each `{name}` fills a whole segment. Path values are required. Query values may have literal defaults. Both use `int`, `float`, `bool` or `str`. Repeated query keys use the last value.
- One UTF-8 JSON body per route, decoded as JSON regardless of content type. Use plain dataclasses, `BaseModel` fields, nested models and lists. Unknown fields are ignored. Custom validators, aliases, model configuration and multiple body parameters are unsupported.
- JSON responses support literal `status_code` and `HTTPException(status_code=..., detail=...)`. Use status codes 200–599 except 204, 205 and 304. There are no arbitrary response headers or cookies. An unknown path returns 404, a wrong method 405 with the first matching method in `Allow`, and validation failures 422 with a `detail` list. Numeric coercion is limited to signed 64-bit integers and finite floats. Invalid UTF-8 returns 400. Malformed JSON wording and positions may differ. Validation stops collecting further errors around 4 MiB.
- One request at a time, one per connection. Blood limits headers to 8 KiB and 32 fields, and the body to 1 MiB. The client read deadline is 3 seconds. Slow clients can get 408. The parent allows 10 seconds per worker exchange and a 64 MiB reply. A worker failure is logged and can return 500. The parent starts a fresh worker up to five times per rolling minute, then returns 503 until a restart is allowed. Worker memory is lost on restart.
- `Depends`, WebSockets, uploads, middleware, streaming, background tasks and HTTPS are outside the native subset. With `--native` these are refused. Without it, an unsupported app may require real FastAPI for the entire module, with no native proof. That path needs the actual packages. For a direct `app = FastAPI()` assignment without an explicit launch, the helper uses uvicorn on `127.0.0.1:8000`. Use `tests/server_tests.py` for HTTP comparisons.

## 16. What it cannot do yet

- **No** packages for C, C# and Java, no `ulf remove`, no check for known security problems in packages, no built-in database. Files, JSON and requests work. Only limited single inheritance and stable aliases are supported in Python.
- **No** requests, JSON, windows, lambdas, streams, interfaces or enums in Java yet. Put a request or JSON into a Python, JavaScript or C# function in the same file, and call it from Java
- **No** Windows, and no Intel Macs
- Native Python and JavaScript whole numbers are 64-bit: the program stops when they overflow
- A proof does not cover running out of memory, or mistakes in ulf, Z3, Blood or Clang

What each language supports: [../skills/ulf/references/languages.md](../skills/ulf/references/languages.md).
How fast it is, and where C is faster: [../notes/speed.md](../notes/speed.md).

## 17. When something goes wrong

| You see | Do this |
|---|---|
| `ulf: command not found` | Run the line the installer printed, or use `bin/ulf` from the ulf folder |
| Something is missing | `ulf doctor` says what |
| "not built, because a rule is broken" | Follow the example input. `--no-verify` builds anyway, without the proof |
| "can overflow" | Limit the inputs, for example `requires: n <= 1000000` |
| A result differs from the real language | That is a bug, unless the README lists it. Please report it with the smallest file that shows it |

## All commands

| Command | What it does |
|---|---|
| `ulf new FILE [language]` | start a file |
| `ulf run FILE` | build and run; what follows `--` goes to the program |
| `ulf test FILE` | run the tests in a file, also with random inputs |
| `ulf model FILE` | try every order of steps of a state machine (`--json`, `--strict`, `--states N`, `--seconds N`) |
| `ulf compare FILE` | run it in the real language too, and compare what both print |
| `ulf check FILE` | find mistakes, prove rules, show what each function touches (`--json`, `--native`, `--since OLD`) |
| `ulf debug FILE` | run, show changes, check rules |
| `ulf build FILE -o APP` | make a program (`--lib` makes a library) |
| `ulf build FILE -o APP --target linux-x64` | build for another computer; needs a linker and C library for it. `examples/smart-bill/linux` does it in Docker |
| `ulf build FILE --lib --target browser` | a library for a web page: `NAME.wasm` and `NAME.js`. Needs `wasm-ld` (part of LLVM's lld). `examples/smart-bill/static` does it in Docker |
| `ulf same FILE OLD NEW` | prove two functions agree |
| `ulf receipt APP FILE` | check a program against its receipt |
| `ulf emit FILE` | show the generated Blood code |
| `ulf add numpy npm:semver` | get packages from pip and npm; without a name, everything in `ulf.lock` |
| `ulf doctor` | show what is installed |
