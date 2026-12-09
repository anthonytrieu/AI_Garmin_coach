# Logging meals and rides in Coach

In the personal app's Coach, try:

- `I ate a jr chicken from mcdonalds add that to the meals today`
- `I ate two Jr Chickens from McDonalds yesterday`
- `I ate lunch 500 calories 30g protein`
- `I biked for 40 minutes, add that to today`

The app opens an editable confirmation. **Add meal** updates food calories/protein; **Save ride** updates manually logged cycling minutes. The request does not write automatically or invoke Groq. Unknown dates need an explicit date, and unknown foods need a portion and nutrition values. Supplied calorie/protein totals describe the whole meal, rather than multiplying the same totals by item count.

Known-food confirmations keep portion, date, totals and the primary save action visible. **Edit food & nutrition** exposes alternate matches, name, lookup, label values and time. Previous exact-name meals can be reused as a logged portion. Matching entries on the same date require confirming that this is an additional meal/ride. **Undo** removes the just-saved entry through the existing revisioned tracking API.

## Food coverage and sources

The initial restaurant entry covers **McDonald's Canada Junior Chicken**, using the [FatSecret Canada entry](https://mobile.fatsecret.ca/calories-nutrition/mcdonalds/junior-chicken/1-serving) checked November 10, 2026: one 132 g sandwich, 380 calories and 12 g protein. The source and Canadian portion are shown for review. This is a sourced reference, not a live McDonald's menu integration; formulations and other countries may differ. Additional foods or toppings are never silently omitted to force this match.

**Search packaged foods** uses [Open Food Facts](https://world.openfoodfacts.org/), a community-contributed database, through the authenticated `/api/nutrition/search` endpoint. Only the food query is sent upstream after the user requests a search; private logs, chat history and credentials are not sent. Results are restricted to Canadian entries and explicitly labeled per 100 g/100 ml according to the package nutrition label. The owner must select the right product and amount. Missing protein remains unknown. Restaurant coverage is limited; use the label/manual fields when the item is absent or uncertain. No calorie estimates are invented.

Open Food Facts attribution links appear on the confirmation. See its [API documentation](https://openfoodfacts.github.io/openfoodfacts-server/api/) and [data reuse terms](https://world.openfoodfacts.org/terms-of-use). Lookup requests have an eight-second timeout, fixed upstream URL, bounded results, a one-hour bounded cache, and a seven-second spacing limit for uncached searches. Lookup failures leave the manual form available.

## Persistence and privacy

The confirmation and its stable record ID are retained in browser storage under a mode-specific key, including the exact submitted payload. A retry reuses that record ID and the existing tracking mutation handling. After a lost response, refresh checks the same ID against the server before offering another save. Submitted fields stay locked while the outcome is uncertain. Backend validation errors allow correcting the form. TrackingProvider, record schemas, workout drafts and Garmin tools are unchanged.

The public demo has the same browser-only confirmation/undo behavior, with no live nutrition search, AI calls or personal API requests. Demo and owner pending entries use different storage keys. Like other private drafts, the pending meal/ride contains personal information in device storage. Close/Cancel clears the pending review; meals/rides have the existing server save behavior, rather than a new automatic offline queue.

## Validation

- 92 backend tests passed, including authenticated lookup, invalid nutrient filtering, missing protein, bounds, caching, upstream failures, rate limiting and no tracking mutations from lookup.
- Ruff/mypy passed. Demo and personal production builds passed. Frontend lint has only the existing warnings.
- `node web/check-coach-logging.mjs` covers intent/date/quantity parsing, supplied totals, source matching, previous portions and avoiding hypothetical/ambiguous matches. It is included in CI.
- `node web/check-coach-logging-browser.mjs` passed against fresh disposable local storage: confirmation/cancel, totals, saved refresh, committed save with lost response, duplicates, ride save/undo, unknown food validation, lookup selection/scaling, date review, unchanged normal AI routing, 320/390/1280px dialogs and demo isolation.
- Existing `check-demo.mjs` and `check-tracking.mjs` passed. Physical iPhone keyboard/background behavior remains a manual check.

The personal browser test explicitly refuses non-loopback origins. It requires an empty synthetic API and personal frontend at 5184, plus demo at 5183; `TRACKING_TEST_URL` and `DEMO_TEST_URL` override those test origins. Nutrition searches and normal AI responses are mocked in browser tests; no test meal/ride is written to production.

## Verified production release — November 10, 2026

- Feature source `767842e`, narrow-phone refinement `7801e07`, and current search integration `87917d0` pushed to `portfolio-release`, using the configured owner Git identity. [Release CI passed](https://github.com/anthonytrieu/AI_Garmin_coach/actions/runs/42961590175).
- Backend deployment `8724cfc0-65c1-4029-b446-a7b3342149ae` succeeded on the existing Railway service and volume. Before deployment, three SQLite databases and runtime files were backed up under `/data/backups/coach-logging-2026-11-10`; integrity checks passed. No record schema or infrastructure changes.
- Personal frontend: `dpl_5QwTwYbMZ5PtY2GPQQ4AqP3EGij6`; public demo: `dpl_2fBQN8aiZ2oTQtSZPnXCuZ9ypbvu`. Both production aliases are active.
- Hosted checks verified owner login, meal and ride previews, unknown-owner denial for food search, narrow layout, and public-demo save/Undo without API requests. No private meal or ride was created during hosted tests.
- The legacy food-search endpoint returned upstream 503 responses from the hosting network. The integration now uses the documented current `https://search.openfoodfacts.org/search` API, with sanitized plain-text queries and a fixed Canada filter. Live lookup through the personal app returned HTTP 200 and seven valid sourced products for a generic test query.
- Backend restart revokes existing web sessions; sign in again if prompted. Physical iPhone validation remains outstanding.


## Reading saved app data — December 2026

Coach can now retrieve app workouts, exercise sets/templates, meal/calorie history, weight logs, manual rides, workout schedules, food-day completeness, rotation and historical notes. Ask `Tell me about my Arms B workout 2026-12-08`. It searches the saved app records by name/template and exact local date, then reads actual exercises, loads, reps and completion flags. A date-only retry handles older names. Garmin is a separate source and is not required to retrieve lifting history.

Daily nutrition summaries multiply per-serving values by servings, retain unknown protein separately and distinguish partial logs from marked-complete days. Prior user/assistant messages and full configured profile/training/session plans are accessible through explicit read tools. Saved device fueling plans and cycling assignments, plus unsynced workout drafts, are supplied per request and labeled as plans or unsynced inputs. Unsaved import/review text and unrelated device storage are not uploaded as background context.

The personal Coach explains that relevant data is sent to the configured Groq provider when asked. Credentials, trusted-device access, Garmin tokens and arbitrary private files are never available as model tools. All routes retain owner authentication. App reads do not use the Garmin cache, so edits are visible immediately.

The Notes section, note entry fields and standalone note-import candidates have been removed from the UI. Workout/weight import remains available. Previously stored notes stay intact when other records are edited.

Reproducible verification: `pytest -q`, Ruff/mypy, demo/personal production builds, existing offline frontend checks, and `node web/check-coach-data-browser.mjs` against the local personal preview. The browser check intercepts all APIs using synthetic data; it covers fresh device context, unsynced drafts, excluded unrelated storage, removed Notes controls, historical-note preservation on edit and 320/390/1280px layouts. Existing food-history and Progress browser checks remain valid. Real-provider synthetic verification retrieves every exercise and set without modifying tracking records; production app-data lookup can be checked read-only without sending owner records to AI.
