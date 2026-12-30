# What Blood's website shows, and what ulf has

Read on 2026-12-30 at https://blood-lang.org. The owner wants all of it in ulf. "Tried" means a small program was run that day.

| Blood | ulf today | Still missing |
|---|---|---|
| Really fast | Yes, the program is built by Blood. [speed.md](speed.md) | Measure on bigger programs |
| No garbage collector, no lifetime marks | Yes, nothing to write | - |
| Memory-safe | Checks stay in; proved ones can be removed | - |
| WebAssembly | `--lib --target browser`, with numbers, text, lists and types with fields | Dictionaries; `wasm-ld` through `ulf add` |
| Refinement types (`where`) | `always:` above a type | - |
| Metaprogramming (`@derive`) | JSON of types, other names in JSON (`JsonPropertyName`), command-line arguments through each language's own ways | No new syntax planned |
| Property tests | `ulf test`, random inputs, a simple failing input | - |
| Model checking | `ulf model` | Lists and decimals in the state |
| Concurrency | Several requests at once | Other work at the same time |
| Effects (`needs`, `provide`) | `touches:` above a function, checked | Stand-ins for files and network in tests |
| Incremental compilation | Only proofs that can see a change run again | Blood still builds the whole program |
| Native UI | `ulf_ui`, macOS only: labels, buttons, fields, switches, rows ([native-trial.md](native-trial.md)) | Linux, menus, images, colours |
| 32 bytes at once (SIMD) | No way to write it | Nothing for now: the four languages have no common way to write it |

## Useful for the main roadmap

Blood has its own packages for SQLite (`bsqlite`, `sql`), PostgreSQL (`pg`) and web servers (`http`). ulf could build its database and server on them, so users install nothing extra. A small trial of SQLite and `http`: [native-trial.md](native-trial.md). Blood calls itself early pre-alpha, and its TLS unaudited.
