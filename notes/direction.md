# Direction

**ulf is a fast translator, made for AI developers, for code that has to be fast, reliable and trustworthy.**

AI writes more and more code, and people cannot read all of it closely. ulf lets the AI write in a language people know, proves the rules people set,
and says plainly what is not proved.

## The core

1. **Translator**: Python, JavaScript, C and C# into one native program.
2. **Verifier**: rules, crashes, endings, and comparing two functions.
3. **AI interface**: `ulf check --json`, the skill, the proof loop, proof receipts.
4. **Libraries**: ulf functions inside normal apps.

## The test for a new feature

Does it make ulf faster, more reliable, or more trustworthy? If not, it waits.

Real projects have several files, talk to a database and to APIs, and answer requests from a web page. ulf supports that step by step ([roadmap.md](roadmap.md)):
the connections themselves cannot be proved, but the code that handles their answers can.

Not planned: a web framework, a user interface kit (the page in the browser stays in JavaScript and HTML), a database of our own, voice, or an ulf package store. No new languages until the four parts above are solid.

## What we say about ulf

- It is **not ready for production apps**.
- We do not say "first" or "nobody else does this". Proving programs is an old and active field: Dafny, SPARK, Frama-C, Verus, Kani, Nagini, Viper and
  ESBMC each cover parts of it, and GraalVM and .NET run several languages together. A comparison is only published after checking each tool's current documentation.
- We say "proved" only for what is proved, and we list the limits.
