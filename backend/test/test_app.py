# Run with: .venv/bin/python -m unittest discover backend/test   (needs Flask, so use the venv)
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import app as a  # noqa: E402
import config  # noqa: E402
import runners as r  # noqa: E402

PSI = {'lighthouseResult': {'categories': {'performance': {'score': 0.5}}, 'audits': {'x': {}}}}


class CacheTest(unittest.TestCase):
    def setUp(self):
        a.cache.clear()
        a._key_locks.clear()
        a._recent.clear()
        a._open_batches.clear()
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

    def test_too_many_waiting_for_one_link_is_busy(self):
        a._key_locks['mobile|https://example.com/'] = [threading.Lock(), a.MAX_WAITERS + 1]
        with mock.patch.object(a, 'fetch_test', return_value=PSI) as f:
            self.assertEqual(self.get().status_code, 503)
        f.assert_not_called()
        self.assertEqual(a._key_locks['mobile|https://example.com/'][1], a.MAX_WAITERS + 1)  # not counted

    def test_visitor_limit_counts_ipv6_by_56(self):
        with mock.patch.object(a, 'IP_LIMIT', 1):
            self.assertTrue(a.allow('2001:db8::1'))
            self.assertFalse(a.allow('2001:db8::2'))  # same /64
            self.assertFalse(a.allow('2001:db8:0:ff::1'))  # another /64 in the same /56
            self.assertTrue(a.allow('2001:db8:0:100::1'))
            self.assertTrue(a.allow('::ffff:1.2.3.4'))  # IPv4 seen through IPv6 counts as itself
            self.assertTrue(a.allow('::ffff:1.2.3.5'))
            self.assertFalse(a.allow('1.2.3.4'))

    def test_busy_when_all_slots_taken(self):
        with mock.patch.object(a, '_running', threading.BoundedSemaphore(1)):
            a._running.acquire()
            with mock.patch.object(a, 'fetch_test', return_value=PSI) as f:
                self.assertEqual(self.get().status_code, 503)
            f.assert_not_called()
            a._running.release()
            with mock.patch.object(a, 'fetch_test', return_value=PSI):
                self.assertEqual(self.get().status_code, 200)

    def test_busy_does_not_count_against_visitor_limit(self):
        with mock.patch.object(a, '_running', threading.BoundedSemaphore(1)), mock.patch.object(a, 'IP_LIMIT', 1):
            a._running.acquire()
            self.assertEqual(self.get('a.com').status_code, 503)
            a._running.release()
            with mock.patch.object(a, 'fetch_test', return_value=PSI):
                self.assertEqual(self.get('a.com').status_code, 200)

    def test_waiters_share_a_failure_instead_of_testing_again(self):
        def slow_fail(url, device):
            time.sleep(0.1)
            raise a.TestError('nope', 504)
        codes = []
        with mock.patch.object(a, 'fetch_test', side_effect=slow_fail) as f:
            threads = [threading.Thread(target=lambda: codes.append(self.get().status_code)) for _ in range(3)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual((f.call_count, codes), (1, [504, 504, 504]))
        self.assertEqual(a._key_locks, {})
        with mock.patch.object(a, 'fetch_test', return_value=PSI):
            self.assertEqual(self.get().status_code, 200)  # a later request tests again

    def test_batch_row_waits_while_busy(self):
        answers = [a.TestError(a.BUSY, 503), PSI]
        with mock.patch.object(a, 'fetch_test', side_effect=answers), mock.patch.object(a, 'BATCH_RETRY_S', 0.01):
            res = self.client.post('/api/batch', json={'urls': 'a.com'})
            last = json.loads(res.get_data(as_text=True).splitlines()[-1])
        self.assertEqual(last['rows'][0]['score'], 50)

    def test_batch_row_crash_becomes_error_row(self):
        with mock.patch.object(a, 'fetch_test', return_value=PSI), mock.patch.object(a, 'batch_row', side_effect=RuntimeError):
            res = self.client.post('/api/batch', json={'urls': 'a.com'})
            last = json.loads(res.get_data(as_text=True).splitlines()[-1])
        self.assertIn('Something went wrong', last['rows'][0]['error'])

    def test_odd_google_answer_is_502_without_python_detail(self):
        bad = {'lighthouseResult': {'categories': {'performance': {'score': 'x'}}, 'audits': {'x': {}}}}
        with mock.patch.object(a, 'fetch_test', return_value=bad):
            res = self.get()
        self.assertEqual((res.status_code, res.get_json()), (502, {'error': 'The test gave an unexpected answer.'}))

    def test_nan_from_google_rejected(self):
        res = mock.MagicMock()
        res.__enter__.return_value.read.side_effect = [b'{"a": Infinity}', b'']
        with mock.patch.object(r, 'urlopen', return_value=res), self.assertRaises(a.TestError):
            a.fetch_test('https://example.com/', 'mobile')

    def test_batch_streams_dedupes_and_sorts(self):
        def fake(url, device):
            score = {'https://slow.com/': 0.2, 'https://fast.com/': 0.95}[url]
            return {'lighthouseResult': {'categories': {'performance': {'score': score}}, 'audits': {'x': {}}}}
        with mock.patch.object(a, 'fetch_test', fake), mock.patch.object(a, 'BATCH_LIMIT', 3):
            res = self.client.post('/api/batch', json={'urls': 'fast.com\nnot-a-link\nfast.com slow.com extra.com', 'device': 'mobile'})
            events = [json.loads(line) for line in res.get_data(as_text=True).splitlines()]
        self.assertEqual(len(events), 4)  # start + one per finished test
        self.assertTrue(all(r['pending'] and r['label'] == '…' for r in events[0]['rows']))
        self.assertEqual([e['finished'] for e in events], [False, False, False, True])
        last = events[-1]
        self.assertEqual(last['status'], '3 of 3 tested · 2 lines skipped (repeats or over 3)')
        self.assertEqual(last['rows'][2]['label'], 'Could not test')
        self.assertEqual([(r['input'], r.get('score')) for r in last['rows']], [('slow.com', 20), ('fast.com', 95), ('not-a-link', None)])
        self.assertIn('does not look like a website link', last['rows'][2]['error'])

    def test_batch_open_at_once_is_capped_per_visitor(self):
        with mock.patch.object(a, 'fetch_test', return_value=PSI):
            open_ = [self.client.post('/api/batch', json={'urls': 'a.com'}, buffered=False) for _ in range(a.BATCH_OPEN_MAX)]
            self.assertTrue(all(res.status_code == 200 for res in open_))
            self.assertEqual(self.client.post('/api/batch', json={'urls': 'a.com'}).status_code, 429)
            open_[0].close()  # visitor left or the batch ended: the slot is free again
            open_[0] = self.client.post('/api/batch', json={'urls': 'a.com'})
            self.assertEqual(open_[0].status_code, 200)
            [res.close() for res in open_]
        self.assertEqual(a._open_batches, {})

    def test_batch_rejects_empty_and_bad_device(self):
        self.assertEqual(self.client.post('/api/batch', json={'urls': '  '}).status_code, 400)
        self.assertEqual(self.client.post('/api/batch', json={'urls': 'a.com', 'device': 'tv'}).status_code, 400)
        self.assertEqual(self.client.post('/api/batch', data='x').status_code, 400)
        self.assertEqual(self.client.post('/api/batch', json={'urls': ['a.com']}).status_code, 400)

    def test_local_devices_run_lighthouse_not_google(self):
        with mock.patch.object(a, 'run_lighthouse', return_value=PSI) as lh, mock.patch.object(a, 'fetch_test') as g:
            res = self.client.get('/api/report', query_string={'url': 'example.com', 'device': 'tablet'})
        self.assertEqual((res.status_code, res.get_json()['device']), (200, 'tablet'))
        lh.assert_called_once_with('https://example.com/', 'tablet')
        g.assert_not_called()

    def test_lighthouse_refuses_private_addresses(self):
        with mock.patch.object(r.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('10.0.0.5', 0))]), \
                mock.patch.object(r.subprocess, 'Popen') as run, self.assertRaises(a.TestError) as err:
            a.run_lighthouse('https://intranet.example.com/', 'tablet')
        self.assertEqual(err.exception.status, 400)
        run.assert_not_called()

    def test_lighthouse_page_load_failure_is_plain_english(self):
        def fake_run(args, **kw):
            path = next(x for x in args if x.startswith('--output-path=')).split('=', 1)[1]
            with open(path, 'w') as f:
                json.dump({'runtimeError': {'code': 'CHROME_INTERSTITIAL_ERROR'}}, f)
            proc = mock.MagicMock(returncode=1)
            proc.communicate.return_value = (None, b'')
            return proc
        with mock.patch.object(r.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', ('93.184.215.14', 0))]), \
                mock.patch.object(r.os.path, 'exists', return_value=True), mock.patch.object(r.subprocess, 'Popen', fake_run), \
                self.assertRaisesRegex(a.TestError, 'could not open that website'):
            a.run_lighthouse('https://example.com/', 'small-phone')
        self.assertTrue(r._local_running.acquire(blocking=False))  # slot given back
        r._local_running.release()

    def test_region_test_runs_on_worker_and_is_cached_apart(self):
        with mock.patch.dict(a.REGIONS, {'Tokyo': 'https://tokyo.example'}), \
                mock.patch.object(a, 'fetch_remote', return_value=PSI) as remote, mock.patch.object(a, 'fetch_test', return_value=PSI) as g:
            res = self.client.get('/api/report', query_string={'url': 'example.com', 'device': 'mobile', 'region': 'Tokyo'})
            self.get()
            bad = self.client.get('/api/report', query_string={'url': 'example.com', 'region': 'Mars'})
            batch = self.client.post('/api/batch', json={'urls': 'a.com', 'region': ['Tokyo']})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.get_json()['meta'].endswith('tested on a phone from Tokyo'))
        self.assertIn('other locations', res.get_json()['field']['note'])
        remote.assert_called_once_with('https://example.com/', 'mobile', 'Tokyo')
        g.assert_called_once()  # the plain test is not served from the Tokyo cache
        self.assertEqual((bad.status_code, batch.status_code), (400, 400))

    def test_worker_needs_token(self):
        with mock.patch.object(a, 'WORKER_TOKEN', ''):
            self.assertEqual(self.client.post('/api/lighthouse', json={}).status_code, 404)
        with mock.patch.object(a, 'WORKER_TOKEN', 's3cret'), mock.patch.object(a, 'run_lighthouse', return_value=PSI) as lh:
            no = self.client.post('/api/lighthouse', json={'url': 'a.com', 'device': 'desktop'}, headers={'Authorization': 'Bearer nope'})
            ok = self.client.post('/api/lighthouse', json={'url': 'a.com', 'device': 'desktop'}, headers={'Authorization': 'Bearer s3cret'})
        self.assertEqual((no.status_code, ok.status_code, ok.get_json()), (403, 200, PSI))
        lh.assert_called_once_with('https://a.com/', 'desktop')

    def test_worker_error_reaches_visitor(self):
        err = r.HTTPError('u', 503, 'busy', {}, mock.MagicMock())
        err.read = lambda *x: b'{"error": "Snappy is busy."}'
        with mock.patch.dict(a.REGIONS, {'Tokyo': 'https://tokyo.example'}), mock.patch.object(r, 'urlopen', side_effect=err), \
                self.assertRaisesRegex(a.TestError, 'busy') as caught:
            a.fetch_remote('https://a.com/', 'mobile', 'Tokyo')
        self.assertEqual(caught.exception.status, 503)

    def test_parse_regions_keeps_only_safe_urls(self):
        with mock.patch('sys.stderr'):
            got = config.parse_regions('Tokyo=https://t.example/, Bad=http://b.example, Here=http://localhost:9000,junk,'
                                  'Empty=https://, Q=https://q.example/?x, V6=https://[::1, Q2=https://q.example?,'
                                  'F=https://f.example#, P=https://p.example:abc, P2=https://p.example:99999,'
                                  'U=https://u:p@u.example, S=https://s.example/a b, N=https://n.example/é,'
                                  'Z=https://z.example:0, D=https://., H=https://-, H2=https://x..example,'
                                  'H3=https://-x.example, Tokyo=https://other.example, V6L=http://[::1]:9,'
                                  'FQ=https://fq.example., I=https://exämple.com')
        self.assertEqual(got, {'Tokyo': 'https://t.example', 'Here': 'http://localhost:9000', 'V6L': 'http://[::1]:9',
                               'FQ': 'https://fq.example.', 'I': 'https://exämple.com'})

    def test_worker_setup_faults_and_redirects_hide_details_and_token(self):
        err = r.HTTPError('u', 404, 'nf', {}, mock.MagicMock())
        err.read = lambda *x: b'{"error": "Not found."}'
        with mock.patch.dict(a.REGIONS, {'Tokyo': 'https://tokyo.example'}), mock.patch.object(r, 'urlopen', side_effect=err) as op, \
                self.assertRaisesRegex(a.TestError, 'Could not reach the test computer in Tokyo'):
            a.fetch_remote('https://a.com/', 'mobile', 'Tokyo')
        req = op.call_args[0][0]
        self.assertNotIn('Authorization', req.headers)  # urllib copies only these onto a redirect
        self.assertTrue(req.unredirected_hdrs['Authorization'].startswith('Bearer '))

    def test_garbled_worker_answer_is_unreachable_not_500(self):
        with mock.patch.dict(a.REGIONS, {'Tokyo': 'https://tokyo.example'}), \
                mock.patch.object(r, 'urlopen', side_effect=r.HTTPException('IncompleteRead')), \
                self.assertRaisesRegex(a.TestError, 'Could not reach the test computer in Tokyo'):
            a.fetch_remote('https://a.com/', 'mobile', 'Tokyo')

    def test_error_body_cut_off_is_a_friendly_error_not_500(self):
        def cut(*x):
            raise r.HTTPException('IncompleteRead')
        err = r.HTTPError('u', 503, 'busy', {}, mock.MagicMock())
        err.read = cut
        with mock.patch.dict(a.REGIONS, {'Tokyo': 'https://tokyo.example'}), mock.patch.object(r, 'urlopen', side_effect=err), \
                self.assertRaisesRegex(a.TestError, 'Could not reach the test computer in Tokyo'):
            a.fetch_remote('https://a.com/', 'mobile', 'Tokyo')
        with mock.patch.object(r, 'urlopen', side_effect=err), self.assertRaises(a.TestError):
            a.fetch_test('https://a.com/', 'mobile')

    def test_security_headers(self):
        res = self.client.get('/')
        self.assertIn("frame-ancestors 'none'", res.headers['Content-Security-Policy'])
        self.assertEqual(res.headers['X-Content-Type-Options'], 'nosniff')


if __name__ == '__main__':
    unittest.main()
