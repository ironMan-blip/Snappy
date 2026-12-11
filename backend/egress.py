"""Forward proxy for this server's Chrome: it connects only to public addresses.

check_public() checks the link once, but the page can still redirect, change its DNS answer, or load
frames from 127.0.0.1 or 169.254.169.254 and show them in the screenshot. Every connection Chrome makes
comes through here instead, and goes to the exact address that was checked.
"""
import ipaddress
import socket
import socketserver
import threading
from urllib.parse import urlsplit

HEAD_MAX = 64 * 1024
IDLE_S = 60
_HOP = (b'connection', b'proxy-connection', b'keep-alive')
_NAT64 = ipaddress.ip_network('64:ff9b::/96')
_NAT64_LOCAL = ipaddress.ip_network('64:ff9b:1::/48')


def is_public(ip):
    """True for a public address. NAT64 and 6to4 addresses carry an IPv4 address that a gateway connects to,
    and Python calls them global even when that IPv4 address is 127.0.0.1 or 10.x, so judge the IPv4 address."""
    addr = ipaddress.ip_address(ip.split('%')[0])
    if addr.version == 6:
        if addr in _NAT64_LOCAL:
            return False  # its IPv4 address can sit anywhere inside, so it cannot be checked
        if addr in _NAT64:
            addr = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        elif addr.sixtofour:
            addr = addr.sixtofour
    return addr.is_global


def public_address(host, port):
    """(ip, port) to connect to, or None when the name does not resolve or any of its addresses is not public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ips = [info[4][0].split('%')[0] for info in infos]
        if ips and all(is_public(ip) for ip in ips):
            return ips[0], port
    except (OSError, UnicodeError, ValueError):
        pass
    return None


def _reply(sock, status):
    sock.sendall(b'HTTP/1.1 ' + status + b'\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')


def _pipe(src, dst):
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client = self.request
        client.settimeout(IDLE_S)
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = client.recv(65536)
            if not chunk or len(head) + len(chunk) > HEAD_MAX:
                return
            head += chunk
        head, rest = head.split(b'\r\n\r\n', 1)
        line, *headers = head.split(b'\r\n')
        try:
            method, target, version = line.decode('ascii').split(' ')
            if method == 'CONNECT':  # https and wss: a tunnel to host:port
                host, port = target.rsplit(':', 1)
            else:  # plain http: "GET http://host/path HTTP/1.1"
                u = urlsplit(target)
                if u.scheme != 'http':
                    raise ValueError
                host, port = u.hostname, u.port or 80
                path = (u.path or '/') + (f'?{u.query}' if u.query else '')
            host, port = (host or '').strip('[]'), int(port)
            if not host:
                raise ValueError
        except ValueError:
            return _reply(client, b'400 Bad Request')
        addr = public_address(host, port)
        if not addr:
            return _reply(client, b'403 Forbidden')
        try:
            upstream = socket.create_connection(addr, timeout=10)
        except OSError:
            return _reply(client, b'502 Bad Gateway')
        with upstream:
            upstream.settimeout(IDLE_S)
            if method == 'CONNECT':
                client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            else:
                # Connection: close, so Chrome cannot reuse this connection for a request to another host.
                kept = [h for h in headers if h.split(b':', 1)[0].strip().lower() not in _HOP]
                rest = b'\r\n'.join([f'{method} {path} {version}'.encode(), *kept, b'Connection: close', b'', rest])
            if rest:
                upstream.sendall(rest)
            back = threading.Thread(target=_pipe, args=(upstream, client), daemon=True)
            back.start()
            _pipe(client, upstream)
            back.join()


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True


_lock = threading.Lock()
_server = None


def address():
    """Starts the proxy once, on a free port of this machine only; returns its address for --proxy-server."""
    global _server
    with _lock:
        if _server is None:
            _server = _Server(('127.0.0.1', 0), _Handler)
            threading.Thread(target=_server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{_server.server_address[1]}'
