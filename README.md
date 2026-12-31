# ulf: Universal Language Format

**One file. Many languages. Proved.**

Write Python, JavaScript, C, C# and Java, set the rules, let ulf prove them, and get a fast native program.

[Set up your AI agent](#set-up-your-ai-agent) · [Install](#install) · [Try it](#try-it-in-a-minute) · [Video](#watch-it) · [How it works](#how-it-works) · [Speed](#speed) · [Guide](docs/guide.md)

## Set up your AI agent

Paste this into Claude Code, Codex or another coding agent. It installs ulf, adds the [ulf skill](skills/ulf) and tries it:

```text
Install ulf from https://github.com/akshayram1/ulf-lang: clone it and run ./install.sh (about 185 MB to download).
Put the folder skills/ulf where you keep your skills, and read its SKILL.md.
Then write discount.ulf in Python with "requires" and "ensures" rules, run "ulf check discount.ulf",
and correct the code until the rules are proved. Do not weaken a rule to make it pass. Show me the rules and the result.
```

Or add the skill yourself, after [installing](#install):

**Claude Code**

```sh
mkdir -p ~/.claude/skills && cp -R ~/.ulf/app/skills/ulf ~/.claude/skills/
```

**Codex**

```sh
mkdir -p ~/.codex/skills && cp -R ~/.ulf/app/skills/ulf ~/.codex/skills/
```

**Another agent:** tell it to read `~/.ulf/app/skills/ulf/SKILL.md` first.

Then start a new session and ask, for example: *"Write the price calculation of my shop in ulf, and prove that the total is never below zero."*

## Install

Needs macOS on Apple Silicon, or Linux.

```sh
git clone https://github.com/akshayram1/ulf-lang.git
cd ulf-lang
./install.sh
```

At the end, the installer prints one line to run, so that your terminal finds the `ulf` command. `ulf doctor` shows what is installed.

It installs into `~/.ulf` (about 185 MB with Blood and the Z3 solver). No Node, .NET or JDK needed. To update: `git pull`, then `./install.sh`. To uninstall: delete `~/.ulf`.

## Try it in a minute

Save this as `price.ulf`. The rule says: nobody pays less than zero, or more than the price.

<!-- broken on purpose -->

```python
use python

# requires: price >= 0 and price <= 1000000 and off >= 0
# ensures: result >= 0 and result <= price
def discount(price: int, off: int) -> int:
    return price - price * off // 100

print(discount(500, 10))
```

Run `ulf check price.ulf`. ulf finds a discount that breaks the rule:

```text
price.ulf:4: error: this 'ensures' does not always hold  Example: price = 1, off = 9223372036854775800 gives result = -92233720368547757
```

Nobody said that a discount ends at 100. Say it, and check again:

```python
# requires: price >= 0 and price <= 1000000 and off >= 0 and off <= 100
```

```text
proved: discount: 2 rule(s) hold and it cannot stop on overflow, division or list positions
```

Now `ulf run price.ulf` prints `450`. More to run, from the `ulf-lang` folder:

```sh
ulf run examples/mixed.ulf        # four languages in one program
ulf run examples/primes_py.ulf    # a fast loop, written in Python
ulf check examples/snake.ulf      # the rules of a game
```

[AKSHA-9](examples/black-hole/) is a 40-second black hole film made with ulf code ([watch it on YouTube](https://youtu.be/6Uv1qEnA-K4)):

[![A black hole with a violet, teal and gold disk](examples/black-hole/ring.jpg)](examples/black-hole/)

## Watch it

[![Part of the ulf video: ulf finds an order that breaks a rule, then proves the corrected code](docs/media/ulf-video.gif)](docs/media/ulf-video.mp4)

**[Watch the whole video](docs/media/ulf-video.mp4)** (3 minutes, with sound)

## How it works

![How ulf works: Python, JavaScript, C, C# and Java become one typed core. Z3 proves it, and Blood and Clang build it into a program, a library or a web page](docs/diagrams/architecture.png)

Each language is read with its own rules for numbers and text, turned into one typed core, proved by the Z3 solver, and built by [Blood](https://blood-lang.org) and Clang. A broken rule stops the build. More: [notes/design.md](notes/design.md).

## Speed

The same programs, written in ulf and run by each language itself. Measured on 30 December 2026.

![Speed: ulf is 32 to 42 times faster than CPython, 1.8 to 3.5 times faster than Node, 1.16 to 1.63 times faster than .NET, and 0.77 to 0.95 times the speed of C. Rust and Go are shown too](docs/diagrams/speed.png)

These are three small programs, and big ones may differ. Java was not measured. The .NET, Node and Python times include start-up.
Numbers: [bench/results.txt](bench/results.txt). Repeat them with `python3 bench/bench.py`; an earlier run is in [notes/speed.md](notes/speed.md).

## What you can do

```sh
ulf new hello.ulf python     # start a file: python, js, c or csharp
ulf run hello.ulf            # build and run
ulf check hello.ulf          # find mistakes and prove rules
ulf test hello.ulf           # run its tests, also with random inputs
ulf build hello.ulf -o app   # a native program, with a proof receipt
ulf build hello.ulf --lib    # a library for Python, Node, C# and C
```

Also: `ulf model` tries every order of steps, `ulf same` proves that two functions agree, `ulf debug` prints every change, and `ulf add` brings in pip and npm packages. The [guide](docs/guide.md) shows each one.

### Native Python

Try `bin/ulf compare examples/native_python.ulf` and `bin/ulf check --native examples/native_python.ulf`.
See the [native Python subset](docs/guide.md#native-python) for defaults, inference, sorting, tuples, sets and classes.

### Python fallback and HTTP routes

Use the ordinary `use python` header for [mixed Python](examples/full_python.ulf). Run `bin/ulf check --json examples/full_python.ulf` to see which definitions need CPython and why. Mixed programs require Python at runtime. Only the checked Blood subset can earn a proof. `--native` on check, run and build disables automatic fallback.

Try `bin/ulf run --native examples/api.ulf` for a [FastAPI-style server](docs/guide.md#native-http-server) at `127.0.0.1:8000`. Its native executable runs without Python. Z3 must establish route safety before the build. The first version handles one request at a time, with bounded JSON bodies and a supervised worker.

## Limits

**ulf is an early version and not ready for production apps.** It supports a part of each language: no built-in database.
A proof relies on ulf, Z3, Blood and Clang being correct. What behaves differently from the real languages: [notes/differences.md](notes/differences.md).

## Help build it

See [CONTRIBUTING.md](CONTRIBUTING.md), the [direction](notes/direction.md) and the [roadmap](notes/roadmap.md). MIT license.
