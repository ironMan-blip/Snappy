"""Snappy server: serves the page and runs tests through Google PageSpeed Insights.

Run: GOOGLE_API_KEY=... python3 app.py   then open http://localhost:8000
"""
import json
import os
import socket
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from flask import Flask, jsonify, request

from report import friendly_error, normalize_url, summarize

API = 'https://www.googleapis.com/pagespeedonline/v5/runPagespeed'
TIMEOUT_S = 120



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

app = Flask(__name__, static_folder=os.path.join(ROOT, 'frontend'), static_url_path='')
CACHE_MAX = 500  # reports kept; the oldest goes first
CACHE_TTL_S = 3600  # after this a site is tested again, so fixes show up
cache = {}  # "device|url" -> (time, summary), oldest first, so switching back is instant
_key_locks = {}  # "device|url" -> [lock, requests using it], so a second request for a running test waits for it
_guard = threading.Lock()  # guards cache, _key_locks and _recent
MAX_RUNNING = 8  # Google tests at once across all visitors; a batch uses 3
_running = threading.BoundedSemaphore(MAX_RUNNING)
IP_LIMIT = 100  # new (uncached) tests per visitor per window: a 50-link batch on both devices
IP_WINDOW_S = 3600
_recent = {}  # visitor IP -> times of their recent uncached tests
CSP = ("default-src 'self'; script-src 'self' 'sha256-Du+OJKJSbdUgz5nrHeWWINvez6XKDDU/tyj/5c2uvwo='; "
       "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def cached(key):
    with _guard:
        hit = cache.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < CACHE_TTL_S else None


def allow(ip):
    """Counts one uncached test for this visitor; False once they hit IP_LIMIT in IP_WINDOW_S."""
    now = time.monotonic()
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
        except (ValueError, OSError):
            message = ''
        if err.code == 429 and not GOOGLE_API_KEY:
            raise TestError('Google needs a free key before it will run tests. Open README.txt and follow the steps.')
        raise TestError(friendly_error(err.code, message))
    except (socket.timeout, TimeoutError):
        raise TestError('The test took too long. Very slow sites sometimes do this. Please try again.', 504)
    except URLError as err:
        if isinstance(err.reason, socket.timeout):
            raise TestError('The test took too long. Very slow sites sometimes do this. Please try again.', 504)
        raise TestError('Could not reach Google. Check the server\'s internet connection.')
    except ValueError:  # Google answered 200 with something that is not JSON
        raise TestError('Unexpected answer from Google.')
    except OSError:  # connection dropped while reading the answer
        raise TestError('Could not reach Google. Check the server\'s internet connection.')
    return data


@app.after_request
def security_headers(res):
    res.headers.setdefault('Content-Security-Policy', CSP)
    res.headers.setdefault('X-Content-Type-Options', 'nosniff')
    res.headers.setdefault('Referrer-Policy', 'no-referrer')
    return res


@app.get('/')
def index():
    return app.send_static_file('index.html')


@app.get('/api/report')
def report():
    url = normalize_url(request.args.get('url'))
    device = request.args.get('device', 'mobile')
    if not url:
        return jsonify(error='That does not look like a website link. Try something like yourwebsite.com'), 400
    if device not in ('mobile', 'desktop'):
        return jsonify(error='Device must be mobile or desktop.'), 400
    key = f'{device}|{url}'
    with _guard:
        entry = _key_locks.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            summary = cached(key)
            if summary is None:
                # shortcut: remote_addr is the proxy's address behind a reverse proxy; use ProxyFix there.
                if not allow(request.remote_addr):
                    return jsonify(error='You have run a lot of tests in the last hour. Please try again later.'), 429
                if not _running.acquire(blocking=False):
                    return jsonify(error='Snappy is busy running other tests. Please try again in a minute.'), 503
                try:
                    summary = summarize(fetch_test(url, device))
                except TestError as err:
                    return jsonify(error=str(err)), err.status
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    # Google's answer had an odd shape; Python's own message means nothing to visitors.
                    return jsonify(error='Unexpected answer from Google.'), 502
                finally:
                    _running.release()
                store(key, summary)
    finally:
        with _guard:
            entry[1] -= 1
            if not entry[1]:
                del _key_locks[key]
    return jsonify(summary)


if __name__ == '__main__':
    app.run(port=int(os.environ.get('PORT', 8000)))
