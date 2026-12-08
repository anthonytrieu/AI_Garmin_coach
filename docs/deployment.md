# Deploy Garmin Coach

## Public demo on Vercel

Import `anthonytrieu/AI_Garmin_coach`; use root directory `web`, Vite framework, `npm run build`, output `dist`. The committed `web/vercel.json` supplies SPA fallback. Leave `VITE_APP_MODE` unset (demo is default). Do not add Garmin, Groq, password, or private-backend settings to this project. Deploy only after checking screenshots and demo network isolation.

## Private Railway backend

Railway remains the recovery host during the Render/Neon migration. The replacement
backend uses `DATABASE_URL` to select PostgreSQL for tracking, chats, and device access;
without it, local and Railway installations retain SQLite. Render refuses to start
without `DATABASE_URL`, and hosted services reject local authentication bypass.

For Render, use the Dockerfile, one process, the `free` web-service compute plan,
and `/healthz`. Keep the existing personal `COACH_ORIGIN` and Groq/weather settings.
Supply `DATABASE_URL` (pooled), `DATABASE_URL_UNPOOLED` (direct migration connection),
and `GARMIN_ENCRYPTION_KEY` through backend secrets. The encryption key must be backed
up separately. Private profile/plan/template files and Garmin tokens are encrypted
inside `coach.private_assets`; they do not depend on the container filesystem.
Garmin refreshes write through to encrypted storage, and stale writers cannot replace
a newer saved session. Never configure these secrets in Vercel or the public demo.

If interactive Garmin reauthentication is needed, load the private production backend
environment before running `garmin-setup`; it saves the replacement token session into
encrypted PostgreSQL storage as well as the owner-only local token directory. For example:
`.venv/bin/python -m dotenv -f /private/operations/production.env run -- .venv/bin/garmin-setup`.
Restart Render after provisioning so any cached Garmin client loads the replacement.

Link the requested Neon project with `neon init`, inspect `neon config plan`, and
run `neon deploy` to reconcile the PostgreSQL-only `neon.ts` and pull the private
local environment. Test a schema change on an isolated Neon branch first.
`scripts/import_railway_backup.py` imports only into an empty destination schema;
it compares all table values before committing and refuses existing owner data.
It preserves original JSON strings, date strings, revisions, mutation records,
conversation ordering, message IDs and autoincrement state, and device-token hashes.

```sh
.venv/bin/python scripts/import_railway_backup.py \
  --archive /private/backup-directory/railway-YYYY-MM-DD.enc \
  --key /private/key-directory/recovery.pem --env .env.local \
  --report /private/backup-directory/neon-verification.json
COACH_PG_TEST_ENV="$PWD/.env.local" .venv/bin/python -m pytest -q tests/test_postgres.py
npm run build
node --experimental-strip-types web/check-backend-wake.mjs
```

The integration tests require the `migration-rehearsal` branch and create/drop only
their own disposable schemas. API reads tolerate a bounded Render wake-up delay;
the device gate explains the wait. This retry helper never replays writes.
Keep Vercel forwarding on Railway until the replacement passes hosted checks and a
fresh final snapshot is imported after pausing new logs and chat messages.

Use the repository root and included Dockerfile. Infrastructure is defined in `.railway/railway.ts`; run `npm ci`, link the intended Railway project/service, and review `npm run infra:plan` before `npm run infra:apply`. Variables remain unmanaged and must be configured privately. Source deployment (`railway up`) is separate from infrastructure changes. One replica and one worker. Attach a persistent volume at `/data` before starting. Configure variables directly in Railway:

| Variable | Value |
| --- | --- |
| `GARMIN_COACH_ENV` | `production` |
| `COACH_ORIGIN` | Exact personal Vercel origin, e.g. `https://your-personal-project.vercel.app` (no trailing slash) |
| `GROQ_API_KEY` | Your Groq key, server only |
| `GROQ_MODEL` | `openai/gpt-oss-120b`, subject to account availability |
| `GARMIN_COACH_DATA` | `/data/coach` |
| `GARMINTOKENS` | `/data/garmin` |
| `GARMIN_COACH_PROFILE` | `/data/private/athlete.md` |
| `GARMIN_COACH_PLAN_DIR` | `/data/private/training` |
| `WEATHER_LATITUDE`, `WEATHER_LONGITUDE` | Your chosen forecast location |
| `WEATHER_TIMEZONE`, `WEATHER_LOCATION` | IANA timezone and display label |

Railway supplies `PORT`. Health check: `/healthz`. Local auth bypass is refused when Railway's environment marker exists. Never use `GARMIN_COACH_ENV=local` in hosted configurations. Keep private variables out of PR previews.

