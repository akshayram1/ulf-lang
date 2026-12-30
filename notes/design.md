# Design

```text
app.ulf -> front.py -> py_front.py / clike_front.py -> lower.py -> emit.py -> Blood -> native program
                                                                \-> verify.py -> Z3 -> proved / example / not proved
```

- **Front ends** only read syntax. They all build the same simple tree (`tree.py`). JS, C and C# share one lexer and most of the grammar.
- **`lower.py`** checks types and decides every rule that differs between languages: overflow, division, conversions, printing. The result is one small typed core.
- **`emit.py`** and **`verify.py`** both read that core. That is on purpose: what is proved is what is compiled.
- **`tools.py`** downloads Blood, Z3, and a Python and Node for packages, at fixed versions with checksums. A new Blood release cannot break an installed ulf.
- **`packages.py`** is `ulf add`: packages for one project, and `ulf.lock`. See [dependencies.md](dependencies.md).
- **`receipt.py`** writes and checks proof receipts, **`rules.py`** compares the rules of two versions of a file.
- **`same.py`** compares two functions. See [translation.md](translation.md).
- **`library.py`** makes the library files for each language. See [library.md](library.md).
- **`cache.py`** remembers finished programs and proofs. See [cache.md](cache.md).

## Decisions

- **Generate Blood code instead of changing the Blood compiler.** Blood is about 1.5 million lines and changes every week.
- **Rules are comments.** The same code still runs in real Python, Node, clang and .NET, which is also how ulf is tested.
- **Stop rather than guess.** Overflow in Python and JS code stops the program, because growing numbers would be slow and lost digits would be wrong.
- **No two names for one list.** Blood has one owner per value. Sharing would need copies (slow) or reference counting.

## Adding a language

Write a front end that builds the tree, add its type names to `tree.py`, its overflow and conversion rules to `lower.py`, its number
printing to `ulf_float` in `emit.py`, and a `prims_*.ulf` test that is compared with the real language.
