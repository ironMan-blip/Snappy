"""Snappy server: serves the page and runs tests through Google PageSpeed Insights.

Run: GOOGLE_API_KEY=... python3 app.py   then open http://localhost:8000
"""
import json
import os
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from flask import Flask, jsonify, request

from report import friendly_error, normalize_url, summarize

API = 'https://www.googleapis.com/pagespeedonline/v5/runPagespeed'
TIMEOUT_S = 120

# Load KEY=value lines from .env next to this file; real environment variables win.
_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.env')
if os.path.exists(_env):
    with open(_env) as f:
        for line in f:
            k, sep, v = line.strip().partition('=')
            if sep and k and not k.startswith('#'):
                os.environ.setdefault(k.strip(), v.strip().strip('"\''))
GOOGLE_API_KEY = os.environ.get('GOOGLE_API_KEY', '').strip()

app = Flask(__name__, static_folder='static', static_url_path='')
# shortcut: unbounded in-memory cache, lost on restart; add a size limit/TTL if the server runs for long.
cache = {}  # "device|url" -> summary, so switching back is instant


class TestError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def fetch_test(url, device):
    params = [('url', url), ('strategy', device)]
    params += [('category', c) for c in ('performance', 'accessibility', 'best-practices', 'seo')]
    if GOOGLE_API_KEY:
        params.append(('key', GOOGLE_API_KEY))
    try:
        with urlopen(f'{API}?{urlencode(params)}', timeout=TIMEOUT_S) as res:
            data = json.load(res)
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
