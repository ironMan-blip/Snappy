// Turns a Google PageSpeed Insights answer into a plain-English summary.
// No page code here, so it can be tested with `node --test`.

const LAB_METRICS = [
  { id: 'largest-contentful-paint', name: 'Main content appears', explain: 'When the biggest thing on screen, usually a photo or the headline, shows up. Visitors judge speed by this.' },
  { id: 'first-contentful-paint', name: 'First thing appears', explain: 'When visitors stop looking at a blank white screen.' },
  { id: 'speed-index', name: 'Page looks complete', explain: 'How quickly the part of the page you can see fills in.' },
  { id: 'total-blocking-time', name: 'Page freezes for', explain: 'Time the page ignores taps and clicks because it is busy running code.' },
  { id: 'cumulative-layout-shift', name: 'Things jump around', explain: 'How much the page moves while loading. High numbers make people tap the wrong thing.' },
  { id: 'server-response-time', name: 'Server answers in', explain: 'How long your web host takes to reply at all, before anything is sent.' },
];

const FIELD_METRICS = [
  { id: 'LARGEST_CONTENTFUL_PAINT_MS', name: 'Main content appears' },
  { id: 'INTERACTION_TO_NEXT_PAINT', name: 'Reacts to taps and clicks' },
  { id: 'CUMULATIVE_LAYOUT_SHIFT_SCORE', name: 'Things jump around' },
  { id: 'FIRST_CONTENTFUL_PAINT_MS', name: 'First thing appears' },
  { id: 'EXPERIMENTAL_TIME_TO_FIRST_BYTE', name: 'Server answers in' },
];

const SUBSCORES = [
  { id: 'accessibility', name: 'Easy for everyone to use' },
  { id: 'best-practices', name: 'Built the safe, modern way' },
  { id: 'seo', name: 'Easy for Google to find' },
];

// Lighthouse names old and new versions of the same check differently; both map to one plain sentence.
const PLAIN_TIPS = {
  'render-blocking-resources': 'Some files stop the page from showing until they finish downloading.',
  'render-blocking-insight': 'Some files stop the page from showing until they finish downloading.',
  'unused-javascript': 'The page downloads code it never uses.',
  'unused-css-rules': 'The page downloads styling it never uses.',
  'uses-optimized-images': 'Photos are larger files than they need to be.',
  'modern-image-formats': 'Photos are saved in old, heavy formats. Newer ones (WebP, AVIF) are much smaller.',
  'uses-responsive-images': 'Photos are bigger than the space they are shown in.',
  'image-delivery-insight': 'Photos are larger files than they need to be.',
  'offscreen-images': 'Photos far down the page load before anyone scrolls to them.',
  'server-response-time': 'Your server is slow to reply. Better hosting or page caching helps.',
  'document-latency-insight': 'Your server is slow to reply. Better hosting or page caching helps.',
  'uses-long-cache-ttl': 'Returning visitors download the same files again instead of reusing saved copies.',
  'cache-insight': 'Returning visitors download the same files again instead of reusing saved copies.',
  'unminified-javascript': 'Code files are not squeezed to their smallest size.',
  'unminified-css': 'Styling files are not squeezed to their smallest size.',
  'uses-text-compression': 'Text files are sent without compression.',
  'font-display': 'Text stays invisible while the fonts download.',
  'font-display-insight': 'Text stays invisible while the fonts download.',
  'third-party-summary': 'Code from other companies (ads, chat, trackers) slows the page.',
  'third-parties-insight': 'Code from other companies (ads, chat, trackers) slows the page.',
  'bootup-time': 'The browser spends a long time running code before the page is usable.',
  'mainthread-work-breakdown': 'The browser is kept busy for a long time while loading.',
  'dom-size': 'The page is built from too many pieces, which makes everything slower.',
  'dom-size-insight': 'The page is built from too many pieces, which makes everything slower.',
  'lcp-discovery-insight': 'The main photo or text is found late. Tell the browser about it sooner.',
  'lcp-breakdown-insight': 'The main photo or text takes a long time to arrive.',
  'lcp-phases-insight': 'The main photo or text takes a long time to arrive.',
  'largest-contentful-paint-element': 'The main photo or text takes a long time to arrive.',
  'cls-culprits-insight': 'Things move around because space for them is not reserved.',
  'layout-shifts': 'Things move around because space for them is not reserved.',
  'unsized-images': 'Photos have no set size, so the page jumps when they load.',
  'total-byte-weight': 'The page is heavy to download, which hurts on phones.',
  'legacy-javascript': 'Old-style code is sent to modern browsers that do not need it.',
  'legacy-javascript-insight': 'Old-style code is sent to modern browsers that do not need it.',
  'duplicated-javascript': 'The same code is downloaded more than once.',
  'duplicated-javascript-insight': 'The same code is downloaded more than once.',
  'redirects': 'The link sends visitors through extra hops before the page loads.',
  'redirects-insight': 'The link sends visitors through extra hops before the page loads.',
  'network-dependency-tree-insight': 'Files load one after another instead of at the same time.',
  'forced-reflow-insight': 'Code makes the browser redo its layout work while loading.',
  'long-tasks': 'Some code runs so long that the page cannot respond meanwhile.',
  'efficient-animated-content': 'Animated GIFs are used where a small video would be far lighter.',
};

