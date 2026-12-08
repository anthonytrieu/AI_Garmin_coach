import assert from 'node:assert/strict'
import { fetchRead, fetchWrite } from './src/lib/backend-wake.ts'

const originalFetch = globalThis.fetch
const options = { budgetMs: 100, retryDelayMs: 1, requestTimeoutMs: 20 }
try {
  const statuses = [503, 200, 401]
  let calls = 0, waiting = 0
  globalThis.fetch = async (_path, init) => {
    assert.equal(init.method, undefined, 'only safe GETs may be replayed')
    const status = statuses[calls++]
    return new Response(status === 200 ? '<html>Starting service</html>' : '{}', {
      status, headers: { 'Content-Type': status === 200 ? 'text/html' : 'application/json' },
    })
  }
  const response = await fetchRead('/api/auth/session', { ...options, onWaiting: () => waiting++ })
  assert.equal(response.status, 401, 'real auth failures must pass through immediately')
  assert.equal(calls, 3)
  assert.equal(waiting, 2)
  globalThis.fetch = async () => { throw new TypeError('Synthetic offline connection') }
  await assert.rejects(fetchRead('/api/tracking', { ...options, budgetMs: 10 }), TypeError)
  let writes = 0, warmed = false
  globalThis.fetch = async (path, init) => {
    if (path === '/api/auth/session') {
      warmed = true
      return new Response('{}', { headers: { 'Content-Type': 'application/json' } })
    }
    assert(warmed, 'wake the backend before sending a mutation')
    assert.equal(init.method, 'PUT')
    writes++
    throw new TypeError('Synthetic lost write response')
  }
  await assert.rejects(fetchWrite('/api/tracking/meal/synthetic', { method: 'PUT' }), TypeError)
  assert.equal(writes, 1, 'a write with a lost response must never be replayed by the wake helper')
  console.log('PASS: cold-start retries, real 401 handling, bounded offline failure, wake before writes, no write replay')
} finally {
  globalThis.fetch = originalFetch
}
