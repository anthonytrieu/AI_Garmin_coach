import { DEMO, storageKey } from './mode'
import { localDate } from './tracking'
import type { Workout } from './tracking'

// Explicit training keys only. Never send cookies, access links or other storage.
export function coachDeviceContext(draft: { id: string; revision: number; data: Workout; dirty: boolean; pending?: unknown } | null) {
  if (DEMO) return undefined
  const unavailable: string[] = []
  function read(name: string, fallback: unknown) {
    try {
      const text = localStorage.getItem(storageKey(name))
      if (text && text.length > 60000) throw new Error('Too large')
      return text ? JSON.parse(text) as unknown : fallback
    } catch { unavailable.push(name === 'fuel-plans' ? 'fuel_plans' : 'cycling_schedule'); return fallback }
  }
  const fuel = read('fuel-plans', []), schedule = read('schedule', {})
  const workout = draft && (draft.dirty || draft.pending) ? { id: draft.id, revision: draft.revision, data: draft.data } : null
  if (workout && JSON.stringify(workout).length > 30000) unavailable.push('workout_draft')
  const fuelPlans = Array.isArray(fuel) && fuel.length <= 100 && fuel.every(p => p && typeof p === 'object' && !Array.isArray(p)) ? fuel : []
  if (fuelPlans !== fuel) unavailable.push('fuel_plans')
  const cyclingSchedule = schedule && typeof schedule === 'object' && !Array.isArray(schedule) && Object.keys(schedule).length <= 500 && Object.values(schedule).every(v => typeof v === 'string') ? schedule : {}
  if (cyclingSchedule !== schedule) unavailable.push('cycling_schedule')
  // Keep the full context below the backend bound; don't silently omit saved plans.
  if (JSON.stringify(fuelPlans).length + JSON.stringify(cyclingSchedule).length > 60000) unavailable.push('fuel_plans', 'cycling_schedule')
  return {
    local_date: localDate(),
    fuel_plans: unavailable.includes('fuel_plans') ? [] : fuelPlans,
    cycling_schedule: unavailable.includes('cycling_schedule') ? {} : cyclingSchedule,
    workout_draft: unavailable.includes('workout_draft') ? null : workout,
    unavailable: [...new Set(unavailable)],
  }
}
