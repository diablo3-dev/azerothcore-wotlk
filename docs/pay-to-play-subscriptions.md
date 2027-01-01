# Pay-to-play subscriptions

This fork supports an account-level paid-game-time expiry.

## How access is checked

- A normal SRP login is rejected when `account.subscription_end` is not later than the current Unix timestamp.
- Reconnect authentication applies the same check, so an expired account cannot bypass the policy with a reconnect.
- Accounts with a global GM level of `SEC_GAMEMASTER` or higher are exempt.
- A new account has no game time by default (`subscription_end = 0`).

The auth database update adds the `subscription_end` column. Apply pending auth database updates with the normal AzerothCore database updater before deploying the updated authserver.

## Granting or extending game time

The column stores a UTC Unix timestamp in seconds. For example, grant an account 30 days from now:

```sql
UPDATE account
SET subscription_end = GREATEST(subscription_end, UNIX_TIMESTAMP()) + 30 * 86400
WHERE username = 'ACCOUNT_NAME';
```

Set an account to expire immediately:

```sql
UPDATE account
SET subscription_end = UNIX_TIMESTAMP()
WHERE username = 'ACCOUNT_NAME';
```

Check an account:

```sql
SELECT username, FROM_UNIXTIME(subscription_end) AS expires_at,
       subscription_end > UNIX_TIMESTAMP() AS subscription_active
FROM account
WHERE username = 'ACCOUNT_NAME';
```

## Payment integration

This change deliberately does not process payments or store card details. Connect a website/payment provider to the auth database through a trusted server-side payment webhook. Only grant time after verifying the provider's signed payment event; make webhook handling idempotent and never trust a client-supplied amount, account name, or payment status. Use a database transaction when recording payment references and extending game time.

Do not expose database credentials or a direct subscription-update endpoint to game clients.
