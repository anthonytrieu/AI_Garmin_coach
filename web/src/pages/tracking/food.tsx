import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useTracking } from '@/components/tracking-provider'
import { dayOffset, mealTotals, today } from '@/lib/tracking'
import { calendarDate, foodDateLabel, foodHistory } from '@/lib/food-history'
import { Card, Empty, Page } from './shared'

export default function Food() {
  const t = useTracking()
  const [params, setParams] = useSearchParams()
  const date = calendarDate(params.get('date')) ?? today()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const meals = t.rows('meal').map(row => row.data!)
  const foodDays = t.rows('food-day').map(row => row.data!)
  const rows = t.rows('meal').filter(row => row.data!.date === date)
    .sort((a, b) => a.data!.time.localeCompare(b.data!.time))
  const total = mealTotals(rows.map(row => row.data!))
  const complete = foodDays.some(day => day.date === date && day.complete)
  const history = foodHistory(meals, foodDays)
  function selectDate(value: string) {
    if (calendarDate(value)) setParams({ date: value })
  }

  return <Page title="Food log">
    <div className="food-date-navigation" aria-label="Food log date navigation">
      <button type="button" aria-label="Previous day" onClick={() => selectDate(dayOffset(date, -1))}>‹ Previous</button>
      <label>Date<input type="date" required value={date} onChange={event => selectDate(event.target.value)} /></label>
      <button type="button" aria-label="Next day" disabled={date >= today()} onClick={() => selectDate(dayOffset(date, 1))}>Next ›</button>
    </div>
    <div className="track-row">
      <button type="button" aria-pressed={date === today()} onClick={() => selectDate(today())}>Today</button>
      <button type="button" aria-pressed={date === dayOffset(today(), -1)} onClick={() => selectDate(dayOffset(today(), -1))}>Yesterday</button>
      <a className="track-button" href="#calorie-history">Calorie history</a>
      <Link className="track-button primary" to={`/log/meal?date=${date}`}>＋ Add meal</Link>
    </div>
    <Card>
      <h2 id="food-day-heading" tabIndex={-1}>{foodDateLabel(date)}</h2>
      <p><strong className="track-number">{Math.round(total.calories).toLocaleString()}</strong> cal · {Math.round(total.protein).toLocaleString()} g protein</p>
      {total.unknownProtein && <small>Some protein values are unknown.</small>}
      <label className="track-check"><input type="checkbox" checked={complete} disabled={busy || t.loading || !!t.error} onChange={async event => {
        setBusy(true)
        setError('')
        try { await t.save('food-day', date, { date, complete: event.target.checked }) }
        catch (err) { setError(String(err)) }
        finally { setBusy(false) }
      }} />This day's food log is complete</label>
      <small>These are calories logged for this day. Earlier days remain in your history below.</small>
    </Card>
    {error && <p role="alert">{error}</p>}
    <section aria-label="Meals for selected day">
      <h2>Meals for {foodDateLabel(date)}</h2>
      {!rows.length && !t.loading && !t.error && <Empty>No meals logged for this date.</Empty>}
      {rows.map(row => <Card key={row.id}>
        <h3>{row.data!.name}</h3>
        <p>{row.data!.time}</p>
        <p>{Math.round(row.data!.calories * row.data!.servings).toLocaleString()} cal · {row.data!.protein === null ? 'protein unknown' : `${Math.round(row.data!.protein * row.data!.servings).toLocaleString()} g protein`}</p>
        <div className="track-row">
          <Link className="track-button" to={`/log/meal/${row.id}`}>Edit</Link>
          <Link className="track-button" to={`/log/meal?repeat=${row.id}`}>Repeat meal</Link>
        </div>
      </Card>)}
    </section>
    <section id="calorie-history" aria-label="Calorie history">
      <Card>
        <h2>Calorie history</h2>
        <p className="track-muted">Choose a day to see what you ate, its calories, and protein. Daily totals start fresh each day; previous logs stay here.</p>
        {!history.length && !t.loading && !t.error && <Empty>Your logged days will appear here.</Empty>}
        {history.map(day => <Link key={day.date} className="food-history-row" to={`/food?date=${day.date}`} aria-current={day.date === date ? 'date' : undefined} onClick={event => {
          if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
            requestAnimationFrame(() => document.getElementById('food-day-heading')?.focus())
          }
        }}>
          <span><strong>{foodDateLabel(day.date)}</strong><small>{day.mealCount} meal{day.mealCount === 1 ? '' : 's'} · {day.complete ? 'Marked complete' : 'Partial log'}</small></span>
          <span><strong>{Math.round(day.calories).toLocaleString()} cal</strong><small>{Math.round(day.protein).toLocaleString()} g protein{day.unknownProtein ? ' · some unknown' : ''}</small></span>
        </Link>)}
      </Card>
    </section>
  </Page>
}
