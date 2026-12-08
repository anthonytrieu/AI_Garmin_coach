import assert from 'node:assert/strict'
import { fetchRead } from './src/lib/backend-wake.ts'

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
  console.log('PASS: cold-start 503/HTML retries, 401 handling, safe reads, bounded offline failure')
} finally {
  globalThis.fetch = originalFetch
}
