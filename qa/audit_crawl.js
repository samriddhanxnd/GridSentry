// Production-topology crawl: static bundle on one origin, API on another. Records console errors, failed or
// non-2xx requests, uncaught exceptions, horizontal overflow and axe-core violations for every page and viewport.
const { chromium } = require('playwright')
const fs = require('fs')
const WEB = process.env.WEB || 'http://127.0.0.1:4400', API = process.env.API || 'http://127.0.0.1:8400'
const AXE = fs.readFileSync(process.env.AXE || '/tmp/axe/node_modules/axe-core/axe.min.js', 'utf8')
const pages = ['overview', 'network', 'simulation', 'crews', 'history', 'settings']
const sizes = { desktop: [1440, 900], tablet: [768, 1024], phone: [375, 740] }
const sleep = ms => new Promise(r => setTimeout(r, ms))
const problems = [], axeSeen = new Map()
;(async () => {
  await fetch(`${API}/api/simulation/reset`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' })
  const b = await chromium.launch()
  for (const [sname, [w, h]] of Object.entries(sizes)) {
    for (const withFailure of [false, true]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, hasTouch: sname !== 'desktop', isMobile: sname === 'phone' })
      const p = await ctx.newPage()
      let cur = ''
      const note = (kind, msg) => problems.push(`${sname}/${withFailure ? 'failed' : 'healthy'}/${cur} ${kind}: ${msg}`)
      p.on('console', m => { if (['error', 'warning'].includes(m.type())) note('console.' + m.type(), m.text().slice(0, 200)) })
      p.on('pageerror', e => note('pageerror', String(e).slice(0, 200)))
      p.on('requestfailed', r => note('requestfailed', r.url() + ' ' + r.failure()?.errorText))
      p.on('response', r => { if (r.status() >= 400) note('http' + r.status(), r.url()) })
      if (withFailure) {   // the app works on its own per-visitor simulation, so the failure goes into this browser's session
        await p.goto(`${WEB}/#/overview`); await sleep(800)
        const sid = await p.evaluate(() => localStorage.getItem('gridsentry.session'))
        const r = await fetch(`${API}/api/simulate/failure${sid ? '?session=' + sid : ''}`, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ node_id: 'sub_a', at: 0, mode: 'dispatch' }) })
        if (r.status !== 201) throw new Error('could not create the failed state: ' + r.status)
      }
      for (const pg of pages) {
        cur = pg
        await p.goto(`${WEB}/#/${pg}`); await p.reload(); await sleep(1500)
        const ov = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
        if (ov > 1) note('overflow', `${ov}px horizontal overflow`)
        const empty = await p.evaluate(() => (document.querySelector('main')?.innerText || '').trim().length)
        if (empty < 20) note('blank', 'main content is empty')
        if (withFailure && pg === 'overview' && !(await p.getByText('Substation A').first().isVisible())) note('state', 'failed state not visible in the UI')
        await p.addScriptTag({ content: AXE })
        const r = await p.evaluate(() => axe.run(document, { resultTypes: ['violations'] }))
        for (const v of r.violations) {
          const key = `${v.impact} ${v.id}`
          const e = axeSeen.get(key) || { help: v.help, where: new Set(), nodes: 0, sample: '' }
          e.where.add(`${sname}/${pg}`); e.nodes += v.nodes.length; e.sample ||= v.nodes[0].html.slice(0, 140); axeSeen.set(key, e)
        }
      }
      await ctx.close()
    }
  }
  await b.close()
  const uniq = [...new Set(problems)]
  console.log(`\nCRAWL: ${uniq.length} distinct runtime problems`); uniq.slice(0, 40).forEach(x => console.log('  -', x))
  console.log(`\nAXE: ${axeSeen.size} distinct violations`)
  for (const [k, e] of axeSeen) console.log(`  - ${k}: ${e.help} | ${e.nodes} nodes | ${[...e.where].slice(0, 4).join(', ')}\n      e.g. ${e.sample}`)
})().catch(e => { console.error('SCRIPT ERROR', e); process.exit(2) })
