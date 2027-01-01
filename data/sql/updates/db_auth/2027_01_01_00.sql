-- Pay-to-play subscription state for account-level world-entry checks.
-- Website payment handlers must update this table only after verifying a
-- completed payment with PayPal/Stripe server-side APIs or signed webhooks.
CREATE TABLE IF NOT EXISTS `account_subscription` (
  `account_id` INT UNSIGNED NOT NULL,
  `expires_at` BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT 'Unix UTC timestamp; access valid while expires_at > current time',
  `provider` VARCHAR(16) NOT NULL DEFAULT 'manual' COMMENT 'manual, paypal, or stripe',
  `provider_subscription_id` VARCHAR(128) DEFAULT NULL,
  `updated_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`account_id`),
  KEY `idx_account_subscription_expiry` (`expires_at`),
  CONSTRAINT `fk_account_subscription_account`
    FOREIGN KEY (`account_id`) REFERENCES `account` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Idempotency ledger: persist provider event IDs before applying subscription
-- changes so webhook retries cannot extend a subscription twice.
CREATE TABLE IF NOT EXISTS `account_subscription_payment_event` (
  `provider` VARCHAR(16) NOT NULL,
  `event_id` VARCHAR(128) NOT NULL,
  `account_id` INT UNSIGNED NOT NULL,
  `processed_at` TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`provider`, `event_id`),
  KEY `idx_subscription_payment_account` (`account_id`),
  CONSTRAINT `fk_subscription_payment_account`
    FOREIGN KEY (`account_id`) REFERENCES `account` (`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
