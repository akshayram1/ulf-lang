// Exercise the deployed Wasm modules and their generated bindings without a server.
import assert from 'node:assert/strict'
import {readFile} from 'node:fs/promises'
import {createHash} from 'node:crypto'

const root = new URL('../website/', import.meta.url)
const file = name => readFile(new URL(name, root))

// Both Rust builds use the same .rs file with different overflow flags.
const sources = JSON.parse(await file('bench-code.json'))
const original = name => readFile(new URL('../bench/' + name, root), 'utf8')
for (const task of ['fib', 'sieve', 'mandel']) {
  for (const [lang, ext] of Object.entries({py:'py', cs:'cs', js:'ts', c:'c'})) {
    const filename = task + '_' + lang + '.ulf'
    const source = await original(filename)
    assert.equal(sources[filename], source)
    assert.equal(sources[task + '_src.' + ext].trimEnd(), source.slice(source.indexOf('\n') + 1).trimEnd())
  }
  for (const ext of ['go', 'rs', 'blood']) {
    const filename = task + '.' + ext
    const prefix = ext === 'blood' ? 'namespace b' + task + '\n' : ''
    assert.equal(sources[filename], prefix + await original(filename))
  }
}
console.log('All 33 benchmark sources match the runner inputs.')

async function library(name) {
  const src = String(await file('wasm/' + name + '.js'))
  const binary = await file('wasm/' + name + '.wasm')
  const url = JSON.stringify('data:application/wasm;base64,' + binary.toString('base64'))
  const module = src.replace('new URL("./' + name + '.wasm", import.meta.url)', url)
  return import('data:text/javascript,' + encodeURIComponent(module))
}

const receipt = JSON.parse(await file('wasm/arcade.wasm.proof.json'))
assert.deepEqual(receipt.summary, {proved:5, depends:0, open:0, broken:0})
for (const [name, hash] of Object.entries({
  'examples/arcade.ulf': receipt.source.sha256,
  'wasm/arcade.wasm': receipt.app.sha256,
  'wasm/arcade.js': receipt.library.files['arcade.js'],
  'wasm/arcade.d.ts': receipt.library.files['arcade.d.ts']
})) {
  assert.equal(createHash('sha256').update(await file(name)).digest('hex'), hash, name)
}

const arcade = await library('arcade')
for (let n = -10; n <= 110; n++) {
  if (n < 0 || n > 99) {
    assert.throws(() => arcade.points(n), {code:'ULF_REFUSED'})
    continue
  }
  assert.equal(arcade.play(n, true), BigInt(50 * n))
  assert.equal(arcade.play(n, false), BigInt(25 * n))
}
const fractal = await library('fractal')
assert.equal(fractal.escape(0, 0), 96n)
assert.equal(fractal.escape(2, 2), 1n)
const bill = await library('checkout')
for (let count = 1; count <= 5; count++) {
  for (let coupon = 0; coupon <= 300000; coupon += 5000) {
    const amount = bill.after_coupon(bill.add_item(0, 50000, count), coupon)
    const due = Math.max(0, 50000 * count - coupon)
    const delivery = due > 0 && due < 100000 ? 4000 : 0
    assert.equal(bill.to_pay(amount, bill.tax_on(amount, 18), bill.delivery_for(amount)),
      BigInt(due + delivery + Math.floor(due * 18 / 100)))
  }
}
console.log('Receipt hashes, all score inputs, fractal samples and 305 checkout combinations passed.')

