import http.client
import json
import tempfile
import unittest
from contextlib import closing
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from threading import Thread

from desk.service import serve_desk
from issue.console import serve_console


@dataclass(frozen=True)
class Response:
    status: int
    raw: bytes

    @property
    def data(self):
        return json.loads(self.raw)


def sample(name='day'):
    path = Path(__file__).resolve().parents[1] / 'samples' / (name + '.json')
    return json.loads(path.read_text(encoding='utf-8'))


def draft_sample(name='day'):
    value = sample(name)
    return {key: value[key] for key in ('draft', 'layout', 'presets')}


def reverse_draft():
    draft = draft_sample()
    for route in draft['layout']['routes']:
        route['upstream'] = {'A1': 'B1', 'B1': 'S'}[route['channel']]
    return draft


def send(address, path, body):
    with closing(http.client.HTTPConnection(*address, timeout=5)) as connection:
        connection.request('POST', path, body, {'Content-Type': 'application/json'})
        with connection.getresponse() as response:
            return Response(response.status, response.read())


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.address = server.server_address
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise AssertionError('HTTP listener did not exit')


class Rig:
    def __init__(self, cleanup):
        temporary = tempfile.TemporaryDirectory(prefix='rehearsal-')
        cleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.keys = {'A': 'a1' * 32, 'B': 'b2' * 32}
        self.nodes = {}
        cleanup(self.close)
        for name in ('console', 'A', 'B'):
            self.start(name)

    def start(self, name):
        if name in self.nodes:
            raise ValueError('Listener already started')
        database = self.root / (name + '.sqlite3')
        if name == 'console':
            server = serve_console(database, self.keys)
        else:
            server = serve_desk(database, name, self.keys[name])
        self.nodes[name] = RunningServer(server)

    def stop(self, name):
        self.nodes.pop(name).close()

    def restart(self, name):
        self.stop(name)
        self.start(name)

    def close(self):
        for name in list(self.nodes):
            self.stop(name)

    def hold(self, name, path, payload):
        body = json.dumps(payload).encode('utf-8')

        def deliver():
            return send(self.nodes[name].address, path, body)

        return deliver

    def call(self, name, path, **payload):
        return self.hold(name, path, payload)()

    def ok(self, name, path, **payload):
        response = self.call(name, path, **payload)
        if response.status != 200:
            raise AssertionError((name, path, response.status, response.data))
        return response.data

    def deliver_then_drop(self, name, path, **payload):
        destination = self.nodes[name].address
        delivered = Queue()

        class DropAfterForward(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers['Content-Length']))
                delivered.put(send(destination, self.path, body))
                self.close_connection = True

        relay = RunningServer(HTTPServer(('127.0.0.1', 0), DropAfterForward))
        try:
            try:
                send(relay.address, path, json.dumps(payload).encode('utf-8'))
            except http.client.RemoteDisconnected:
                return delivered.get(timeout=5)
            raise AssertionError('Client unexpectedly received an HTTP response')
        finally:
            relay.close()

    def publish(self, draft=None):
        value = draft_sample() if draft is None else draft
        self.ok('console', '/draft/save', **value)
        return self.ok('console', '/publish', draft=value['draft'])

    def create(self, session):
        return self.ok('console', '/session/create', session=session, desks=['A', 'B'])

    def issue(self, session, revision):
        result = self.ok('console', '/issue', session=session, revision_id=revision['revision_id'])
        return {order['data']['desk']: order for order in result['orders']}

    def install(self, desk, order, revision):
        return self.ok(desk, '/install', order=order, revision=revision)

    def prepare(self, session='show', revision=None):
        revision = self.publish() if revision is None else revision
        self.create(session)
        orders = self.issue(session, revision)
        receipts = {desk: self.install(desk, orders[desk], revision) for desk in orders}
        return revision, orders, receipts

    def open(self, session, receipts, protected_desk=None):
        payload = {'session': session, 'receipts': list(receipts.values())}
        if protected_desk is not None:
            payload['protected_desk'] = protected_desk
        basis = self.ok('console', '/open', **payload)
        for desk, opening in basis['passes'].items():
            self.ok(desk, '/apply-opening', basis=opening)
        return basis

    def opened(self, session='show', revision=None, protected_desk=None):
        revision, orders, receipts = self.prepare(session, revision)
        return revision, orders, receipts, self.open(session, receipts, protected_desk)

    def protected_listen(self, desk, segment, operation, reading, session='show', channel=None):
        return self.ok(
            desk, '/listen', session=session, operation=operation,
            channel=channel or desk + '1', db=reading, segment=segment,
        )

    def resume_monitoring(self, desk, session, recovery_id):
        return self.ok(desk, '/resume-monitoring', session=session, recovery_id=recovery_id)

    def listen(self, desk, operation, reading, session='show', channel=None):
        return self.ok(desk, '/listen', session=session, operation=operation, channel=channel or desk + '1', db=reading)

    def finish(self, desk, session='show'):
        return self.ok(desk, '/finish', session=session, operation='wrap')


class RehearsalTest(unittest.TestCase):
    def setUp(self):
        self.rig = Rig(self.addCleanup)

    def assert_error(self, response, status, code):
        self.assertEqual((response.status, response.data.get('error')), (status, code), response.data)


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False, sort_keys=True))
