"""Tests for the public-only proxy that this server's Chrome uses."""
import http.server
import os
import socket
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import egress  # noqa: E402


def ask(raw):
    """Sends raw bytes to the proxy; returns everything it answers."""
    port = int(egress.address().rsplit(':', 1)[1])
    with socket.create_connection(('127.0.0.1', port), timeout=5) as s:
        s.sendall(raw)
        out = b''
        while data := s.recv(65536):
            out += data
    return out


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = f'{self.path}|{self.headers.get("Connection")}'.encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class EgressTest(unittest.TestCase):
    def test_public_address_needs_every_address_public(self):
        def answer(*ips):
            return mock.patch.object(egress.socket, 'getaddrinfo', return_value=[(2, 1, 6, '', (ip, 0)) for ip in ips])
        with answer('93.184.215.14'):
            self.assertEqual(egress.public_address('example.com', 443), ('93.184.215.14', 443))
        with answer('93.184.215.14', '10.0.0.1'):
            self.assertIsNone(egress.public_address('example.com', 443))
        for private in ('127.0.0.1', '169.254.169.254', '::1', '::ffff:127.0.0.1', '192.168.1.1',
                        '64:ff9b::7f00:1', '64:ff9b::a00:5', '64:ff9b:1::1', '2002:7f00:1::', '2002:a9fe:a9fe::1'):
            with answer(private):
                self.assertIsNone(egress.public_address('x.example', 80), private)
        self.assertIsNone(egress.public_address('localhost', 80))
        for public in ('64:ff9b::5db8:d70e', '2002:5db8:d70e::1', '2606:4700::1111'):  # NAT64, 6to4 of a public IPv4
            with answer(public):
                self.assertIsNotNone(egress.public_address('x.example', 80), public)

    def test_private_destinations_refused(self):
        for raw in (b'CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n',
                    b'CONNECT [::1]:443 HTTP/1.1\r\n\r\n',
                    b'CONNECT localhost:8080 HTTP/1.1\r\n\r\n',
                    b'GET http://169.254.169.254/latest/meta-data/ HTTP/1.1\r\nHost: 169.254.169.254\r\n\r\n'):
            self.assertTrue(ask(raw).startswith(b'HTTP/1.1 403'), raw)

    def test_garbage_refused(self):
        for raw in (b'hello\r\n\r\n', b'GET /relative HTTP/1.1\r\n\r\n', b'GET ftp://x.example/ HTTP/1.1\r\n\r\n',
                    b'CONNECT x.example:notaport HTTP/1.1\r\n\r\n'):
            self.assertTrue(ask(raw).startswith(b'HTTP/1.1 400'), raw)

    def test_public_request_forwarded_once_with_connection_close(self):
        site = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(egress, 'public_address', return_value=('127.0.0.1', site.server_address[1])):
                out = ask(b'GET http://public.example/a?b=1 HTTP/1.1\r\nHost: public.example\r\n'
                          b'Proxy-Connection: keep-alive\r\n\r\n')
                tunnel = ask(b'CONNECT public.example:443 HTTP/1.1\r\n\r\nGET /t HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n')
        finally:
            site.shutdown()
            site.server_close()
        self.assertTrue(out.startswith(b'HTTP/1.0 200'), out)
        self.assertTrue(out.endswith(b'/a?b=1|close'), out)
        self.assertTrue(tunnel.startswith(b'HTTP/1.1 200 Connection Established\r\n\r\nHTTP/1.0 200'), tunnel)
        self.assertTrue(tunnel.endswith(b'/t|close'), tunnel)


if __name__ == '__main__':
    unittest.main()
