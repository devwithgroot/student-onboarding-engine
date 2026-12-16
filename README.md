# Alcovia: Zero-Touch Student Onboarding & Engagement Engine

After a successful payment (a Razorpay webhook) or a manual trial grant, a student moves through these steps with no staff involvement:

1. The parent gets a registration link.
2. The app download link is sent.
3. The student installs the app and logs in for the first time.
4. The student answers an adaptive questionnaire.
5. The student is onboarded.

If a step stalls, the engine sends reminders, but only between 08:00 and 20:00 IST. After 3 reminder rounds it escalates to the student's CRO. Once onboarded, the student's daily study log is monitored. An admin panel shows every student, message and job, and lets staff act on them.

## Run it

```
docker compose up --build
```

Open http://localhost:5173. Demo logins:
- Admin: `admin@alcovia.test` / `admin123`
- CRO: `priya.cro@alcovia.test` / `cro123`

**Demo controls** (admin only, and only when `DEMO_MODE=true`) let you fast-forward the shared business clock, send signed payment webhooks through the real endpoint, replay or conflict them, inject provider faults, and simulate an app install or login. They also show a mock inbox of everything "sent". Nothing external is called and no keys are needed.

## Tests

| What | Command |
| --- | --- |
| Backend (84 tests, real Postgres) | `docker compose up -d db`, then in `backend/`: `TEST_DATABASE_URL=postgresql+psycopg://alcovia:alcovia@localhost:5432/alcovia_test pytest` |
| Frontend unit and component tests (22) | `cd frontend && npm test` |
| End-to-end (3, Playwright, against the running stack; resets demo data) | `cd frontend && npx playwright test` |
| CI | `.github/workflows/ci.yml` runs lint, `alembic check`, pytest, typecheck, vitest, build and e2e |

## Architecture

The system is a modular monolith: a FastAPI API and a separate worker process, sharing one PostgreSQL database. There is no Redis or broker. Postgres itself is the job queue and the notification outbox, with rows claimed using `FOR UPDATE SKIP LOCKED` and leases.

**Duplicate protection:**
- Unique webhook event ids, plus a payload hash so a conflicting replay is detected.
- Unique provider payment ids, and a payment status never moves backwards.
- An idempotency key on every notification, also passed to the provider.
- Idempotency keys on admin actions.
- Partial unique indexes on pending jobs and open attention items.

**Concurrency:** every stage change locks the enrollment row, and a message is re-checked against the student's current stage right before sending.

**Delivery:** up to 3 attempts per channel with backoff, then fallback to the next channel (WhatsApp → SMS, plus email).

**Restarts:** `docker compose restart worker` is safe. A crash mid-send is reclaimed after the lease expires.

**Settings:** reminder interval, quiet hours, retry limits and message templates can all be edited in the admin panel.

**Questionnaire:**
- It is a versioned rule graph (no AI).
- Publishing is blocked if the graph has broken references, loops, unreachable questions or contradictory rules.
- Students keep the version they started with.

## Assumptions and exclusions

- Payments, SMS, WhatsApp and email are mocked. In the mock provider:
  - Numbers starting `+91000…` are invalid.
  - Emails at `@bounce.test` bounce.
- The APK install and login are simulated. The student app at `/app` uses the same endpoints a real app would.
- Delivery is at-least-once to the provider, with deduplication by idempotency key. True exactly-once delivery is impossible across a network.
- Parent links are hashed, expire, and are single-use. Logs mask phone numbers and email addresses.
- Not production-hardened: no real SSO or secrets management, and not deployed anywhere.

The Loom walkthrough outline is in [docs/loom-walkthrough.md](docs/loom-walkthrough.md).
