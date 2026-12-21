// Run before a production build (`npm run build:production`, used by Amplify). Stops a deploy that would ship a broken
// or leaking site. Everything named VITE_* ends up in the public JavaScript, so it must never hold a secret.
const env = process.env
const problems = []

const api = (env.VITE_API_BASE_URL ?? '').trim()
if (!api) problems.push('VITE_API_BASE_URL is not set. Set it to the API URL (the ApiUrl output of the SAM stack). Without it the site cannot reach the API.')
else {
  let url
  try { url = new URL(api) } catch { problems.push(`VITE_API_BASE_URL "${api}" is not a valid URL.`) }
  if (url) {
    const local = ['localhost', '127.0.0.1'].includes(url.hostname)
    if (url.protocol !== 'https:' && !local) problems.push(`VITE_API_BASE_URL must use https, got "${api}". A page served over https cannot call an http API.`)
    if (url.pathname !== '/' || url.search || url.hash) problems.push(`VITE_API_BASE_URL must be the bare API address with no path, got "${api}".`)
    if (api.endsWith('/')) problems.push(`VITE_API_BASE_URL must not end with "/", got "${api}".`)
  }
}

const poll = (env.VITE_POLL_MS ?? '').trim()
if (poll && !(Number.isInteger(+poll) && +poll >= 1000)) problems.push(`VITE_POLL_MS must be a whole number of milliseconds, at least 1000, got "${poll}".`)

const scope = (env.VITE_STATE_SCOPE ?? '').trim()
if (scope && !['visitor', 'shared'].includes(scope)) problems.push(`VITE_STATE_SCOPE must be "visitor" or "shared", got "${scope}".`)

const risky = Object.keys(env).filter(k => k.startsWith('VITE_') && /(SECRET|PASSWORD|TOKEN|PRIVATE|ACCESS_?KEY|CREDENTIAL)/i.test(k))
for (const k of risky) problems.push(`${k} looks like a secret, and VITE_* values are published in the website's JavaScript. Remove it from the frontend build environment.`)

if (problems.length) {
  console.error('\nProduction build blocked:\n' + problems.map(p => '  - ' + p).join('\n') + '\n')
  process.exit(1)
}
console.log(`Environment OK: API ${api}, polling ${poll || 'default'} ms, ${scope || 'visitor'} simulations.`)
