from dataclasses import dataclass

from store import array, fail, fields, identifier


@dataclass(frozen=True)
class ChannelRef:
    desk: str
    channel: str


@dataclass(frozen=True)
class ChannelRoute:
    ref: ChannelRef
    upstream: str | None


@dataclass(frozen=True)
class SourceLayout:
    host: str | None
    desks: tuple[str, ...]
    routes: tuple[ChannelRoute, ...]


def normalize_desks(value):
    desks = tuple(identifier(desk, 'desk') for desk in array(value))
    if len(desks) != 2 or len(set(desks)) != 2:
        fail(400, 'expected_two_desks')
    return desks


def optional_ref(value, field):
    return None if value is None or value == '' else identifier(value, field)


def normalize_layout(value):
    fields(value, ('host', 'desks', 'routes'))
    host = optional_ref(value['host'], 'host')
    desks = normalize_desks(value['desks'])
    routes = {}
    for row in array(value['routes']):
        fields(row, ('desk', 'channel', 'upstream'))
        desk = identifier(row['desk'], 'desk')
        channel = identifier(row['channel'], 'channel')
        if desk not in desks:
            fail(400, 'unknown_desk', desk=desk)
        if channel in routes or channel == host:
            fail(400, 'duplicate_source', channel=channel)
        routes[channel] = ChannelRoute(ChannelRef(desk, channel), optional_ref(row['upstream'], 'upstream'))
    return SourceLayout(host, desks, tuple(routes[key] for key in sorted(routes)))


def encode_layout(layout):
    return {
        'host': layout.host,
        'desks': list(layout.desks),
        'routes': [
            {'desk': route.ref.desk, 'channel': route.ref.channel, 'upstream': route.upstream}
            for route in layout.routes
        ],
    }
