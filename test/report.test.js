// Run with: node --test test/report.test.js
const test = require('node:test');
const assert = require('node:assert');
const r = require('../report.js');

const IMG = 'data:image/jpeg;base64,AAAA';

// Trimmed-down shape of a real PageSpeed Insights answer (Lighthouse 12).
const psi = {
  id: 'https://example.com/',
  loadingExperience: {
    metrics: {
      LARGEST_CONTENTFUL_PAINT_MS: { percentile: 3100, category: 'AVERAGE' },
      CUMULATIVE_LAYOUT_SHIFT_SCORE: { percentile: 5, category: 'FAST' },
    },
  },
  lighthouseResult: {
    finalDisplayedUrl: 'https://example.com/',
    fetchTime: '2026-12-10T10:00:00.000Z',
    configSettings: { formFactor: 'mobile' },
    categories: {
      performance: {
        score: 0.62,
        auditRefs: [
          { id: 'largest-contentful-paint', group: 'metrics' },
          { id: 'render-blocking-insight', group: 'insights' },
          { id: 'unused-javascript', group: 'diagnostics' },
          { id: 'some-new-check', group: 'diagnostics' },
          { id: 'passing-check' },
          { id: 'info-only' },
        ],
      },
      accessibility: { score: 0.91 },
      seo: { score: null },
    },
    audits: {
      'largest-contentful-paint': { numericValue: 4200, score: 0.3 },
      'cumulative-layout-shift': { numericValue: 0.04, score: 1 },
      'server-response-time': { numericValue: 1200, score: 0 },
      'render-blocking-insight': { id: 'render-blocking-insight', title: 'Render blocking', score: 0, scoreDisplayMode: 'metricSavings', metricSavings: { FCP: 900, LCP: 900 }, description: 'Fix it. [Learn more](https://x.y)' },
      'unused-javascript': { id: 'unused-javascript', title: 'Reduce unused JS', score: 0.5, scoreDisplayMode: 'metricSavings', details: { overallSavingsMs: 300 } },
      'some-new-check': { id: 'some-new-check', title: 'A brand new check', score: 0.2, scoreDisplayMode: 'numeric' },
      'passing-check': { id: 'passing-check', title: 'Fine', score: 1, scoreDisplayMode: 'binary' },
      'info-only': { id: 'info-only', title: 'Info', score: 0, scoreDisplayMode: 'informative' },
      'screenshot-thumbnails': { details: { items: [{ timing: 300, data: IMG }, { timing: 600, data: 'javascript:alert(1)' }] } },
      'final-screenshot': { details: { data: IMG } },
      'largest-contentful-paint-element': { details: { type: 'list', items: [{ type: 'table', items: [{ node: { nodeLabel: 'Hero photo', snippet: '<img src="a.jpg">' } }] }] } },
      'layout-shifts': { details: { items: [{ node: { nodeLabel: 'Banner', snippet: '<div class="ad">' }, score: 0.03 }] } },
      'resource-summary': { details: { items: [
        { resourceType: 'total', label: 'Total', requestCount: 5, transferSize: 3000 },
        { resourceType: 'image', label: 'Image', requestCount: 3, transferSize: 2000 },
        { resourceType: 'script', label: 'Script', requestCount: 2, transferSize: 1000 },
        { resourceType: 'font', label: 'Font', requestCount: 0, transferSize: 0 },
      ] } },
      'network-requests': { details: { items: [
        { url: 'https://example.com/b.js', networkRequestTime: 50, networkEndTime: 80, transferSize: 10, resourceType: 'Script' },
        { url: 'https://example.com/', networkRequestTime: 0, networkEndTime: 40, transferSize: 20, resourceType: 'Document' },
        { url: 'https://example.com/never-finished', networkRequestTime: 10 },
      ] } },
      'third-party-summary': { details: { items: [{ entity: 'Google Analytics', transferSize: 500, blockingTime: 20 }, { entity: { text: 'Old shape' }, transferSize: 900 }] } },
    },
  },
};

test('summarize turns a PageSpeed answer into plain numbers', () => {
  const s = r.summarize(psi);
  assert.strictEqual(s.score, 62);
  assert.strictEqual(s.rating, 'ok');
  assert.strictEqual(s.device, 'mobile');
  assert.deepStrictEqual(s.subscores, [{ name: 'Easy for everyone to use', score: 91 }]);

  const lcp = s.metrics.find((m) => m.name === 'Main content appears');
  assert.deepStrictEqual([lcp.value, lcp.rating], ['4.2 s', 'poor']);
  assert.strictEqual(s.metrics.find((m) => m.name === 'Things jump around').value, '0.04');
  assert.strictEqual(s.metrics.find((m) => m.name === 'Server answers in').rating, 'ok');

  assert.strictEqual(s.field.wholeSite, false);
  assert.deepStrictEqual(s.field.metrics.map((m) => m.value), ['3.1 s', '0.05']);
});

test('tips: failing checks only, biggest saving first, plain words when known', () => {
  const s = r.summarize(psi);
  assert.deepStrictEqual(s.tips.map((t) => t.id), ['render-blocking-insight', 'unused-javascript', 'some-new-check']);
  assert.match(s.tips[0].plain, /stop the page from showing/);
  assert.strictEqual(s.tips[0].detail, 'Fix it. Learn more');
  assert.strictEqual(s.tips[2].plain, 'A brand new check');
});

test('only safe image data is kept', () => {
  const s = r.summarize(psi);
  assert.strictEqual(s.filmstrip.length, 1);
  assert.strictEqual(s.finalShot, IMG);
});

test('culprits, weight, timeline and third parties', () => {
  const s = r.summarize(psi);
  assert.deepStrictEqual(s.lcpNodes, [{ label: 'Hero photo', snippet: '<img src="a.jpg">' }]);
  assert.strictEqual(s.shiftNodes[0].label, 'Banner');
  assert.deepStrictEqual(s.weight.map((w) => w.label), ['Image', 'Script']);
  assert.deepStrictEqual([s.totalBytes, s.totalRequests], [3000, 5]);
  assert.deepStrictEqual(s.requests.map((q) => q.url), ['https://example.com/', 'https://example.com/b.js']);
  assert.deepStrictEqual(s.thirdParties.map((t) => t.name), ['Old shape', 'Google Analytics']);
});

test('summarize rejects a broken answer', () => {
  assert.throws(() => r.summarize({}), /Unexpected answer/);
});

test('normalizeUrl', () => {
  assert.strictEqual(r.normalizeUrl('example.com'), 'https://example.com/');
  assert.strictEqual(r.normalizeUrl('  http://shop.example.com/a?b=1 '), 'http://shop.example.com/a?b=1');
  assert.strictEqual(r.normalizeUrl(''), null);
  assert.strictEqual(r.normalizeUrl('hello'), null);
  assert.strictEqual(r.normalizeUrl('ftp://example.com'), null);
  assert.strictEqual(r.normalizeUrl('javascript:alert(1)'), null);
});

test('friendlyError and formatting', () => {
  assert.match(r.friendlyError(429), /daily test limit/);
  assert.match(r.friendlyError(500, 'Lighthouse returned error: FAILED_DOCUMENT_REQUEST'), /could not open/);
  assert.match(r.friendlyError(400, 'API key not valid'), /not valid/);
  assert.strictEqual(r.formatMs(340), '340 ms');
  assert.strictEqual(r.formatMs(2450), '2.5 s');
  assert.strictEqual(r.formatBytes(2.5 * 1024 * 1024), '2.5 MB');
  assert.strictEqual(r.formatBytes(300), '1 KB');
});