For Garmin provisioning, use an authenticated operator shell in the actual deployed container with its volume mounted, then run `garmin-setup` interactively and complete MFA. `railway run` locally is not a remote container shell and does not provision the hosted volume. Do not paste tokens into chat, commits or build logs. Place the owner's private profile and plans on the volume through a secure operator transfer; use `sessions.json` for structured sessions. On expiry, repeat interactive setup. There is no public Garmin-provisioning endpoint.

## Private Vercel frontend

Create a separate Vercel project with root `web`. Set `VITE_APP_MODE=personal`. Generate the private rewrite file using:

```sh
node scripts/configure-private-vercel.mjs https://YOUR-BACKEND.up.railway.app
```

This writes ignored `web/vercel.personal.json`. Deploy this project with Vercel CLI's `--local-config vercel.personal.json` from `web`, or use its equivalent project configuration. Do not replace the public demo's committed config. The generated config places `/api/:path*` forwarding before SPA fallback. Keep the private origin stable; update `COACH_ORIGIN` for a changed domain. No secrets are needed in the frontend.

## Required hosted smoke checks

1. `/healthz` returns only health status; direct Railway `/api/rides` and conversations return 401 anonymously.
2. A one-time setup link sets Secure/HttpOnly cookies. Reload and backend restart retain the session; logout and expiry deny access again.
3. A request with an incorrect Origin cannot log in, delete conversations, or send chat.
4. Test a full streamed coach reply through Vercel, including multiple tool rounds and provider timeout/quota errors.
5. Confirm Garmin reads work without exposing tokens, and chats survive backend restart. Restart should retain a trusted-device session.
6. Confirm demo traffic never calls `/api` or external providers.

Hosted owner login/logout, cookie flags, origin rejection, and a short live Groq streamed reply passed on November 5, 2026. After interactive reauthentication, a live Garmin ride read returned HTTP 200 through the private frontend. A live Garmin tool-assisted Groq response also completed. A backend restart preserved the synthetic chat and Garmin access and revoked the previous web session. Long-running proxy timeouts, volume restore, and broader model quality remain unverified. The application imposes a 100-second overall reply timeout; platform proxy limits may be lower. Shorten the request budget if deployment tests require it.

## Costs and data

