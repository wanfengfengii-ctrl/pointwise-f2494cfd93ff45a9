import json
from dataclasses import asdict, dataclass

from desk.patch import load_patch, write_installed_group
from issue.orders import verify_order
from store import artifact_id, canonical, fail, fingerprint, same, sign
from wiring.presets import encode_preset, preset_for_desk
from wiring.revisions import decode_revision


@dataclass(frozen=True)
class InstallReceipt:
    session: str
    round: int
    desk: str
    revision_id: str
    order_id: str
    preset: dict


def installation_facts(order, order_id):
    return asdict(InstallReceipt(order.session, order.round, order.desk, order.revision_id, order_id, order.preset))


def initialize_installations(db):
    db.execute('CREATE TABLE IF NOT EXISTS installations (order_id TEXT PRIMARY KEY, revision_hash TEXT NOT NULL, body TEXT NOT NULL)')


def find_install_receipt(db, order_id):
    row = db.execute('SELECT body FROM installations WHERE order_id = ?', (order_id,)).fetchone()
    return json.loads(row['body']) if row is not None else None


def install_order(db, desk, key, envelope, revision_value):
    order = verify_order(envelope, key) if _destined_for(envelope, desk) else None
    if order is None:
        fail(409, 'wrong_desk', desk=desk)
    order_id = artifact_id(envelope)
    revision_hash = fingerprint('install-input', revision_value)
    prior = db.execute('SELECT revision_hash, body FROM installations WHERE order_id = ?', (order_id,)).fetchone()
    if prior is not None:
        if prior['revision_hash'] != revision_hash:
            fail(409, 'operation_conflict', order_id=order_id)
        return json.loads(prior['body'])
    patch = load_patch(db, order.session)
    if patch is not None:
        if patch.opening_id is not None:
            fail(409, 'locked_patch', session=order.session)
        if order.round <= patch.order.round:
            fail(409, 'stale_order', round=order.round, installed_round=patch.order.round)
    revision = decode_revision(revision_value)
    if revision.revision_id != order.revision_id:
        fail(409, 'wrong_revision', order_id=order_id)
    if not same(order.preset, encode_preset(preset_for_desk(revision.presets, desk))):
        fail(409, 'wrong_preset', order_id=order_id)
    receipt = sign('install', installation_facts(order, order_id), key)
    write_installed_group(db, order, order_id, artifact_id(receipt), revision)
    db.execute('INSERT INTO installations VALUES (?, ?, ?)', (order_id, revision_hash, canonical(receipt)))
    return receipt


def _destined_for(envelope, desk):
    from store import artifact_data

    return artifact_data(envelope, 'prepare').get('desk') == desk
