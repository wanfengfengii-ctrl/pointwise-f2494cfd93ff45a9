import argparse
import hashlib
from dataclasses import asdict
from pathlib import Path

from desk.install import find_install_receipt, initialize_installations, install_order
from desk.listen import resolve_installed_path
from desk.lock import apply_opening
from desk.patch import describe_patch, initialize_patches, load_patch
from http_api import JsonHandler, JsonServer
from monitor.finish import finish_checks, initialize_finishes, load_finish
from monitor.journal import record_listening
from monitor.receipts import get_listening_receipt, initialize_listening_receipts, list_listening_receipts
from store import bind_identity, fail, fields, identifier, normalize_key, transaction


class DeskHandler(JsonHandler):
    routes = {
        '/install': ('install', True), '/install-receipt': ('installation', False),
        '/apply-opening': ('opening', True), '/patch': ('patch', False),
        '/listen-path': ('listen_path', False), '/listen': ('listen', True),
        '/listening-receipt': ('listening_receipt', False), '/finish': ('finish', True),
        '/finish-receipt': ('finish_receipt', False),
    }

    @property
    def desk(self):
        return self.server.settings['desk']

    @property
    def key(self):
        return self.server.settings['key']

    def install(self, db, payload):
        fields(payload, ('order', 'revision'))
        return install_order(db, self.desk, self.key, payload['order'], payload['revision'])

    def installation(self, db, payload):
        fields(payload, ('order_id',))
        receipt = find_install_receipt(db, identifier(payload['order_id'], 'order_id'))
        if receipt is None:
            fail(404, 'install_receipt_not_found')
        return receipt

    def opening(self, db, payload):
        fields(payload, ('basis',))
        return apply_opening(db, self.desk, self.key, payload['basis'])

    def patch(self, db, payload):
        fields(payload, ('session',))
        patch = load_patch(db, identifier(payload['session'], 'session'))
        if patch is None:
            fail(404, 'patch_not_found')
        return describe_patch(patch)

    def listen_path(self, db, payload):
        fields(payload, ('session', 'channel'))
        return asdict(resolve_installed_path(db, self.desk, identifier(payload['session'], 'session'), payload['channel']))

    def listen(self, db, payload):
        fields(payload, ('session', 'operation', 'channel', 'db'))
        return record_listening(
            db, self.desk, self.key, identifier(payload['session'], 'session'),
            payload['operation'], payload['channel'], payload['db'],
        )

    def listening_receipt(self, db, payload):
        fields(payload, ('session', 'operation'))
        receipt = get_listening_receipt(db, identifier(payload['session'], 'session'), identifier(payload['operation'], 'operation'))
        if receipt is None:
            fail(404, 'listening_receipt_not_found')
        return receipt

    def finish(self, db, payload):
        fields(payload, ('session', 'operation'))
        return finish_checks(db, self.desk, self.key, identifier(payload['session'], 'session'), payload['operation'])

    def finish_receipt(self, db, payload):
        fields(payload, ('session',))
        session = identifier(payload['session'], 'session')
        envelope = load_finish(db, session)
        if envelope is None:
            fail(404, 'finish_not_found')
        return {'finish': envelope, 'records': list_listening_receipts(db, session, envelope['data']['last_sequence'])}


def serve_desk(db_path, desk, key_hex, port=0):
    desk = identifier(desk, 'desk')
    key = normalize_key(key_hex)
    with transaction(db_path, write=True) as db:
        bind_identity(db, {'service': 'desk', 'desk': desk, 'key': hashlib.sha256(key).hexdigest()})
        initialize_patches(db)
        initialize_installations(db)
        initialize_listening_receipts(db)
        initialize_finishes(db)
    return JsonServer(port, DeskHandler, db_path, desk=desk, key=key)


def main():
    parser = argparse.ArgumentParser(description='Run one rehearsal monitor desk on loopback')
    parser.add_argument('--db', required=True)
    parser.add_argument('--desk', required=True)
    parser.add_argument('--key-file', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8011)
    options = parser.parse_args()
    with serve_desk(options.db, options.desk, options.key_file.read_text(encoding='utf-8').strip(), options.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
