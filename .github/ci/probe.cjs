const assert = require('node:assert/strict')
const { randomUUID } = require('node:crypto')
const fs = require('node:fs')
const origin = 'http://frontend'
let cookie = ''

async function request(path, body) {
  const response = await fetch(origin + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', cookie },
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
  })
  assert.equal(response.status, 200, path)
  if (response.headers.has('set-cookie')) cookie = response.headers.get('set-cookie').split(';')[0]
  return response
}

async function api(path, body) {
  const result = await (await request('/api' + path, body)).json()
  assert.equal(result.code, 0, path)
  return result.data
}

async function check() {
  assert.match(await (await request('/')).text(), /assets\//)
  assert.equal(await api('/health/'), 'ok')
  const userAccount = 'ci' + randomUUID().replaceAll('-', '').slice(0, 10)
  const userPassword = randomUUID().replaceAll('-', '').slice(0, 16)
  await api('/user/register', { userAccount, userPassword, checkPassword: userPassword })
  await api('/user/login', { userAccount, userPassword })
  assert.ok(cookie)
  const id = await api('/app/add', { initPrompt: 'CI isolated smoke test' })
  assert.match(String(id), /^\d+$/)
  const html = '<html><body>' + randomUUID() + '</body></html>'
  for (const [folder, url] of [
    ['code_output/html_' + id, '/api/static/html_' + id + '/'],
    ['code_deploy/ciTest', '/dist/ciTest/'],
  ]) {
    fs.mkdirSync('/app/tmp/' + folder, { recursive: true })
    fs.writeFileSync('/app/tmp/' + folder + '/index.html', html)
    assert.equal(await (await request(url)).text(), html)
  }
  console.log('PASS: proxy, authenticated app creation, preview and published files')
}
check().catch(error => {
  console.error(error.name, error.message.slice(0, 100))
  process.exitCode = 1
})
