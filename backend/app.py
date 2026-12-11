"""Snappy server: serves the page and runs tests through Google PageSpeed Insights.

Run: GOOGLE_API_KEY=... python3 app.py   then open http://localhost:8000
"""
import hmac
import ipaddress
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from flask import Flask, Response, jsonify, request

import egress
from report import batch_row, friendly_error, normalize_url, summarize

API = 'https://www.googleapis.com/pagespeedonline/v5/runPagespeed'
TIMEOUT_S = 120
MOBILE = ['--form-factor=mobile', '--screenEmulation.mobile']
# Lighthouse flags per device; used here for LOCAL_DEVICES and on region workers for every device.
DEVICE_FLAGS = {
    'mobile': MOBILE,  # Lighthouse's own phone defaults, like Google's phone test
    'desktop': ['--preset=desktop'],
    'tablet': [*MOBILE, '--screenEmulation.width=800', '--screenEmulation.height=1280', '--screenEmulation.deviceScaleFactor=2',
               # Android tablet: no "Mobile" in it, so sites serve their tablet layout.
               '--emulatedUserAgent=Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'],
    'small-phone': [*MOBILE, '--screenEmulation.width=360', '--screenEmulation.height=640', '--screenEmulation.deviceScaleFactor=2'],
}
DEVICES = tuple(DEVICE_FLAGS)
# Google's API only knows phone and computer; these sizes run Lighthouse on this server instead (npm install + Chrome).
LOCAL_DEVICES = ('tablet', 'small-phone')
LOCAL_MAX = 2  # Chromes at once on this server; more would slow each other and skew the numbers
_local_running = threading.BoundedSemaphore(LOCAL_MAX)
BATCH_LIMIT = 50
BATCH_PARALLEL = 3



def load_env(path):
    """Loads KEY=value lines (optionally "export KEY=value"); real environment variables win."""
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8-sig') as f:
        for line in f:
            k, sep, v = line.strip().partition('=')
            k = k.strip()
            if k.startswith('export '):
                k = k[len('export '):].strip()
            if not sep or not k or k.startswith('#'):
                continue
            v = v.strip()
            if v[:1] in ('"', "'") and v[0] in v[1:]:
                v = v[1:v.index(v[0], 1)]  # quoted: keep everything inside, including " #"
            else:
                v = v.split(' #', 1)[0].strip()
            os.environ.setdefault(k, v)


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_env(os.path.join(ROOT, '.env'))
GOOGLE_API_KEY = os.environ.get('GOOGLE_API_KEY', '').strip()
LIGHTHOUSE = os.path.join(ROOT, 'node_modules', '.bin', 'lighthouse')
# Region tests: this server sends them to other Snappy copies (workers) that share WORKER_TOKEN.
WORKER_TOKEN = os.environ.get('WORKER_TOKEN', '').strip()


def parse_regions(text):
    """'Tokyo=https://a.example, Frankfurt=https://b.example' -> {name: base URL}. The token travels along, so https only (or this machine)."""
    regions = {}
    for part in filter(str.strip, text.split(',')):
        name, sep, base = (x.strip() for x in part.partition('='))
        base = base.rstrip('/')
        try:
            u = urlsplit(base)
            port = u.port  # raises on a bad or out-of-range port, which would fail every test later
        except ValueError:  # e.g. an unclosed [IPv6
            u, port = urlsplit(''), None
        host = u.hostname or ''
        # Every DNS label non-empty and not starting or ending in '-' (one trailing dot is a valid FQDN); IPv6 has ':'.
        labels = host.removesuffix('.').split('.')
        good_host = host and (':' in host or all(l and l[0] != '-' and l[-1] != '-' for l in labels))
        # /api/lighthouse is appended to base, so a query or fragment (even an empty one) would swallow it;
        # spaces, control characters, user:pass@, a non-ASCII path and port 0 make every request fail in http.client.
        safe = good_host and port != 0 and not any(c in base for c in '?#@ ') and base.isprintable() and \
            u.path.isascii() and (u.scheme == 'https' or (u.scheme == 'http' and host in ('localhost', '127.0.0.1', '::1')))
        if not sep or not name or not safe:
            print(f'Warning: REGIONS entry {part.strip()!r} skipped; write it as Name=https://...', file=sys.stderr)
            continue
        if name in regions:
            print(f'Warning: REGIONS entry {part.strip()!r} skipped; the name {name!r} is already used.', file=sys.stderr)
            continue
        regions[name] = base
    return regions


REGIONS = parse_regions(os.environ.get('REGIONS', '')) if WORKER_TOKEN else {}
if os.environ.get('REGIONS') and not WORKER_TOKEN:
    print('Warning: REGIONS is set but WORKER_TOKEN is not; location tests are off.', file=sys.stderr)

