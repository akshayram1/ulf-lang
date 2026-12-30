# Native UI, SQLite and a web server: what was tried

Tried on 2026-12-30: Mac with Apple Silicon, macOS 27.2, Blood 0.0.21. Everything below was built and run, unless it says "not tried".

## Short answer

| | Works today | What ulf does |
|---|---|---|
| Native UI | Yes on macOS, through AppKit | Shipped small: `ulf_ui` for Python, JavaScript and C# |
| SQLite | Yes, through the SQLite of the system | Plan only, below |
| Web server | Yes, through Blood's `http`. One overflow ends the whole server | Plan only, below |

## Which packages are on this Mac

- `ui`, `ui.app` and `bsqlite` are not in Blood's package store. They would come from github.com/anomalyco/blood, tag v0.0.21. The size in bytes could not be seen without a download. Number of files: `ui` 401 (it also needs six smaller packages), `bsqlite` 281.
- `http` (6.6 MB), `sql` (1.0 MB), `tls` (2.2 MB), `schedule` (0.3 MB) are there already. On another computer they are downloaded with the first build.
- So Blood's own `ui` was **not tried**. A comparison with it needs a yes to that download.

## Measured

| Program | Build | Size | Memory |
|---|---|---|---|
| Web server, one GET, 127.0.0.1 | 3.4 s | 718 KB | 2.3 MB, the same after 10,000 requests |
| SQLite, one table | 0.6 s | 186 KB | 7.1 MB |
| `examples/bill_ui.ulf` | 7.3 s with all proofs, 0.7 s without them (Blood's own cache was warm) | 241 KB | 107 MB for a trial window with three controls; 92 MB for this program with the window hidden; 7 MB with `ULF_UI=text` |

- Server: 10,000 requests over 4 connections in 0.47 s.
- SQLite: 100,000 inserted rows in 0.54 s, start included. Python's `sqlite3` read the file and found the right sum.

## Native UI

`ulf/ui.c` holds what every system shares, `ulf/ui_mac.m` is the only file that knows AppKit. Another system needs one more file with the same six functions (`ui_back` in `ulf/ui.h`).

Linux, not tried:

- Blood's `ui` asks there for wayland-client, xkbcommon, xcb, wgpu_native, HarfBuzz, FreeType, fontconfig and dbus.
- A file of ulf's own would use GTK 4. The user would need its development files, so it belongs behind `ulf add`.

## SQLite: plan

The prototype calls the system's library through a small C file: `/usr/lib/libsqlite3.dylib` on macOS. On Linux the name would be `libsqlite3.so.0`; not tried, and not every Linux has it. No download is needed on macOS.

Written as in the real languages, so that `ulf compare` can check it:

| Language | Written as |
|---|---|
| Python | `sqlite3.connect(path)`, `con.execute(sql, (a, b))`, `con.commit()`, `con.close()`, `for row in con.execute(...)` |
| JavaScript | `import { DatabaseSync } from "node:sqlite"`, `db.prepare(sql)`, `.run(a, b)`, `.get(a)`, `.all(a)` |
| C# | `Microsoft.Data.Sqlite`: `SqliteConnection`, `CreateCommand`, `Parameters.AddWithValue`, `ExecuteNonQuery`, `ExecuteReader` |
| C | `sqlite3_open`, `sqlite3_prepare_v2`, `sqlite3_bind_*`, `sqlite3_step`, `sqlite3_column_*`; last, because pointers to pointers are new for ulf |

Rules:

1. **SQL is a fixed text in the source.** Values go in only as bound parameters (`?`). An f-string, `+` or a variable as SQL is an error with a line number. The prototype stored the text `'); drop table ...` as plain text, and the table stayed.
2. The number of `?` is compared with the number of values while compiling.
3. **A row has no types that ulf could trust.** SQLite can keep text in a column called INTEGER. A row is therefore read into a class with typed fields, each field is checked while running, and a wrong one raises an error that can be caught.
4. The prover treats everything read as unknown, like the text of a file. The `always` rule of a type is checked when the row is read.
5. Whole numbers are 64 bits in SQLite, as in ulf. In Python and JavaScript, larger ones must stop before they are bound.

Honest first part: open, one statement, bound values, rows into a class, commit, roll back, close. Not in it: SQL built while running, several threads, own SQL functions, blobs, dates.

Differences to respect: Python opens a transaction by itself before an INSERT, and loses it without `commit()`. Node and .NET save each statement at once.

## Web server: plan

The prototype answered 200, 400, 404 and 405 correctly and listened on 127.0.0.1 only. Blood's `http` limits a request head to 8 KiB and 32 fields, and a body to 1 MiB.

| Language | Written as |
|---|---|
| Python | `http.server`: a class with `do_GET(self)`, `self.path`, `self.send_response`, `self.wfile.write` |
| JavaScript | `node:http`: `createServer((req, res) => { ... })`, `res.writeHead`, `res.end`, `listen(port, "127.0.0.1")` |
| C# | `HttpListener`: `GetContext()` in a loop, `Request.Url`, `Response.StatusCode`, `Response.OutputStream` |
| C | Nothing: the C standard library has no server |

Honest first part: one request at a time, GET and POST, path, query, headers, body as text, status, text or JSON back, 127.0.0.1 only. Not in it: HTTPS (put a known server in front), WebSockets, uploads, several requests at once. Several at once also needs an answer for state that two handlers change.

C# is the best first one, because `HttpListener` is a plain loop. Python needs a class that inherits, JavaScript needs a function without a name; ulf refuses both today.

### One bad request must not end the server

Tried: an overflow in the handler ended the whole program (exit code 101), and the client got an empty answer. Blood's own text says the same is true with several workers. Errors that a language can catch are easy (answer 500). An overflow, a list position or a broken rule cannot be caught. Three ways:

1. **Prove it.** The proof already says "it cannot stop on overflow, division or list positions". The server part would demand this of each handler, with everything in the request unknown, and refuse to build otherwise. No cost while running. It does not cover a full memory, a stack that is too deep, or a handler that never ends.
2. **Two processes.** A small parent holds the port and starts a worker. When the worker stops, the client gets 500, the reason and the line go to the log, and a new worker starts. This covers every kind of stop, but state in memory is lost, so it must be in a file or database. Restarts need a limit.
3. **A library boundary.** In a Blood library a stop returns to the caller instead of ending the program; ulf libraries use this. State that the failed call had half changed stays as it is, and whether the memory of that call is given back was not tried. Good for one call; not shown to be good for a server that runs for months.

Recommendation: 1 as the rule, 2 as the safety net. Not 3.

## Order

1. SQLite in Python and C#. 2. SQLite in JavaScript. 3. The server in C#, with the proof demanded. 4. The parent process. 5. The server in JavaScript and Python.
