# Alcovia: Zero-Touch Student Onboarding & Engagement Engine

After a payment webhook or a manual trial grant, students are guided through parent registration, app install, first login and an adaptive questionnaire, with no staff involvement. Stalled steps get reminders and escalate to the CRO. Once onboarded, missed daily study logs are followed up.

## Run

```
docker compose up --build
```

Open http://localhost:5173 and log in as `admin@alcovia.test` / `admin123` (CRO: `priya.cro@alcovia.test` / `cro123`). Use **Demo controls** to fast-forward time, simulate payments, app events and provider failures.

**Hosted demo:** https://student-onboarding-engine.vercel.app. Reviewer logins are shared privately. It runs on free Vercel and Render plans, so the first request after 15 idle minutes takes about a minute. See [docs/deployment.md](docs/deployment.md) for the setup and free-tier limits.

## Architecture

The stack is FastAPI, PostgreSQL and SQLAlchemy/Alembic, with a separate worker process and a React/TypeScript admin panel. PostgreSQL is also the job queue and notification outbox. There is no Redis or message broker.

## Reliability

- **Idempotency:** duplicate webhooks, payments, messages and admin actions are de-duplicated through unique keys.
- **Retries:** failed sends are retried with backoff, then fall back to another channel.
- **Scheduling:** reminders and jobs are stored in the database, deferred out of quiet hours (8 PM–8 AM IST), and escalate after 3 rounds.
- **Restart safety:** the worker can be restarted safely; pending work resumes.

## Assumptions and limitations

- **Mocked:** Razorpay, SMS, WhatsApp and email. No external services or keys are needed.
- **Simulated:** APK install and student login.
- **Questionnaire:** rule-based, versioned and validated before publishing. No AI.
- **Delivery:** at-least-once, with de-duplication.
- **Not production-ready:** local only, and not deployed.

## Testing

Backend tests (pytest, real PostgreSQL), frontend unit tests (Vitest) and Playwright end-to-end tests are included. GitHub Actions runs them, plus linting and builds, on every push.
