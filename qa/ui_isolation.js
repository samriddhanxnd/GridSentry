// Per-visitor simulations, end to end in a real browser. Needs the NORMAL build (`npm run build`), not the shared-state QA build.
const { chromium } = require('playwright'); const { spawn } = require('child_process'); const os = require('os'), path = require('path')
const B = 'http://127.0.0.1:4173', A = 'http://127.0.0.1:8000'
const dir = path.join(os.tmpdir(), 'uiiso-' + Date.now()); const state = path.join(dir, 's.json')
const api = spawn((process.env.PYTHON || 'python3'), ['-B', '-m', 'uvicorn', 'app.main:app', '--port', '8000'], { cwd: require('path').join(__dirname, '..', 'backend'), env: { PATH: process.env.PATH, SAMARIUM_STATE_PATH: state, NO_PROXY: '127.0.0.1' }, stdio: 'ignore' })
const web = spawn('node', ['node_modules/vite/bin/vite.js', 'preview', '--port', '4173', '--strictPort'], { cwd: require('path').join(__dirname, '..', 'frontend'), stdio: 'ignore' })
const sleep = ms => new Promise(r => setTimeout(r, ms))
let pass = 0, fail = 0
const check = (ok, what, extra = '') => { if (ok) { pass++; console.log('  ok   ' + what) } else { fail++; console.log('FAIL   ' + what + ' ' + extra) } }
const failedIn = async (page, id) => (await page.getByTestId('node-' + id).getAttribute('data-tone')) === 'down'
;(async () => {
  for (let i = 0; i < 80; i++) { try { if ((await fetch(A + '/health')).ok) break } catch {} await sleep(250) }
  const b = await chromium.launch()
  const mk = async () => { const ctx = await b.newContext({ viewport: { width: 1366, height: 800 } }); const p = await ctx.newPage(); await p.goto(B + '/#/network'); await sleep(1200); return { ctx, p } }
  const one = await mk(), two = await mk()
  const idOf = async p => p.evaluate(() => localStorage.getItem('gridsentry.session'))
  const s1 = await idOf(one.p), s2 = await idOf(two.p)
  check(/^[A-Za-z0-9_-]{8,64}$/.test(s1 || '') && /^[A-Za-z0-9_-]{8,64}$/.test(s2 || '') && s1 !== s2, 'each browser gets its own valid session id', `${s1} / ${s2}`)

  await one.p.getByTestId('node-sub_a').dispatchEvent('click'); await one.p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(1500)
  check(await failedIn(one.p, 'sub_a'), 'visitor 1: Substation A shows as failed')
  await sleep(3500)   // longer than the 2.5 s poll, so a shared simulation would have appeared on visitor 2's screen
  check(!(await failedIn(two.p, 'sub_a')), 'visitor 2 does NOT see visitor 1\'s failure (after a poll)')
  const shared = await (await fetch(`${A}/api/simulation/state?at=0&mode=none`)).json()
  check(shared.nodes.every(n => n.status !== 'FAILED'), 'the shared default simulation is untouched')
  const mine = await (await fetch(`${A}/api/simulation/state?at=0&mode=none&session=${s1}`)).json()
  check(mine.nodes.find(n => n.node_id === 'sub_a').status === 'FAILED', 'the API holds the failure under visitor 1\'s session id')

  await two.p.getByTestId('node-sub_b').dispatchEvent('click'); await two.p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(1500)
  check(await failedIn(two.p, 'sub_b') && !(await failedIn(two.p, 'sub_a')), 'visitor 2: only Substation B is failed')

  await two.p.getByRole('button', { name: 'Settings' }).click().catch(() => {}); await two.p.goto(B + '/#/simulation'); await sleep(800)
  const resetBtn = two.p.getByRole('button', { name: /Clear all failures|Reset/ }).first(); await resetBtn.click(); await sleep(1500)
  await two.p.goto(B + '/#/network'); await sleep(800)
  check(!(await failedIn(two.p, 'sub_b')), 'visitor 2 resets: their own failure clears')
  await sleep(3000)
  check(await failedIn(one.p, 'sub_a'), 'visitor 1 is unaffected by visitor 2\'s reset')

  await one.p.reload(); await sleep(1500)
  check(await idOf(one.p) === s1 && await failedIn(one.p, 'sub_a'), 'a refresh keeps the same simulation')
  await one.p.evaluate(() => localStorage.setItem('gridsentry.session', 'bad id!')); await one.p.reload(); await sleep(1500)
  const s3 = await idOf(one.p)
  check(s3 !== 'bad id!' && /^[A-Za-z0-9_-]{8,64}$/.test(s3 || '') && !(await failedIn(one.p, 'sub_a')), 'a corrupt stored id is replaced with a fresh simulation, not an error')
  await b.close(); api.kill(); web.kill()
  console.log(`\nIsolation QA: ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0)
})().catch(e => { console.error('SCRIPT ERROR', e); api.kill(); web.kill(); process.exit(2) })
