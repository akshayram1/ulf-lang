---
name: ulf
description: Write, prove, debug and speed up .ulf programs. A .ulf file holds Python, JavaScript, C, C# or Java code (or a mix) that ulf compiles to native code, with optional Python fallback. Use when the user mentions ulf, when a task touches a `.ulf` file, or when code should be formally verified with `requires` / `ensures` / `invariant` rules.
---

# ulf

One or more `.ulf` files can use Python, JavaScript, C, C# or Java. A single Python module can include real Python at runtime. Verify its execution mode before promising a native executable.
ulf is an early version: if something is missing, the compiler says so with a line number. Trust its message over your memory.

## Work in this loop

1. Write the code, with a rule comment above each function that matters.
2. `ulf check --json FILE`: finds mistakes and proves rules, without running anything.
3. Fix every problem in `problems`, first one first, and read `notes`. `ok: true` only means that no mistake and no broken or undecided rule was found.
   `all_proved: true` means everything is proved, and that it ends.
4. `ulf run FILE`, if it has main code. If the result is wrong, `ulf debug FILE` prints every change to a variable and checks every rule while running.

Never tell the user something is proved unless `status` is `proved`. `broken` means an input was found that breaks it, `open` means not known,
`depends` means it relies on a function that is not proved (named in `depends_on`). If `ends` is false, also say that it is not proved to ever finish:
an endless loop or a function that calls itself.

**Proved means the rules hold, not that the code does what its comment says.** `answer` tells how much the rules say about the result:

| `answer` | Meaning |
|---|---|
| `exact` | the rules allow one answer for each input |
| `loose` | they allow several. `notes` shows an example, and says if even `return 0` would pass |
| `no rule` | there is no `ensures`, so nothing is proved about the result |
| `unknown` | could not tell |

Loose rules can be fine (`result >= 0`), but tell the user when a function is proved with loose rules. Test such a function with a few values you worked out by hand.

| `code` in JSON | Meaning | Do this |
|---|---|---|
| `syntax`, `type`, `name` | mistake in the code | fix that line |
| `unsupported` | ulf cannot do this yet | rewrite it with the features below |
| `rule_broken` | a rule is false; `message` often has an example input | fix the code, or the rule if the rule is wrong |
| `rule_unproven` | the prover could not decide | add an `invariant` above the loop, or an `ensures` on the called function |
| `rules_changed` | a rule is weaker than in the `--since` file | put the rule back, or ask the user |
| `may_stop_broken` | some input stops the program (overflow, division by zero, list position), or keeps it running forever | add a `requires`, or handle the case |
| `may_stop_unproven` | could not rule that out | same, or leave it: the program checks it while running |

Do not weaken or delete a rule just to make the check pass. Ask the user if the rule itself looks wrong.

## The proof loop

When the user wants code that is proved, and the rules are agreed:

1. Save a copy with the agreed rules: `cp app.ulf app.rules.ulf`. Never edit that copy.
2. Run `ulf check --json --since app.rules.ulf app.ulf`.
3. Take the first problem. `inputs` holds values that break it, like `{"a": 0, "b": 1}`. Work through the code by hand with them, find the cause, fix the code.
4. Repeat from 2. A problem keeps its `id` while its line of code is unchanged, so the same `id` again means the fix did not work.
5. Stop when `ok` is true and every function that matters is `proved` with `ends` true. Then run the program once.

Stop and ask the user after 8 rounds, when the same `id` is left 3 times, or when the only fix is to change or remove an agreed rule, or to add a `requires`.
Show the input that breaks it. Never use `--no-verify` or replace the copy to get past a problem.
You may add new `ensures` rules and any `invariant` without asking. `notes` lists the new rules, so mention them in your report.

- A function that calls another one knows only what the `ensures` of that function says, not its code. If the caller is stuck, say more there.
- If a comment can be read in two ways, say which one you chose. The proof cannot tell.
- Rules cannot say something about every item of a list, like "sorted" or "all below 100". Say in your report that this part is only assumed.
- In a function that is `open`, each rule without a problem of its own still holds whenever the function returns.
- Split a big program into several files, one job each, and check the main file: ulf follows the imports and names the file in every problem. How to write them: [languages.md](references/languages.md).
- A file with only functions has nothing to run. To try them, add a few prints at the end, or test them through `--lib`.

## Translating a function

Keep the old function, write the new one in another section, and run `ulf same --json FILE old new`. `answer` is `same`, `different` (with `inputs`) or `not_proved`.
`tried` is how many inputs were run in both functions; `inputs` is filled only for `different`. Only `same` is a proof. Whole-number functions only. Loops prove best when both versions have the same shape.

- **Often only overflow in the old function is in the way.** The answer then says so. Best: an `invariant` above its loop that rules overflow out. It is a comment, so
  the old code stays the same, and ulf proves it before using it. Otherwise add `--where-old-works` and tell the user that inputs which stop the old function were left out.
