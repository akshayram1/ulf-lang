const $ = id => document.getElementById(id)

function setTheme(light) {
  document.documentElement.dataset.theme = light ? 'light' : 'dark'
  $('theme').setAttribute('aria-pressed', String(light))
  $('theme').title = light ? 'Switch to dark mode' : 'Switch to light mode'
  document.querySelector('meta[name="theme-color"]').content = light ? '#ffffff' : '#000000'
}
setTheme(document.documentElement.dataset.theme === 'light')
$('theme').onclick = () => {
  setTheme(document.documentElement.dataset.theme !== 'light')
  try { localStorage.setItem('ulf-theme', document.documentElement.dataset.theme) } catch {}
}

const embedded = JSON.parse($('demo-data').textContent)
const {checks, commands:cliTabs, testCommand, transcript, showCheck, agentPrompt, ratio} =
  await import('./panels.mjs' + $('demo-data').dataset.panels)

const sourceDialog = $('site-source')
$('source').onclick = $('view-code').onclick = async () => {
  sourceDialog.showModal()
  if (!$('site-code').textContent) {
    try {
      code('site-code', await read('site.ulf'))
    } catch {
      $('site-code').textContent = 'Could not load site.ulf. Try again.'
    }
  }
}
sourceDialog.querySelector('.close').onclick = () => sourceDialog.close()
copyButton($('copy-site'), $('site-code'))

// Links to .ulf files open here. Without JavaScript, or in a new tab, they open the file.
const codeDialog = $('code-view')
let codePath
document.addEventListener('click', async event => {
  const link = event.target.closest('a[href$=".ulf"]')
  if (!link || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  const path = codePath = link.getAttribute('href')
  $('code-name').textContent = path.split('/').pop()
  $('code-text').textContent = 'Loading…'
  $('copy-code').disabled = true
  $('copy-code').textContent = 'copy code'
  codeDialog.showModal()
  codeDialog.scrollTop = 0
  try {
    const text = await read(path)
    if (path !== codePath) return
    code('code-text', text.trimEnd())
    $('copy-code').disabled = false
  } catch {
    if (path === codePath) $('code-text').textContent = 'Could not load this file. Close this and try again.'
  }
})
codeDialog.querySelector('.close').onclick = () => codeDialog.close()
codeDialog.onclick = event => {
  // The dialog has padding, so check that the click was outside its box.
  const box = codeDialog.getBoundingClientRect()
  if (event.target === codeDialog && (event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom)) codeDialog.close()
}
copyButton($('copy-code'), $('code-text'))
window.releaseCode?.()

// Copy a <pre>. If the browser refuses, select the text so that Ctrl+C works.
function copyButton(button, pre) {
  let reset
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(pre.textContent + '\n')
      button.textContent = 'copied!'
    } catch {
      getSelection().selectAllChildren(pre)
      button.textContent = 'selected'
    }
    clearTimeout(reset)
    reset = setTimeout(() => { button.textContent = 'copy code' }, 1800)
  }
}

async function read(path) {
  // A standalone "ulf run site.ulf" can still load the files individually.
  if (Object.hasOwn(embedded, path)) return embedded[path]
  const response = await fetch(path)
  if (!response.ok) throw Error(`Cannot load ${path}`)
  return response.text()
}

function tabs(id, labels, select) {
  const buttons = labels.map((label, index) => {
    const button = document.createElement('button')
    button.textContent = label
    button.onclick = () => {
      buttons.forEach(other => other.setAttribute('aria-pressed', other === button))
      select(index)
    }
    button.onkeydown = event => {
      const target = {ArrowRight: (index + 1) % labels.length, ArrowLeft: (index + labels.length - 1) % labels.length,
        Home: 0, End: labels.length - 1}[event.key]
      if (target === undefined) return
      event.preventDefault()
      buttons[target].focus()
      buttons[target].click()
    }
    $(id).append(button)
    return button
  })
  buttons[0].onclick()
}

