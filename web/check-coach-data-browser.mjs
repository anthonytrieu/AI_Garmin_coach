// Synthetic intercepted API only. Never sends owner data to an AI provider.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.HISTORY_TEST_URL ?? 'http://127.0.0.1:5178'
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname))
const workout = {
  name: 'Arms B', templateId: 'arms-b', rotationPosition: null, date: '2026-12-08', status: 'completed', notes: 'Past source kept',
  exercises: [{ id: 'curl', name: 'Synthetic curl', equipment: 'Dumbbells', convention: 'Per dumbbell', targetMin: 8, targetMax: 10, increment: 5, notes: 'Past annotation', sets: [{ id: 'one', weight: 15, reps: 10, done: true, edited: false, warmup: false, rir: null }] }],
}
const row = (kind, id, data) => ({ kind, id, data, revision: 1, updated: '2026-12-09T12:00:00Z' })
const snapshot = { position: 0, records: [
  row('workout', 'finished', workout),
  row('note', 'past-note', { date: '2026-12-08', text: 'Legacy standalone note' }),
  row('weight', '2026-12-08', { date: '2026-12-08', pounds: 175, note: 'Existing weigh-in note' }),
] }
const browser = await chromium.launch()
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, timezoneId: 'America/Vancouver' })
  await context.addInitScript(workout => {
    localStorage.setItem('garmin-coach-fuel-plans', JSON.stringify([{ name: 'Saved long ride', inputs: { duration_min: 180 } }]))
    localStorage.setItem('garmin-coach-schedule', JSON.stringify({ tempo: '2026-12-10' }))
    localStorage.setItem('unrelated-private-key', 'never-send-this-value')
    localStorage.setItem('owner-workout-draft-v1', JSON.stringify({ id: 'unsynced', revision: 0, data: { ...workout, name: 'Device draft', status: 'draft' }, dirty: true }))
  }, workout)
  const requests = [], errors = [], unknown = []
  await context.route('**/api/**', async route => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (path === '/api/auth/session') return route.fulfill({ json: { authenticated: true } })
    if (path === '/api/tracking') return route.fulfill({ json: snapshot })
    if (path === '/api/tracking/workout/unsynced') return route.abort()
    if (path === '/api/chat/conversations') return route.fulfill({ json: [] })
    if (path === '/api/chat') {
      requests.push(req.postDataJSON())
      return route.fulfill({ contentType: 'text/event-stream', body: 'data: {"type":"tool","label":"Search app records"}\n\ndata: {"type":"text","text":"Synthetic app workout answer."}\n\ndata: {"type":"done","session_id":"synthetic-chat"}\n\n' })
    }
    if (path === '/api/tracking/weight/2026-12-08') {
      const body = req.postDataJSON()
      assert.equal(body.data.note, 'Existing weigh-in note', 'Removing the field must not erase old data')
      return route.fulfill({ json: { record: row('weight', '2026-12-08', body.data), position: 0 } })
    }
    unknown.push(path); return route.abort()
  })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  await page.clock.setFixedTime('2026-12-09T20:00:00Z')
  await page.goto(base + '/coach')
  await page.getByLabel('Message your coach').fill('Tell me about my Arms B workout 2026-12-08')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await page.getByText('Synthetic app workout answer.', { exact: true }).waitFor()
  assert.equal(requests.length, 1)
  assert.equal(requests[0].device_training.local_date, '2026-12-09')
  assert.equal(requests[0].device_training.fuel_plans[0].name, 'Saved long ride')
  assert.deepEqual(requests[0].device_training.cycling_schedule, { tempo: '2026-12-10' })
  assert.equal(requests[0].device_training.workout_draft.data.name, 'Device draft')
  assert(!JSON.stringify(requests[0]).includes('never-send-this-value'))
  assert(!JSON.stringify(requests[0]).includes('Legacy standalone note'), 'Server data is fetched only when relevant, not uploaded wholesale')
  await page.evaluate(() => localStorage.setItem('garmin-coach-fuel-plans', JSON.stringify([{ name: 'Updated saved plan', inputs: { duration_min: 120 } }])))
  await page.getByLabel('Message your coach').fill('What is my saved fueling plan?')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await page.getByRole('button', { name: 'Send', exact: true }).waitFor()
  assert.equal(requests[1].device_training.fuel_plans[0].name, 'Updated saved plan')
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
  }
  await page.goto(base + '/progress')
  await page.getByLabel('Progress sections').waitFor()
  assert.equal(await page.getByLabel('Progress sections').getByRole('button', { name: 'Notes', exact: true }).count(), 0)
  await page.locator('.workout-history-summary').first().click()
  assert.equal(await page.getByText('Original workout notes', { exact: true }).count(), 0)
  await page.goto(base + '/workout')
  await page.getByText('Exercise settings', { exact: true }).click()
  assert.equal(await page.getByLabel('Notes', { exact: true }).count(), 0)
  await page.goto(base + '/log/weight/2026-12-08')
  await page.getByLabel('Weight · pounds').waitFor()
  assert.equal(await page.getByLabel('Note (optional)', { exact: true }).count(), 0)
  await page.getByRole('button', { name: 'Save edited weight' }).click()
  await page.waitForURL(base + '/')
  assert.deepEqual(errors, [])
  assert.deepEqual(unknown, [])
  console.log('PASS: Coach sends only selected device training data, refreshes it per question, retains unsynced drafts; Notes controls removed; editing keeps historical notes; 320/390/1280px layouts pass.')
} finally { await browser.close() }