- **`/` and `%` differ for negative numbers.** C, C#, Java and JS round toward zero, Python's `//` rounds down: `-7 / 2` is `-3` in C, `-7 // 2` is `-4` in Python.
- **Python's `int` has 64 bits here, C's `int` 32.** So `ulf check` may warn about overflow in the new function for inputs the old one could never get. `ulf same` covers
  only inputs that fit the old types. Tell the user, and offer a `requires` with the old limits.

## The format

- A line `use python`, `use js`, `use c`, `use csharp` or `use java` starts a section. Functions can call functions in any section.
- Give parameters and results explicit types at public boundaries. Native Python can infer types from a function body or direct calls in the same section, up to eight versions. Local variables keep the type of their first value.
- The main code is loose code (Python, JS, C#), `int main(void)` (C) or `public static void main(String[] args)` (Java).
- Conditions must be true or false, also in Python: write `if x != 0:`, not `if x:`. (C may use a number.)
- Types and what works per language: [references/languages.md](references/languages.md). Read it before writing C, C# or Java.

```text
use python

# requires: len(xs) > 0
def mean(xs: list[int]) -> float:
    total = 0
    for x in xs:
        total += x
    return total / len(xs)

use js

const marks: int[] = [70, 85, 91]
console.log(`mean: ${mean(marks)}`)
```

## Rules

Comments, so the code still runs in its real language. Written in that section's own syntax (`and` in Python, `&&` elsewhere).

- `requires:` above a function: what callers must guarantee.
- `ensures:` above a function: what it promises. `result` is the returned value; parameters mean their starting values, but a list, dictionary or object means its final contents. `old(...)` is the value at the start: `ensures: self.n == old(self.n) + 1`.
- `invariant:` above a loop: true before every round, and after the last one if there is no `break`. In a Python `for i in range(...)`, `i` is the value the next round will use.
- `always:` above a type: true for every value of it. `# always: value >= 1 and value <= 12` above `Month = int` (JS `type Month = int`, C `typedef int Month;`, C# `using Month = int;`), or `# always: low <= high` above a class. Prefer it to the same `requires` on many functions. A value that does not fit stops the program, so use a plain `int` for a counter that ends one past the limit.
- `touches:` above a function: what it may reach. `# touches: nothing`, `# touches: read files, network`. Words: files, read files, write files, network, environment, packages, input, arguments, clock, print, window, exit, parameters. `check --json` lists what each function really touches. Do not widen such a rule without asking.
- Rules cannot call your functions. `abs`, `min`, `max` and `a if c else b` (`c ? a : b`) work.
- Rules can use fields (`p.x`), items, `len(d)` and `k in d` (JS `d.has(k)`, C# `d.ContainsKey(k)`). To prove `d[k]` safe, require the key or check it with `if` first.
- "If A then B" is written `not A or B` (`!A || B`).
- Whole numbers in rules never overflow.

```text
use python

# requires: n >= 0 and n <= 1000000
# ensures: result == n * (n + 1) // 2
def total(n: int) -> int:
    t = 0
    # invariant: t == (i - 1) * i // 2 and i >= 1 and i <= n + 1
    for i in range(1, n + 1):
        t += i
    return t
```

How to find an invariant: write down what the result variable equals after `i` rounds, then add the limits of `i`.
ulf finds simple facts by itself (a counter only grows, stays below the limit, a count is at most the number of rounds), so try without one first.
Limits on inputs (`n <= 1000000`) are what usually makes an overflow proof possible.

More examples: [references/proofs.md](references/proofs.md).

## Tests

- `ulf test --json FILE` runs functions called `test_...`. Give a test parameters and a `requires`, and ulf makes about 200 inputs and shows a simple one that fails.
- `assert c, "text"` in Python, `assert(c)` with `<assert.h>` in C, `Debug.Assert(c)` in C#, `assert c : "text";` in Java, `import assert from "node:assert"` in JS. `ulf check` tries to prove each one.
- `ulf model --json FILE` tries every order of steps of a state machine: a type for the state, `start()`, functions that return the next state, `requires` as guard, rules as `always:` or `always_x` / `never_x` / `reach_x` functions. Exit 1: broken, with the shortest way. Exit 3: not finished, so claim nothing.
- A passed test is not a proof. Say "tested with N inputs", and "proved" only for what `ulf check` proves.

## Other commands

- `ulf new app.ulf python` (`js`, `c`, `csharp`, `java`) starts a file.
- `ulf build app.ulf -o app` makes a program, and writes `app.proof.json`. `ulf receipt app app.ulf` checks that the receipt is true for this program and source.
- `--target linux-x64` builds for Linux, and `--lib --target browser` makes WebAssembly for a web page. Both need a linker that ulf does not bring; the build says what is missing.
- `ulf doctor` shows what is installed. `ulf add blood`, `z3`, `python` or `node` gets a missing tool: ask the user first, it downloads.

## Command line

`sys.argv`, `process.argv`, `int main(int argc, char **argv)`, C# and Java `args`; end with `sys.exit(n)`, `process.exit(n)`, `exit(n)`, `Environment.Exit(n)`, `System.exit(n)`. Run with `ulf run FILE -- ARGUMENTS`.
Check how many there are first. Rules cannot be about them: pass the values to a function with rules.

## Dictionaries and objects

An object, list or dictionary normally has one owner. Python can unify two stable names in one scope. Rebinding or sharing a nested value may still be refused.

- `ps.append(p)` moves `p` into the list. Afterwards write `ps[-1].x = 3`, not `p.x = 3`.
- To change items in a loop, go over the positions: `for i in range(len(ps)): ps[i].x += 1`. A `for p in ps` loop may only read `p`.
- Make a new object for a second place. For a list of lists write `[[0] * m for _ in range(n)]`.
- Functions may change an object they get (`def move(p: Point)`), as in the real language, but may not return it.
- Do not remove or add keys while looping over the same dictionary. In Python loop over `list(d)`.

What each language can write: [references/languages.md](references/languages.md).

## Files and JSON

JSON is always read into a type you name. In Python that is a `TypedDict`, in JavaScript an `interface`, in C# a class or record:

```text
use python
import json, os
from typing import TypedDict

class Task(TypedDict):
    title: str
    done: bool

def load(path: str) -> list[Task]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        tasks: list[Task] = json.load(f)
    return tasks
```

- Put a `try` around it: a missing file and broken JSON can be caught. Correct JSON of another shape (text where the type says number, a missing field) stops the program in Python and JS; in C# it is a `JsonException`. In C, `fopen` gives `NULL`.
- A field that can be `null` or missing needs a type that says so: `str | None`, `string | null`, `email?: string`, `string?`. Fields of changing type cannot be read. Extra fields are skipped, but such an object cannot be written as JSON again: build a new one.
- Python: `5` in JSON does not fit a `float` field. Use `json.loads(text, parse_int=float)` if the type has no `int`.
- Write the fields in the order of the type. JSON shows that order.
- Values from files and JSON are never proved, so a function that reads them stays `open`. Keep it small, check the values, and put the calculation in a second function that can be proved.

## Errors and empty values

- Python `try/except/else/finally`, `raise`, `class NotFound(Exception): pass`. JS `try/catch/finally`, `throw new Error(..)`, `e instanceof NotFound`, `class NotFound extends Error {}`. C# `try/catch/finally`, `throw`, `class NotFound : Exception { public NotFound(string message) : base(message) { } }`.
- An error has a kind and one text. No other fields, no `catch ... when`, no `return` inside `finally`, and an error cannot be stored in a variable, list or field.
- Caught: your own errors, files, broken JSON, `int(text)`, `float(text)`, `int.Parse`. JS `Number(text)` stops instead, because real JS gives NaN.
- Never caught: list positions, missing keys, division by zero, overflow, an empty value used with `!` or `.Value`. Check before, do not write `except KeyError`: ulf refuses it.
- Empty values: check first (`if x is not None:`, `if (x !== null)`, `if (x != null)`), then use `x`. This works for a variable or a field like `user.email`. Put a list item or the result of a call in a variable first. A call that changes the object ends what the check said.
- `x ?? other`, `x?.field` and `d.get(key)` (gives `T | None`) work.
- An `ensures` counts only when the function returns. If an error can leave it, `ulf check` says so in a note: tell the user.
- `ulf check` warns about errors nothing catches in the main code.

## API requests and AI models

- Python `urllib.request` (not `requests`), JS `fetch`, C# `HttpClient`. The full list is in [languages.md](references/languages.md). Not in C.
- Keys only from the environment: `os.environ["K"]`, `process.env.K`, `Environment.GetEnvironmentVariable("K")`. ulf refuses files with a key in them. Never ask the user to paste a key into the chat.
- Always give a time limit: `timeout=30`, `signal: AbortSignal.timeout(30000)`, `http.Timeout = TimeSpan.FromSeconds(30)`.
- Check the status: `r.ok` in JS, `r.IsSuccessStatusCode` in C#. In Python a bad status raises `urllib.error.HTTPError`; catch it before `URLError`.
- `await` every request and every async function right where it is called. No `Task` in a variable, no streaming (`"stream": true`).
- Several at the same time: `await Promise.all(urls.map(u => load(u)))`, `await Task.WhenAll(urls.Select(u => ...))`, `list(pool.map(load, urls))` with `ThreadPoolExecutor`. One request in each function, which cannot print or change what it was given.
- Read an answer once and keep it in a variable. JSON goes into a type with only the fields you need; use `text?: string` for one that can be missing.
- Such a function is always `open`. Put calculations in other functions and prove those.
- `ulf compare --twice` sends every request two times, and pays two times. Use a local server or ask the user first.
- Start from `examples/ask_ai.ulf`.

## Packages from pip and npm

`use python` and `use js` can import packages (`import numpy as np`, `import x from "x"`). `ulf add numpy` gets one from pip, `ulf add npm:semver` one from npm.

- Ask the user before you add a package, and check its exact name: a wrong name can be harmful code. Keep `ulf.lock` with the source; a plain `ulf add` installs what it names.
- Give each answer that you use as a normal value a type: `m: float = np.mean(xs)`. The wrong type stops the program.
- Answers are trusted, not proved. Check them with an `if`, then the rules of the function can be proved.
- Do much work in one call. A call costs about 0.03 ms, so do not call a package for each item in a hot loop.
- Pass `list(xs)` or `[...xs]` to a package that changes its argument.
- Do not put package values in lists, dictionaries or structs, and do not pass a lambda to a package: not supported yet.
- Start from `examples/use_numpy.ulf`.

## In an existing app

For a real app, put only the important calculations in a `.ulf` file, run `ulf build calc.ulf --lib`, and call the
result from Python (`import calc`), Node (`require("./calc.node")`), C# (`CalcLib`) or C (`calc.h`). Python, Node and web pages can pass numbers, true/false, text, lists and types with such fields; C and C# numbers and true/false only. No dictionaries.

- Write a `requires` for every limit. It is checked on each call, and the caller gets `Refused`. Overflow and similar give `Stopped`. Handle both.
- In Node, 64-bit whole numbers come back as `bigint`.
- Avoid recursion: it is refused, because very deep calls crash the whole app. Use a loop.
- Read the build output. It names functions that were left out, and functions not proved to end.
- After changing the `.ulf` file, build again and replace the whole folder.

## A window (macOS only)

`import ulf_ui as ui` (JS `import * as ui from "ulf_ui"`, C# `using UlfUi;`), a class for the state, handlers that change it, one `draw(state, v)` with `v.label`, `v.button`, `v.number`, `v.text`, `v.switch`, `v.row`, then `ui.run("Title", 440, 320, state, draw)`.
A person can type any number: test it with `if` in the handler. `draw` cannot change the state. Test with `ULF_UI=text`. Start from `examples/bill_ui.ulf`.

## Python execution modes

Use `use python` for both [native](../../docs/guide.md#native-python) and [mixed](../../docs/guide.md#real-python) programs. Check `ulf check --json FILE` and read each classification, status, reason and effects. Use `--native` on check, build and run when fallback is unacceptable. Keep rules in closed typed functions. Real Python and native callbacks into Python are unproved and can touch everything. Mixed programs need a compatible Python at runtime. Never install extras by hand.

## HTTP routes

Begin with `examples/api.ulf`. Run `ulf check --native FILE` and resolve every route safety issue. Treat all inputs as unknown and guard calls to helpers with preconditions. Do not assume a precondition on a route. Only synchronous GET, POST, PUT and DELETE handlers with simple JSON models are native. Keep `127.0.0.1` unless the user explicitly requests exposure. See [limits and differences](../../docs/guide.md#differences-from-fastapi) before promising compatibility. An app delegated to real FastAPI has no native proof.

## Fast code

For native code, apply the usual performance rules.

- Make lists at full size (`[0] * n`, `new Array(n).fill(0)`, `calloc`, `new int[n]`) instead of growing them.
- Use whole numbers for counting. In JS write `int`; `number` and `float` are decimals.
- `row = grid[i]` and `for row in grid` copy the row. In a hot loop write `grid[i][j]`.
- Use the smallest item type that fits for big lists: `bool`, `uint8_t`, `byte`.
- Build one text and print it once, instead of printing in a tight loop.
- `ulf build --trust-proofs` removes overflow checks that are proved unnecessary. It can help loops that count or add. Tell the user when you use it, and measure: often it changes nothing.
- Proofs cost nothing at run time. `ulf debug` is slow on purpose; never measure with it.
- Measure with `ulf build` and `time ./app`, not with `ulf run`, which includes compiling.

## Never do this

- In Java: compare text with `equals`, use `LinkedHashMap` when you go over a map, `new ArrayList<>(List.of(...))` for a list that changes, and no lambdas, streams, interfaces, enums, JSON or requests.
- Do not use packages in C, C# or Java or assume a built-in database. For native Python single inheritance, static closures, direct generators and decorators, see the [guide](../../docs/guide.md#native-python).
- Do not edit the output of `ulf emit`. It is for reading.
- Do not install Python, Node, .NET or other compilers for ulf: it does not need them. `ulf doctor` shows what is missing and `ulf add` fixes it.