// Keep flags intact without inserting invisible characters into copied commands.
function commandText(node, text) {
  node.replaceChildren()
  for (const part of text.split(/(--[\w-]*)/g)) {
    if (part.startsWith('--')) {
      const flag = document.createElement('span')
      flag.className = 'command'
      flag.textContent = part
      node.append(flag)
    } else node.append(part)
  }
}

// Render only the original text inside the highlighting spans.
function code(target, text) {
  const node = typeof target === 'string' ? $(target) : target
  node.replaceChildren()
  const tokens = /(^use \w+$)|(^\s*(?:# |\/\/ ).*$)|("[^"\n]*"|\b\d+\b)|(\b(?:assert|int|long|bool|boolean|return|if|else|while|for|in|def|function|static|const|true|false|class|try|except|import|from|with|as|float|void|and|or|using)\b)/gm
  let start = 0
  for (const match of text.matchAll(tokens)) {
    const token = document.createElement('span')
    token.className = match[1] ? 'lang' : match[2] ? 'comment' : match[3] ? 'lit' : 'kw'
    if (match[0].includes('--')) commandText(token, match[0])
    else token.textContent = match[0]
    node.append(text.slice(start, match.index), token)
    start = match.index + match[0].length
  }
  node.append(text.slice(start))
}

let context
$('sound').onclick = () => {
  context ??= new AudioContext()
  context.resume()
  $('sound').setAttribute('aria-pressed', $('sound').getAttribute('aria-pressed') !== 'true')
}
document.addEventListener('click', event => {
  if (!event.target.closest('button,a,summary,input,canvas') || $('sound').getAttribute('aria-pressed') !== 'true') return
  const buffer = context.createBuffer(1, 700, context.sampleRate)
  const samples = buffer.getChannelData(0)
  for (let i = 0; i < samples.length; i++) samples[i] = (Math.random() - .5) * .25 * Math.exp(-i / 100)
  const source = context.createBufferSource()
  source.buffer = buffer
  source.connect(context.destination)
  source.start()
})

const setup = [
  './install.sh\nexport PATH="$HOME/.ulf/bin:$PATH"\nulf run examples/arcade.ulf',
  agentPrompt(document.querySelector('meta[property="og:url"]')?.content)
]
const copy = $('copy')
const copyLabel = copy.querySelector('span span')
let timer
// One click copies the setup prompt for a coding agent.
const aiToast = $('ai-toast')
let aiTimer
$('ai-copy').onclick = async () => {
  let copied = true
  try {
    await navigator.clipboard.writeText(setup[1])
  } catch {
    // Older browsers and pages without clipboard permission.
    const box = document.createElement('textarea')
    box.style.cssText = 'position:fixed;top:0;opacity:0'
    try {
      box.value = setup[1]
      document.body.append(box)
      box.select()
      copied = document.execCommand('copy')
    } catch {
      copied = false
    } finally {
      box.remove()
      $('ai-copy').focus({preventScroll: true})
    }
  }
  aiToast.textContent = copied ? 'Setup prompt copied' : 'Copy failed'
  clearTimeout(aiTimer)
  aiTimer = setTimeout(() => aiToast.textContent = '', 2000)
}
tabs('setup', ['Terminal', 'Agent'], i => {
  const instruction = copy.querySelector('code')
  const [first, last] = setup[i].split('skills/ulf/SKILL.md')
  instruction.textContent = first
  if (last) {
    const path = document.createElement('span')
    path.textContent = 'skills/ulf/SKILL.md'
    instruction.append(path, last)
  }
  copyLabel.textContent = 'copy'
})
copy.onclick = async () => {
  const node = copy.querySelector('code')
  try {
    await navigator.clipboard.writeText(node.textContent)
    copyLabel.textContent = 'copied!'
    copy.classList.add('copied')
  } catch {
    getSelection().selectAllChildren(node)
    copyLabel.textContent = 'selected'
  }
  clearTimeout(timer)
  timer = setTimeout(() => {
    copyLabel.textContent = 'copy'
    copy.classList.remove('copied')
  }, 1900)
}

async function benchmarks() {
  const raw = await read('benchmarks.txt')
  const results = raw.trim().split(/\n\s*\n/).map(block =>
    Object.fromEntries([...block.matchAll(/^  (.+?) +(\d+) ms/gm)].map(m => [m[1], Number(m[2])])))
  const names = ['Fibonacci', 'Prime sieve', 'Mandelbrot']
  const workloads = ['fib(39)', 'primes up to 30,000,000', '900 × 900 · 200 iterations']
  const answers = [...raw.matchAll(/\(answer (\d+),/g)].map(m => m[1])
  const sources = JSON.parse(await read('bench-code.json'))
  const pairs = [
    ['.ulf Python', 'Python', 'ulf (Python)', 'CPython 3.14', 'py', 'py'],
    ['.ulf C#', 'C# (.NET)', 'ulf (C#)', 'C# · .NET 11', 'cs', 'cs'],
    ['.ulf JS', 'Node JS', 'ulf (JavaScript)', 'JS · Node.js 26', 'js', 'ts'],
    ['.ulf C', 'C (clang -O3)', 'ulf (C)', 'C · Clang -O3', 'c', 'c']
  ]
  const notes = {
    'Python': 'CPython 3.14.3',
    'C# (.NET)': '.NET 11 · Release · JIT',
    'Node JS': 'Node.js 26 strips the type annotations from this .ts file.',
    'C (clang -O3)': 'clang -O3'
  }
  const opened = new Set()
  const showAll = $('toggle-sources')
  function syncToggle() {
    showAll.textContent = opened.size === pairs.length * 2 ? 'hide all code' : 'show all code'
  }
  function sourceRow(key, title, time, scale, filename, note) {
    const row = document.createElement('details')
    const src = sources[filename]
    row.className = 'bench-row'
    row.open = opened.has(key)
    row.ontoggle = () => {
      if (!row.isConnected) return
      if (row.open) opened.add(key)
      else opened.delete(key)
      syncToggle()
    }
    const summary = document.createElement('summary')
    summary.className = 'bar-row'
    summary.innerHTML = `<span>${title}</span><div class="bar"><i style="width:${100*time/scale}%"></i></div><span>${time} ms</span>`
    const panel = document.createElement('div')
    panel.className = 'bench-source'
    const heading = document.createElement('div')
    heading.className = 'between'
    const name = document.createElement('b')
    name.textContent = filename
    const button = document.createElement('button')
    button.textContent = 'copy code'
    const pre = document.createElement('pre')
    code(pre, src.trimEnd())
    let reset
    button.onclick = async () => {
      try {
        await navigator.clipboard.writeText(src)
        button.textContent = 'copied!'
      } catch {
        getSelection().selectAllChildren(pre)
        button.textContent = 'selected'
      }
      clearTimeout(reset)
      reset = setTimeout(() => { button.textContent = 'copy code' }, 1800)
    }
    heading.append(name, button)
    const caption = document.createElement('p')
    caption.textContent = note
    panel.append(heading, pre, caption)
    row.append(summary, panel)
    return row
  }
  showAll.onclick = () => {
    const rows = [...$('chart').querySelectorAll('details')]
    const expand = rows.some(row => !row.open)
    for (const row of rows) row.open = expand
  }
  tabs('workload', names, i => {
    const times = results[i]
    const prefix = ['fib', 'sieve', 'mandel'][i]
    $('work').textContent = workloads[i] + ' → ' + answers[i]
    $('comparison').innerHTML = `<mark>${ratio(times.Python, times['.ulf Python'])} on ${names[i]}</mark> for ulf (Python) compared with CPython.`
    $('chart').replaceChildren()
    for (const [compiled, runtime, label, baseline, lang, ext] of pairs) {
      const pair = document.createElement('div')
      pair.className = 'pair'
      const longest = Math.max(times[compiled], times[runtime])
      const file = `${prefix}_${lang}.ulf`
      const rows = document.createElement('div')
      rows.append(sourceRow(compiled, label, times[compiled], longest, file, 'ulf run ' + file),
                  sourceRow(runtime, baseline, times[runtime], longest, `${prefix}_src.${ext}`, notes[runtime]))
      const comparison = document.createElement('b')
      comparison.textContent = ratio(times[runtime], times[compiled])
      const task = document.createElement('small')
      task.textContent = times[runtime] > times[compiled] ? 'faster' : 'slower'
      comparison.append(task)
      pair.append(rows, comparison)
      $('chart').append(pair)
    }
    syncToggle()
  })
  const table = document.createElement('table')
  table.innerHTML = '<thead><tr><th>time (ms)</th><th>fib</th><th>sieve</th><th>mandel</th></tr></thead>'
  const body = table.createTBody()
  for (const label of Object.keys(results[0])) {
    const row = body.insertRow()
    if (label.startsWith('.ulf')) row.className = 'ulf'
    const title = document.createElement('th')
    title.textContent = label
    row.append(title)
    results.forEach(r => row.insertCell().textContent = r[label])
  }
  $('table').append(table)
  const dialog = $('results')
  $('all-results').onclick = () => dialog.showModal()
  dialog.querySelector('button').onclick = () => dialog.close()
}

async function arcade() {
  const src = await read('examples/arcade.ulf')
  const parts = src.trim().split(/\r?\n(?=use )/).map(block => block.trim())
  let gems = 3
  let language = 0
  function renderCode() {
    const selected = [src, parts[3], parts[2], parts[0], parts[1]][language]
    code('mixed-code', selected.replace('play(3, true)', `play(${gems}, ${$('bonus').checked})`))
  }
  tabs('languages', ['Full file', 'JavaScript', 'Python', 'C', 'C#'], i => {
    language = i
    renderCode()
    $('mixed-code').scrollTop = 0
  })
  code('guard-code', parts[0])
  const app = await import('./wasm/arcade.js')
  function update(change) {
    gems = Math.min(99, Math.max(0, gems + change))
    const bonus = $('bonus').checked
    $('score').textContent = app.play(gems, bonus).toString().padStart(4, '0')
    $('gems').textContent = gems
    $('call').textContent = `play(${gems}, ${bonus}) → collect → points${bonus ? ' → DoubleScore' : ''}`
    $('minus').disabled = gems === 0
    $('gem').disabled = $('plus').disabled = gems === 99
    renderCode()
  }
  $('plus').onclick = $('gem').onclick = () => update(1)
  $('minus').onclick = () => update(-1)
  $('bonus').onchange = () => update(0)
  update(0)

  $('count').oninput = () => {
    const n = Number($('count').value)
    $('num').textContent = n
    try {
      $('guard-result').textContent = `points(${n}) → ${app.points(n)} points`
    } catch (err) {
      if (err.code !== 'ULF_REFUSED') throw err
      $('guard-result').textContent = `points(${n}) → ULF_REFUSED · gems must be between 0 and 99`
    }
  }
  $('count').oninput()
}

async function examples() {
  const files = ['max', 'max_fixed', 'exact', 'translate', 'translate_bug', 'loop', 'data', 'json']
  const src = await Promise.all(files.map(name => read('examples/' + name + '.ulf')))
  tabs('proof', ['bug', 'fix', 'stronger rule'], i => {
    code('proof-code', src[i].trim())
    $('verdict').innerHTML = `<strong>test</strong><span>biggest(5, 3) → 5</span>
        <strong>${i ? 'proved' : 'broken'}</strong><span>${['biggest(−1, 0) → −1 · expected at least 0', 'the result is at least as large as both inputs', 'the result is the larger of the two inputs'][i]}</span>`
    $('proof-note').textContent = [
      'ulf check max.ulf found an input where the rule fails.',
      'This rule still allows biggest(0, 0) to return 1. The verifier flags that gap.',
      'Requiring the result to equal one of the inputs closes the gap.'
    ][i]
  })
  tabs('translation', ['matching', 'off by one'], i => {
    code('translation-code', src[3 + i].trim())
    $('same-result').textContent = i ? 'DIFFERENT · n = 0 → C returns 0, Python returns 1' : 'SAME · both functions agree for every integer from 0 to 1,000,000'
  })
  files.slice(5).forEach((key, i) => code(key + '-code', src[5 + i].trim()))
}

async function receipts() {
  const receipt = JSON.parse(await read('wasm/arcade.wasm.proof.json'))
  const files = {
    'examples/arcade.ulf': receipt.source.sha256,
    'wasm/arcade.wasm': receipt.app.sha256,
    ...Object.fromEntries(Object.entries(receipt.library.files).map(([name, hash]) => ['wasm/' + name, hash]))
  }
  const rows = Object.entries(files).map(([path, hash]) => {
    const row = document.createElement('div')
    const name = document.createElement('span')
    name.textContent = path.split('/')[1]
    const value = document.createElement('code')
    value.textContent = hash
    row.append(name, value)
    $('hashes').append(row)
    return {path, hash, value}
  })
  $('verified').textContent = `${receipt.summary.proved} proved · ${receipt.summary.open} open · ${receipt.summary.broken} broken`
  $('verify').onclick = async () => {
    const output = $('verified')
    output.textContent = 'Checking…'
    try {
      if (!crypto.subtle) throw Error('Open over HTTPS or localhost to check file hashes.')
      let matched = 0
      for (const {path, hash, value} of rows) {
        const response = await fetch(path, {cache:'no-store'})
        if (!response.ok) throw Error(`Could not load ${path}`)
        const bytes = await crypto.subtle.digest('SHA-256', await response.arrayBuffer())
        const actual = [...new Uint8Array(bytes)].map(b => b.toString(16).padStart(2, '0')).join('')
        value.textContent = (actual === hash ? 'match · ' : 'mismatch · ') + hash
        if (actual === hash) matched++
      }
      output.textContent = `${matched} of ${rows.length} files match the receipt.`
    } catch (error) { output.textContent = error.message }
  }
}

function libraries() {
  const samples = [
    'import arcade\nprint(arcade.play(3, True))',
    'const arcade = require("./arcade.node")\nconsole.log(arcade.play(3, true))',
    'using System;\nConsole.WriteLine(ArcadeLib.play(3, true));',
    '#include "arcade.h"\n#include <stdio.h>\nint main(void) {\n    int64_t score;\n    if (!arcade_play(3, true, &score)) return 1;\n    printf("%lld\\n", (long long)score);\n    return 0;\n}',
    'import { play } from "./arcade.js"\nconsole.log(play(3, true))'
  ]
  tabs('targets', ['Python', 'Node', 'C#', 'C', 'Browser'], i => {
    commandText($('lib-note'), 'ulf build arcade.ulf --lib' + (i === 4 ? ' --target browser' : ''))
    code('lib-code', samples[i])
    $('lib-output').textContent = [
      'From arcade_lib · prints 150',
      'From arcade_lib · returns 150n',
      'Include ArcadeLib.cs and place the native library next to the app · prints 150',
      'Include arcade.h and link with libarcade · prints 150',
      'Serve arcade.js and arcade.wasm together over HTTP · returns 150n'
    ][i]
  })
}

async function commands() {
  const log = JSON.parse(await read('cli.json'))
  const example = log['ulf check max.ulf'].match(/Example: .*/)[0]
  // Keep the failing inputs and the returned value together on narrow screens.
  const [inputs, result] = example.split(/ (?=gives )/)
  const output = document.createElement('span')
  output.textContent = result
  $('hero-result').replaceChildren(inputs, ' ', output)
  const loadCode = async (id, name, end) => {
    const src = await read('examples/' + name + '.ulf')
    code(id + '-code', src.split('\n').slice(0, end).join('\n').trimEnd())
  }
  await Promise.all([loadCode('hero', 'max', 5), loadCode('tests', 'calendar_test'),
    loadCode('types', 'month'), loadCode('args', 'app'),
    loadCode('model', 'order'), loadCode('touches', 'touches')])
  $('model-result').textContent = transcript(log, 'ulf model order.ulf')
  $('touches-result').textContent = transcript(log, 'ulf check touches.ulf')
  commandText($('tests-result'), transcript(log, testCommand))
  $('types-result').textContent = ['ulf check month.ulf', 'ulf run month.ulf']
    .map(cmd => transcript(log, cmd)).join('\n\n')
  commandText($('args-result'), transcript(log, 'ulf run app.ulf -- --name value'))
  tabs('commands', cliTabs.map(([label]) => label), i => {
    const [, cmd, description] = cliTabs[i]
    $('description').textContent = description
    commandText($('transcript'), transcript(log, cmd))
    $('transcript').scrollTop = 0
  })
}

async function mandelbrot() {
  const canvas = $('mandel')
  const ctx = canvas.getContext('2d')
  const {width, height} = canvas
  const frame = ctx.createImageData(width, height)
  const [module, src] = await Promise.all([import('./wasm/fractal.js'), read('examples/fractal.ulf')])
  code('fractal-code', src.trim())
  let x, y, zoom, version = 0
  function draw() {
    const current = ++version
    const scale = 4.6 / width / zoom
    $('zoom').textContent = zoom + '×'
    let row = 0
    function paint() {
      if (version !== current) return
      const end = Math.min(row + 24, height)
      for (; row < end; row++) {
        for (let col = 0; col < width; col++) {
          const n = Number(module.escape(x + (col - width / 2) * scale, y + (row - height / 2) * scale))
          const index = (row * width + col) * 4
          const t = n === 96 ? 0 : (n % 18) / 17
          frame.data[index] = 5 + 230 * t ** 3
          frame.data[index + 1] = 5 + 237 * t ** 1.45
          frame.data[index + 2] = 5 + 250 * Math.min(1, 1.95 * t)
          frame.data[index + 3] = 255
        }
      }
      ctx.putImageData(frame, 0, 0)
      if (row < height) requestAnimationFrame(paint)
    }
    paint()
  }
  $('reset').onclick = () => { x = -.57; y = 0; zoom = 1; draw() }
  canvas.onclick = event => {
    if (!zoom) return
    x += (event.offsetX / canvas.clientWidth - .5) * 4.6 / zoom
    y += (event.offsetY / canvas.clientHeight - .5) * 4.6 / zoom * height / width
    zoom = Math.min(65536, zoom * 2)
    draw()
  }
  canvas.onkeydown = event => {
    if (!zoom) return
    switch (event.key) {
      case 'ArrowUp': y -= .28 / zoom; break
      case 'ArrowDown': y += .28 / zoom; break
      case 'ArrowLeft': x -= .28 / zoom; break
      case 'ArrowRight': x += .28 / zoom; break
      case '-': zoom = Math.max(1, zoom / 2); break
      case 'Enter': case ' ': case '+': case '=': zoom = Math.min(65536, zoom * 2); break
      default: return
    }
    event.preventDefault()
    draw()
  }
  $('reset').onclick()
}

async function checkout() {
  const [bill, src] = await Promise.all([import('./wasm/checkout.js'), read('examples/checkout.ulf')])
  const money = paise => '₹' + (Number(paise) / 100).toFixed(2)
  function update() {
    const qty = Number($('quantity').value)
    const coupon = Number($('coupon').value) * 100
    const subtotal = bill.add_item(0, 50000, qty)
    const amount = bill.after_coupon(subtotal, coupon)
    const tax = bill.tax_on(amount, 18)
    const shipping = bill.delivery_for(amount)
    $('qty').textContent = qty
    $('coupon-value').textContent = money(coupon)
    $('subtotal').textContent = money(subtotal)
    $('discounted').textContent = money(amount)
    $('tax').textContent = money(tax)
    $('shipping').textContent = money(shipping)
    $('pay').textContent = money(bill.to_pay(amount, tax, shipping))
  }
  $('quantity').oninput = $('coupon').oninput = update
  update()
  code('coupon-code', src.split('\n\n').find(block => block.includes('def after_coupon')))
}

async function snake() {
  const {start, step} = await import('./wasm/snake.js')
  const board = $('snake-board')
  const toggle = $('snake-toggle')
  const ctx = board.getContext('2d')
  const cols = 28, rows = 14, size = board.width / cols
  const turns = []
  let game = start(), timer, touch
  const initialLength = game.body.length

  function draw() {
    ctx.fillStyle = '#050b17'
    ctx.fillRect(0, 0, board.width, board.height)
    ctx.fillStyle = '#1c3356'
    for (let y = size / 2; y < board.height; y += size)
      for (let x = size / 2; x < board.width; x += size) ctx.fillRect(x - 2, y - 2, 4, 4)

    function at(cell, paint) {
      ctx.save()
      ctx.translate(Number(cell) % cols * size, Math.floor(Number(cell) / cols) * size)
      paint()
      ctx.restore()
    }
    if (game.food >= 0) at(game.food, () => {
      ctx.shadowColor = '#438dff'
      ctx.shadowBlur = 18
      ctx.fillStyle = '#fff'
      for (const [i, width] of [1, 3, 5, 7, 5, 3, 1].entries())
        ctx.fillRect(16 - width * 2, 2 + i * 4, width * 4, 4)
    })
    game.body.forEach((cell, i) => at(cell, () => {
      ctx.fillStyle = i ? 'hsl(217 100% ' + Math.max(32, 63 - i * 3) + '%)' : '#88cbff'
      ctx.fillRect(1, 1, 30, 30)
      if (i) return
      ctx.translate(16, 16)
      ctx.rotate(['right', 'down', 'left', 'up'].indexOf(game.direction) * Math.PI / 2)
      ctx.fillStyle = '#010e20'
      ctx.fillRect(3, -11, 6, 6)
      ctx.fillRect(3, 5, 6, 6)
    }))
    $('snake-score').textContent = game.body.length - initialLength
  }

  function pause() {
    if (!timer) return
    clearInterval(timer)
    timer = null
    const ended = game.status !== 'playing'
    if (ended) turns.length = 0
    toggle.textContent = ended ? 'Play again' : 'Resume'
    $('snake-status').textContent = ended ? (game.status === 'won' ? 'You win!' : 'Game over') : 'Paused'
  }
  function play() {
    if (game.status !== 'playing') game = start()
    board.focus({preventScroll:true})
    toggle.textContent = 'Pause'
    $('snake-status').textContent = ''
    draw()
    timer = setInterval(() => {
      game = step(game, turns.shift() || game.direction, Math.floor(Math.random() * cols * rows))
      draw()
      if (game.status !== 'playing') pause()
    }, 210)
  }
  function steer(direction) {
    if (!timer) play()
    if (turns.length < 2 && direction !== (turns.at(-1) || game.direction)) turns.push(direction)
  }
  toggle.disabled = false
  toggle.onclick = () => timer ? pause() : play()
  board.onkeydown = event => {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const direction = {ArrowUp:'up', ArrowDown:'down', ArrowLeft:'left', ArrowRight:'right'}[event.key]
    if (!direction && event.key !== ' ') return
    event.preventDefault()
    if (event.repeat) return
    if (direction) steer(direction)
    else toggle.click()
  }
  board.onpointerdown = event => {
    board.setPointerCapture(event.pointerId)
    touch = event
  }
  board.onpointerup = event => {
    if (touch?.pointerId !== event.pointerId) return
    const x = event.clientX - touch.clientX, y = event.clientY - touch.clientY
    touch = null
    if (Math.max(Math.abs(x), Math.abs(y)) < 12) toggle.click()
    else steer(Math.abs(x) > Math.abs(y) ? (x > 0 ? 'right' : 'left') : (y > 0 ? 'down' : 'up'))
  }
  window.addEventListener('blur', pause)
  new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) pause()
  }).observe(board)
  draw()
}

