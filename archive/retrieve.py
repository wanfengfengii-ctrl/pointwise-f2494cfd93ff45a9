from archive.seal import load_sealed_volume
from store import fail, identifier


def retrieve_volume(db, volume_id):
    volume_id = identifier(volume_id, 'volume_id')
    volume = load_sealed_volume(db, volume_id)
    if volume is None:
        fail(404, 'volume_not_found', volume_id=volume_id)
    return volume
