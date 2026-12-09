# Architecture and engineering decisions

## Shared data boundary

`client.py` is the Garmin library boundary. `normalize.py` converts provider payloads to explicit units and preserves unavailable values. The MCP server and HTTP API reuse the same functions, avoiding conflicting calculations across interfaces. Read-only scope excludes uploads and edits.

## Public demo

`web/src/lib/mode.ts` selects the build mode. Every ordinary build defaults to synthetic data; `VITE_APP_MODE=personal` explicitly selects the authenticated API. The demo uses generated data and authored coaching examples, with no anonymous AI usage. Dates are anchored to a reference week. It is independently deployable without a Python server.

## Owner authentication

The single-owner server uses FastAPI/Starlette middleware and random opaque device sessions. Setup uses single-use, expiring private links, issued by an operator or another trusted device. Links carry the credential in a URL fragment, which the frontend removes immediately; redemption requires an explicit button and a same-origin POST. Only SHA-256 token hashes are stored in a separate owner-only `auth.db` on the persistent volume. Link consumption and session creation are atomic.

Remembered devices expire after 90 days and survive deployment/restart. Secure/HttpOnly/SameSite=Strict cookies remain host-only under `/api`; logout revokes the database session. Ten devices and twenty outstanding links are allowed; redemption is limited to five attempts/minute per process. Additional-device links expire in 15 minutes; operator links default to 24 hours. Password login is removed. The operator can revoke every device/link with `python -m garmin_coach.web.access revoke-all`.

This is a temporary single-owner access mechanism, not a multi-user identity platform. Future Google/account sign-in should use a maintained identity provider and per-user data authorization. See [device access](device-access.md).


## AI boundary

Groq's streaming chat-completions endpoint uses explicitly allowlisted read-only app and Garmin functions. Pydantic validates arguments and rejects unknown fields. App tools search revisioned tracking records by kind, dates, workout/template identity and exercise text; read exact fields, sets and paginated text; summarize logged calories/protein, training status and manual ride minutes; and retrieve configured profile/plans and previous chat statements. Deleted records are excluded. Per-serving nutrition, unknown measurements, completion flags, equipment and weight conventions stay explicit. Assistant messages and device plans are not evidence of completed training.

App reads are always fresh. Garmin schemas load on demand to keep ordinary app questions below the provider's context allowance; only Garmin results use the bounded two-minute cache. There are at most six provider rounds and two calls per round, a 28,000-character request guard, 6,000-character tool responses, bounded history/output and a 100-second overall timeout. Large records expose explicit paths and pagination. No model tool writes records, opens arbitrary files/URLs, or reads access credentials or Garmin tokens. Logging still requires the existing UI review/confirmation.

Each personal chat request includes only the current local calendar date and explicitly selected device training fields: saved fuel plans, cycling assignments and any unsynced workout draft. These are request-scoped, labeled device-only, and fetched by the model only when relevant. Other localStorage keys are excluded. Invalid/oversized device state is labeled unavailable instead of being mistaken for an empty plan. The public demo never submits private context or calls AI.

Synchronous reads run in threads. A coroutine timeout ends waiting but cannot forcibly kill an already-running library request. The app serializes chat and protects conversation deletion during an active response. Dashboard requests can run concurrently. Context variables prevent device state from leaking between requests.

## Persistence

The hosted private app uses Neon PostgreSQL for tracking, transcripts, trusted-device sessions and encrypted private assets. Garmin refreshes survive Render restarts; the encryption key remains a separate backend secret. SQLite remains available for local use. Render Free's filesystem is not persistent. See the deployment/recovery instructions for encrypted exports and restore verification. Browser-local schedule/fuel state remains device-specific and is not a server backup.

Notes controls and the standalone Progress Notes section are removed. Existing notes remain in storage, exports and historical workout copy text; removing UI fields never clears old annotations when another field is edited. Past notes can still provide context to Coach.

## Configuration and tradeoffs

Private athlete context, training plans and forecast location are runtime configuration. Public synthetic examples cannot reveal real Garmin data. Vercel external rewrites keep cookies and streaming same-origin; hosted end-to-end validation remains required before claiming production readiness.

The app uses a small single-owner backend and one managed PostgreSQL database. A multi-user version would need isolated Garmin accounts, per-user persistence, durable sessions, fair-use limits and a different database design.
