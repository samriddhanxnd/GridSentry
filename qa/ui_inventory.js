const { chromium } = require('playwright'); const { spawn } = require('child_process'); const os=require('os'), path=require('path')
const state = path.join(os.tmpdir(), 'inv-'+Date.now()+'.json')
const api = spawn((process.env.PYTHON || 'python3'), ['-B','-m','uvicorn','app.main:app','--port','8000'], { cwd:require('path').join(__dirname, '..', 'backend'), env:{PATH:process.env.PATH,SAMARIUM_STATE_PATH:state}, stdio:'ignore' })
const web = spawn('node', ['node_modules/vite/bin/vite.js','preview','--port','4173','--strictPort'], { cwd:require('path').join(__dirname, '..', 'frontend'), stdio:'ignore' })
;(async()=>{ await new Promise(r=>setTimeout(r,4500))
 const post=(p,b)=>fetch('http://127.0.0.1:8000'+p,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)})
 await post('/api/simulate/failure',{node_id:'sub_a',at:0,mode:'dispatch'})
 const b=await chromium.launch(); const p=await b.newPage({viewport:{width:1366,height:900}})
 for (const pg of ['overview','network','simulation','crews','history','settings']) {
  await p.goto('http://127.0.0.1:4173/#/'+pg); await p.waitForTimeout(900)
  const items = await p.evaluate(()=>[...document.querySelectorAll('button, a, input, select, textarea, [role=button]')].filter(e=>e.offsetParent!==null).map(e=>{const n=(e.getAttribute('aria-label')||e.innerText||e.placeholder||e.title||'').trim().replace(/\s+/g,' ').slice(0,40); return `${e.tagName.toLowerCase()}${e.type?'['+e.type+']':''}:${n}`}))
  console.log('\n##',pg,items.length); console.log([...new Set(items)].join(' | '))
 }
 await b.close(); api.kill('SIGKILL'); web.kill('SIGKILL') })()