// Exercise lists, strings and records across the generated WebAssembly boundary.
const snake = await library('snake')
let state = snake.start()
const length = state.body.length
assert.equal(snake.step(state, 'left', 0).direction, 'right')
for (let i = 0; i < 6; i++) state = snake.step(state, 'right', 181)
assert.equal(state.body.length, length + 1)
assert.equal(state.body[0], 187n)
assert.ok(!state.body.includes(state.food))
assert.equal(snake.step(state, 'down', 0).body[0], 215n)
const position = (body, direction = 'right') => ({body, direction, food:100, status:'playing'})
assert.equal(snake.step(position([27, 26]), 'right', 0).status, 'over')
assert.equal(snake.step(position([29, 1, 2, 30, 58]), 'right', 0).status, 'over')
assert.equal(snake.step(position([29, 1, 2, 30]), 'right', 0).status, 'playing')
assert.equal(snake.next_food(Array.from({length:392}, (_, i) => i), 42), -1n)
assert.throws(() => snake.step(position([]), 'left', 0), {code:'ULF_REFUSED'})
const game = await library('game')
const endings = [0, 0, 0]
function playAll(board) {
  for (let i = 0; i < 9; i++) {
    assert.equal(game.can_play(board, i), board[i] === 0)
    if (board[i]) continue
    const next = board.slice()
    next[i] = 1
    if (game.won(next, 1)) { endings[1]++; continue }
    if (game.full(next)) { endings[0]++; continue }
    const move = Number(game.best_move(next))
    assert.equal(next[move], 0)
    next[move] = 2
    if (game.won(next, 2)) endings[2]++
    else playAll(next)
  }
}
playAll(Array(9).fill(0))
assert.equal(endings[1], 12)
assert.equal(endings.reduce((a, b) => a + b), 489)
for (const [filename, src] of [['game','examples/tic-tac-toe/game'], ['snake','examples/snake'], ['bill_ui','examples/bill_ui']]) {
  assert.deepEqual(await file('examples/' + filename + '.ulf'), await file('../' + src + '.ulf'))
}
assert.equal(JSON.parse(await file('wasm/game.wasm.proof.json')).functions.find(f => f.name === 'best_move').status, 'proved')
console.log('Snake movement, growth, collisions and food passed. Tic-tac-toe endings (draw, X, O):', endings)

