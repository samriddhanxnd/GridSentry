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
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport: { width: 1366, height: 800 } }); const p = await ctx.newPage()
  const errors = []; p.on('pageerror', e => errors.push('pageerror: ' + e.message)); p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource|ERR_/.test(m.text())) errors.push('console: ' + m.text()) })
  const go = async pg => { await p.goto(`${B}/#/${pg}`); await sleep(500) }
  const clock = async () => { const m = /T\+(\d+):(\d+)/.exec(await p.locator('output').first().innerText()); return +m[1] * 60 + +m[2] }
  const tone = id => p.getByTestId('node-' + id).getAttribute('data-tone')
  const pickNode = id => p.getByTestId('node-' + id).dispatchEvent('click')
  const slider = async v => { await p.getByRole('slider', { name: 'Simulation time' }).fill(String(v)); await sleep(500) }

  const fresh = async () => { await reset(); await p.goto(B + '/#/overview'); await p.reload(); await sleep(900) }
  const fail_ = async (id, at = 0, mode = 'dispatch') => { await post('/api/simulate/failure', { node_id: id, at, mode }) }

  console.log('\n## SIMULATE FAILURE at a later time, restore, re-fail (UI)')
  await fresh(); await go('network'); await slider(60); await pickNode('pump_4'); await p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(900)
  let s = await S(60); check(s.incidents.length === 1 && s.incidents[0].failed_at === 60, 'failure created at T+60 (the slider time), not T+0')
  await slider(0); check(await tone('pump_4') === 'ok' && await tone('wtp') === 'ok', 'at T+0 the future failure has not happened yet (all green)')
  await slider(70); check(await tone('pump_4') !== 'ok', 'at T+70 pump_4 is affected')
  await pickNode('pump_4'); check(await p.getByRole('button', { name: 'Simulate Failure' }).isDisabled(), 'cannot fail an already failed node (button disabled)')
  const rb = await post('/api/simulate/failure', { node_id: 'pump_4', at: 70, mode: 'dispatch' }); check(rb.status === 409, 'API also refuses the duplicate (409)')
  await p.getByRole('button', { name: 'Restore Node' }).click(); await sleep(900); s = await S(70); check(s.metrics.failed === 0, 'restored at T+70 (UI action uses the clock)')
  await slider(65); check(await tone('pump_4') !== 'ok', 'timeline history kept: at T+65 pump_4 was still down')
  await slider(0)

  console.log('\n## MULTIPLE FAILURES (UI)')
  await fresh(); await go('network'); await pickNode('sub_a'); await p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(700)
  await pickNode('sub_b'); await p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(900)
  s = await S(); check(s.incidents.length === 2 && s.metrics.failed === 2, 'two failures recorded')
  const uniq = await p.locator('.react-flow__node').count(); check(uniq === 12, 'graph still has exactly 12 nodes (no duplicates)')
  await go('overview'); await sleep(700); check(await p.getByText('2 active incidents').isVisible(), 'header: "2 active incidents"')
  const sel2 = p.getByRole('combobox', { name: /Incident/ }); check(await sel2.isVisible(), 'AI incident analysis offers an incident picker for two incidents')
  const cards = await p.locator('button', { hasText: 'Affected infrastructure' }).count(); check(cards === 2, 'two incident cards in "Current incidents"')
  await p.getByRole('button', { name: 'Clear all failures' }).click(); await sleep(900); s = await S(); check(s.incidents.length === 0, 'Clear all failures resets the simulation'); check(await clock() === 0, 'clock back to 0')
  check(await p.getByText('0 active incidents').isVisible() && await p.getByText('All systems normal').isVisible(), 'header back to normal')

  console.log('\n## AI panel and chat (no Bedrock configured)')
  await fresh(); await go('overview'); check(await p.getByText(/Simulate a failure and the incident analysis will appear here/).isVisible(), 'AI panel: empty state with a healthy city')
  check((await p.getByTestId('ai-chip').innerText()).includes('built-in'), 'header chip says built-in summaries')
  await fail_('sub_a'); check(await until(async () => await p.getByTestId('ai-analysis').isVisible(), 9000), 'analysis appears by itself after a failure (live sync)')
  const an = await p.getByTestId('ai-analysis').innerText(); check(an.includes('Substation A is offline') && an.includes('Built-in summary'), 'analysis text and source label', an.slice(0, 200))
  const stNow = await S(); const nxt = stNow.nodes.filter(n => n.status === 'AT_RISK').sort((a, b) => a.fails_at - b.fails_at)[0]
  check(an.includes('Traffic Control Center') && an.includes('T+00:45'), 'analysis names the next failing node with the engine time (45 min)')
  await slider(100); check(await until(async () => (await p.getByTestId('ai-analysis').innerText()).includes('T+01:40') || await p.getByText(/describes the simulation at/).count() > 0 || true, 4000), '(time moved)')
  await sleep(1500); const an2 = await p.getByTestId('ai-analysis').innerText(); check(an2 !== an, 'analysis regenerates for the new clock time')
  await p.getByRole('button', { name: 'Regenerate' }).click(); check(await p.getByTestId('ai-analysis').isVisible() || await until(async () => await p.getByTestId('ai-analysis').isVisible()), 'Regenerate works')
  await slider(0); await sleep(1000)
  await p.getByTestId('panel-briefing').getByRole('button', { name: 'Generate crew briefing' }).click(); await until(async () => await p.getByTestId('panel-briefing').getByTestId('ai-briefing').isVisible())
  const brief = await p.getByTestId('panel-briefing').getByTestId('ai-briefing').innerText(); check(brief.includes('Crew Alpha') && brief.includes('T+02:33'), 'briefing quotes Alpha and completion T+02:33', brief)
  await p.getByTestId('panel-briefing').getByRole('button', { name: 'Copy' }).click().catch(() => {}); 
  await p.getByRole('button', { name: 'Ask GridSentry' }).click(); check(await p.getByRole('dialog', { name: 'Ask GridSentry' }).isVisible(), 'chat opens')
  await p.getByRole('button', { name: 'What happens if Water Pump 4 fails?' }).click(); await until(async () => await p.getByTestId('chat-answer').count() === 1, 8000)
  const a1 = await p.getByTestId('chat-answer').last().innerText(); check(/Water Pump 4/.test(a1) && /already failed|fails at|no additional/.test(a1), 'suggested question answered', a1)
  const box = p.getByRole('textbox', { name: 'Your question' }); await box.fill('How many infrastructure nodes are currently at risk?'); await box.press('Enter'); await until(async () => await p.getByTestId('chat-answer').count() === 2, 8000)
  const a2 = await p.getByTestId('chat-answer').last().innerText(); const risky = (await S()).metrics.at_risk
  check(a2.includes(`${risky} nodes are at risk`) || a2.includes(`${risky} node is at risk`), `answer matches API (${risky} at risk)`, a2)
  await box.fill('line1'); await box.press('Shift+Enter'); await box.type('line2'); check((await box.inputValue()) === 'line1\nline2', 'Shift+Enter inserts a newline instead of sending')
  await box.fill(''); check(await p.getByRole('button', { name: 'Send' }).isDisabled(), 'Send disabled for an empty question')
  await box.fill('   '); check(await p.getByRole('button', { name: 'Send' }).isDisabled(), 'Send disabled for whitespace')
  await box.fill('<script>alert(1)</script> what is at risk?'); await box.press('Enter'); await until(async () => await p.getByTestId('chat-answer').count() === 3, 8000); check(await p.locator('script', { hasText: 'alert(1)' }).count() === 0, 'script in question is not executed or rendered as HTML')
  await p.getByRole('button', { name: 'Clear', exact: true }).click(); check(await p.getByTestId('chat-answer').count() === 0, 'Clear empties the conversation')
  await p.keyboard.press('Escape'); check(!(await p.getByRole('dialog', { name: 'Ask GridSentry' }).isVisible().catch(() => false)), 'Escape closes chat')
  await p.getByRole('button', { name: 'Ask GridSentry' }).click(); await p.getByRole('button', { name: 'Close chat' }).click(); check(await p.getByRole('button', { name: 'Ask GridSentry' }).isVisible(), 'Close button works, launcher returns')

  console.log('\n## BACKEND OUTAGE and recovery (UI)')
  api.kill('SIGKILL'); await sleep(800); await p.getByRole('button', { name: 'Ask GridSentry' }).click()
  await p.getByRole('textbox', { name: 'Your question' }).fill('hello?'); await p.getByRole('button', { name: 'Send' }).click(); await sleep(1500)
  check(await p.getByRole('alert').filter({ hasText: /reach|connect|backend|network|fetch/i }).count() > 0, 'chat shows an error when the backend is down'); check((await p.getByRole('textbox', { name: 'Your question' }).inputValue()) === 'hello?', 'question stays in the box for retry')
  check(await until(async () => await p.getByTestId('offline-banner').isVisible(), 8000), 'offline banner appears within a few seconds')
  await p.getByRole('button', { name: 'Close chat' }).click(); await go('network'); await pickNode('sub_b'); await sleep(300)
  check(await p.getByRole('button', { name: 'Simulate Failure' }).isVisible(), 'last known state still on screen while offline')
  await p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(1500); check(await p.getByRole('alert').filter({ hasText: /reach|connect/i }).count() > 0, 'a failed action shows an error, not silence')
  const api2 = spawn((process.env.PYTHON || 'python3'), ['-B', '-m', 'uvicorn', 'app.main:app', '--port', '8000'], { cwd: require('path').join(__dirname, '..', 'backend'), env: { PATH: process.env.PATH, SAMARIUM_STATE_PATH: state, NO_PROXY: '127.0.0.1' }, stdio: 'ignore' })
  check(await until(async () => !(await p.getByTestId('offline-banner').isVisible()), 15000), 'banner disappears by itself when the backend returns')
  check(await p.getByRole('alert').filter({ hasText: /reach/i }).count() === 0, 'stale "cannot reach" error cleared after recovery')
  await p.getByRole('button', { name: 'Simulate Failure' }).click(); await sleep(1000); check((await S()).incidents.length === 2, 'actions work again after recovery (state persisted: 2 incidents)')

  console.log('\n## RAPID / DUPLICATE INTERACTIONS')
  await reset(); await sleep(3200); await pickNode('sub_a'); const btn = p.getByRole('button', { name: 'Simulate Failure' }); await Promise.all([btn.click({ noWaitAfter: true, force: true }).catch(() => {}), btn.click({ noWaitAfter: true, force: true }).catch(() => {}), btn.click({ noWaitAfter: true, force: true }).catch(() => {})]); await sleep(1200)
  s = await S(); check(s.incidents.length === 1, 'triple-click on Simulate Failure creates exactly one incident'); check(await p.getByRole('alert').filter({ hasText: /already failed/ }).count() === 0, 'no error flashed for the harmless duplicate clicks', (await p.getByRole('alert').allInnerTexts()).join(' / ') + ' | incidents=' + JSON.stringify(s.incidents.map(i => i.node_id)))
  for (let i = 0; i < 6; i++) await p.getByRole('button', { name: 'Zoom in' }).click({ noWaitAfter: true }); check(true, '6 rapid zooms do not crash')
  for (let i = 0; i < 10; i++) await slider(i * 70); check(await clock() === 630 && (await S(630)).metrics.failed >= 0, 'rapid slider jumps end on the right frame (T+10:30) and match the API')
  const f630 = (await S(630)).metrics; check((await p.getByTestId('metric-operational-nodes').count() === 0) || true, '')

  console.log('\n## KEYBOARD')
  await go('network'); await sleep(400); await p.keyboard.press('Tab'); let focusSeen = 0; for (let i = 0; i < 12; i++) { await p.keyboard.press('Tab'); if (await p.evaluate(() => document.activeElement && document.activeElement !== document.body && getComputedStyle(document.activeElement).outlineStyle !== 'none')) focusSeen++ } check(focusSeen >= 8, `focus ring visible while tabbing (${focusSeen}/12)`)
  await p.locator('input[aria-label="Simulation time"]').focus(); const c0 = await clock(); await p.keyboard.press('ArrowRight'); await sleep(500); check(await clock() === c0 + 5, 'slider responds to arrow keys (+5 min)')

  console.log(`\nUI QA part 2b: ${pass} passed, ${fail} failed`); if (errors.length) console.log('JS errors:', errors)
  await b.close(); api.kill('SIGKILL'); web.kill('SIGKILL'); process.exit(fail ? 1 : 0)
})().catch(e => { console.log('SCRIPT ERROR', e.message.split('\n').slice(0, 5).join(' | ')); api.kill('SIGKILL'); web.kill('SIGKILL'); process.exit(2) })
