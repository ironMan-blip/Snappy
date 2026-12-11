"""Settings from the environment and .env, read once at start-up."""
import os
import sys
from urllib.parse import urlsplit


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


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_env(os.path.join(ROOT, '.env'))
GOOGLE_API_KEY = os.environ.get('GOOGLE_API_KEY', '').strip()
# How many reverse proxies (nginx, a load balancer) sit in front of this server. Their X-Forwarded-For then names
# the visitor for per-visitor limits. Keep 0 when visitors connect directly, or they could fake their address.
try:
    TRUSTED_PROXIES = max(0, int(os.environ.get('TRUSTED_PROXIES') or 0))
except ValueError:
    TRUSTED_PROXIES = 0
    print('Warning: TRUSTED_PROXIES must be a number like 1; ignored.', file=sys.stderr)
LIGHTHOUSE = os.path.join(ROOT, 'node_modules', '.bin', 'lighthouse')
# Region tests: this server sends them to other Snappy copies (workers) that share WORKER_TOKEN.
WORKER_TOKEN = os.environ.get('WORKER_TOKEN', '').strip()
REGIONS = parse_regions(os.environ.get('REGIONS', '')) if WORKER_TOKEN else {}
if os.environ.get('REGIONS') and not WORKER_TOKEN:
    print('Warning: REGIONS is set but WORKER_TOKEN is not; location tests are off.', file=sys.stderr)
