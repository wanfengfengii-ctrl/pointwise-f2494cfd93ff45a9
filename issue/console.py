import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from archive.coverage import check_coverage
from archive.intake import initialize_intake, receive_materials
from archive.provenance import load_archive_context
from archive.recovery import initialize_console_recoveries
from archive.retrieve import retrieve_volume
from archive.seal import initialize_volumes, seal_session
from http_api import JsonHandler, JsonServer, RawJSON
from issue.admission import initialize_openings, load_opening, open_session
from issue.orders import initialize_orders, issue_orders, load_active_orders, orders_for_round
from issue.receipts import current_install_receipts, initialize_returned_receipts, record_install_receipt
from issue.session import create_session, initialize_sessions, load_session
from store import bind_identity, counter, fail, fields, identifier, normalize_key, transaction
from wiring.drafts import encode_draft, initialize_drafts, load_draft, save_draft
from wiring.revisions import compare_revisions, encode_revision, initialize_revisions, load_revision, publish_revision
from wiring.sources import normalize_desks


class ConsoleHandler(JsonHandler):
    routes = {
        '/draft/save': ('save', True), '/draft': ('draft', False), '/publish': ('publish', True),
        '/revision': ('revision', False), '/compare': ('compare', False),
        '/session/create': ('create', True), '/session': ('session', False),
        '/issue': ('issue', True), '/orders': ('orders', False),
        '/install-receipt': ('return_receipt', True), '/install-receipts': ('receipts', False),
        '/open': ('open_session', True), '/opening': ('opening', False),
        '/intake': ('intake', True), '/seal': ('seal', True), '/volume': ('volume', False),
    }

    @property
    def keys(self):
        return self.server.settings['keys']

    def save(self, db, payload):
        fields(payload, ('draft', 'layout', 'presets'))
        return encode_draft(save_draft(db, payload['draft'], payload['layout'], payload['presets']))

    def draft(self, db, payload):
        fields(payload, ('draft',))
        return encode_draft(load_draft(db, payload['draft']))

    def publish(self, db, payload):
        fields(payload, ('draft',))
        return encode_revision(publish_revision(db, payload['draft']))

    def revision(self, db, payload):
        fields(payload, ('revision_id',))
        return encode_revision(load_revision(db, payload['revision_id']))

    def compare(self, db, payload):
        fields(payload, ('before', 'after'))
        return compare_revisions(db, payload['before'], payload['after'])

    def create(self, db, payload):
        fields(payload, ('session', 'desks'))
        if set(normalize_desks(payload['desks'])) != self.keys.keys():
            fail(409, 'session_desks_mismatch')
        return asdict(create_session(db, payload['session'], payload['desks']))

    def session(self, db, payload):
        fields(payload, ('session',))
        return asdict(load_session(db, payload['session']))

    def issue(self, db, payload):
        fields(payload, ('session', 'revision_id'))
        return {'orders': issue_orders(db, self.keys, payload['session'], payload['revision_id'])}

    def orders(self, db, payload):
        fields(payload, ('session',), ('round',))
        state = load_session(db, payload['session'])
        orders = orders_for_round(db, state, payload['round']) if 'round' in payload else load_active_orders(db, state)
        return {'orders': orders}

    def return_receipt(self, db, payload):
        fields(payload, ('session', 'receipt'))
        return record_install_receipt(db, self.keys, identifier(payload['session'], 'session'), payload['receipt'])

    def receipts(self, db, payload):
        fields(payload, ('session',), ('round',))
        state = load_session(db, payload['session'])
        round_number = counter(payload['round'], 1) if 'round' in payload else None
        return {'receipts': current_install_receipts(db, state, round_number)}

    def open_session(self, db, payload):
        fields(payload, ('session', 'receipts'), ('protected_desk',))
        return asdict(open_session(
            db, self.keys, payload['session'], payload['receipts'], payload.get('protected_desk'),
        ))

    def opening(self, db, payload):
        fields(payload, ('session',))
        return asdict(load_opening(db, identifier(payload['session'], 'session')))

    def intake(self, db, payload):
        fields(payload, ('session',), ('finishes', 'records', 'recovery'))
        context = load_archive_context(db, payload['session'], self.keys)
        received = receive_materials(
            db, context, self.keys, payload.get('finishes', []), payload.get('records', []),
            payload.get('recovery'),
        )
        coverage = asdict(check_coverage(context, received))
        if context.opening.protected_desk is None:
            coverage.pop('missing_recovery', None)
        return coverage

    def seal(self, db, payload):
        fields(payload, ('session',), ('finishes', 'records', 'recovery'))
        return seal_session(
            db, self.keys, payload['session'], payload.get('finishes', []),
            payload.get('records', []), payload.get('recovery'),
        )

    def volume(self, db, payload):
        fields(payload, ('volume_id',))
        return RawJSON(retrieve_volume(db, payload['volume_id']).body)


def serve_console(db_path, key_values, port=0):
    if type(key_values) is not dict or len(key_values) != 2:
        raise ValueError('Supply separate signing keys for the two desks')
    keys = {identifier(desk, 'desk'): normalize_key(value) for desk, value in key_values.items()}
    if len(set(keys.values())) != 2:
        raise ValueError('The two desk signing keys must be distinct')
    with transaction(db_path, write=True) as db:
        bind_identity(db, {'service': 'console', 'keys': {desk: hashlib.sha256(key).hexdigest() for desk, key in keys.items()}})
        for initialize in (
            initialize_drafts, initialize_revisions, initialize_sessions, initialize_orders,
            initialize_returned_receipts, initialize_openings, initialize_intake,
            initialize_console_recoveries, initialize_volumes,
        ):
            initialize(db)
    return JsonServer(port, ConsoleHandler, db_path, keys=keys)


def main():
    parser = argparse.ArgumentParser(description='Run the rehearsal console on loopback')
    parser.add_argument('--db', required=True)
    parser.add_argument('--keys', required=True, type=Path)
    parser.add_argument('--port', type=int, default=8010)
    options = parser.parse_args()
    keys = json.loads(options.keys.read_text(encoding='utf-8'))
    with serve_console(options.db, keys, options.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
