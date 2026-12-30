// Only the screen. What is allowed, who won and where the computer plays is decided in game.ulf.
import { can_play, won, full, best_move } from "./game.js"

const YOU = 1, COMPUTER = 2
const $ = id => document.getElementById(id)
const score = { you: 0, computer: 0, draws: 0 }
let board, over

const cells = Array.from({ length: 9 }, (_, at) => {
  const b = document.createElement("button")
  b.type = "button"
  b.onclick = () => play(at)
  $("board").append(b)
  return b
})

function show(text) {
  $("status").textContent = text
  $("score").textContent = `You ${score.you} · Computer ${score.computer} · Draws ${score.draws}`
  cells.forEach((b, at) => {
    const mark = ["", "X", "O"][board[at]]
    b.textContent = mark
    b.className = mark.toLowerCase()
    b.disabled = over || !can_play(board, at)
    b.setAttribute("aria-label", `Row ${Math.floor(at / 3) + 1}, column ${at % 3 + 1}: ${mark || "empty"}`)
  })
}

// Puts a mark and says if the game ended with it.
function put(at, player) {
  board[at] = player
  if (won(board, player)) {
    over = true
    score[player === YOU ? "you" : "computer"]++
    show(player === YOU ? "You win!" : "The computer wins")
  } else if (full(board)) {
    over = true
    score.draws++
    show("Draw")
  }
  return over
}

function play(at) {
  if (over || !can_play(board, at) || put(at, YOU)) return
  if (!put(best_move(board), COMPUTER)) show("Your turn")
}

function start() {
  board = Array(9).fill(0)
  over = false
  show("Your turn")
}

$("new").onclick = start
start()
