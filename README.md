# StudyQue — Backend

Flask API behind [StudyQue](https://studyque-ai.vercel.app): turn
lecture audio and study material into transcripts, summaries, explanations,
quizzes, flashcards, tests, oral exams, AI chat over your material, and PDF
exports.

Live: **https://studyque-backend.vercel.app**

## Quotas and plans

Usage is tracked in memory per Firebase UID (resets on cold start /
redeploy; per-instance on Vercel). Only successful (2xx) responses
consume quota. Over-quota responses are `429` JSON with
`retry_after_seconds` and a `Retry-After` header.

| Limit | Free | Pro |
|---|---|---|
| AI generation calls/day | 5 | 150 |
| Transcription minutes/day | 20 | 280 |
| Feedback messages/hour | 10 | 10 |

The plan is read from Firestore `users/{uid}` field `plan` (`"free"` or
`"pro"`; missing/invalid → `"free"`). If Firestore is unavailable the
plan lookup fails safe to free limits — never unlimited. A global rate
limit of 120 requests/minute per client IP applies to all `/api/*`
except `/api/test`.

## Billing (free-only for now)

The product is **free** until the owner wires up Stripe. The billing
endpoints exist so payments can be switched on later **without a code
change**: set the three `STRIPE_*` env vars in Vercel and they start
working. Until then:

- `POST /api/billing/checkout` (auth required) returns `503`
  `"Billing is not configured"` and makes **no** Stripe call. When
  configured it creates a Stripe Checkout session for the Pro monthly
  price (`STRIPE_PRICE_PRO_MONTHLY`) and returns `checkout_url` /
  `session_id`. Optional JSON body: `success_url`, `cancel_url`
  (defaults point at the production frontend dashboard).
- `POST /api/billing/webhook` (called by Stripe, no Firebase auth —
  the Stripe signature is verified with `STRIPE_WEBHOOK_SECRET`)
  returns `503` while the secret is unset and `400` on a bad signature.
  On `checkout.session.completed`,
  `customer.subscription.updated` and `customer.subscription.deleted`
  it sets `users/{uid}` `plan` to `"pro"` / `"free"` and stores
  `stripeCustomerId`.

No Stripe key, price ID or webhook secret is hardcoded anywhere.

## License

MIT — see [LICENSE](LICENSE).
