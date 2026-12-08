import { localDate, mealTotals } from './tracking'
import type { FoodDay, Meal } from './tracking'

export function calendarDate(value: string | null): string | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null
  const parsed = new Date(value + 'T12:00:00')
  return !Number.isNaN(parsed.valueOf()) && localDate(parsed) === value ? value : null
}

export function foodHistory(meals: Meal[], completedDays: FoodDay[]) {
  const dates = new Set([...meals.map(meal => meal.date), ...completedDays.filter(day => day.complete).map(day => day.date)])
  return [...dates].sort().reverse().map(date => {
    const entries = meals.filter(meal => meal.date === date)
    return {
      date,
      ...mealTotals(entries),
      mealCount: entries.length,
      complete: completedDays.some(day => day.date === date && day.complete),
    }
  })
}

export function foodDateLabel(date: string): string {
  return new Date(date + 'T12:00:00').toLocaleDateString(undefined, {
    weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
  })
}
