// Production behaviour in a real browser: the website is a static bundle on one origin, the API runs in production mode on
// another (python -m app.serve), exactly like Amplify plus API Gateway. Needs: node, playwright, and PYTHON with the backend's
// runtime requirements. Usage: node ui_production.js
const { chromium } = require('playwright'); const { spawn, execSync } = require('child_process'); const fs = require('fs'), os = require('os'), path = require('path')
const ROOT = path.join(__dirname, '..'), WEB = 'http://127.0.0.1:4400', API = 'http://127.0.0.1:8400'
const dist = fs.mkdtempSync(path.join(os.tmpdir(), 'gs-dist-')), state = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'gs-state-')), 's.json')
execSync(`npx vite build --outDir ${dist} --emptyOutDir`, { cwd: path.join(ROOT, 'frontend'), env: { ...process.env, VITE_API_BASE_URL: API, VITE_STATE_SCOPE: '' }, stdio: 'ignore' })
const procs = []
const start = (cmd, args, opts) => { const p = spawn(cmd, args, { stdio: 'ignore', ...opts }); procs.push(p); return p }
start(process.env.PYTHON || 'python3', ['-m', 'app.serve'], { cwd: path.join(ROOT, 'backend'), env: { PATH: process.env.PATH, SAMARIUM_ENV: 'production', SAMARIUM_CORS_ORIGINS: WEB, SAMARIUM_STATE_PATH: state, PORT: '8400' } })
start('python3', ['-m', 'http.server', '4400', '--bind', '127.0.0.1'], { cwd: dist })
const sleep = ms => new Promise(r => setTimeout(r, ms))
let pass = 0, fail = 0
const check = (ok, what, extra = '') => { if (ok) { pass++; console.log('  ok   ' + what) } else { fail++; console.log('FAIL   ' + what + ' ' + extra) } }
const text = p => p.evaluate(() => document.body.innerText)
;(async () => {
  for (let i = 0; i < 80; i++) { try { if ((await fetch(API + '/health')).ok) break } catch {} await sleep(250) }
  const b = await chromium.launch()
  const page = async (init) => { const ctx = await b.newContext({ viewport: { width: 1280, height: 800 } }); const p = await ctx.newPage(); if (init) await init(p); return p }

  console.log('\n## DEEP LINKS AND REFRESH')
  const markers = { overview: 'City health score', network: 'Infrastructure dependency graph', simulation: 'Load', crews: 'Scoring formula', history: 'Incident history', settings: 'Operator name' }
  const p = await page()
  for (const [route, marker] of Object.entries(markers)) {
    await p.goto(`${WEB}/#/${route}`); await sleep(1200); await p.reload(); await sleep(1500)
    check((await text(p)).includes(marker) && p.url().endsWith('#/' + route), `refreshing #/${route} stays on the page`)
  }
  await p.goto(`${WEB}/#/does-not-exist`); await sleep(1200)
  check((await text(p)).includes('City health score'), 'an unknown address falls back to the overview')
  check((await p.title()).includes('GridSentry'), 'the tab has a title')

  console.log('\n## API IN PRODUCTION MODE')
  // Read with a plain HTTP client: a browser only exposes a few response headers to a page on another origin.
  const headers = Object.fromEntries((await fetch(API + '/health', { headers: { origin: WEB } })).headers.entries())
  check(headers['x-content-type-options'] === 'nosniff' && headers['cache-control'] === 'no-store' && !!headers['strict-transport-security'] && headers['x-frame-options'] === 'DENY', 'API sends security headers')
  check(!headers['server'], 'API does not announce its server software')
  check((await fetch(API + '/docs')).status === 404 && (await fetch(API + '/openapi.json')).status === 404, 'API docs are not public')
  const denied = await fetch(API + '/health', { headers: { origin: 'https://evil.example' } })
  check(!denied.headers.get('access-control-allow-origin'), 'another origin gets no CORS permission')

  console.log('\n## A REDEPLOY WHILE A TAB IS OPEN')
  const stale = await page(async q => { await q.route(/\/assets\/Crews-.*\.js/, r => r.fulfill({ status: 404, body: 'gone' })) })
  await stale.goto(`${WEB}/#/overview`); await sleep(1500)
  await stale.getByRole('button', { name: 'Crew Dispatcher' }).click(); await sleep(1200)
  check((await text(stale)).includes('A new version is available') && await stale.getByRole('button', { name: 'Reload' }).isVisible(), 'a missing page file shows "new version available" with a Reload button')
  check(await stale.getByRole('button', { name: 'Overview', exact: true }).isVisible(), 'navigation stays usable around the message')
  await stale.getByRole('button', { name: 'Incident History' }).click(); await sleep(1200)
  check((await text(stale)).includes('Incident history') && !(await text(stale)).includes('new version is available'), 'moving to another page recovers')

  console.log('\n## FIRST LOAD FAILURES (deployed visitor)')
  const down = await page(async q => { await q.route(`${API}/**`, r => r.abort('connectionrefused')) })
  await down.goto(`${WEB}/#/overview`); await sleep(2500)
  const t = await text(down)
  check(t.includes('Could not load the simulation') && t.includes('Cannot reach'), 'backend down: clear error')
  check(!/uvicorn|cd backend/i.test(t), 'backend down: no developer instructions shown to visitors')
  check(await down.getByRole('button', { name: 'Try again' }).isVisible(), 'backend down: Try again button')
  const html = await page(async q => { await q.route(`${API}/**`, r => r.fulfill({ status: 200, contentType: 'text/html', body: '<html>spa</html>' })) })
  await html.goto(`${WEB}/#/overview`); await sleep(2500)
  check((await text(html)).includes('VITE_API_BASE_URL'), 'wrong API address: message names the setting to check')
  const slow = await page(async q => { await q.route(`${API}/**`, async r => { await sleep(2500); r.continue() }) })
  await slow.goto(`${WEB}/#/overview`); await sleep(700)
  check((await text(slow)).includes('Loading simulation'), 'slow API: loading indicator is shown')
  await slow.waitForFunction(() => document.body.innerText.includes('City health score'), null, { timeout: 15000 }).then(() => check(true, 'slow API: page appears when data arrives'), () => check(false, 'slow API: page appears when data arrives'))

  console.log('\n## NOTHING SECRET IN THE PUBLISHED FILES')
  const files = fs.readdirSync(path.join(dist, 'assets')).filter(f => /\.(js|css)$/.test(f)).map(f => fs.readFileSync(path.join(dist, 'assets', f), 'utf8')).join('\n') + fs.readFileSync(path.join(dist, 'index.html'), 'utf8')
  check(!/AKIA[0-9A-Z]{16}|aws_secret|AWS_SECRET|BEGIN (RSA|PRIVATE)|BEDROCK_MODEL|SAMARIUM_/.test(files), 'no AWS keys, private keys or backend settings in the bundle')
  check(files.includes(API) && !/localhost:5173|localhost:8000/.test(files), 'the bundle calls the configured API and no hardcoded localhost')
  check(!fs.readdirSync(path.join(dist, 'assets')).some(f => f.endsWith('.map')), 'no source maps are published')

  await b.close(); procs.forEach(p => p.kill())
  console.log(`\nProduction QA: ${pass} passed, ${fail} failed`); process.exit(fail ? 1 : 0)
})().catch(e => { console.error('SCRIPT ERROR', e); procs.forEach(p => p.kill()); process.exit(2) })
