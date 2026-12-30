# Outside libraries: the plan

**Built:** Python and JavaScript parts can use pip and npm packages (guide, section 14). The package runs in a separate process (`ulf/pkg.c`, `pkg_host.py`, `pkg_host.mjs`), and its answers are never proved.
The separate process stops a crash from damaging the program. It is not a sandbox: a package can still do everything the user can.

**Built:** `ulf add` (`ulf/packages.py`) installs them for one project, with a Python and Node that ulf brings along.

- pip and npm choose the versions and check the checksums. Versions in `ulf.lock` stay until a package is named again; if a new package cannot work with them, nothing is changed.
- For pip, `ulf.lock` also has the checksums of the files for Linux and Apple Silicon. A package that needs other packages on another system can still differ; only Apple Silicon was tested.
- Install scripts never run, and packages from git, a folder or an address are refused.
- If `ulf.lock` changed and the packages were not installed again, the program is not built.
- `ulf.lock` protects the download. Files that somebody changes later in `ulf_packages` are not noticed.

**Not built yet:** everything below, `ulf remove`, and programs that carry their packages, so that another computer needs nothing.

An app around an ulf library keeps its own packages, and ulf does not check those.

## Later: a few chosen C libraries

- **`ulf.lock`** holds the exact version and checksum of each one. A file that does not match stops the build.
- One version per library. A conflict stops the build and names who wants what.
- No install scripts. No automatic updates. An optional copy inside the project, for building offline.
- **`ulf update`** shows the changes first, then runs the tests and proofs again.

## Later: `ulf audit`

- Compares `ulf.lock` with the public list of known problems at OSV.dev. An offline mode keeps a private dependency list on the computer.
- A serious finding stops a release build. An exception needs a reason and an end date.
- It says "no known vulnerabilities", never "100% secure". A problem nobody has reported yet cannot be found this way.

## How trust is shown

| Status | Meaning |
|---|---|
| proved | ulf proved its rules |
| trusted | its rules are written down, but believed, not proved |
| flagged | a known problem, or it does not match its checksum |

A function that uses a trusted library is never plainly "proved". It is "proved if X is right", and the proof receipt says so.

## Questions to answer first

- Which libraries, and who writes and reviews their rules?
- C code inside the program can damage its memory. Can it run apart from the rest?
