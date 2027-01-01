-- Pay-to-play subscriptions. Zero means no active game time.
ALTER TABLE `account`
    ADD COLUMN `subscription_end` BIGINT UNSIGNED NOT NULL DEFAULT 0
    COMMENT 'Unix timestamp when paid game time expires';