Check current [Railway pricing](https://railway.com/pricing), [Vercel Hobby terms](https://vercel.com/docs/plans/hobby), and [Groq limits](https://console.groq.com/docs/rate-limits) before activation. Existing Railway workspace credits may be shared with other apps. The code does not enable billing or paid fallback. The Groq key's account must itself remain on the intended plan.

Groq receives bounded chat history, athlete/plan context and selected tool results. Review [data controls](https://console.groq.com/docs/your-data), including exceptions for reliability and abuse monitoring; do not interpret a free API as a privacy guarantee.

## Backup, restore and rollback

Use Railway volume backups before changes. For a portable SQLite backup, use SQLite's backup API in an authenticated operator shell; do not copy a database while a write may be in progress. Back up Garmin tokens and private profile/plan files through secure storage with restrictive permissions. Never attach these backups to GitHub issues/releases.

Test restore in an isolated private environment: restore the volume data, start the same compatible application revision, log in again, and verify chat history and Garmin access. Roll back code via the previous Railway deployment and Vercel deployment; preserve the volume. This release preserves the existing transcript schema. Avoid running a future incompatible schema migration without a backup and tested rollback.

### Portable encrypted backup before the Render/Neon migration

`scripts/railway_backup.py` takes online SQLite backup-API snapshots of `tracking.db`,
`chat.db`, and `auth.db` over the authenticated Railway operator connection. It also
captures Garmin tokens, private templates/profile/plans, historical recovery files,
the deployed Python source, and private application configuration. It encrypts the
archive in the container with AES-256-GCM and wraps its random key with RSA-OAEP.
Only the public encryption key travels to Railway; the recovery private key stays
on the operator computer. Temporary plaintext is deleted when the command completes.
The script requires `cryptography` in both Python environments and a logged-in Railway CLI.
If Railway is asleep, wake its health endpoint before opening the operator SSH connection.

Keep the encrypted archive and recovery key outside the repository, in separate
owner-only directories. Use a new output filename for every backup:

```sh
umask 077
.venv/bin/python scripts/railway_backup.py \
  --railway /absolute/path/to/railway \
  --project YOUR_PROJECT_ID --service YOUR_SERVICE_ID \
  --key /private/key-directory/recovery.pem \
  --output /private/backup-directory/railway-YYYY-MM-DD.enc
```

An absent key is generated with owner-only permissions. The script decrypts locally
into a disposable directory, checks every file checksum, restores all three databases
using SQLite's backup API, and compares schemas and all table values (including mutation
history and autoincrement state). It checks SQLite integrity and foreign keys, then
loads tracking and complete conversation history through the captured deployed readers.
It also checks that an unknown device session is rejected. No provider requests are made.
The adjacent `.verification.json` report contains counts and hashes, without record contents.

Repeat verification independently without contacting Railway:

```sh
.venv/bin/python scripts/railway_backup.py --verify-only \
  --key /private/key-directory/recovery.pem \
  --output /private/backup-directory/railway-YYYY-MM-DD.enc
```

The first encrypted production backup and local restore verification passed on
December 7, 2026. This is a rehearsal snapshot taken while writes remained enabled;
the final transfer still requires a fresh backup after pausing writes. Keep Railway
and Vercel forwarding in place until PostgreSQL persistence, refreshed Garmin tokens,
authentication, and Render restart/sleep behavior pass replacement-host checks.
The local restore check does not prove live Garmin login or a Render/Neon migration.

Protect the recovery key separately from any shared archive, and retain an additional
copy under owner control. Losing the key makes the encrypted archive unrecoverable.
After a disaster restore, revoke all restored trusted-device sessions/setup links
before issuing new links, as described in [device access](device-access.md). During
the planned migration, preserve the current access records and cookie configuration
to retain the existing device-login system.

### Regular Neon exports and restore verification

`scripts/postgres_backup.py` uses the direct database URL and a repeatable-read
snapshot shared with `pg_dump`. The dump is encrypted with the recovery public key.
Verification decrypts it, creates a random `coach_restore_*` database on the same
branch, runs `pg_restore`, compares every table value, decrypts all private assets,
and drops only that temporary database. The live application schema stays unchanged.
PostgreSQL's `pg_dump` and `pg_restore` must be installed; on this Mac they are in
`/opt/homebrew/opt/libpq/bin`. Use a client version at least as new as the server.

```sh
.venv/bin/python scripts/postgres_backup.py \
  --env /private/operations/production.env --require-branch production \
  --key /private/key-directory/recovery.pem \
  --output-directory /private/backup-directory
```

The production environment file and encryption keys must be stored separately from
the archive directory and restricted to the owner. Each run creates a uniquely named
encrypted archive and verification report. No archives are automatically deleted.
The daily local scheduled task requires this checkout and the private operations
files to remain available, with the computer and desktop app running.

### Rollback after new PostgreSQL entries

Pause new entries and coach messages before any rollback. Take a fresh verified
PostgreSQL backup, then run `scripts/export_rollback_snapshot.py` to create a portable,
encrypted SQLite recovery archive from the current PostgreSQL snapshot:

```sh
.venv/bin/python scripts/export_rollback_snapshot.py \
  --env /private/operations/production.env \
  --key /private/key-directory/recovery.pem \
  --output /private/backup-directory/rollback-YYYY-MM-DD.enc
```

This export preserves all tracking/mutation values, device-token hashes, conversation
row ordering, message IDs and sequence state, and current private assets. It verifies
all source-to-SQLite table values and a local restore through the application readers.
It does not modify Railway. With Railway stopped, securely restore these current
databases and private files to its volume, compare contents and test the retained
Railway code, then switch Vercel forwarding and resume logging. Switching only the
frontend to the old Railway data would omit entries created after the migration.

## Current release

- Public synthetic demo: https://garmin-coach-demo.vercel.app
- Private owner app: https://garmin-coach-personal.vercel.app
- Backend health: https://garmin-coach-api-dfgt.onrender.com/healthz
- Production storage is Neon PostgreSQL. The Render service uses the Free web-service
  compute plan. Railway and its original volume are retained for recovery; its
  previous health URL is https://coach-api-production-a667.up.railway.app/healthz.
- The December 7, 2026 transfer compared all source tracking/chat/device tables and
  private assets before commit. Hosted checks passed authenticated data and Garmin
  reads, anonymous rejection, wrong-Origin rejection, coach streaming through Vercel,
  mobile history/copy/charts and meal/weight saves, and restart/redeploy persistence.
  A confirmed inactivity shutdown and subsequent Vercel wake retained data and device
  access. One observed wake took about 14 seconds; future wake times can vary.
- Daily encrypted exports and full restore verification are scheduled locally for
  3 a.m. America/Vancouver. The computer and desktop app must be running. Encryption
  keys and the private production environment are stored separately from archives,
  outside the repository. Current owner-device access is preserved; Google sign-in
  and Neon Auth are not enabled by this migration.
- Password login has been removed; `COACH_PASSWORD` is unused. Issue device links through an authenticated operator shell: `python -m garmin_coach.web.access create-link --label "Owner phone"`. Treat its output as a private credential and open it only on your own device. See [device access](device-access.md).
- Garmin tokens, athlete profile and training plans were transferred to the private volume with explicit owner approval. Files use owner-only permissions. Refresh rejected Garmin sessions using `garmin-setup`, then securely replace the volume tokens.
- The selected model is `openai/gpt-oss-120b`, confirmed available via this account's Models API. The initial Llama model was unavailable. Model availability and quotas can change; consult [Groq models](https://console.groq.com/docs/models). No billing or paid fallback was enabled.
- Rotate the Groq key shared in chat and replace `GROQ_API_KEY` directly in Railway.