async function ticTacToe() {
  const {can_play, won, full, best_move} = await import('./wasm/game.js')
  const reset = $('match-reset')
  const scores = [0, 0, 0]
  let board, over
  const squares = Array.from({length:9}, (_, at) => {
    const square = document.createElement('button')
    square.onclick = () => {
      if (over || !can_play(board, at)) return
      board[at] = 1
      if (!won(board, 1) && !full(board)) board[Number(best_move(board))] = 2
      const winner = won(board, 1) ? 1 : won(board, 2) ? 2 : 0
      over = !!winner || full(board)
      if (over) scores[winner]++
      show(over ? ['Draw', 'You win!', 'Computer wins'][winner] : 'Your turn')
      if (over) reset.focus({preventScroll:true})
    }
    $('match-board').append(square)
    return square
  })
  function show(message) {
    $('match-status').textContent = message
    $('match-score').textContent = `You ${scores[1]} · Computer ${scores[2]} · Draws ${scores[0]}`
    squares.forEach((square, at) => {
      const mark = ['', 'X', 'O'][board[at]]
      square.dataset.mark = mark
      square.setAttribute('aria-label', `Row ${Math.floor(at / 3) + 1}, column ${at % 3 + 1}: ${mark || 'empty'}`)
      square.setAttribute('aria-disabled', over || !can_play(board, at))
    })
  }
  function start() {
    board = Array(9).fill(0)
    over = false
    show('Your turn')
  }
  reset.disabled = false
  reset.onclick = () => {
    start()
    squares[0].focus({preventScroll:true})
  }
  start()
}

