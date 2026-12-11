"""Snappy server: serves the page, caches reports and limits visitors; runners.py runs the tests.

Run: GOOGLE_API_KEY=... python3 app.py   then open http://localhost:8000
"""
import hmac
import ipaddress
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from flask import Flask, Response, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from config import REGIONS, ROOT, TRUSTED_PROXIES, WORKER_TOKEN
from report import batch_row, normalize_url, summarize
from runners import BUSY, DEVICES, LOCAL_DEVICES, TestError, fetch_remote, fetch_test, run_lighthouse

BATCH_LIMIT = 50
BATCH_PARALLEL = 3
BATCH_WAIT_S = 300  # how long a batch link keeps retrying while Snappy is busy, before its row says so
BATCH_RETRY_S = 5

app = Flask(__name__, static_folder=os.path.join(ROOT, 'frontend'), static_url_path='')
app.config['MAX_CONTENT_LENGTH'] = 256 * 1024  # a batch is at most 50 links; refuse huge bodies
if TRUSTED_PROXIES:  # behind a proxy remote_addr is the proxy, so every visitor would share one limit
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=TRUSTED_PROXIES)
CACHE_MAX = 500  # reports kept; the oldest goes first
CACHE_TTL_S = 3600  # after this a site is tested again, so fixes show up
cache = {}  # "device|url" -> (time, summary), oldest first, so switching back is instant
# "device|url" -> [lock, requests using it, (message, status) of a failed test], so a second request for a
# running test waits for it and shares its answer, even a failure: running a second test after waiting for the
# first could take twice the page's time limit.
_key_locks = {}
_guard = threading.Lock()  # guards cache, _key_locks and _recent
MAX_RUNNING = 8  # Google tests at once across all visitors; a batch uses 3
_running = threading.BoundedSemaphore(MAX_RUNNING)
MAX_WAITERS = 4  # requests queued behind one running test of the same link; waiting is free, so more would let one visitor hold every thread
IP_LIMIT = 100  # new (uncached) tests per visitor per window: a 50-link batch on both devices
IP_WINDOW_S = 3600
_recent = {}  # visitor() -> times of their recent uncached tests
# Batches one visitor may stream at once. Waiting while Snappy is busy costs no tests, so without this one visitor
# could open hundreds of batches, each holding 3 threads for up to BATCH_WAIT_S per link.
BATCH_OPEN_MAX = 2
_open_batches = {}  # visitor() -> batches streaming now
CSP = ("default-src 'self'; script-src 'self'; "
       "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def cached(key):
    with _guard:
        hit = cache.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_TTL_S else None


def visitor(ip):
    """The key a visitor's limits count under: their IPv4 address, or their IPv6 /56. Homes and servers get a whole
    /56 or /48, so counting each /64 would give one visitor 256 or more allowances."""
    try:
        addr = ipaddress.ip_address(ip)
        if addr.version == 6:
            return str(addr.ipv4_mapped or ipaddress.ip_network(f'{addr}/56', strict=False))
    except ValueError:
        pass
    return ip


def allow(ip):
    """Counts one uncached test for this visitor; False once they hit IP_LIMIT in IP_WINDOW_S."""
    now = time.monotonic()
    ip = visitor(ip)
    with _guard:
        if len(_recent) > 10000:  # forget idle visitors so the table stays small
            for k in [k for k, ts in _recent.items() if now - ts[-1] >= IP_WINDOW_S]:
                del _recent[k]
        times = [t for t in _recent.get(ip, ()) if now - t < IP_WINDOW_S]
        ok = len(times) < IP_LIMIT
        if ok:
            times.append(now)
        _recent[ip] = times
        return ok


def store(key, summary):
    with _guard:
        cache.pop(key, None)  # re-insert so it counts as newest
        cache[key] = (time.monotonic(), summary)
        while len(cache) > CACHE_MAX:
            del cache[next(iter(cache))]



@app.post('/api/lighthouse')
def lighthouse():
    """Worker side of region tests: runs one Lighthouse test for the main Snappy server, which sends WORKER_TOKEN."""
    if not WORKER_TOKEN:
        return jsonify(error='Not found.'), 404
    if not hmac.compare_digest(request.headers.get('Authorization', '').encode(), f'Bearer {WORKER_TOKEN}'.encode()):
        return jsonify(error='Not allowed.'), 403
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    url = normalize_url(body.get('url'))
    device = body.get('device')
    if not url or not isinstance(device, str) or device not in DEVICES:
        return jsonify(error='That does not look like a website link. Try something like yourwebsite.com'), 400
    try:
        return jsonify(run_lighthouse(url, device))
    except TestError as err:
        return jsonify(error=str(err)), err.status


@app.get('/api/regions')
def regions():
    return jsonify(list(REGIONS))


@app.after_request
def security_headers(res):
    res.headers.setdefault('Content-Security-Policy', CSP)
    res.headers.setdefault('X-Content-Type-Options', 'nosniff')
    res.headers.setdefault('Referrer-Policy', 'no-referrer')
    return res


@app.get('/')
def index():
    return app.send_static_file('index.html')


def get_report(raw_url, device, ip, region=''):
    """Checks the link, then returns the cached or freshly tested summary. Raises TestError with the HTTP status.
    region: '' tests at Google (phone, computer) or here (other sizes); a REGIONS name tests on that worker."""
    url = normalize_url(raw_url)
    if not url:
        raise TestError('That does not look like a website link. Try something like yourwebsite.com', 400)
    if device not in DEVICES:
        raise TestError('Unknown test device.', 400)
    if region and region not in REGIONS:
        raise TestError('Unknown test location.', 400)
    key = f'{device}|{region}|{url}' if region else f'{device}|{url}'
    summary = cached(key)  # cache hits never wait, so only waits for a running test count against MAX_WAITERS
    if summary is not None:
        return summary
    with _guard:
        entry = _key_locks.setdefault(key, [threading.Lock(), 0, None])
        if entry[1] > MAX_WAITERS:
            raise TestError(BUSY, 503)
        entry[1] += 1
    try:
        with entry[0]:
            summary = cached(key)
            if summary is None:
                if entry[2]:
                    raise TestError(*entry[2])
                if not _running.acquire(blocking=False):
                    raise TestError(BUSY, 503)
                try:
                    if not allow(ip):  # counted only once a slot is free, so busy answers cost the visitor nothing
                        raise TestError('You have run a lot of tests in the last hour. Please try again later.', 429)
                    try:
                        if region:
                            answer = fetch_remote(url, device, region)
                        else:
                            answer = (run_lighthouse if device in LOCAL_DEVICES else fetch_test)(url, device)
                        summary = summarize(answer, device, region)
                    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                        # The answer had an odd shape; Python's own message means nothing to visitors.
                        entry[2] = ('The test gave an unexpected answer.', 502)
                        raise TestError(*entry[2])
                    except TestError as err:
                        entry[2] = (str(err), err.status)
                        raise
                finally:
                    _running.release()
                store(key, summary)
    finally:
        with _guard:
            entry[1] -= 1
            if not entry[1]:
                del _key_locks[key]
    return summary


@app.get('/api/report')
def report():
    try:
        return jsonify(get_report(request.args.get('url'), request.args.get('device', 'mobile'), request.remote_addr,
                                  request.args.get('region', '')))
    except TestError as err:
        return jsonify(error=str(err)), err.status


def _batch_rank(row):
    # Slowest first; unscored then failed tests at the bottom.
    if 'error' in row:
        return 102
    return 101 if row.get('score') is None else row['score']


@app.post('/api/batch')
def batch():
    """Tests many links, BATCH_PARALLEL at a time, streaming one JSON line of table state per finished test."""
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    device = body.get('device', 'mobile')
    if device not in DEVICES:
        return jsonify(error='Unknown test device.'), 400
    region = body.get('region') or ''
    if region and (not isinstance(region, str) or region not in REGIONS):
        return jsonify(error='Unknown test location.'), 400
    urls = body.get('urls')
    lines = urls.split() if isinstance(urls, str) else []  # a list or number would turn into junk rows like "['a.com',"
    links = list(dict.fromkeys(lines))[:BATCH_LIMIT]  # the server checks each link; bad ones become failed rows
    if not links:
        return jsonify(error='Paste at least one website link, like yourwebsite.com'), 400
    skipped = len(lines) - len(links)
    ip = request.remote_addr
    who = visitor(ip)
    with _guard:
        if _open_batches.get(who, 0) >= BATCH_OPEN_MAX:
            return jsonify(error='Your other batch tests are still running. Wait for them to finish, then try again.'), 429
        _open_batches[who] = _open_batches.get(who, 0) + 1
    gone = threading.Event()  # set when the visitor leaves, so waiting rows stop

    def closed():
        # The server calls this once the response ends or the visitor leaves, even before the stream started.
        gone.set()
        with _guard:
            _open_batches[who] -= 1
            if not _open_batches[who]:
                del _open_batches[who]

    def run(link):
        deadline = time.monotonic() + BATCH_WAIT_S
        while True:
            try:
                return {'input': link, **batch_row(get_report(link, device, ip, region))}
            except TestError as err:
                # Busy is the only answer that waiting can change; retry outside the link's lock.
                if str(err) != BUSY or time.monotonic() > deadline or gone.wait(BATCH_RETRY_S):
                    return {'input': link, 'label': 'Could not test', 'error': str(err)}
            except Exception:  # one broken row must not end the stream and leave the rest pending
                app.logger.exception('batch row failed: %s', link)
                return {'input': link, 'label': 'Could not test', 'error': 'Something went wrong while testing. Please try again.'}

    def state(rows, done):
        note = f' · {skipped} lines skipped (repeats or over {BATCH_LIMIT})' if skipped else ''
        # finished lets the page tell a complete table from a cut connection without reading rows.
        return json.dumps({'status': f'{done} of {len(rows)} tested{note}', 'finished': done == len(rows), 'rows': rows}) + '\n'

    def stream():
        rows = [{'input': link, 'pending': True, 'label': '…'} for link in links]
        pool = ThreadPoolExecutor(BATCH_PARALLEL)
        try:
            futures = {pool.submit(run, link): i for i, link in enumerate(links)}
            yield state(rows, 0)
            for done, f in enumerate(as_completed(futures), 1):
                rows[futures[f]] = f.result()
                if done == len(rows):
                    rows.sort(key=_batch_rank)
                yield state(rows, done)
        finally:
            gone.set()
            pool.shutdown(wait=False, cancel_futures=True)  # visitor left: skip the tests not started yet

    res = Response(stream(), mimetype='application/x-ndjson')
    res.call_on_close(closed)
    return res


if __name__ == '__main__':
    app.run(port=int(os.environ.get('PORT', 8000)))
