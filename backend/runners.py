"""The three ways to run one test: Google's API, Lighthouse on this server, or a Snappy worker in another region.
Each returns Google's answer shape ({'lighthouseResult': ...}) or raises TestError with a plain-English message.
"""
import ipaddress
import json
import os
import signal
import socket
import subprocess
import tempfile
import threading
import time
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import egress
from config import GOOGLE_API_KEY, LIGHTHOUSE, REGIONS, WORKER_TOKEN
from report import friendly_error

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
BUSY = 'Snappy is busy running other tests. Please try again in a minute.'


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
        raise TestError(BUSY, 503)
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
