# Run with: python3 -m unittest discover test
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import app as a  # noqa: E402

PSI = {'lighthouseResult': {'categories': {'performance': {'score': 0.5}}, 'audits': {'x': {}}}}


class CacheTest(unittest.TestCase):
    def setUp(self):
        a.cache.clear()
        a._key_locks.clear()
        self.client = a.app.test_client()

    def get(self, url='example.com'):
        return self.client.get('/api/report', query_string={'url': url, 'device': 'mobile'})

    def test_same_test_runs_once_and_locks_are_dropped(self):
        calls = []

        def slow(url, device):
            calls.append(url)
            time.sleep(0.1)
            return PSI
        with mock.patch.object(a, 'fetch_test', slow):
            threads = [threading.Thread(target=self.get) for _ in range(4)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(len(calls), 1)
        self.assertEqual(a._key_locks, {})

    def test_failure_not_cached_and_lock_dropped(self):
        with mock.patch.object(a, 'fetch_test', side_effect=a.TestError('nope', 504)):
            self.assertEqual(self.get().status_code, 504)
        self.assertEqual((a.cache, a._key_locks), ({}, {}))

    def test_cache_expires_and_is_capped(self):
        with mock.patch.object(a, 'fetch_test', return_value=PSI) as f, mock.patch.object(a, 'CACHE_MAX', 2):
            for host in ('a.com', 'b.com', 'c.com'):
                self.assertEqual(self.get(host).status_code, 200)
            self.assertEqual(list(a.cache), ['mobile|https://b.com/', 'mobile|https://c.com/'])
            self.get('c.com')
            self.assertEqual(f.call_count, 3)  # cache hit
            with mock.patch.object(a, 'CACHE_TTL_S', 0):
                self.get('c.com')
            self.assertEqual(f.call_count, 4)  # expired, tested again


if __name__ == '__main__':
    unittest.main()
