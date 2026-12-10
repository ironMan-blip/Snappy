"""Turns a Google PageSpeed Insights answer into a plain-English summary.

No web code here, so it can be tested with `python3 -m unittest`.
"""
import ipaddress
import math
import re
from urllib.parse import urlsplit

LAB_METRICS = [
    {'id': 'largest-contentful-paint', 'name': 'Main content appears', 'explain': 'When the biggest thing on screen, usually a photo or the headline, shows up. Visitors judge speed by this.'},
    {'id': 'first-contentful-paint', 'name': 'First thing appears', 'explain': 'When visitors stop looking at a blank white screen.'},
    {'id': 'speed-index', 'name': 'Page looks complete', 'explain': 'How quickly the part of the page you can see fills in.'},
    {'id': 'total-blocking-time', 'name': 'Page freezes for', 'explain': 'Time the page ignores taps and clicks because it is busy running code.'},
    {'id': 'cumulative-layout-shift', 'name': 'Things jump around', 'explain': 'How much the page moves while loading. When things move, people tap the wrong thing.'},
    {'id': 'server-response-time', 'name': 'Server answers in', 'explain': 'How long your web host takes to reply at all, before anything is sent.'},
]

FIELD_METRICS = [
    {'id': 'LARGEST_CONTENTFUL_PAINT_MS', 'name': 'Main content appears'},
    {'id': 'INTERACTION_TO_NEXT_PAINT', 'name': 'Reacts to taps and clicks'},
    {'id': 'CUMULATIVE_LAYOUT_SHIFT_SCORE', 'name': 'Things jump around'},
    {'id': 'FIRST_CONTENTFUL_PAINT_MS', 'name': 'First thing appears'},
    {'id': 'EXPERIMENTAL_TIME_TO_FIRST_BYTE', 'name': 'Server answers in'},
]

SUBSCORES = [
    {'id': 'accessibility', 'name': 'Easy for everyone to use'},
    {'id': 'best-practices', 'name': 'Built the safe, modern way'},
    {'id': 'seo', 'name': 'Easy for Google to find'},
]

# Lighthouse names old and new versions of the same check differently; both map to one plain sentence.
PLAIN_TIPS = {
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
}

SKIP_MODES = {'informative', 'notApplicable', 'manual', 'error'}


def _round(x):
    # Half rounds up, like JavaScript's Math.round (Python's round() rounds half to even).
    return math.floor(x + 0.5)


def rate_score(score):
    if score is None:
        return 'none'
    if score >= 0.9:
        return 'good'
    if score >= 0.5:
        return 'ok'
    return 'poor'


# Server reply time: Lighthouse only says pass/fail, so we use web.dev's TTFB bands instead.
def rate_server(ms):
    if ms is None:
        return 'none'
    if ms <= 800:
        return 'good'
    if ms <= 1800:
        return 'ok'
    return 'poor'


def format_ms(ms):
    if ms is None or (isinstance(ms, float) and math.isnan(ms)):
        return 'n/a'
    # Compare after rounding, so 999.6 reads "1.0 s" and not "1000 ms".
    return f'{ms / 1000:.1f} s' if _round(ms) >= 1000 else f'{_round(ms)} ms'


# Layout shift is a unitless score that means nothing to owners; say it in words when it is rated.
def jump_words(value, rating):
    words = {'good': 'Hardly at all', 'ok': 'A little', 'poor': 'A lot'}.get(rating)
    return words or ('n/a' if value is None else f'{float(value):.2f}')


def format_bytes(b):
    if not b:
        return '0 KB'
    if b >= 1024 * 1024:
        return f'{b / 1024 / 1024:.1f} MB'
    return f'{max(1, _round(b / 1024))} KB'


