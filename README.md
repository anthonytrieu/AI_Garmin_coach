# Garmin Coach

A cycling dashboard and AI coach that turns Garmin activity data into understandable training context. Explore ride details, weekly load, recovery trends, a flexible schedule, and a timed fueling planner.

**[Try the public demo](https://garmin-coach-demo.vercel.app)** — synthetic data, no account or API key required. The personal app has authenticated, single-owner Garmin/Groq integration; it is deployed separately from the public demo.

![Synthetic training dashboard](docs/screenshots/dashboard.png)

## Try locally

Node.js 22+ and npm:

```sh
cd web
npm ci
npm run dev
```

Open the URL Vite prints. Demo mode is the default: no backend, Garmin credentials, or paid AI service is needed. The dataset has a fixed June 17, 2026 reference date so the schedule remains useful. Coach replies in the demo are clearly labeled authored examples. Use **Reset demo** to clear saved demo tracking, schedules and fueling plans.

## What it demonstrates

- React/TypeScript dashboard with ride streams, zones, training trends, and recovery data.
- Scheduling sessions around availability, with browser-local persistence.
- Deterministic fueling calculations and printable plans.
- A FastAPI backend sharing normalized, read-only Garmin tools with an MCP server.
- Groq coaching with streamed responses, validated tools, bounded requests, caching, and persistent SQLite/PostgreSQL conversation history.
- Separate public-demo and private-data paths, server-enforced owner sessions, and deployment configuration for Vercel/Render/Neon.

## Manual tracking

The new phone-first screens add workout templates, editable per-set logging, custom exercises and workouts, recoverable drafts, simple calorie/protein meals, reviewed history imports, gym scheduling, pound weigh-ins, bike minutes, and template-first exercise history. Today, Train, Schedule, Progress and Coach form the navigation; cycling tools remain accessible from Train. Basic tracking works without AI.

See [tracking setup and validation](docs/tracking.md) for private template provisioning, storage, draft recovery and backup/restore. Public examples are synthetic. The private app and public demo share the mobile tracking UI. Actual iPhone Safari validation remains pending.

Coach supports confirmed meal and ride logging, sourced food matches, packaged-food search, retained review drafts, duplicate checks and Undo. See [Coach logging and nutrition sources](docs/coach-logging.md) for supported requests and coverage limits.

## Architecture

```mermaid
flowchart LR
  Visitor --> Demo[Vercel public demo]
  Demo --> Fixtures[Synthetic browser data]
  Owner --> Personal[Vercel personal frontend]
  Personal -->|same-origin API proxy| API[Render FastAPI + owner sessions]
  API --> Garmin[Garmin Connect read-only tools]
  API --> Groq[Groq API]
  API --> Database[Neon PostgreSQL: tracking, chats, device access and encrypted private assets]
```

The demo does not contact the private API or AI provider. Personal endpoints require authentication even when accessed directly on Render. Trusted devices remain signed in for 90 days, including through backend restarts, and are revoked on logout. The app supports one backend process and one owner. Render Free can sleep; the device gate explains the wake-up wait. SQLite remains available for local use and Railway recovery.

## Personal setup

Python 3.12+:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
```

See [.env.example](.env.example) for configuration. Environment files are **not loaded automatically**: export the variables or configure them in the hosting dashboard. Keep secrets out of `VITE_*` variables, which are public build inputs.

For an explicitly local session:

```sh
export GARMIN_COACH_ENV=local
.venv/bin/garmin-setup
.venv/bin/garmin-coach-web
```

In another terminal, run `cd web && VITE_APP_MODE=personal npm run dev`. Local mode binds the application entry point to loopback and intentionally bypasses owner login. Never expose this mode publicly. Hosted mode requires an HTTPS `COACH_ORIGIN` and operator-issued device access. Render also requires `DATABASE_URL` and `GARMIN_ENCRYPTION_KEY`.

Private athlete context defaults to `.local/athlete.md`; private plans to `.local/training/`, with `sessions.json` for the schedule. Start from the synthetic examples in `training/`. These private paths are ignored by Git. Garmin setup supports MFA; tokens are kept outside the public source.

## Deployment and validation

- [Deployment guide](docs/deployment.md): Vercel demo/personal projects, Render/Neon, secrets, retained Railway recovery, verified encrypted backups and rollback.
- [Architecture and tradeoffs](docs/architecture.md)
- [Privacy review](docs/privacy-review.md): scan scope and unresolved history exposure.
- [Project roadmap](PROJECT_PLAN.md): current progress and remaining work.
- [Walkthrough](docs/walkthrough.md)

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check src tests
.venv/bin/python -m mypy
cd web && npm run build && npm run lint
```

Tests use fixtures and mocked services, not real credentials. The demo adapter test exercises its data routes with network access forbidden. Browser checks cover visible navigation and interactions. No fabricated performance claims are used.

## Limits and data handling

Garmin integration uses the unofficial `python-garminconnect` library; upstream changes or rate limits can break it. Strava and workout uploads are not implemented. Coaching is advisory and must distinguish measured facts from interpretation; missing recovery data is not a readiness score.

The private coach sends your question, a bounded recent transcript, configured athlete/plan context, and selected Garmin tool results to Groq. It does not send Garmin login tokens. Review [Groq data controls](https://console.groq.com/docs/your-data) before enabling it. Free-tier quotas vary; the app reports exhaustion rather than switching to a paid provider. Hosting can still incur charges. Model quality and hosted streaming need live validation with the owner's configured accounts.

No license has been selected yet; public source visibility does not itself grant an open-source license.
