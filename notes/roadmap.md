# Roadmap

What ulf is for, and what it will not become: [direction.md](direction.md).

## Done

- Build cache and fast start ([cache.md](cache.md))
- Proof receipts, the AI proof loop, removing checks that are proved unnecessary ([verification.md](verification.md))
- Comparing two functions, whole numbers only ([translation.md](translation.md))
- Libraries for Python, Node, C# and C, also text, lists and types with fields for Python and Node ([library.md](library.md))
- Text and keyboard input
- Programs with several files, with rules that work across files
- Dictionaries, structs and simple classes, and lists inside lists
- Reading and writing text files, and JSON (JSON not in C)
- Errors (`try`, `raise`, `throw`) and values that can be empty (`None`, `null`) in Python, JavaScript, C# and Java

- API requests in Python, JavaScript and C#, also to AI models, with keys from the environment

- Libraries for web pages (WebAssembly), also with text, lists and types with fields; building for Linux from a Mac
- Packages from pip and npm in a separate process, `ulf add` and `ulf.lock` ([dependencies.md](dependencies.md))

- Native Python inference, sorting, tuples, sets, static callbacks and [simple classes](../docs/guide.md#native-python)
- [Mixed Python](../docs/guide.md#real-python) with native functions and separate proof and effects reporting
- [Local HTTP server](../docs/guide.md#native-http-server) with mandatory route proofs and a supervised worker

What Blood itself shows on its website, and what ulf should get from it: [blood-features.md](blood-features.md).

## Next, in this order

What a bigger project needs. Answers from a file, the network or a database cannot be proved: for the prover they can be anything, so it checks that the code handles them.

1. Built programs that carry their Python or Node packages along, `ulf remove` and `ulf audit`
2. A database, SQLite to begin with
3. Extend HTTP validation coverage and test concurrent requests and worker state before permitting parallel handlers
4. A few outside C libraries ([dependencies.md](dependencies.md))
5. One package that installs without internet

After that:

- More trials with real AI tools, on bigger tasks and with other companies' models ([trial.md](trial.md))
- Requests: answers that arrive bit by bit (streaming), several at the same time, and the response headers in C#
- Rules about every item in a list ("for all")
- Lists, text, dictionaries and structs across the library border
- Comparing functions that use lists, dictionaries or structs, or call other functions
- More general sharing beyond stable Python aliases, and types that contain themselves (trees)

## Also needed

- Run all tests on Linux (the proof tests pass there). Windows and Intel Macs (Blood has no Intel Mac build at 0.0.21)
- A ready-made ulf program, so Python is not needed to run the compiler
- `switch`, default arguments, C# constructors
- An editor extension that shows `ulf check --json` while typing

## Later

Java: JSON, requests, lambdas and streams, interfaces, enums, sorting. More languages, like Go, only when the core parts are solid.
