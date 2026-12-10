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
        a._recent.clear()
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


    def test_visitor_limit_counts_only_new_tests(self):
        with mock.patch.object(a, 'fetch_test', return_value=PSI) as f, mock.patch.object(a, 'IP_LIMIT', 2):
            self.assertEqual(self.get('a.com').status_code, 200)
            self.assertEqual(self.get('b.com').status_code, 200)
            self.assertEqual(self.get('a.com').status_code, 200)  # cached, not counted
            self.assertEqual(self.get('c.com').status_code, 429)
        self.assertEqual(f.call_count, 2)

    def test_busy_when_all_slots_taken(self):
        with mock.patch.object(a, '_running', threading.BoundedSemaphore(1)):
            a._running.acquire()
            with mock.patch.object(a, 'fetch_test', return_value=PSI) as f:
                self.assertEqual(self.get().status_code, 503)
            f.assert_not_called()
            a._running.release()
            with mock.patch.object(a, 'fetch_test', return_value=PSI):
                self.assertEqual(self.get().status_code, 200)

    def test_odd_google_answer_is_502_without_python_detail(self):
        bad = {'lighthouseResult': {'categories': {'performance': {'score': 'x'}}, 'audits': {'x': {}}}}
        with mock.patch.object(a, 'fetch_test', return_value=bad):
            res = self.get()
        self.assertEqual((res.status_code, res.get_json()), (502, {'error': 'Unexpected answer from Google.'}))

    def test_nan_from_google_rejected(self):
        res = mock.MagicMock()
        res.__enter__.return_value.read.side_effect = [b'{"a": Infinity}', b'']
        with mock.patch.object(a, 'urlopen', return_value=res), self.assertRaises(a.TestError):
            a.fetch_test('https://example.com/', 'mobile')

    def test_security_headers(self):
        res = self.client.get('/')
        self.assertIn("frame-ancestors 'none'", res.headers['Content-Security-Policy'])
        self.assertEqual(res.headers['X-Content-Type-Options'], 'nosniff')


if __name__ == '__main__':
    unittest.main()
