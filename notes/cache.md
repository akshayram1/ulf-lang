# Build cache

`ulf run`, `build`, `debug` and `check` remember finished programs and proofs in `~/.ulf/cache`. If nothing changed, Blood and Z3 are skipped.
`--no-cache` does everything again and stores nothing. Deleting `~/.ulf/cache` is always safe.

## When it is used

The name of an entry is a SHA-256 of everything that can change the result:

- programs: your source with every file it uses, ulf's own code, the Blood and clang files in use, the system, normal or debug, and Blood's environment settings
- proofs: your source with every file it uses, ulf's own code, the Z3 file in use, and the time limits
- the proof of one function: its code and rules, the rules of the functions it calls, the code that those calls reach, and the tools as above.
  So after a small change only the functions it touches are proved again, even when others moved to another line.

The rules of a file are settled before every normal run, even when the program itself is cached. A broken rule stays refused, and warnings are shown again.
An answer that may have been cut short by a time limit is not stored.

## Safety

- The folder is private (0700). ulf does not use it if it is a link, belongs to someone else, or can be changed by other users.
- Every program and proof is compared with its stored SHA-256 before use. If it differs, it is made again.
- Entries appear in one step, so two ulfs at once, or a stopped one, cannot leave half an entry.
- Only ulf's own entries are cleaned up, oldest first, above 200 MB.

The checksum catches damage. It does not stop someone who already controls your account: they could change ulf itself.

## Times

Middle of 8 repeated runs, small programs, Apple Silicon Mac, 29 December 2026.

| | Before | After (installed ulf) |
|---|---|---|
| `ulf --version` (start only) | 80 ms | 43 ms |
| `ulf run` again, no rules | 544 ms | 53 ms |
| `ulf run` again, with rules | 503 ms | 51 ms |
| `ulf check` again, with rules | 111 ms | 49 ms |

The first run after a change still needs Blood, so it is not faster in a meaningful way. About 20 ms of every start is Python itself.
