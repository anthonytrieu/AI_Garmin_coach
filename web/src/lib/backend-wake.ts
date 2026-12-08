// Retry safe reads while a sleeping backend starts. Writes are never replayed here.
export async function fetchRead(path: string, options: {
  onWaiting?: () => void
  budgetMs?: number
  requestTimeoutMs?: number
  retryDelayMs?: number
} = {}): Promise<Response> {
  const deadline = Date.now() + (options.budgetMs ?? 90_000)
  let lastError: unknown = new Error("Your coach is still waking up. Please retry in a moment.")
  do {
    try {
      const response = await fetch(path, {
        signal: AbortSignal.timeout(Math.min(options.requestTimeoutMs ?? 15_000, Math.max(1, deadline - Date.now()))),
      })
      // A host's wake-up page can return 200 with HTML instead of our API JSON.
      const waking = [502, 503, 504].includes(response.status) ||
        (response.ok && !response.headers.get("content-type")?.includes("application/json"))
      if (!waking) return response
      await response.body?.cancel()
    } catch (error) { lastError = error }
    options.onWaiting?.()
    const remaining = deadline - Date.now()
    if (remaining <= 0) break
    await new Promise(resolve => setTimeout(resolve, Math.min(options.retryDelayMs ?? 2_000, remaining)))
  } while (Date.now() < deadline)
  throw lastError
}

let awakeUntil = 0
let waking: Promise<void> | null = null

export async function fetchWrite(path: string, init: RequestInit): Promise<Response> {
  // A phone can leave the app open while the backend falls asleep. Wake it with
  // a safe read before submitting a mutation; share that warm-up across callers.
  if (Date.now() >= awakeUntil) {
    waking ??= (async () => {
      const response = await fetchRead('/api/auth/session')
      if (!response.ok && response.status !== 401) throw new Error('Your coach is unavailable. Please retry.')
      awakeUntil = Date.now() + 30_000
    })().finally(() => { waking = null })
    await waking
  }
  return fetch(path, init)
}
