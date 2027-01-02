# Pay-to-play subscriptions

This branch adds the AzerothCore enforcement point and the auth-database schema for account subscriptions.

## Behaviour

- Accounts can authenticate and reach character selection as usual.
- On each character world-entry request, the world server checks `account_subscription.expires_at > UNIX_TIMESTAMP()`.
- Missing or expired subscriptions are denied world entry with a renewal message.
- GM accounts (security level GM or higher) bypass the check.
- The world server is authoritative. Hiding a website button or checking expiry only in the website is not access control.

## Database installation

Apply `data/sql/updates/db_auth/2027_01_01_00.sql` to the AzerothCore auth database (`acore_auth`). Back up the database first.

To grant an initial subscription manually:

```sql
INSERT INTO account_subscription (account_id, expires_at, provider)
VALUES (123, UNIX_TIMESTAMP() + 30 * 86400, 'manual')
ON DUPLICATE KEY UPDATE expires_at = GREATEST(expires_at, VALUES(expires_at)),
                        provider = VALUES(provider);
```

Replace 123 with the numeric `account.id`. Never use an untrusted website-supplied account ID without verifying ownership.

## Existing website: PayPal and Stripe integration contract

No website source/framework exists in this repository, so this change does not invent or deploy checkout pages or credentials. Integrate the following server-side flow into your existing website:

1. Require an authenticated website user and map that user to the AzerothCore `account.id` using your existing account-linking mechanism.
2. Create checkout sessions on the server using configured PayPal/Stripe credentials. Keep secret keys in environment variables or a secret manager, never in browser code or this repository.
3. Store the pending provider checkout/subscription ID against the verified account in your website's own order records.
4. Accept PayPal webhooks and Stripe webhooks over HTTPS. Verify each provider's signature using the official SDK before trusting the event. Do not activate access from a browser redirect or client callback.
5. For a verified successful payment/renewal event, begin a DB transaction; insert the provider event ID into `account_subscription_payment_event` (unique key makes retries idempotent); only if the insert is new, extend expiry from `GREATEST(expires_at, UNIX_TIMESTAMP()) + purchased_duration_seconds` (or set a plan-defined absolute expiry), set provider and provider subscription ID, then commit.
6. Handle refunds, chargebacks, cancellations and subscription payment failures explicitly according to your published policy. For a cancellation at period end, retain access through the paid-through timestamp. For immediate revocation/refund, set `expires_at = UNIX_TIMESTAMP()`. Never trust event payloads until signature and provider-side status are verified.
7. Reconcile subscriptions periodically against each provider API to recover missed webhooks.

### Subscription extension

Within the same transaction as the idempotency-ledger insert, use a parameterized update that adds the trusted plan duration (in seconds) to `GREATEST(expires_at, UNIX_TIMESTAMP())`. If no subscription row exists, insert one with `UNIX_TIMESTAMP() + duration_seconds`. Derive duration from the server-side plan catalogue, not from a client request.

## Configuration and testing

There are no payment secrets or website URLs in the core. Build and test the worldserver after applying the migration. Verify: no row denies entry; future expiry permits entry; expiry equal to or earlier than current UTC time denies entry; GM bypass works. Test webhook signature failures, duplicate event delivery, payment failure, cancellation, refund and chargeback in provider sandbox environments.

### Offline verification

Run `python3 apps/ci/check-subscription-query.py` from the repository root to exercise the exact prepared lookup against a temporary SQLite fixture. It covers active, expired, missing and exact-expiry rows, account isolation, renewal and revocation. It needs only Python 3 and does not modify a real database.

The dedicated `Fork CI` workflow also prepares the same query against MySQL 8.4 and checks the migration and payment-event uniqueness. The offline test does not validate MySQL-specific DDL, C++ compilation, GM bypass or in-game login behaviour; those still require their respective runtime checks.

## Files changed

- `src/server/game/Handlers/CharacterHandler.cpp`: subscription check immediately before character load.
- `src/server/database/Database/Implementation/LoginDatabase.h` and `LoginDatabase.cpp`: prepared subscription lookup statement.
- `data/sql/updates/db_auth/2027_01_01_00.sql`: subscription and idempotency tables.