async function nativeWindow() {
  const src = await read('examples/bill_ui.ulf')
  const row = src.slice(src.indexOf('    with v.row():'), src.indexOf('    v.text("Coupon"'))
  code('native-code', row.replace(/^    /gm, '').trimEnd())
}

function openTopic() {
  if (location.hash === '#limits') $('limits').open = true
  const index = checks.findIndex(([id]) => id === location.hash.slice(1))
  if (index >= 0) {
    $('checks').children[index].onclick()
    $('verification').scrollIntoView({behavior:'instant'})
  }
}
window.addEventListener('hashchange', openTopic)

// The video lives on YouTube. A jump reloads the player at that second.
function chapters(player, list) {
  if (!player || !list) return
  const base = player.src.split('?')[0]
  list.addEventListener('click', event => {
    const button = event.target.closest('button[data-at]')
    if (!button) return
    list.querySelector('[aria-current]')?.removeAttribute('aria-current')
    button.setAttribute('aria-current', 'time')
    player.src = `${base}?rel=0&autoplay=1&start=${Math.floor(button.dataset.at)}`
  })
}
chapters(document.querySelector('#film iframe'), $('moments'))
tabs('checks', checks.map(([, label]) => label), index => showCheck(index, $))
libraries()
const demos = [[commands, 'description'], [arcade, 'call', 'guard-result'], [benchmarks, 'chart'], [examples, 'verdict', 'same-result'],
                           [snake, 'snake-status'], [receipts, 'verified'], [mandelbrot, 'zoom'], [nativeWindow, 'native-code'],
                           [ticTacToe, 'match-status'], [checkout, 'coupon-code']]
await Promise.all(demos.map(async ([task, ...outputs]) => {
  try {
    await task()
  } catch (error) {
    for (const id of outputs) $(id).textContent = 'Could not load this demo. Reload to retry.'
    console.error(error)
  }
}))
// Earlier sections grow as the benchmark rows and source previews arrive.
openTopic()
