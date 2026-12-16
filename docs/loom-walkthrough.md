# Loom walkthrough outline (about 10–12 minutes)

## 1. Demo (about 6 minutes)

Before starting, run `docker compose up --build` and log in as admin. Keep **Demo controls** and **Students** open in two tabs.

1. **Dashboard.** Point out the business clock, the quiet-hours badge and the "worker online" badge. Explain that every number is computed live from the database.
2. **Trigger.** In Demo controls, choose *Simulate successful payment* for ENR-DEMO01.
   - This sends a signed `payment.captured` webhook through the real endpoint.
   - The student page now shows the stage *Parent registration*.
   - The outbox shows WhatsApp and email to the parent, plus an email to the CRO.
3. **Idempotency.** Use *Replay identical webhook* (reported as a duplicate), then *Conflicting payload* (rejected and flagged). Show that no second set of messages was sent.
4. **Parent form.** Open the link from the mock inbox and submit invalid input to show validation. Then submit valid details and show the stage advance to *App install*. Reload the link to show it is single-use ("Already completed").
5. **Reminders and quiet hours.**
   - Set the clock to 14:00 on a new student and pay.
   - Click *Jump to next scheduled event* twice.
   - Reminder 1 goes out at 18:00. Reminder 2 would be due at 22:00 but is shown as *moved out of quiet hours* and goes out at 08:00.
6. **Escalation.** Keep jumping until reminder round 3 has passed. Show the *Needs attention* item and the CRO email. Reminders then stop.
7. **Failure and fallback.**
   - Inject a *temporary* WhatsApp fault for 2 sends, and show the retries with backoff and eventual success.
   - Inject a *permanent* fault and show the fallback to SMS.
   - Pay for ENR-DEMO04 (invalid number) and show that the phone channels are skipped and an *invalid contact* attention item is raised.
8. **Admin actions.**
   - Pause automation and show messages held. Resume.
   - Use *Resend current step* (protected by an idempotency key, so double-clicking is safe).
   - Retry a failed notification. Resolve an attention item. Edit contacts.
9. **App and questionnaire.**
   - Use *First login → open student app*.
   - Answer "No" to competitive exams: the exam questions are skipped.
   - The student reaches *Onboarded*.
10. **Questionnaire editor.** Create a draft, add a rule that creates a loop, and show the live error that blocks publishing. Fix it and publish v2. Explain that students already in progress stay on v1.
11. **Engagement (Stage 6).** Jump to the next 18:00 with no study log. Show the student nudge, then the parent follow-up 90 minutes later, then the escalation after 3 misses. Submit a log in the app and show that the escalation auto-resolves.
12. **Settings.** Change the reminder interval from 4h to 2h and show that pending reminder jobs are re-timed. Edit a template and show that a typo in a placeholder is rejected.
13. **Crash safety.** Stop the worker with `docker compose stop worker`, then pay. The dashboard shows *worker offline* and work queueing up. Run `docker compose start worker` and show everything drains exactly once.

## 2. Reasoning (about 4 minutes)

- **Why Postgres as the queue and outbox.** State changes and the messages they cause are written in one transaction, so a crash can't produce "stage advanced but no message" or the reverse. There are fewer moving parts than with Redis or Celery. `SKIP LOCKED` plus leases makes it safe to run several workers.
- **Idempotency at every boundary.**
  - Webhook event id plus a payload hash.
  - Payment id, with a status that never moves backwards.
  - A notification idempotency key that is also passed to the provider.
  - Admin action keys.
  - Partial unique indexes for pending jobs and open attention items.
  - Exactly-once delivery is impossible across a network. This design is at-least-once with deduplication, and it says so.
- **Correctness under races.** Every transition locks the enrollment row. A message is re-checked against the current stage just before sending, so a reminder never goes out after the parent has registered.
- **Quiet hours defer, never drop.** Retries, reminders and policy changes are all re-placed into the next send window.
- **Rules, not an LLM, for the questionnaire.** It is deterministic, explainable to parents and auditors, and validated before publishing (references, loops, reachability, contradictions). It is versioned so no in-progress student sees a changing questionnaire. An LLM could later help *authors* draft questions, but never decide routing at runtime.

## 3. Metrics I would watch

- Payment → registration conversion.
- Registration → first-login conversion.
- Average time to onboard.
- Escalation rate.
- Manual intervention rate.
- Delivery success rate, and how many messages were recovered by a retry versus a fallback.
- Queue lag.
- Daily study-log rate.

All of these are on the dashboard.

## 4. Scaling to 10k students

- **Load is small.** About 10k active students × a few messages per day is a few requests per second.
- **The first bottleneck is the provider, not the database.** WhatsApp and SMS rate limits and throughput would bind first. Fixes: per-channel rate limiting in the dispatcher, and spreading the 08:00 burst of deferred reminders.
- **Next: the reminder spike at 08:00.** Overnight deferrals all come due at once. Fix by jittering, plus more worker replicas, which is safe because of `SKIP LOCKED`.
- **Then: table growth.** Partition or archive the delivery-attempt and notification tables, and keep the partial indexes on "pending" rows small.
- **Later:** split the read-heavy admin queries onto a replica. Only move to a dedicated broker if throughput really needs it.
