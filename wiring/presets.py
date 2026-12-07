from dataclasses import dataclass

from store import array, fail, fields, identifier


@dataclass(frozen=True)
class DeskPreset:
    desk: str
    channels: tuple[str, ...]
    limit_db: int


def normalize_presets(value, layout):
    by_desk = {}
    assigned = {desk: set() for desk in layout.desks}
    for route in layout.routes:
        assigned[route.ref.desk].add(route.ref.channel)
    for row in array(value):
        fields(row, ('desk', 'channels', 'limit_db'))
        desk = identifier(row['desk'], 'desk')
        channels = tuple(identifier(channel, 'channel') for channel in array(row['channels']))
        if desk not in assigned or desk in by_desk:
            fail(400, 'invalid_preset_desk', desk=desk)
        if not 1 <= len(channels) <= 2 or len(set(channels)) != len(channels) or set(channels) != assigned[desk]:
            fail(400, 'invalid_preset_members', desk=desk, assigned=sorted(assigned[desk]))
        if type(row['limit_db']) is not int:
            fail(400, 'invalid_limit', desk=desk)
        by_desk[desk] = DeskPreset(desk, channels, row['limit_db'])
    if by_desk.keys() != assigned.keys():
        fail(400, 'missing_presets', desks=[desk for desk in layout.desks if desk not in by_desk])
    return tuple(by_desk[desk] for desk in layout.desks)


def preset_for_desk(presets, desk):
    for preset in presets:
        if preset.desk == desk:
            return preset
    fail(409, 'preset_not_available', desk=desk)


def encode_preset(preset):
    return {'desk': preset.desk, 'channels': list(preset.channels), 'limit_db': preset.limit_db}
