---
title: Smart Bill
emoji: 🧾
colorFrom: green
colorTo: gray
sdk: static
app_file: index.html
pinned: false
short_description: A bill calculator with proved math, made in ulf
---

A small bill calculator. Its calculations are written in ulf, proved with the Z3 solver, and run in your browser as WebAssembly.
There is no server: what you type stays on your computer. Checking the inputs and showing the numbers is plain JavaScript and is not proved.

- `bill.ulf` is the source code: the calculations and their rules.
- `bill.wasm` and `bill.js` are made from it by `ulf build bill.ulf --lib --target browser`, because browsers cannot run `.ulf` directly.
- `bill.wasm.proof.json` says what was proved.
