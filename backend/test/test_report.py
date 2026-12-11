# Run with: python3 -m unittest discover test
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import report as r  # noqa: E402

IMG = 'data:image/jpeg;base64,AAAA'

# Trimmed-down shape of a real PageSpeed Insights answer (Lighthouse 12).
PSI = {
    'id': 'https://example.com/',
    'loadingExperience': {'metrics': {
        'LARGEST_CONTENTFUL_PAINT_MS': {'percentile': 3100, 'category': 'AVERAGE'},
        'CUMULATIVE_LAYOUT_SHIFT_SCORE': {'percentile': 5, 'category': 'FAST'},
    }},
    'lighthouseResult': {
        'finalDisplayedUrl': 'https://example.com/',
        'fetchTime': '2026-12-10T10:00:00.000Z',
        'configSettings': {'formFactor': 'mobile'},
        'categories': {
            'performance': {'score': 0.62, 'auditRefs': [
                {'id': 'largest-contentful-paint', 'group': 'metrics'},
                {'id': 'render-blocking-insight', 'group': 'insights'},
                {'id': 'unused-javascript', 'group': 'diagnostics'},
                {'id': 'some-new-check', 'group': 'diagnostics'},
                {'id': 'passing-check'},
                {'id': 'info-only'},
            ]},
            'accessibility': {'score': 0.91},
            'seo': {'score': None},
        },
        'audits': {
            'largest-contentful-paint': {'numericValue': 4200, 'score': 0.3},
            'cumulative-layout-shift': {'numericValue': 0.04, 'score': 1},
            'server-response-time': {'numericValue': 1200, 'score': 0},
            'render-blocking-insight': {'id': 'render-blocking-insight', 'title': 'Render blocking', 'score': 0, 'scoreDisplayMode': 'metricSavings', 'metricSavings': {'FCP': 900, 'LCP': 900}, 'description': 'Fix it. [Learn more](https://x.y)'},
            'unused-javascript': {'id': 'unused-javascript', 'title': 'Reduce unused JS', 'score': 0.5, 'scoreDisplayMode': 'metricSavings', 'details': {'overallSavingsMs': 300}},
            'some-new-check': {'id': 'some-new-check', 'title': 'A brand new check', 'score': 0.2, 'scoreDisplayMode': 'numeric'},
            'passing-check': {'id': 'passing-check', 'title': 'Fine', 'score': 1, 'scoreDisplayMode': 'binary'},
            'info-only': {'id': 'info-only', 'title': 'Info', 'score': 0, 'scoreDisplayMode': 'informative'},
            'screenshot-thumbnails': {'details': {'items': [{'timing': 300, 'data': IMG}, {'timing': 600, 'data': 'javascript:alert(1)'}]}},
            'final-screenshot': {'details': {'data': IMG}},
            'largest-contentful-paint-element': {'details': {'type': 'list', 'items': [{'type': 'table', 'items': [{'node': {'nodeLabel': 'Hero photo', 'snippet': '<img src="a.jpg">'}}]}]}},
            'layout-shifts': {'details': {'items': [{'node': {'nodeLabel': 'Banner', 'snippet': '<div class="ad">'}, 'score': 0.03}]}},
            'resource-summary': {'details': {'items': [
                {'resourceType': 'total', 'label': 'Total', 'requestCount': 5, 'transferSize': 3000},
                {'resourceType': 'image', 'label': 'Image', 'requestCount': 3, 'transferSize': 2000},
                {'resourceType': 'script', 'label': 'Script', 'requestCount': 2, 'transferSize': 1000},
                {'resourceType': 'font', 'label': 'Font', 'requestCount': 0, 'transferSize': 0},
            ]}},
            'network-requests': {'details': {'items': [
                {'url': 'https://example.com/b.js', 'networkRequestTime': 50, 'networkEndTime': 80, 'transferSize': 10, 'resourceType': 'Script'},
                {'url': 'https://example.com/', 'networkRequestTime': 0, 'networkEndTime': 40, 'transferSize': 20, 'resourceType': 'Document'},
                {'url': 'https://example.com/never-finished', 'networkRequestTime': 10},
            ]}},
            'third-party-summary': {'details': {'items': [{'entity': 'Google Analytics', 'transferSize': 500, 'blockingTime': 20}, {'entity': {'text': 'Old shape'}, 'transferSize': 900}]}},
        },
    },
}


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.s = r.summarize(PSI)

    def test_summarize_plain_numbers(self):
        s = self.s
        self.assertEqual((s['score'], s['rating'], s['device']), (62, 'ok', 'mobile'))
        self.assertEqual(s['subscores'], [{'name': 'Easy for everyone to use', 'score': 91, 'rating': 'good'}])
        m = {x['name']: x for x in s['metrics']}
        self.assertEqual((m['Main content appears']['value'], m['Main content appears']['rating']), ('4.2 s', 'poor'))
        self.assertEqual(m['Things jump around']['value'], 'Hardly at all')
        self.assertEqual(m['Server answers in']['rating'], 'ok')
        self.assertFalse(s['field']['wholeSite'])
        self.assertEqual([x['value'] for x in s['field']['metrics']], ['3.1 s', 'Hardly at all'])
        self.assertRegex(s['field']['note'], 'visited this page')

    def test_view_ready_text(self):
        s = self.s
        self.assertEqual(s['verdict'], 'Okay, but visitors notice the wait.')
        self.assertEqual(s['meta'], 'https://example.com/ · tested on a phone')
        self.assertEqual(s['otherDevices'], [{'device': 'desktop', 'label': 'A computer'}, {'device': 'tablet', 'label': 'A tablet'},
                                             {'device': 'small-phone', 'label': 'A small phone'}])
        self.assertEqual(s['metrics'][0]['ratingWords'], 'slow')
        self.assertEqual((s['filmstrip'][0]['label'], s['filmstrip'][0]['alt']), ('300 ms', 'Screen at 300 ms'))
        self.assertEqual([t['impact'] for t in s['tips']], ['Could save about 1.8 s', 'Could save about 300 ms', ''])
        self.assertEqual(s['tips'][0]['technical'], 'Render blocking. Fix it. Learn more')
        self.assertEqual([(w['percent'], w['detail']) for w in s['weight']], [(100, '2 KB · 3 files'), (50, '1 KB · 2 files')])
        self.assertEqual(s['weightNote'], '3 KB in 5 files. Under 2 MB is good for phones.')
        q = s['requests']
        self.assertEqual([(x['name'], x['left'], x['width'], x['duration']) for x in q],
                         [('example.com/', 0, 50, '40 ms'), ('example.com/b.js', 62.5, 37.5, '30 ms')])
        self.assertEqual(s['timelineEnd'], '0 s to 80 ms')
        self.assertEqual([x['kind'] for x in q], ['document', 'script'])
        self.assertEqual((s['scoreLabel'], s['tipsNote'], s['culpritsNote'], s['timelineNote']), ('62', '', '', ''))
        self.assertEqual((s['thirdParties'][1]['size'], s['thirdParties'][1]['blockingTime']), ('1 KB', '20 ms'))
        self.assertEqual(r.batch_row(s), {'score': 62, 'scoreLabel': '62', 'rating': 'ok', 'lcp': '4.2 s', 'tbt': 'n/a', 'cls': 'Hardly at all'})

    def test_no_field_data_still_has_note(self):
        s = r.summarize({'lighthouseResult': {'categories': {'performance': {}}, 'audits': {'x': {}}}})
        self.assertEqual((s['field']['metrics'], s['verdict']), ([], 'We could not score this page.'))
        self.assertEqual((s['scoreLabel'], s['tipsNote'], s['culpritsNote'], s['timelineNote']),
                         ('?', 'Nothing major to fix. Nice work.', 'No single piece stands out. Good.', 'No timeline available for this test.'))
        self.assertRegex(s['field']['note'], 'not have enough visitor data')

    def test_device_from_caller_and_no_visitor_data_off_google(self):
        s = r.summarize({'lighthouseResult': {'categories': {'performance': {}}, 'audits': {'x': {}}}}, 'tablet')
        self.assertEqual((s['device'], s['meta'].endswith('tested on a tablet')), ('tablet', True))
        self.assertNotIn('tablet', [d['device'] for d in s['otherDevices']])
        self.assertRegex(s['field']['note'], 'only with phone and computer')

    def test_jump_words(self):
        self.assertEqual([r.jump_words(0.3, x) for x in ('good', 'ok', 'poor', 'none')], ['Hardly at all', 'A little', 'A lot', '0.30'])
        self.assertEqual(r.jump_words(None, 'none'), 'n/a')  # missing CLS is unknown, not 0.00

    def test_tips(self):
        tips = self.s['tips']
        self.assertEqual([t['id'] for t in tips], ['render-blocking-insight', 'unused-javascript', 'some-new-check'])
        self.assertRegex(tips[0]['plain'], 'stop the page from showing')
        self.assertEqual(tips[0]['detail'], 'Fix it. Learn more')
        self.assertEqual(tips[2]['plain'], 'A brand new check')

    def test_only_safe_images(self):
        self.assertEqual(len(self.s['filmstrip']), 1)
        self.assertEqual(self.s['finalShot'], IMG)

    def test_culprits_weight_timeline_third_parties(self):
        s = self.s
        self.assertEqual(s['culprits'][0]['nodes'], [{'label': 'Hero photo', 'snippet': '<img src="a.jpg">'}])
        self.assertEqual(s['culprits'][1]['nodes'][0]['label'], 'Banner')
        self.assertEqual([w['label'] for w in s['weight']], ['Image', 'Script'])
        self.assertEqual((s['totalBytes'], s['totalRequests']), (3000, 5))
        self.assertEqual([q['url'] for q in s['requests']], ['https://example.com/', 'https://example.com/b.js'])
        self.assertEqual([t['name'] for t in s['thirdParties']], ['Old shape', 'Google Analytics'])

    def test_lighthouse_13_insights(self):
        # Lighthouse 13 dropped largest-contentful-paint-element and third-party-summary.
        psi = {'lighthouseResult': {
            'categories': {'performance': {'score': 0.4}},
            'audits': {
                'lcp-breakdown-insight': {'details': {'type': 'list', 'items': [
                    {'type': 'table', 'items': [{'label': 'Time to first byte', 'duration': 13}]},
                    {'type': 'node', 'nodeLabel': 'Hero', 'snippet': '<img src="h.jpg">'},
                ]}},
                'third-parties-insight': {'details': {'type': 'table', 'items': [
                    {'entity': 'Small', 'transferSize': 10, 'mainThreadTime': 5},
                    {'entity': 'Ads', 'transferSize': 900, 'mainThreadTime': 97.5},
                ]}},
            },
        }}
        s = r.summarize(psi)
        self.assertEqual([c['nodes'] for c in s['culprits']], [[{'label': 'Hero', 'snippet': '<img src="h.jpg">'}]])
        self.assertEqual(s['thirdParties'][0], {'name': 'Ads', 'bytes': 900, 'blocking': 97.5, 'size': '1 KB', 'blockingTime': '98 ms'})

    def test_total_without_counts_falls_back_to_sum(self):
        psi = {'lighthouseResult': {'categories': {'performance': {}}, 'audits': {'resource-summary': {'details': {'items': [
            {'resourceType': 'total'}, {'resourceType': 'image', 'label': 'Image', 'requestCount': 2, 'transferSize': 700}]}}}}}
        s = r.summarize(psi)
        self.assertEqual((s['totalBytes'], s['totalRequests']), (700, 2))

    def test_rejects_broken_answer(self):
        with self.assertRaisesRegex(ValueError, 'Unexpected answer'):
            r.summarize({})
        for junk in ([1], {'lighthouseResult': 'x'}, {'lighthouseResult': {'audits': [1], 'categories': {'performance': {}}}}):
            with self.assertRaisesRegex(ValueError, 'Unexpected answer'):
                r.summarize(junk)

    def test_normalize_url(self):
        self.assertEqual(r.normalize_url('example.com'), 'https://example.com/')
        self.assertEqual(r.normalize_url('example.com:8080/a'), 'https://example.com:8080/a')
        self.assertEqual(r.normalize_url('  http://shop.example.com/a?b=1 '), 'http://shop.example.com/a?b=1')
        self.assertEqual(r.normalize_url('example.com.'), 'https://example.com./')
        self.assertEqual(r.normalize_url('8.8.8.8'), 'https://8.8.8.8/')
        self.assertEqual(r.normalize_url('example.com/a#top'), 'https://example.com/a')  # an anchor only scrolls
        self.assertEqual(r.normalize_url('example.com/#/pricing'), 'https://example.com/#/pricing')  # hash route
        self.assertEqual(r.normalize_url('example.com/#!/pricing'), 'https://example.com/#!/pricing')
        # Look-alike and invisible characters in the name map to the real name.
        self.assertEqual(r.normalize_url('\uff45xample.com'), 'https://example.com/')
        self.assertEqual(r.normalize_url('exa\u00admple.com'), 'https://example.com/')
        self.assertEqual(r.normalize_url('b\u00fccher.de'), 'https://xn--bcher-kva.de/')
        for bad in ('', 'hello', 'ftp://example.com', 'javascript:alert(1)', 'mailto:a@b.com', None,
                    '.', '.com', 'a..b', 'example.com:0', 'http://user:pw@example.com', 'http://example.com\\@evil.com',
                    '127.0.0.1', 'http://10.0.0.1/', 'http://169.254.169.254/latest', 'ex\x00ample.com',
                    'example.com/\x7f', 'example.com/' + 'a' * 2048,
                    # Browsers read these as 127.0.0.1; this machine's resolver may not (macOS: 0177 -> 177).
                    '0177.0.0.1', 'http://0x7f.1/', '127.1', 'example.0x10', '8.8.8.8.'):
            self.assertIsNone(r.normalize_url(bad), bad)

    def test_friendly_error_and_formatting(self):
        self.assertRegex(r.friendly_error(429), 'daily test limit')
        self.assertRegex(r.friendly_error(500, 'Lighthouse returned error: FAILED_DOCUMENT_REQUEST'), 'could not open')
        self.assertRegex(r.friendly_error(400, 'API key not valid'), 'not valid')
        self.assertEqual(r.format_ms(340), '340 ms')
        self.assertEqual(r.format_ms(2450), '2.5 s')
        self.assertEqual(r.format_ms(999.6), '1.0 s')
        self.assertEqual(r.format_bytes(2.5 * 1024 * 1024), '2.5 MB')
        self.assertEqual(r.format_bytes(300), '1 KB')


if __name__ == '__main__':
    unittest.main()
