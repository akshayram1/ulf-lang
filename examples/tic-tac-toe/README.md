# Tic-tac-toe

You (X) against the computer (O), in the browser. The rules and the computer's moves are written in ulf.

```bash
./run.sh
```

Then open http://127.0.0.1:7870. `PORT=8000 ./run.sh` uses another port. Stop it with Ctrl+C.

| File | What it does |
|---|---|
| `game.ulf` | the game: what is allowed, who won, where the computer plays. Its rules are proved |
| `index.html`, `app.js` | the screen: plain HTML, CSS and JavaScript, not ulf |
| `game.js`, `game.wasm` | made from `game.ulf` by `build.sh` |
| `build.sh` | proves and builds again after a change in `game.ulf`. Needs `wasm-ld` or Docker |
| `test.mjs` | plays every possible game against the computer: `node test.mjs` |

- Proved: the computer only plays in an empty place, and finds one whenever there is one.
- Not proved: that the computer never loses. It can be beaten: 12 of the 489 possible games end with your win.