def normalize_url(raw):
    """Accepts "example.com", "www.example.com/page" or a full link. Returns None for anything else."""
    raw = str(raw or '').strip()
    # Browsers and Google cap links near 2 KB; control characters have no business in a link.
    if not raw or len(raw) > 2048 or re.search(r'[\s\x00-\x1f\x7f]', raw):
        return None
    if not re.match(r'^https?://', raw, re.I):
        # "mailto:a@b.com" would otherwise pass as user "mailto:a" at host b.com; "host:8080" is fine.
        if re.match(r'^[a-z][a-z0-9+.-]*:(?!\d)', raw, re.I):
            return None
        raw = 'https://' + raw
    try:
        u = urlsplit(raw)
        u.port  # raises ValueError for a bad port, like "javascript:alert(1)"
    except ValueError:
        return None
    labels = (u.hostname or '').rstrip('.').split('.')  # "example.com." is a valid name; ".com" and "a..b" are not
    if u.scheme.lower() not in ('http', 'https') or len(labels) < 2 or not all(labels) or u.port == 0:
        return None
    if '@' in u.netloc:  # a login in the link would be sent to Google, cached and shown in the report
        return None
    try:
        # IDNA maps look-alikes ("ｅxample") and invisible soft hyphens to the real name, or fails.
        host = u.hostname.encode('idna').decode('ascii').lower()
    except UnicodeError:
        return None
    try:
        if not ipaddress.ip_address(host).is_global:  # 127.0.0.1, 10.x, 169.254.x: nothing Google can test
            return None
    except ValueError:
        pass  # a name, not an IP address
    url = f"{u.scheme.lower()}://{host}{f':{u.port}' if u.port else ''}{u.path or '/'}"
    if u.query:
        url += '?' + u.query
    if u.fragment:
        url += '#' + u.fragment
    return url


def friendly_error(status, message=''):
    message = message or ''
    if status == 429:
        return "Google's free daily test limit is used up. Set your own free Google key in GOOGLE_API_KEY (see README.txt), or try again tomorrow."
    if status == 400 and re.search(r'API key', message, re.I):
        return 'The Google key in GOOGLE_API_KEY is not valid. Check that you copied it fully.'
    if re.search(r'FAILED_DOCUMENT_REQUEST|ERRORED_DOCUMENT_REQUEST|DNS_FAILURE|NO_FCP|net::', message, re.I):
        return 'We could not open that website. Check the link is right and that the site is online.'
    if status == 403:
        return 'Google refused the request. Check that the PageSpeed Insights API is switched on for your key.'
    if status >= 500:
        return "Google's test service had a problem. Please try again in a minute."
    return 'Something went wrong while testing. Please try again.'


def collect_nodes(details, out=None):
    """Finds every page element mentioned in an audit's details, however deep Lighthouse nested it."""
    if out is None:
        out = []
    if not isinstance(details, dict):
        return out
    # Lighthouse 13 insights list the element itself as an item of type 'node'.
    node = details if details.get('type') == 'node' else details.get('node')
    if isinstance(node, dict) and (node.get('snippet') or node.get('nodeLabel')):
        out.append({'label': node.get('nodeLabel') or '', 'snippet': node.get('snippet') or ''})
    for value in details.values():
        if isinstance(value, list):
            for v in value:
                collect_nodes(v, out)
        elif isinstance(value, dict) and value is not node and node is not details:
            collect_nodes(value, out)
    return out


def _first_nodes(audits, ids, limit):
    for i in ids:
        nodes = collect_nodes((audits.get(i) or {}).get('details'))
        if nodes:
            return nodes[:limit]
    return []


def _safe_image(data):
    return data if isinstance(data, str) and re.match(r'^data:image/(jpeg|png|webp);base64,', data) else None


def _tip_savings(audit):
    d = audit.get('details') or {}
    if d.get('overallSavingsMs'):
        return d['overallSavingsMs']
    m = audit.get('metricSavings') or {}
    return (m.get('LCP') or 0) + (m.get('FCP') or 0) + (m.get('TBT') or 0)


