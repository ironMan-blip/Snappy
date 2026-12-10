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
# shortcut: unbounded in-memory cache, lost on restart; add a size limit/TTL if the server runs for long.
cache = {}  # "device|url" -> summary, so switching back is instant
_key_locks = {}  # "device|url" -> lock, so a second request for a running test waits for it
_key_locks_guard = threading.Lock()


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
            data = json.loads(b''.join(chunks))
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
    with _key_locks_guard:
        lock = _key_locks.setdefault(key, threading.Lock())
    with lock:
        if key not in cache:
            try:
                cache[key] = summarize(fetch_test(url, device))
            except TestError as err:
                return jsonify(error=str(err)), err.status
            except ValueError as err:
                return jsonify(error=str(err)), 502
    return jsonify(cache[key])


if __name__ == '__main__':
    app.run(port=int(os.environ.get('PORT', 8000)))
