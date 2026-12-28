from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from urllib.parse import urlencode
from wsgiref.simple_server import WSGIRequestHandler, make_server

from app import create_app


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class WebCase(TestCase):
    def setUp(self):
        folder = TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'test.db'
        self.server = make_server('127.0.0.1', 0, create_app(self.path), handler_class=QuietHandler)
        self.server.timeout = 3
        self.addCleanup(self.server.server_close)

    def request(self, path, data=None, status=None):
        client = HTTPConnection('127.0.0.1', self.server.server_port, timeout=4)
        try:
            if data is None:
                client.request('GET', path)
            else:
                client.request('POST', path, urlencode(data, doseq=True), {'Content-Type': 'application/x-www-form-urlencoded'})
            self.server.handle_request()
            result = client.getresponse()
            body = result.read().decode()
            self.assertEqual(result.status, status or (200 if data is None else 303), body[-500:])
            return result.getheader('Location') or body
        finally:
            client.close()

    def reopen(self):
        self.server.set_app(create_app(self.path))