def summarize(psi):
    lh = psi.get('lighthouseResult') if isinstance(psi, dict) else None
    if not isinstance(lh, dict) or not isinstance(lh.get('audits'), dict) or not isinstance(lh.get('categories'), dict) \
            or not lh['audits'] or not lh['categories']:
        raise ValueError('Unexpected answer from Google.')
    audits = lh['audits']
    cats = lh['categories']
    perf = cats.get('performance') or {}
    score = None if perf.get('score') is None else _round(perf['score'] * 100)

    metrics = []
    for m in LAB_METRICS:
        a = audits.get(m['id'])
        if not a:
            continue
        v = a.get('numericValue')
        rating = rate_server(v) if m['id'] == 'server-response-time' else rate_score(a.get('score'))
        metrics.append({
            'name': m['name'],
            'explain': m['explain'],
            'value': jump_words(v, rating) if m['id'] == 'cumulative-layout-shift' else format_ms(v),
            'rating': rating,
        })

    page_exp = psi.get('loadingExperience') or {}
    exp = page_exp if page_exp.get('metrics') else psi.get('originLoadingExperience')
    field_metrics = []
    if exp and exp.get('metrics'):
        for m in FIELD_METRICS:
            f = exp['metrics'].get(m['id'])
            if not f:
                continue
            p = f.get('percentile')
            rating = {'FAST': 'good', 'AVERAGE': 'ok', 'SLOW': 'poor'}.get(f.get('category'), 'none')
            field_metrics.append({
                'name': m['name'],
                'value': jump_words(None if p is None else p / 100, rating) if m['id'] == 'CUMULATIVE_LAYOUT_SHIFT_SCORE' else format_ms(p),
                'rating': rating,
            })
    field = {
        'metrics': field_metrics,
        'wholeSite': exp is psi.get('originLoadingExperience') or bool(exp.get('origin_fallback')),
    } if field_metrics else None

    tips = []
    for ref in perf.get('auditRefs') or []:
        a = audits.get(ref.get('id'))
        if ref.get('group') == 'metrics' or not a:
            continue
        if not a.get('title') or a.get('score') is None or a['score'] >= 0.9 or a.get('scoreDisplayMode') in SKIP_MODES:
            continue
        tips.append({
            'id': a.get('id'),
            'plain': PLAIN_TIPS.get(a.get('id')) or a['title'],
            'title': a['title'],
            # Drop Lighthouse's markdown "[Learn more](link)" text; the rest is kept for the curious.
            'detail': re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', str(a.get('description') or '')).strip(),
            'savings': _tip_savings(a),
            'display': a.get('displayValue') or '',
            'score': a['score'],
        })
    tips = sorted(tips, key=lambda t: (-t['savings'], t['score']))[:8]

    def items(key):
        return ((audits.get(key) or {}).get('details') or {}).get('items') or []

    summary = items('resource-summary')
    weight = sorted(
        ({'label': r.get('label'), 'count': r['requestCount'], 'bytes': r.get('transferSize') or 0}
         for r in summary if r.get('resourceType') != 'total' and (r.get('requestCount') or 0) > 0),
        key=lambda w: -w['bytes'])
    total = next((r for r in summary if r.get('resourceType') == 'total'), None)

    requests = [
        {'url': r.get('url'), 'type': r.get('resourceType') or 'Other', 'start': r['networkRequestTime'],
         'end': r['networkEndTime'], 'bytes': r.get('transferSize') or 0}
        for r in sorted(
            (r for r in items('network-requests')
             if r.get('networkRequestTime') is not None and r.get('networkEndTime') is not None),
            key=lambda r: r['networkRequestTime'])[:30]
    ]

    def entity_name(e):
        if isinstance(e, str):
            return e
        return (e or {}).get('text') or 'Unknown'

    third_parties = sorted(
        # Lighthouse 13 replaced third-party-summary (blockingTime) with third-parties-insight (mainThreadTime).
        ({'name': entity_name(t.get('entity')), 'bytes': t.get('transferSize') or 0,
          'blocking': t.get('blockingTime') or t.get('mainThreadTime') or 0}
         for t in items('third-party-summary') or items('third-parties-insight')),
        key=lambda t: -t['bytes'])[:10]

    filmstrip = [{'time': f.get('timing'), 'src': _safe_image(f.get('data'))} for f in items('screenshot-thumbnails')]

    return {
        'url': lh.get('finalDisplayedUrl') or lh.get('finalUrl') or lh.get('requestedUrl') or psi.get('id'),
        'device': 'desktop' if (lh.get('configSettings') or {}).get('formFactor') == 'desktop' else 'mobile',
        'fetchTime': lh.get('fetchTime') or psi.get('analysisUTCTimestamp'),
        'score': score,
        'rating': rate_score(perf.get('score')),
        'subscores': [{'name': s['name'], 'score': _round(cats[s['id']]['score'] * 100)}
                      for s in SUBSCORES if (cats.get(s['id']) or {}).get('score') is not None],
        'metrics': metrics,
        'field': field,
        'filmstrip': [f for f in filmstrip if f['src']],
        'finalShot': _safe_image(((audits.get('final-screenshot') or {}).get('details') or {}).get('data')),
        'tips': tips,
        'lcpNodes': _first_nodes(audits, ['largest-contentful-paint-element', 'lcp-breakdown-insight', 'lcp-discovery-insight'], 1),
        'shiftNodes': _first_nodes(audits, ['layout-shifts', 'layout-shift-elements', 'cls-culprits-insight'], 5),
        'weight': weight,
        'totalBytes': (total or {}).get('transferSize') or sum(w['bytes'] for w in weight),
        'totalRequests': (total or {}).get('requestCount') or sum(w['count'] for w in weight),
        'requests': requests,
        'thirdParties': third_parties,
    }

