# ulf

**Trust the code your AI writes. Set the rules, let ulf prove them, and get a fast native program.**

Your AI writes Python, JavaScript, C or C#, so you can read it. ulf proves your rules for every possible input, or shows an input that breaks them,
and says plainly what is not proved. One `.ulf` file can mix the languages:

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

ulf turns this into [Blood](https://blood-lang.org), and Blood makes the native program.

> **Early version.** ulf supports a small part of each language: numbers, text, true/false, lists, dictionaries, structs
> and simple classes, functions, loops, keyboard input, text files, JSON, and programs with several `.ulf` files, errors (`try`, `raise`, `throw`) and values that can be empty (`None`, `null`). Programs can send HTTP requests, several at the same time, also to AI models. They can read command-line arguments. Python and JavaScript parts can use pip and npm packages (`ulf add numpy`, `ulf add npm:semver`). There is no built-in database or web server yet.
> **It is not ready for production apps.**

## Install

Needs macOS on Apple Silicon, or Linux. From this folder:

```sh
./install.sh
```

It puts everything in `~/.ulf`, including Blood and the Z3 solver (about 185 MB to download). You do not need Node, .NET or
any other compiler, not even to write C#. ulf itself runs on Python 3.9+ and Blood uses Clang; on a Mac, both come with Apple's free
developer tools, and the installer opens Apple's installer if they are missing. To uninstall, delete `~/.ulf`.

## Use

```sh
ulf new hello.ulf csharp     # start a file: python, js, c or csharp
ulf run hello.ulf            # build and run
ulf check hello.ulf          # find mistakes and prove rules
ulf test hello.ulf           # run its tests, also with random inputs
ulf debug hello.ulf          # run, print every change, check every rule
ulf build hello.ulf -o app   # make a native program
ulf build hello.ulf --lib    # make a library for Python, Node, C# and C
ulf same hello.ulf old new   # prove two functions always give the same answer
ulf receipt app hello.ulf    # check a program against its proof receipt
ulf doctor                   # what is installed, what is missing
```

Unchanged code starts at once: finished programs and proofs are remembered ([notes/cache.md](notes/cache.md)). `--no-cache` turns that off.

## Proved, not just tested

Write rules as comments: `requires` (what callers must guarantee), `ensures` (what the function promises), `invariant` (what stays true in a loop).
`ulf check` proves them for **every** possible input, or shows an input that breaks them:

```text
max.ulf:2: error: this 'ensures' does not always hold  Example: a = 0, b = 1
```

It also looks for inputs that cause overflow, division by zero, a list position outside the list, or a missing dictionary key, with no rules needed.
A rule above a type (`# always: value >= 1 and value <= 12`) holds for every value of that type.
`ulf test` runs functions called `test_...`, and makes inputs for those with parameters.
`ulf model` tries every order of steps, and shows the shortest way to a broken rule.
`# touches: read files` above a function makes it an error when it reaches for more, also through the functions it calls.
It also warns when your rules are too loose to mean much: "even `return 0` would be proved".
What it cannot decide, it calls "not proved", and the program checks it while running.

A proof covers your code, not the tools under it: it relies on ulf, Z3, Blood and Clang being correct. It does not cover endless loops,
or running out of memory. See [notes/verification.md](notes/verification.md).

**Proof receipts.** `ulf build` writes `app.proof.json` next to the program: what was proved, what was not, and for exactly which source,
program and tools. `ulf receipt app app.ulf` proves the source again and reports anything in the receipt that is not true.
Receipts are not signed, so they do not show who built the program.

**Safe translation.** Put an old C function and its new Python version in one file, and `ulf same app.ulf old_sum new_sum` proves that they
give the same answer for every input, shows an input where they differ, or says "not proved". Whole-number functions only, for now.
See [notes/translation.md](notes/translation.md).

## Inside your own app

`ulf build calc.ulf --lib` makes a library, so an app can keep its framework and packages and hand the important part to ulf:

```python
import calc            # from the folder calc_lib
calc.total(10)         # 45
calc.total(-1)         # calc.Refused: total: requires: n >= 0
```

Rules are checked on every call, and overflow becomes an exception instead of a crash or a wrong number.
Python, Node and web pages can also pass text, lists and types with fields. C and C# get numbers and true/false only, for now.
What can still go wrong: [notes/library.md](notes/library.md).

## Speed

See [notes/speed.md](notes/speed.md) for the measurements and how to repeat them.

`ulf build --trust-proofs` leaves out overflow checks that were proved unnecessary. Some loops get much faster, many programs do not change.
It is off by default: a bug in the prover could then give a wrong number instead of a stop. List positions are always checked.

## For AI tools

Give your AI the [skills/ulf](skills/ulf) folder. For Claude Code:

```sh
cp -R skills/ulf ~/.claude/skills/
```

`ulf check --json` gives every problem with a line, a code, an example input when there is one, and a hint.
`--since old.ulf` also fails when a rule was removed or weakened, so an AI cannot pass by editing the rule.

## Differences from the real languages

- Python and JavaScript whole numbers are 64-bit, and the program stops when they overflow.
- JSON is read into a type you name. A text that does not fit (missing field, `null` where the type does not allow it, `5` for a Python `float`) stops the program, where JavaScript or Python would go on.
- `try` catches the errors your code raises, missing files, broken JSON, and text that is not a number. A position outside a list, a missing key, division by zero and overflow
  still stop the program, also inside a `try`. ulf refuses `except KeyError` and similar, and says what to check instead.
- The words of a few caught errors differ from the real language: broken JSON, text that is not UTF-8, and missing files in C#. `ulf check` names the lines that show such words.
- When nothing catches an error, the program ends with a message and a failing exit code, but not the same number as in the real language.
- A value that can be empty must be checked before it is used. ulf refuses the program otherwise, also where Python would only fail while running.
- An object that was read from JSON with extra fields, or in another order, cannot be written as JSON again: the program stops instead of losing the extra fields.
- Files are UTF-8 text. Other files, and opening a file that the program still has open, stop the program.
- JavaScript whole numbers have no "minus zero", and `x % 0` stops instead of giving NaN.
- Reading outside a list, or a key that is not in a dictionary, stops the program, in every language.
- A JavaScript loop over a `Map` stops when its body adds a new key. Real JavaScript would visit that key too.
- C# accepts a few constant casts that real C# refuses, like `(byte)300`.

Everything else that ulf accepts should print exactly what the real language prints. If it does not, that is a bug.

## Help build it

See [CONTRIBUTING.md](CONTRIBUTING.md), the [direction](notes/direction.md) and the [roadmap](notes/roadmap.md). MIT license.