// Exercise the same panel selection and transcripts as the page.
import {agentPrompt, checks, commands, ratio, showCheck, testCommand, transcript} from '../website/panels.mjs'
import {execFileSync} from 'node:child_process'
const page = String(await file('index.html'))
assert.equal(page.split('href="https://github.com/akshayram1/ulf-lang"').length - 1, 2)
assert.match(page, /id="theme" aria-label="Light mode"/)
assert.doesNotMatch(page, /other native builds/i)
const data = page.match(/<script type="application\/json" id="demo-data" data-panels="\?v=([0-9a-f]+)">([^<]+)<\/script>/)
assert.ok(data, 'Missing embedded demo content')
assert.equal(data[1], createHash('sha256').update(await file('panels.mjs')).digest('hex').slice(0, 12))
const embedded = JSON.parse(data[2])
for (const path of ['cli.json', 'benchmarks.txt', 'bench-code.json', 'wasm/arcade.wasm.proof.json',
                    'examples/order.ulf', 'examples/touches.ulf', 'examples/arcade.ulf']) {
  assert.equal(embedded[path], String(await file(path)), path)
}
console.log('GitHub links, theme control, panel version and embedded demo files passed.')
// Catch markup changes that haven't made it into the generated page.
const ids = html => [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1])
const generatedIds = new Set(ids(page))
for (const id of ids(String(await file('site.ulf')))) {
  if (!id.includes('{')) assert.ok(generatedIds.has(id), 'Rebuild the page with website/build.py --page. Missing #' + id)
}
const log = JSON.parse(await file('cli.json'))
const panels = Object.fromEntries(checks.map(([id]) => [id, {}]))
for (const [id, label] of [['tests', 'Tests'], ['types', 'Rules on types'], ['rules', 'Contracts'],
                           ['model', 'Model checking'], ['touches', 'Touches']]) {
  const index = checks.findIndex(([name, text]) => name === id && label === text)
  assert.notEqual(index, -1)
  assert.ok(page.includes('<article id="' + id + '"'))
  showCheck(index, key => panels[key])
  assert.deepEqual(Object.keys(panels).filter(k => !panels[k].hidden), [id])
}
assert.match(transcript(log, 'ulf model order.ulf'), /always_paid.*false after 4 steps[\s\S]*pay\(\)[\s\S]*pay\(\)[\s\S]*ship\(\)[\s\S]*refund\(\)/)
assert.match(transcript(log, 'ulf check touches.ulf'), /'preview' writes files.*allows: nothing.*preview calls save/)
assert.match(String(await file('examples/touches.ulf')), /# touches: nothing\ndef preview/)
assert.ok(String(await file('../docs/guide.md')).includes(String(await file('examples/order.ulf')).trim()))
assert.match(page, /macOS only for now/)
assert.match(page, /<img src="bill-ui.jpg"/)
assert.equal((await file('bill-ui.jpg')).readUInt16BE(0), 0xffd8)
assert.match(page, /C and C# support only numbers and true\/false/)
assert.match(page, /Not available yet\.<\/b> A built-in database\./)
assert.match(page, /id="snake-board"[\s\S]*id="toolkit"[\s\S]*id="match-board"/)
const testTab = commands.find(([label]) => label === 'test')
assert.equal(testTab[1], testCommand)
for (const [, cmd] of commands) assert.ok(transcript(log, cmd).startsWith('$ ' + cmd + '\n'))
assert.match(transcript(log, testCommand), /FAIL +test_month +m = 12[\s\S]*assert next_month\(m\) <= 12/)
assert.match(String(await file('examples/calendar_test.ulf')), /def test_month\(m: int\)/)
assert.match(String(await file('examples/month.ulf')), /# always: value >= 1 and value <= 12\nMonth = int/)
assert.match(log['ulf check month.ulf'], /proved: next_month/)
assert.equal(log['ulf run month.ulf'], '1')
assert.equal(log['ulf run app.ulf -- --name value'], '--name value')
assert.match(log['ulf check max.ulf'], /Example: a = -1, b = 0 gives result = -1/)
assert.equal(ratio(7741, 232), '33x')
assert.equal(ratio(171, 222), '0.77x')
assert.equal(String(await file('benchmarks.txt')).match(/ ms +\(middle run/g).length, 36)
assert.ok((await file('wolf.webp')).length <= 250000)
const social = await file('social.png')
assert.deepEqual([social.readUInt32BE(16), social.readUInt32BE(20)], [1200, 630])
// Code opens in a popup. Only the compiler, the whole site and proof receipts download.
const links = [...page.matchAll(/<a [^>]*href="([^"]+)"[^>]*>/g)]
assert.ok(links.filter(m => m[1].endsWith('.ulf')).length >= 12)
for (const [tag, href] of links) {
  if (href.endsWith('.ulf')) assert.ok((await file(href)).length)
  if (/ download/.test(tag)) assert.match(href, /\.(tar\.gz|zip|json)$/)
}
assert.match(page, /<dialog id="code-view"/)
const flow = page.slice(page.indexOf('id="how"'), page.indexOf('id="film"'))
for (const word of ['Python', 'JavaScript', 'C#', 'Java', 'Z3', 'Blood', 'broken rule stops the build', 'trusted, not proved']) assert.ok(flow.includes(word), word)
const player = page.match(/<iframe [^>]+>/)[0]
assert.match(player, /src="https:\/\/www\.youtube-nocookie\.com\/embed\/LVLzQBJHx-4\?rel=0"/)
assert.match(player, /loading="lazy"/)
assert.ok(!player.includes('autoplay=1'))
const film = [...page.matchAll(/<iframe [^>]+>/g)].map(m => m[0])
assert.equal(film.length, 2)
assert.match(film[1], /src="https:\/\/www\.youtube-nocookie\.com\/embed\/6Uv1qEnA-K4\?rel=0"/)
assert.match(film[1], /loading="lazy"/)
assert.ok(page.indexOf('id="black-hole"') > page.indexOf('id="about"'))
const chapters = [...page.matchAll(/data-at="([\d.]+)"/g)].map(m => Number(m[1]))
assert.deepEqual(chapters, [29.5, 59.5, 68.5, 86.5, 111.5, 123, 134, 149])
console.log('Verification and CLI tabs, recordings, ratios, wolf, social card and video passed.')

// Render both configurations in memory, without changing the generated page.
const local = 'http://127.0.0.1:4173/preview'
const [offline, configured] = JSON.parse(execFileSync('python3', ['-B', '-c',
  'import json,sys; from website.build import render_html; print(json.dumps([render_html(url).decode() for url in sys.argv[1:]]))',
  '', local], {cwd:new URL('../', root), encoding:'utf8'}))
for (const asset of ['style.css', 'app.js']) {
  const version = createHash('sha256').update(await file(asset)).digest('hex').slice(0, 12)
  for (const html of [page, offline, configured]) {
    assert.ok(html.includes('="' + asset + '?v=' + version + '"'), 'Missing or stale version for ' + asset)
  }
}
for (const html of [offline, configured]) {
  for (const tag of ['og:title','og:description','twitter:card','twitter:title','twitter:description']) {
    assert.ok(html.includes('="' + tag + '"'))
  }
}
assert.doesNotMatch(offline, /"(og:image|og:url|twitter:image)/)
assert.match(agentPrompt(), /download .*extract it and give you the folder/)
assert.ok(configured.includes('property="og:url" content="' + local + '/"'))
for (const tag of ['og:image','twitter:image']) {
  assert.ok(configured.includes('="' + tag + '" content="' + local + '/social.png"'))
}
const base = configured.match(/property="og:url" content="([^"]+)"/)[1]
assert.ok(agentPrompt(base).includes(local + '/ulf-0.1.0.tar.gz'))
console.log('Empty SITE_URL and absolute URLs under a configured subpath passed.')