const SKIP_MODES = new Set(['informative', 'notApplicable', 'manual', 'error']);

function rateScore(score) {
  if (score == null) return 'none';
  if (score >= 0.9) return 'good';
  if (score >= 0.5) return 'ok';
  return 'poor';
}

// Server reply time: Lighthouse only says pass/fail, so we use web.dev's TTFB bands instead.
function rateServer(ms) {
  if (ms == null) return 'none';
  if (ms <= 800) return 'good';
  if (ms <= 1800) return 'ok';
  return 'poor';
}

function formatMs(ms) {
  if (ms == null || Number.isNaN(ms)) return 'n/a';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

function formatBytes(bytes) {
  if (!bytes) return '0 KB';
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

// Accepts "example.com", "www.example.com/page" or a full link. Returns null for anything else.
function normalizeUrl(input) {
  const raw = String(input || '').trim();
  if (!raw) return null;
  const withScheme = /^https?:\/\//i.test(raw) ? raw : `https://${raw}`;
  try {
    const u = new URL(withScheme);
    if (!['http:', 'https:'].includes(u.protocol) || !u.hostname.includes('.')) return null;
    return u.href;
  } catch {
    return null;
  }
}

function friendlyError(status, message = '') {
  if (status === 429) return 'Google\'s free daily test limit is used up. Add your own free Google key in config.js (see README.txt), or try again tomorrow.';
  if (status === 400 && /API key/i.test(message)) return 'The Google key in config.js is not valid. Check that you copied it fully.';
  if (/FAILED_DOCUMENT_REQUEST|ERRORED_DOCUMENT_REQUEST|DNS_FAILURE|NO_FCP|net::/i.test(message)) {
    return 'We could not open that website. Check the link is right and that the site is online.';
  }
  if (status === 403) return 'Google refused the request. Check that the PageSpeed Insights API is switched on for your key.';
  if (status >= 500) return 'Google\'s test service had a problem. Please try again in a minute.';
  return 'Something went wrong while testing. Please try again.';
}

// Finds every page element mentioned in an audit's details, however deep Lighthouse nested it.
function collectNodes(details, out = []) {
  if (!details || typeof details !== 'object') return out;
  if (details.node && (details.node.snippet || details.node.nodeLabel)) {
    out.push({ label: details.node.nodeLabel || '', snippet: details.node.snippet || '' });
  }
  for (const value of Object.values(details)) {
    if (Array.isArray(value)) value.forEach((v) => collectNodes(v, out));
    else if (value && typeof value === 'object' && value !== details.node) collectNodes(value, out);
  }
  return out;
}

function firstNodes(audits, ids, limit) {
  for (const id of ids) {
    const nodes = collectNodes(audits[id] && audits[id].details);
    if (nodes.length) return nodes.slice(0, limit);
  }
  return [];
}

function safeImage(data) {
  return typeof data === 'string' && /^data:image\/(jpeg|png|webp);base64,/.test(data) ? data : null;
}

function tipSavings(audit) {
  const d = audit.details || {};
  if (d.overallSavingsMs) return d.overallSavingsMs;
  const m = audit.metricSavings || {};
  return (m.LCP || 0) + (m.FCP || 0) + (m.TBT || 0);
}

function summarize(psi) {
  const lh = psi && psi.lighthouseResult;
  if (!lh || !lh.audits || !lh.categories) throw new Error('Unexpected answer from Google.');
  const audits = lh.audits;
  const perf = lh.categories.performance || {};
  const score = perf.score == null ? null : Math.round(perf.score * 100);

  const metrics = LAB_METRICS.filter((m) => audits[m.id]).map((m) => {
    const a = audits[m.id];
    const isServer = m.id === 'server-response-time';
    const isCls = m.id === 'cumulative-layout-shift';
    return {
      name: m.name,
      explain: m.explain,
      value: isCls ? Number(a.numericValue || 0).toFixed(2) : formatMs(a.numericValue),
      rating: isServer ? rateServer(a.numericValue) : rateScore(a.score),
    };
  });

  const exp = psi.loadingExperience && psi.loadingExperience.metrics ? psi.loadingExperience : psi.originLoadingExperience;
  const fieldMetrics = exp && exp.metrics
    ? FIELD_METRICS.filter((m) => exp.metrics[m.id]).map((m) => {
        const f = exp.metrics[m.id];
        const isCls = m.id === 'CUMULATIVE_LAYOUT_SHIFT_SCORE';
        return {
          name: m.name,
          value: isCls ? (f.percentile / 100).toFixed(2) : formatMs(f.percentile),
          rating: { FAST: 'good', AVERAGE: 'ok', SLOW: 'poor' }[f.category] || 'none',
        };
      })
    : [];
  const field = fieldMetrics.length
    ? { metrics: fieldMetrics, wholeSite: exp === psi.originLoadingExperience || Boolean(exp.origin_fallback) }
    : null;

  const tips = (perf.auditRefs || [])
    .filter((ref) => ref.group !== 'metrics' && audits[ref.id])
    .map((ref) => audits[ref.id])
    .filter((a) => a.title && a.score != null && a.score < 0.9 && !SKIP_MODES.has(a.scoreDisplayMode))
    .map((a) => ({
      id: a.id,
      plain: PLAIN_TIPS[a.id] || a.title,
      title: a.title,
      // Drop Lighthouse's markdown "[Learn more](link)" text; the rest is kept for the curious.
      detail: String(a.description || '').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').trim(),
      savings: tipSavings(a),
      display: a.displayValue || '',
      score: a.score,
    }))
    .sort((x, y) => y.savings - x.savings || x.score - y.score)
    .slice(0, 8);

  const items = (key) => (audits[key] && audits[key].details && audits[key].details.items) || [];

  const weight = items('resource-summary')
    .filter((r) => r.resourceType !== 'total' && r.requestCount > 0)
    .map((r) => ({ label: r.label, count: r.requestCount, bytes: r.transferSize || 0 }))
    .sort((a, b) => b.bytes - a.bytes);
  const total = items('resource-summary').find((r) => r.resourceType === 'total');

  const requests = items('network-requests')
    .filter((r) => r.networkRequestTime != null && r.networkEndTime != null)
    .sort((a, b) => a.networkRequestTime - b.networkRequestTime)
    .slice(0, 30)
    .map((r) => ({
      url: r.url,
      type: r.resourceType || 'Other',
      start: r.networkRequestTime,
      end: r.networkEndTime,
      bytes: r.transferSize || 0,
    }));

  const thirdParties = items('third-party-summary')
    .map((t) => ({
      name: typeof t.entity === 'string' ? t.entity : (t.entity && t.entity.text) || 'Unknown',
      bytes: t.transferSize || 0,
      blocking: t.blockingTime || 0,
    }))
    .sort((a, b) => b.bytes - a.bytes)
    .slice(0, 10);

  return {
    url: lh.finalDisplayedUrl || lh.finalUrl || lh.requestedUrl || psi.id,
    device: (lh.configSettings && lh.configSettings.formFactor) === 'desktop' ? 'desktop' : 'mobile',
    fetchTime: lh.fetchTime || psi.analysisUTCTimestamp,
    score,
    rating: rateScore(perf.score),
    subscores: SUBSCORES.filter((s) => lh.categories[s.id] && lh.categories[s.id].score != null)
      .map((s) => ({ name: s.name, score: Math.round(lh.categories[s.id].score * 100) })),
    metrics,
    field,
    filmstrip: items('screenshot-thumbnails')
      .map((f) => ({ time: f.timing, src: safeImage(f.data) }))
      .filter((f) => f.src),
    finalShot: safeImage(audits['final-screenshot'] && audits['final-screenshot'].details && audits['final-screenshot'].details.data),
    tips,
    lcpNodes: firstNodes(audits, ['largest-contentful-paint-element', 'lcp-breakdown-insight', 'lcp-discovery-insight'], 1),
    shiftNodes: firstNodes(audits, ['layout-shifts', 'layout-shift-elements', 'cls-culprits-insight'], 5),
    weight,
    totalBytes: total ? total.transferSize : weight.reduce((s, w) => s + w.bytes, 0),
    totalRequests: total ? total.requestCount : weight.reduce((s, w) => s + w.count, 0),
    requests,
    thirdParties,
  };
}

function verdict(rating) {
  return {
    good: 'Fast. Most visitors will not wait at all.',
    ok: 'Okay, but visitors notice the wait.',
    poor: 'Slow. Many visitors leave before it loads.',
  }[rating] || 'We could not score this page.';
}

if (typeof module !== 'undefined') {
  module.exports = { summarize, normalizeUrl, friendlyError, formatMs, formatBytes, rateScore, rateServer, collectNodes, verdict };
}
