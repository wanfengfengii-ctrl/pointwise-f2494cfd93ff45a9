import json
import sqlite3
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from store import BusinessError, canonical, fail, transaction


@dataclass(frozen=True)
class RawJSON:
    body: str


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('Non-finite JSON number: ' + value)


class JsonServer(ThreadingHTTPServer):
    def __init__(self, port, handler, db_path, **settings):
        self.db_path = db_path
        self.settings = settings
        super().__init__(('127.0.0.1', port), handler)


class JsonHandler(BaseHTTPRequestHandler):
    routes = {}

    def log_message(self, format, *args):
        return

    def read_json(self):
        if self.headers.get_content_type() != 'application/json':
            fail(415, 'expected_json')
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError:
            fail(400, 'invalid_length')
        if not 0 < length <= 1024 * 1024:
            fail(413, 'invalid_body_size')
        try:
            return json.loads(self.rfile.read(length), object_pairs_hook=unique_object, parse_constant=reject_constant)
        except (ValueError, RecursionError):
            fail(400, 'invalid_json')

    def do_POST(self):
        status = 200
        try:
            route = self.routes.get(self.path)
            if route is None:
                fail(404, 'unknown_endpoint')
            method, write = route
            payload = self.read_json()
            with transaction(self.server.db_path, write=write) as db:
                response = getattr(self, method)(db, payload)
                body = response.body if isinstance(response, RawJSON) else canonical(response)
        except BusinessError as error:
            status, body = error.status, canonical(error.body)
        except sqlite3.OperationalError as error:
            if getattr(error, 'sqlite_errorcode', None) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            status, body = 503, canonical({'error': 'database_busy'})
        encoded = body.encode('ascii')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError):
            return
