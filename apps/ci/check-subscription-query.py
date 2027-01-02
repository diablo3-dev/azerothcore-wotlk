"""Offline regression checks for the subscription lookup registered in LoginDatabase.cpp."""

import argparse
import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'src/server/database/Database/Implementation/LoginDatabase.cpp'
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
