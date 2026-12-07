import hashlib
import hmac
import json
import sqlite3
from contextlib import closing, contextmanager


class BusinessError(Exception):
    def __init__(self, status, code, **details):
        super().__init__(code)
        self.status = status
        self.body = {'error': code, **details}


def fail(status, code, **details):
    raise BusinessError(status, code, **details)


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False)


def fingerprint(prefix, value):
    return prefix + '-' + hashlib.sha256(canonical(value).encode('ascii')).hexdigest()


def same(left, right):
    return canonical(left) == canonical(right)


def fields(value, required, optional=()):
    if type(value) is not dict:
        fail(400, 'expected_object')
    missing = sorted(set(required) - value.keys())
    extra = sorted(value.keys() - set(required) - set(optional))
    if missing or extra:
        fail(400, 'invalid_fields', missing=missing, extra=extra)
    return value


def array(value):
    if type(value) is not list:
        fail(400, 'expected_array')
    return value


def identifier(value, field):
    if type(value) is not str or not value or value != value.strip() or '\x00' in value:
        fail(400, 'invalid_identifier', field=field)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        fail(400, 'invalid_identifier', field=field)
    return value


def counter(value, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        fail(400, 'invalid_counter', minimum=minimum)
    return value


def normalize_key(value):
    if type(value) is not str or len(value) != 64:
        raise ValueError('Signing keys must be 64 hexadecimal characters')
    key = bytes.fromhex(value)
    if len(key) != 32:
        raise ValueError('Signing keys must contain 32 bytes')
    return key


def sign(kind, data, key):
    message = {'kind': kind, 'data': data}
    mac = hmac.digest(key, canonical(message).encode('ascii'), 'sha256').hex()
    return {**message, 'mac': mac}


def artifact_data(value, kind):
    fields(value, ('kind', 'data', 'mac'))
    if value['kind'] != kind or type(value['data']) is not dict or type(value['mac']) is not str:
        fail(409, 'invalid_evidence', kind=kind)
    return value['data']


def verify(value, kind, key):
    data = artifact_data(value, kind)
    expected = sign(kind, data, key)['mac']
    if not hmac.compare_digest(value['mac'].encode('utf-8', 'surrogatepass'), expected.encode('ascii')):
        fail(409, 'invalid_evidence', kind=kind)
    return data


def artifact_id(value):
    return fingerprint(value['kind'], value)


@contextmanager
def transaction(path, *, write):
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        with connection:
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield connection


def bind_identity(db, identity):
    db.execute('CREATE TABLE IF NOT EXISTS service_identity (slot INTEGER PRIMARY KEY CHECK(slot = 1), body TEXT NOT NULL)')
    stored = db.execute('SELECT body FROM service_identity WHERE slot = 1').fetchone()
    body = canonical(identity)
    if stored is None:
        db.execute('INSERT INTO service_identity VALUES (1, ?)', (body,))
    elif stored['body'] != body:
        raise ValueError('Database belongs to another service identity')
