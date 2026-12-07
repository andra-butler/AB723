"""Focused tests for database commands and append-only recovery."""

import os
import tempfile
import time
import unittest

from kvstore import CommandError, Database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.temp_dir.name, "data.db")
        self.database = Database(self.path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_set_overwrite_and_replay(self):
        self.assertEqual(self.database.execute("SET key first"), ["OK"])
        self.database.execute("SET key last")
        self.assertEqual(self.database.execute("GET key"), ["last"])

        restarted = Database(self.path)
        self.assertEqual(restarted.execute("GET key"), ["last"])

    def test_mset_mget_delete_and_range(self):
        self.database.execute("MSET c three a one b two")
        self.assertEqual(self.database.execute("MGET b missing a"), ["two", "", "one"])
        self.assertEqual(self.database.execute('RANGE "" b'), ["a", "b", "END"])
        self.assertEqual(self.database.execute("DEL b"), ["1"])
        self.assertEqual(self.database.execute("EXISTS b"), ["0"])

    def test_transactions_abort_and_commit(self):
        self.database.execute("BEGIN")
        self.database.execute("SET temporary value")
        self.assertEqual(self.database.execute("GET temporary"), ["value"])
        self.database.execute("ABORT")
        self.assertEqual(self.database.execute("GET temporary"), [""])

        self.database.execute("BEGIN")
        self.database.execute("SET committed value")
        self.database.execute("COMMIT")
        restarted = Database(self.path)
        self.assertEqual(restarted.execute("GET committed"), ["value"])

    def test_expiration(self):
        self.database.execute("SET short lived")
        self.database.execute("EXPIRE short 1")
        self.assertEqual(self.database.execute("TTL short"), ["0"])
        time.sleep(1.05)
        self.assertEqual(self.database.execute("GET short"), [""])
        self.assertEqual(self.database.execute("TTL short"), ["-2"])

    def test_hash_list_counters_and_flush(self):
        self.database.execute("HSET profile name Ada")
        self.database.execute("HSET profile city Paris")
        self.assertEqual(self.database.execute("HGET profile name"), ["Ada"])
        self.assertEqual(
            self.database.execute("HGETALL profile"), ["name Ada", "city Paris"]
        )

        self.database.execute("LPUSH items first")
        self.database.execute("RPUSH items second")
        self.assertEqual(
            self.database.execute("LRANGE items 0 -1"), ["first", "second"]
        )
        self.assertEqual(self.database.execute("LPOP items"), ["first"])
        self.assertEqual(self.database.execute("INCR count"), ["1"])
        self.assertEqual(self.database.execute("DECR count"), ["0"])

        self.database.execute("FLUSHDB")
        self.assertEqual(self.database.execute("EXISTS profile"), ["0"])
        self.assertEqual(self.database.execute("EXISTS items"), ["0"])
        self.assertEqual(self.database.execute("EXISTS count"), ["0"])

    def test_invalid_operation_does_not_write(self):
        with self.assertRaises(CommandError):
            self.database.execute("MSET key")
        self.database.execute("SET not-a-number abc")
        with self.assertRaises(CommandError):
            self.database.execute("INCR not-a-number")
        self.assertEqual(self.database.execute("GET not-a-number"), ["abc"])


if __name__ == "__main__":
    unittest.main()
