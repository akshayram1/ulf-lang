// Plays every possible game against the computer, with the same files the page uses. Run: node test.mjs
import http from "node:http"
import fs from "node:fs"

const here = new URL(".", import.meta.url)
const server = http.createServer((q, r) => r.end(fs.readFileSync(new URL("." + q.url, here))))
await new Promise(ok => server.listen(0, "127.0.0.1", ok))
const at = `http://127.0.0.1:${server.address().port}/`
const code = fs.readFileSync(new URL("game.js", here), "utf8").replace("import.meta.url", JSON.stringify(at))
const { can_play, won, full, best_move } = await import("data:text/javascript," + encodeURIComponent(code))
server.close()

// The rules once more, written separately in JavaScript, to compare.
const LINES = [[0, 1, 2], [3, 4, 5], [6, 7, 8], [0, 3, 6], [1, 4, 7], [2, 5, 8], [0, 4, 8], [2, 4, 6]]
const real = (b, p) => LINES.some(l => l.every(i => b[i] === p))
const count = { you: 0, computer: 0, draw: 0 }
const must = (ok, what, b) => { if (!ok) { console.log("WRONG:", what, String(b)); process.exit(1) } }

function check(b) {
  for (const p of [1, 2]) must(won(b, p) === real(b, p), "won", b)
  must(full(b) === !b.includes(0), "full", b)
  for (let i = -1; i <= 9; i++) must(can_play(b, i) === (b[i] === 0), "can_play " + i, b)
}
function you(b) {
  check(b)
  for (let i = 0; i < 9; i++) if (b[i] === 0) {
    const c = [...b]; c[i] = 1; check(c)
    if (real(c, 1)) { count.you++; continue }
    if (!c.includes(0)) { count.draw++; continue }
    const m = Number(best_move(c))
    must(c[m] === 0, "the computer's move " + m, c)
    c[m] = 2
    if (real(c, 2)) { check(c); count.computer++ } else you(c)
  }
}
you(Array(9).fill(0))
console.log("every game played, 0 wrong. Ends:", count)
