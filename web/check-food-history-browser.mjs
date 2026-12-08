// Personal-mode UI with synthetic, intercepted API data. Never uses an owner database.
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const base = process.env.HISTORY_TEST_URL ?? 'http://127.0.0.1:5178'
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Use only a local preview')
const set = (id, weight, reps, extra = {}) => ({ id, weight, reps, done: true, edited: true, warmup: false, rir: null, ...extra })
const workout = {
  name: 'Synthetic entire workout', templateId: null, rotationPosition: null,
  date: '2026-12-07', status: 'completed', notes: 'Synthetic workout note',
  exercises: [
    { id: 'press', name: 'Synthetic press', equipment: 'Dumbbells', convention: 'Per dumbbell', targetMin: 8, targetMax: 12, increment: 5, notes: 'Synthetic exercise note', sets: [set('warm', 10, 12, { warmup: true }), set('work', 25, 8, { rir: 2 }), set('unknown', 30, null, { done: false })] },
    { id: 'row', name: 'Synthetic row', equipment: 'Cable', convention: 'Stack display', targetMin: 8, targetMax: 12, increment: 5, notes: '', sets: [set('row-set', 40, 10)] },
  ],
}
const row = (kind, id, data) => ({ kind, id, data, revision: 1, updated: '2026-12-08T12:00:00Z' })
const meal = (name, date, calories, protein, servings = 1) => ({ name, date, time: '12:00', calories, protein, servings, carbs: null, fat: null, favourite: false })
const snapshot = { position: 0, records: [
  row('workout', 'finished', workout),
  row('meal', 'breakfast', meal('Synthetic breakfast', '2026-12-07', 200, 10, 2)),
  row('meal', 'snack', meal('Synthetic snack', '2026-12-07', 150, null)),
  row('meal', 'dinner', meal('Synthetic dinner', '2026-12-08', 300, 25)),
  row('meal', 'older', meal('Synthetic older meal', '2026-10-01', 123, 5)),
] }
const browser = await chromium.launch()
try {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, timezoneId: 'America/Vancouver', permissions: ['clipboard-read', 'clipboard-write'] })
  const unknownCalls = [], errors = []
  await context.route('**/api/**', async route => {
    const request = route.request(), path = new URL(request.url()).pathname
    if (path === '/api/auth/session') return route.fulfill({ json: { authenticated: true } })
    if (path === '/api/tracking' && request.method() === 'GET') return route.fulfill({ json: snapshot })
    if (path.startsWith('/api/tracking/') && request.method() === 'PUT') {
      const [, , , kind, id] = path.split('/')
      const body = request.postDataJSON()
      const record = { kind, id, revision: body.revision + 1, data: body.data, updated: '2026-12-09T12:00:00Z' }
      snapshot.records = snapshot.records.filter(r => !(r.kind === kind && r.id === id)).concat(record)
      return route.fulfill({ json: { record, position: snapshot.position } })
    }
    unknownCalls.push(path)
    return route.abort()
  })
  const page = await context.newPage()
  await page.clock.setFixedTime('2026-12-08T20:00:00Z')
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(base + '/progress')
  const card = page.locator('.workout-history-card').first()
  await card.waitFor()
  assert.equal(await card.locator(':scope > details').getAttribute('open'), null)
  assert(await card.getByRole('button', { name: 'Copy workout', exact: true }).isVisible(), 'Copy is available without expanding the workout')
  await card.getByRole('button', { name: 'Copy workout', exact: true }).click()
  await card.getByText('Workout copied', { exact: true }).waitFor()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  for (const text of ['Synthetic entire workout', '2026-12-07', 'Synthetic press', 'Synthetic row', 'Per dumbbell', 'Stack display', '10 lb × 12 reps', '25 lb × 8 reps', '40 lb × 10 reps', 'reps not recorded', '2 RIR', 'Synthetic exercise note', 'Synthetic workout note']) assert(copied.includes(text), text)
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async () => { throw Error('Synthetic clipboard denial') } } }))
  await card.getByRole('button', { name: 'Copy workout', exact: true }).click()
  await page.getByRole('dialog', { name: 'Copy entire workout' }).waitFor()
  assert.equal(await page.getByLabel('Workout text to copy').inputValue(), copied)
  await page.getByRole('button', { name: 'Select all text' }).click()
  assert(await page.getByLabel('Workout text to copy').evaluate(el => el.selectionStart === 0 && el.selectionEnd === el.value.length))
  await page.keyboard.press('Escape')
  await page.getByRole('dialog').waitFor({ state: 'hidden' })

  await page.goto(base + '/')
  await page.getByRole('button', { name: 'Copy workout', exact: true }).waitFor()
  await page.goto(base + '/food')
  await page.getByRole('heading', { name: 'Synthetic dinner', exact: true }).waitFor()
  await page.getByRole('button', { name: 'Yesterday', exact: true }).click()
  await page.getByRole('heading', { name: 'Synthetic breakfast', exact: true }).waitFor()
  assert.equal(await page.getByLabel('Date', { exact: true }).inputValue(), '2026-12-07')
  await page.getByRole('heading', { name: 'Synthetic snack', exact: true }).waitFor()
  const historyRow = () => page.locator('a.food-history-row[href="/food?date=2026-12-07"]')
  assert.match(await historyRow().innerText(), /550 cal/)
  assert.match(await historyRow().innerText(), /2 meals/)
  await page.reload()
  await page.getByRole('heading', { name: 'Synthetic breakfast', exact: true }).waitFor()
  await page.getByRole('link', { name: '＋ Add meal', exact: true }).click()
  assert.equal(await page.getByLabel('Date', { exact: true }).inputValue(), '2026-12-07')
  await page.getByLabel('Meal name (optional)').fill('Synthetic backfill')
  await page.getByLabel('Calories', { exact: true }).fill('70')
  await page.getByRole('button', { name: 'Save entry', exact: true }).click()
  await page.waitForURL('**/food?date=2026-12-07')
  await page.getByRole('heading', { name: 'Synthetic backfill', exact: true }).waitFor()
  assert.match(await historyRow().innerText(), /620 cal/)
  const backfill = page.locator('section.track-card').filter({ has: page.getByRole('heading', { name: 'Synthetic backfill', exact: true }) })
  await backfill.getByRole('link', { name: 'Edit', exact: true }).click()
  await page.getByLabel('Calories', { exact: true }).fill('80')
  await page.getByRole('button', { name: 'Save entry', exact: true }).click()
  await page.waitForURL('**/food?date=2026-12-07')
  await page.getByRole('heading', { name: 'Synthetic backfill', exact: true }).waitFor()
  assert.match(await historyRow().innerText(), /630 cal/)

  // A new calendar day resets only the displayed daily total, preserving old meals.
  await page.clock.setFixedTime('2026-12-09T20:00:00Z')
  await page.goto(base + '/food')
  await page.getByText('No meals logged for this date.', { exact: true }).waitFor()
  assert.equal(await page.getByLabel('Date', { exact: true }).inputValue(), '2026-12-09')
  await page.getByRole('button', { name: 'Yesterday', exact: true }).click()
  await page.getByRole('heading', { name: 'Synthetic dinner', exact: true }).waitFor()
  await historyRow().click()
  await page.getByRole('heading', { name: 'Synthetic breakfast', exact: true }).waitFor()
  assert.match(await historyRow().innerText(), /630 cal/)
  await page.goto(base + '/progress')
  await page.getByRole('button', { name: 'Calories', exact: true }).click()
  await page.locator('a.track-button[href="/food?date=2026-10-01"]').click()
  await page.getByRole('heading', { name: 'Synthetic older meal', exact: true }).waitFor()

  const draft = structuredClone(workout)
  draft.status = 'draft'; draft.date = '2026-12-09'; draft.name = 'Synthetic newly finished workout'
  snapshot.records.push(row('workout', 'draft-to-finish', draft))
  await page.goto(base + '/workout')
  await page.getByRole('button', { name: 'Finish workout', exact: true }).click()
  await page.getByRole('button', { name: 'Save completed workout', exact: true }).click()
  await page.getByText('Your workout is saved. Copy the entire workout to paste it into another app.', { exact: true }).waitFor()
  assert(await page.getByRole('button', { name: 'Copy workout', exact: true }).isVisible(), 'Copy remains available immediately after finishing')
  assert.equal(snapshot.records.find(r => r.id === 'draft-to-finish').data.status, 'completed')
  await page.goto(base + '/food?date=2026-12-07')
  await page.getByRole('heading', { name: 'Synthetic breakfast', exact: true }).waitFor()
  for (const width of [320, 390, 1280]) {
    await page.setViewportSize({ width, height: 844 })
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), `No horizontal overflow at ${width}px`)
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: '/private/tmp/garmin-food-history-390.png', fullPage: true })
  await page.goto(base + '/progress')
  await page.locator('.workout-history-card').first().waitFor()
  await page.screenshot({ path: '/private/tmp/garmin-copy-workout-390.png', fullPage: true })
  assert.deepEqual(unknownCalls, [])
  assert.deepEqual(errors, [])
  console.log('PASS: visible full-workout copy, manual-copy fallback, finished-workout copy, prior-day meals, historical add/edit dates, reload and day-rollover persistence, older calorie history, and responsive layouts.')
} finally { await browser.close() }