app = Flask(__name__, static_folder=os.path.join(ROOT, 'frontend'), static_url_path='')
app.config['MAX_CONTENT_LENGTH'] = 256 * 1024  # a batch is at most 50 links; refuse huge bodies
CACHE_MAX = 500  # reports kept; the oldest goes first
CACHE_TTL_S = 3600  # after this a site is tested again, so fixes show up
cache = {}  # "device|url" -> (time, summary), oldest first, so switching back is instant
_key_locks = {}  # "device|url" -> [lock, requests using it], so a second request for a running test waits for it
_guard = threading.Lock()  # guards cache, _key_locks and _recent
MAX_RUNNING = 8  # Google tests at once across all visitors; a batch uses 3
_running = threading.BoundedSemaphore(MAX_RUNNING)
MAX_WAITERS = 4  # requests queued behind one running test of the same link; waiting is free, so more would let one visitor hold every thread
IP_LIMIT = 100  # new (uncached) tests per visitor per window: a 50-link batch on both devices
IP_WINDOW_S = 3600
_recent = {}  # visitor IP -> times of their recent uncached tests
CSP = ("default-src 'self'; script-src 'self'; "
       "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def cached(key):
    with _guard:
        hit = cache.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_TTL_S else None


def allow(ip):
    """Counts one uncached test for this visitor; False once they hit IP_LIMIT in IP_WINDOW_S."""
    now = time.monotonic()
    try:
        addr = ipaddress.ip_address(ip)
        if addr.version == 6:  # one IPv6 user holds a whole /64, so count the /64
            ip = str(addr.ipv4_mapped or ipaddress.ip_network(f'{addr}/64', strict=False))
    except ValueError:
        pass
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


def _no_constant(name):
    raise ValueError(f'{name} is not a number')  # NaN/Infinity would crash the summary


class TestError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def fetch_test(url, device):
    params = [('url', url), ('strategy', device)]
    params += [('category', c) for c in ('performance', 'accessibility', 'best-practices', 'seo')]
    if GOOGLE_API_KEY:
        params.append(('key', GOOGLE_API_KEY))
    deadline = time.monotonic() + TIMEOUT_S
    try:
        with urlopen(f'{API}?{urlencode(params)}', timeout=TIMEOUT_S) as res:
            chunks = []
            # shortcut: the wait for Google's first byte is still bounded per read, not by the deadline.
            while chunk := res.read(65536):
                if time.monotonic() > deadline:
                    raise TimeoutError
                chunks.append(chunk)
            data = json.loads(b''.join(chunks), parse_constant=_no_constant)
    except HTTPError as err:
        try:
            body = json.load(err)
            error = body.get('error') if isinstance(body, dict) else None
            message = str(error.get('message') or '') if isinstance(error, dict) else ''
        except (ValueError, OSError, HTTPException):  # error body cut off or garbled
            message = ''
        if err.code == 429 and not GOOGLE_API_KEY:
            raise TestError('Google needs a free key before it will run tests. Open README.txt and follow the steps.')
        raise TestError(friendly_error(err.code, message))
    except (socket.timeout, TimeoutError):
        raise TestError(TOO_LONG, 504)
    except URLError as err:
        if isinstance(err.reason, socket.timeout):
            raise TestError(TOO_LONG, 504)
        raise TestError('Could not reach Google. Check the server\'s internet connection.')
    except ValueError:  # Google answered 200 with something that is not JSON
        raise TestError('Unexpected answer from Google.')
    except (OSError, HTTPException):  # connection dropped or a garbled answer (IncompleteRead, BadStatusLine)
        raise TestError('Could not reach Google. Check the server\'s internet connection.')
    return data


NOT_OPENED = 'We could not open that website. Check the link is right and that the site is online.'
NO_LIGHTHOUSE = 'This test needs Lighthouse on the test server. Open README.txt and follow the steps.'
TOO_LONG = 'The test took too long. Very slow sites sometimes do this. Please try again.'


def check_public(url):
    """This server's own Chrome opens the link, so it must not reach this machine or its private network.
    This gives a clear message up front; egress.py enforces it for everything the page loads afterwards."""
    try:
        addrs = {info[4][0].split('%')[0] for info in socket.getaddrinfo(urlsplit(url).hostname, None)}
    except (OSError, UnicodeError):
        raise TestError(NOT_OPENED)
    if not addrs or not all(ipaddress.ip_address(a).is_global for a in addrs):
        raise TestError('That link points to a private address. Snappy only tests public websites.', 400)


def run_lighthouse(url, device):
    """Tests with Lighthouse on this server; returns the same shape as Google's answer, without visitor data."""
    deadline = time.monotonic() + TIMEOUT_S
    check_public(url)
    if not os.path.exists(LIGHTHOUSE):
        raise TestError(NO_LIGHTHOUSE, 503)
    if not _local_running.acquire(timeout=TIMEOUT_S / 2):
        raise TestError('Snappy is busy running other tests. Please try again in a minute.', 503)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'report.json')  # a file, not stdout: Lighthouse can exit before a pipe is flushed
            try:
                proc = subprocess.Popen(
                    # Chrome's every connection goes through the public-only proxy; <-loopback> stops Chrome sending
                    # localhost past it, and WebRTC may not use UDP outside the proxy.
                    [LIGHTHOUSE, url, '--output=json', f'--output-path={out}', '--quiet',
                     f'--chrome-flags=--headless=new --proxy-server={egress.address()} --proxy-bypass-list=<-loopback> '
                     '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
                     '--only-categories=performance,accessibility,best-practices,seo',
                     *DEVICE_FLAGS[device]],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except OSError:  # node missing or Lighthouse not runnable
                raise TestError(NO_LIGHTHOUSE, 503)
            try:
                _, err = proc.communicate(timeout=max(1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                proc.send_signal(signal.SIGINT)  # Lighthouse closes its Chrome on Ctrl+C; a kill would leave it running
                try:
                    proc.communicate(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
                raise TestError(TOO_LONG, 504)
            try:
                with open(out, encoding='utf-8') as f:
                    lh = json.load(f, parse_constant=_no_constant)
            except (OSError, ValueError):
                lh = None
    finally:
        _local_running.release()
    if not isinstance(lh, dict):
        if b'No Chrome installations found' in err:
            raise TestError('This test needs Google Chrome on the test server.', 503)
        raise TestError('Something went wrong while testing. Please try again.')
    if lh.get('runtimeError'):  # the page did not load: bad name, interstitial, server down
        raise TestError(NOT_OPENED)
    return {'lighthouseResult': lh}


def fetch_remote(url, device, region):
    """Runs the test with Lighthouse on the Snappy worker in that region; returns its answer in Google's shape."""
    req = Request(f'{REGIONS[region]}/api/lighthouse', data=json.dumps({'url': url, 'device': device}).encode(),
                  headers={'Content-Type': 'application/json'})
    req.add_unredirected_header('Authorization', f'Bearer {WORKER_TOKEN}')  # never sent on to a redirect's host
    unreachable = f'Could not reach the test computer in {region}. Please try again later.'
    try:
        with urlopen(req, timeout=TIMEOUT_S + 15) as res:  # the worker has its own TIMEOUT_S limit
            return json.load(res, parse_constant=_no_constant)
    except HTTPError as err:
        try:
            body = json.load(err)
        except (ValueError, OSError, HTTPException):  # error body cut off or garbled
            body = None
        message = body.get('error') if isinstance(body, dict) else None
        # The worker is ours and words its errors for visitors; 403 (tokens differ) and 404 (no WORKER_TOKEN there)
        # are setup faults visitors cannot fix.
        if not isinstance(message, str) or err.code in (403, 404):
            raise TestError(unreachable)
        raise TestError(message, err.code if err.code in (400, 503, 504) else 502)
    except (socket.timeout, TimeoutError):
        raise TestError(TOO_LONG, 504)
    except URLError as err:
        raise TestError(TOO_LONG, 504) if isinstance(err.reason, socket.timeout) else TestError(unreachable)
    except ValueError:
        raise TestError('The test gave an unexpected answer.')
    except (OSError, HTTPException):  # dropped connection or a garbled answer (IncompleteRead, BadStatusLine)
        raise TestError(unreachable)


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
        entry = _key_locks.setdefault(key, [threading.Lock(), 0])
        if entry[1] > MAX_WAITERS:
            raise TestError('Snappy is busy running other tests. Please try again in a minute.', 503)
        entry[1] += 1
    try:
        with entry[0]:
            summary = cached(key)
            if summary is None:
                if not allow(ip):
                    raise TestError('You have run a lot of tests in the last hour. Please try again later.', 429)
                if not _running.acquire(blocking=False):
                    raise TestError('Snappy is busy running other tests. Please try again in a minute.', 503)
                try:
                    if region:
                        answer = fetch_remote(url, device, region)
                    else:
                        answer = (run_lighthouse if device in LOCAL_DEVICES else fetch_test)(url, device)
                    summary = summarize(answer, device, region)
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    # The answer had an odd shape; Python's own message means nothing to visitors.
                    raise TestError('The test gave an unexpected answer.')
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
        # shortcut: remote_addr is the proxy's address behind a reverse proxy; use ProxyFix there.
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
    lines = str(body.get('urls') or '').split()
    links = list(dict.fromkeys(lines))[:BATCH_LIMIT]  # the server checks each link; bad ones become failed rows
    if not links:
        return jsonify(error='Paste at least one website link, like yourwebsite.com'), 400
    skipped = len(lines) - len(links)
    ip = request.remote_addr

    def run(link):
        try:
            return {'input': link, **batch_row(get_report(link, device, ip, region))}
        except TestError as err:
            return {'input': link, 'error': str(err)}

    def state(rows, done):
        note = f' · {skipped} lines skipped (repeats or over {BATCH_LIMIT})' if skipped else ''
        return json.dumps({'status': f'{done} of {len(rows)} tested{note}', 'rows': rows}) + '\n'

    def stream():
        rows = [{'input': link, 'pending': True} for link in links]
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
            pool.shutdown(wait=False, cancel_futures=True)  # visitor left: skip the tests not started yet

    return Response(stream(), mimetype='application/x-ndjson')


if __name__ == '__main__':
    app.run(port=int(os.environ.get('PORT', 8000)))
