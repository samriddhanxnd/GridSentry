const { chromium } = require('playwright'); const { spawn } = require('child_process'); const os = require('os'), path = require('path')
const B = 'http://127.0.0.1:4173', A = 'http://127.0.0.1:8000'
const state = path.join(os.tmpdir(), 'uiqa-' + Date.now() + '.json')
const api = spawn((process.env.PYTHON || 'python3'), ['-B', '-m', 'uvicorn', 'app.main:app', '--port', '8000'], { cwd: require('path').join(__dirname, '..', 'backend'), env: { PATH: process.env.PATH, SAMARIUM_STATE_PATH: state, NO_PROXY: '127.0.0.1' }, stdio: 'ignore' })
const web = spawn('node', ['node_modules/vite/bin/vite.js', 'preview', '--port', '4173', '--strictPort'], { cwd: require('path').join(__dirname, '..', 'frontend'), stdio: 'ignore' })
const sleep = ms => new Promise(r => setTimeout(r, ms))
let pass = 0, fail = 0; const bugs = []
const check = (ok, what, extra = '') => { if (ok) { pass++; console.log('  ok   ' + what) } else { fail++; bugs.push(what); console.log('FAIL   ' + what + ' ' + extra) } }
const until = async (fn, ms = 6000) => { const end = Date.now() + ms; while (Date.now() < end) { try { const v = await fn(); if (v) return v } catch {} await sleep(100) } return false }
const J = async (path, init) => (await fetch(A + path, init)).json()
const post = (p, b) => fetch(A + p, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(b) })
const S = (at = 0, mode = 'dispatch') => J(`/api/simulation/state?at=${at}&mode=${mode}`)
const reset = async () => { await post('/api/simulation/reset', {}) }
;(async () => {
  for (let i = 0; i < 80; i++) { try { if ((await fetch(A + '/health')).ok) break } catch {} await sleep(250) }

  const b = await chromium.launch()
  for (const [label, vw, vh] of [['phone 375x740', 375, 740], ['small phone 320x640', 320, 640], ['tablet 768x1024', 768, 1024]]) {
    console.log('\n## ' + label.toUpperCase())
    await reset(); await post('/api/simulate/failure', { node_id: 'sub_a', at: 0, mode: 'dispatch' }); await post('/api/simulate/failure', { node_id: 'sub_b', at: 0, mode: 'dispatch' })
    const ctx = await b.newContext({ viewport: { width: vw, height: vh }, hasTouch: true, isMobile: vw < 700, deviceScaleFactor: 2 }); const p = await ctx.newPage()
    const errors = []; p.on('pageerror', e => errors.push(e.message))
    const go = async pg => { await p.goto(`${B}/#/${pg}`); await sleep(700) }
    const overflow = () => p.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    for (const pg of ['overview', 'network', 'simulation', 'crews', 'history', 'settings']) {
      await go(pg); const o = await overflow(); check(o <= 0, `${pg}: no horizontal scroll`, o + 'px')
      const clipped = await p.evaluate(() => [...document.querySelectorAll('button, a, select, input')].filter(e => e.offsetParent && !e.closest('.react-flow')).filter(e => { const r = e.getBoundingClientRect(); return r.right > innerWidth + 1 || r.left < -1 }).map(e => (e.getAttribute('aria-label') || e.innerText || e.tagName).slice(0, 30)))
      check(clipped.length === 0, `${pg}: no control cut off by the screen edge`, JSON.stringify(clipped))
    }
    // navigation by tap
    for (const [name, pg] of [['Infrastructure Network', 'network'], ['Crew Dispatcher', 'crews'], ['Incident History', 'history'], ['Settings', 'settings'], ['Failure Simulation', 'simulation'], ['Overview', 'overview']]) {
      const el = p.getByRole('button', { name, exact: true }); await el.scrollIntoViewIfNeeded(); await el.tap(); await sleep(350); check(p.url().endsWith('#/' + pg), `tap nav "${name}"`)
    }
    // tap target sizes of the primary controls
    await go('network')
    const small = await p.evaluate(() => [...document.querySelectorAll('button, select, input[type=range], input[type=checkbox]')].filter(e => e.offsetParent && !e.closest('.react-flow__node') && !e.closest('.react-flow__controls')).map(e => { const r = e.getBoundingClientRect(); return { n: (e.getAttribute('aria-label') || e.innerText || e.tagName).trim().slice(0, 28), w: Math.round(r.width), h: Math.round(r.height) } }).filter(x => x.h < 32 || x.w < 32))
    console.log(`      controls smaller than 32px (${small.length}):`, JSON.stringify(small.slice(0, 12)))
    // node panel as a sheet
    await p.getByTestId('node-sub_a').tap(); await sleep(500)
    const panel = p.getByRole('complementary', { name: /Substation A details/ }); check(await panel.isVisible(), 'tap node opens details')
    const pb = await panel.boundingBox(); check(pb.x >= 0 && pb.x + pb.width <= vw + 1 && pb.y >= 0 && pb.y + pb.height <= vh + 1, `details sheet fits the screen (${Math.round(pb.width)}x${Math.round(pb.height)})`)
    const actions = await panel.getByRole('button', { name: 'Restore Node' }).boundingBox(); check(actions && actions.y + actions.height <= vh, 'Restore/Simulate buttons are reachable without scrolling the page')
    await panel.getByRole('button', { name: 'Close details' }).tap(); await sleep(300); check(await panel.count() === 0, 'sheet closes')
    // timeline control
    await p.getByRole('button', { name: 'Play simulation' }).tap(); await sleep(1500); await p.getByRole('button', { name: 'Pause simulation' }).tap(); check((await p.locator('output').first().innerText()) !== 'T+00:00', 'play/pause by tap works')
    // chat
    await p.getByRole('button', { name: 'Ask GridSentry' }).tap(); const dlg = p.getByRole('dialog', { name: 'Ask GridSentry' }); const db = await dlg.boundingBox(); check(db.x >= 0 && db.x + db.width <= vw + 1 && db.y >= 0 && db.y + db.height <= vh + 1, 'chat dialog fits the screen')
    await p.getByRole('textbox', { name: 'Your question' }).fill('How many nodes are at risk?'); await p.getByRole('button', { name: 'Send' }).tap(); check(await until(async () => await p.getByTestId('chat-answer').count() === 1), 'chat works on touch')
    await p.getByRole('button', { name: 'Close chat' }).tap()
    // overview content order and graph usable
    await go('overview'); const kp = await p.getByTestId('kpi-health').boundingBox(); check(kp && kp.width > 120, 'KPI cards readable')
    const gb = await p.locator('.react-flow').first().boundingBox(); check(gb.height >= 300, `graph area is tall enough to use (${Math.round(gb.height)}px)`)
    await p.screenshot({ path: `/tmp/shots/qa-${vw}.png`, fullPage: true })
    check(errors.length === 0, 'no JS errors', errors.join('|'))
    await ctx.close()
  }
  console.log(`\nMobile QA: ${pass} passed, ${fail} failed`)
  await b.close(); api.kill('SIGKILL'); web.kill('SIGKILL'); process.exit(fail ? 1 : 0)
})().catch(e => { console.log('SCRIPT ERROR', e.message.split('\n').slice(0, 5).join(' | ')); api.kill('SIGKILL'); web.kill('SIGKILL'); process.exit(2) })
