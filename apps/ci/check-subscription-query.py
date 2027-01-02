"""Offline regression checks for the subscription lookup and schema constraints."""

import argparse
import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'src/server/database/Database/Implementation/LoginDatabase.cpp'
MIGRATION = ROOT / 'data/sql/updates/db_auth/2027_01_01_00.sql'
NOW = 1800000000


def subscription_query():
    source = SOURCE.read_text(encoding='utf-8')
    registrations = re.findall(
        r'PrepareStatement\(\s*LOGIN_SEL_ACCOUNT_SUBSCRIPTION\s*,\s*'
        r'((?:"[^"\\]*"\s*)+),\s*CONNECTION_\w+\s*\);',
        source,
    )
    if len(registrations) != 1:
        raise ValueError('Expected one subscription statement with plain C++ string literals')
    return ''.join(re.findall(r'"([^"\\]*)"', registrations[0]))


def sqlite_migration():
    """Translate only MySQL-specific metadata; keep the actual table constraints."""
    sql = MIGRATION.read_text(encoding='utf-8')
    sql = re.sub(r"\s+COMMENT\s+'[^']*'", '', sql)
    sql = re.sub(r'^\s*KEY\s+[^,\n]+,\s*$', '', sql, flags=re.MULTILINE)
    sql = sql.replace(' ON UPDATE CURRENT_TIMESTAMP', '')
    return re.sub(r'\)\s+ENGINE=[^;]+;', ');', sql)


class SubscriptionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys = ON')
        self.db.execute('CREATE TABLE account (id INTEGER PRIMARY KEY)')
        self.db.executemany('INSERT INTO account (id) VALUES (?)', [(1,), (2,)])
        self.db.executescript(sqlite_migration())
        self.db.create_function('UNIX_TIMESTAMP', 0, lambda: NOW)

    def apply_payment(self, provider, event_id, account_id, duration):
        # SQLite equivalent of the documented transactional MySQL upsert.
        with self.db:
            self.db.execute(
                'INSERT INTO account_subscription_payment_event (provider, event_id, account_id) VALUES (?, ?, ?)',
                (provider, event_id, account_id),
            )
            self.db.execute(
                'INSERT INTO account_subscription (account_id, expires_at, provider) VALUES (?, ?, ?) '
                'ON CONFLICT(account_id) DO UPDATE SET expires_at = MAX(expires_at, ?) + ?, provider = excluded.provider',
                (account_id, NOW + duration, provider, NOW, duration),
            )

    def expiry(self, account_id):
        return self.db.execute(
            'SELECT expires_at FROM account_subscription WHERE account_id = ?', (account_id,),
        ).fetchone()

    def test_distinct_renewals_extend_from_existing_expiry(self):
        self.apply_payment('stripe', 'first', 1, 600)
        self.apply_payment('stripe', 'second', 1, 300)
        self.assertEqual(self.expiry(1), (NOW + 900,))

    def test_duplicate_event_cannot_extend_expiry(self):
        self.apply_payment('stripe', 'first', 1, 600)
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply_payment('stripe', 'first', 1, 600)
        self.assertEqual(self.expiry(1), (NOW + 600,))

    def test_expired_renewal_starts_from_current_time(self):
        self.db.execute('INSERT INTO account_subscription (account_id, expires_at) VALUES (1, ?)', (NOW - 600,))
        self.apply_payment('stripe', 'renewal', 1, 300)
        self.assertEqual(self.expiry(1), (NOW + 300,))

    def test_duplicate_event_for_different_account_cannot_grant_access(self):
        self.apply_payment('stripe', 'first', 1, 600)
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply_payment('stripe', 'first', 2, 600)
        self.assertIsNone(self.expiry(2))
        self.assertEqual(self.expiry(1), (NOW + 600,))

    def test_provider_event_namespaces(self):
        self.apply_payment('stripe', 'same-id', 1, 600)
        self.apply_payment('paypal', 'same-id', 1, 300)
        self.assertEqual(self.expiry(1), (NOW + 900,))

    def test_failed_renewal_rolls_back_event(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.db:
                self.db.execute(
                    "INSERT INTO account_subscription_payment_event (provider, event_id, account_id) VALUES ('stripe', 'retry', 1)"
                )
                self.db.execute('INSERT INTO account_subscription (account_id, expires_at) VALUES (1, NULL)')
        self.apply_payment('stripe', 'retry', 1, 600)
        self.assertEqual(self.expiry(1), (NOW + 600,))

    def test_orphan_rows_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply_payment('stripe', 'orphan', 99, 600)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('INSERT INTO account_subscription (account_id, expires_at) VALUES (99, 0)')

    def test_account_delete_cascades_only_to_its_own_rows(self):
        self.apply_payment('stripe', 'first', 1, 600)
        self.apply_payment('stripe', 'second', 2, 600)
        with self.db:
            self.db.execute('DELETE FROM account WHERE id = 1')
        self.assertIsNone(self.expiry(1))
        self.assertEqual(self.expiry(2), (NOW + 600,))
        self.assertEqual(
            self.db.execute('SELECT account_id FROM account_subscription_payment_event').fetchall(), [(2,)],
        )

    def test_migration_replay_preserves_existing_rows(self):
        self.apply_payment('stripe', 'first', 1, 600)
        self.db.executescript(sqlite_migration())
        self.assertEqual(self.expiry(1), (NOW + 600,))
        self.assertEqual(
            self.db.execute('SELECT event_id FROM account_subscription_payment_event').fetchall(), [('first',)],
        )


class SubscriptionLookupTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.create_function('UNIX_TIMESTAMP', 0, lambda: NOW)
        self.db.execute(
            'CREATE TABLE account_subscription (account_id INTEGER PRIMARY KEY, expires_at INTEGER NOT NULL DEFAULT 0)'
        )
        self.db.executemany(
            'INSERT INTO account_subscription (account_id, expires_at) VALUES (?, ?)',
            [(1, NOW + 3600), (2, NOW - 1), (4, NOW), (5, NOW + 1), (6, 0)],
        )
        self.query = subscription_query()

    def lookup(self, account_id):
        return self.db.execute(self.query, (account_id,)).fetchall()

    def test_active(self):
        self.assertEqual(self.lookup(1), [(1,)])
        self.assertEqual(self.lookup(5), [(1,)])

    def test_expired(self):
        self.assertEqual(self.lookup(2), [])
        self.assertEqual(self.lookup(6), [])

    def test_missing_account(self):
        self.assertEqual(self.lookup(3), [])

    def test_exact_expiry(self):
        self.assertEqual(self.lookup(4), [])

    def test_renewal_and_revocation(self):
        self.db.execute('UPDATE account_subscription SET expires_at = ? WHERE account_id = 2', (NOW + 1,))
        self.assertEqual(self.lookup(2), [(1,)])
        self.db.execute('UPDATE account_subscription SET expires_at = ? WHERE account_id = 2', (NOW,))
        self.assertEqual(self.lookup(2), [])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mysql-prepare', action='store_true', help='Emit SQL that prepares the core lookup in MySQL')
    args = parser.parse_args()
    if args.mysql_prepare:
        # Hex encoding avoids quoting or shell interpolation of the query text.
        encoded = subscription_query().encode('utf-8').hex()
        print(f"SET @subscription_sql = CONVERT(X'{encoded}' USING utf8mb4);")
        print('PREPARE subscription_lookup FROM @subscription_sql;')
    else:
        unittest.main(argv=[__file__], verbosity=2)


if __name__ == '__main__':
    main()
