export const testCommand = 'ulf test calendar_test.ulf --seed 7 --runs 200'
export const checks = [
  ['rules', 'Contracts'], ['tests', 'Tests'], ['types', 'Rules on types'],
  ['model', 'Model checking'], ['touches', 'Touches'],
  ['guards', 'Runtime checks'], ['same', 'Safe rewrites'], ['receipt', 'Proof receipts']
]
export const commands = [
  ['debug', 'ulf debug arcade.ulf', 'Follow the score through all four languages.'],
  ['test', testCommand, 'The test finds December. Use the same seed to repeat it.'],
  ['JSON', 'ulf check max.ulf --json', 'A counterexample your agent can read.'],
  ['since', 'ulf check weak.ulf --since exact.ulf', 'The edit weakened a rule. The check fails even though the new rule holds.'],
  ['emit', 'ulf emit arcade.ulf', 'The generated Blood functions, with runtime helpers omitted.']
]

export function transcript(log, command) {
  if (!log[command]) throw Error('Missing recording for ' + command)
  return '$ ' + command + '\n' + log[command]
}

export function showCheck(index, lookup) {
  checks.forEach(([id], i) => { lookup(id).hidden = i !== index })
}

export function agentPrompt(url) {
  const start = url
    ? 'Download ' + new URL('ulf-0.1.0.tar.gz', url).href + ' and extract it into a new folder.'
    : 'First, ask me to download ulf-0.1.0.tar.gz from the ulf landing page, extract it and give you the folder if I haven’t already.'
  return ['Set up ulf on this computer and show me that it works.',
    '1. ' + start,
    '2. In the extracted ulf-0.1.0 folder, read skills/ulf/SKILL.md and docs/guide.md.',
    '3. Check the requirements (Python 3.9+ and Clang), then run ./install.sh. It installs into ~/.ulf and downloads about 185 MB.',
    '4. Run ~/.ulf/bin/ulf doctor, then ~/.ulf/bin/ulf run examples/arcade.ulf.',
    '5. Copy the folder skills/ulf to where you keep your skills.',
    '6. Write discount.ulf in Python with “requires” and “ensures” rules, run ~/.ulf/bin/ulf check discount.ulf and correct the code until the rules are proved. Do not weaken a rule to make it pass.',
    'Tell me what each command does before you run it, and show me the results.'].join('\n')
}

export function ratio(other, compiled) {
  const value = other / compiled
  return (value >= 10 ? Math.round(value) : Number(value.toFixed(2))) + 'x'
}
