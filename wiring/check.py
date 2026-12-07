from dataclasses import dataclass


@dataclass(frozen=True)
class RouteReport:
    paths: dict[str, tuple[str, ...]]
    errors: tuple[dict, ...]


def resolve_paths(layout):
    upstream = {route.ref.channel: route.upstream for route in layout.routes}
    paths = {}
    errors = []
    for channel in sorted(upstream):
        if layout.host is None:
            errors.append({'channel': channel, 'reason': 'missing_host'})
            continue
        trail = []
        positions = {}
        current = channel
        while current != layout.host:
            if current in positions:
                cycle = sorted(trail[positions[current]:])
                errors.append({'channel': channel, 'reason': 'cycle', 'members': cycle})
                break
            if current not in upstream:
                reason = 'empty_upstream' if current is None else 'unknown_upstream'
                errors.append({'channel': channel, 'reason': reason, 'at': trail[-1], 'upstream': current})
                break
            positions[current] = len(trail)
            trail.append(current)
            current = upstream[current]
        else:
            paths[channel] = tuple([*trail, layout.host])
    return RouteReport(paths, tuple(errors))
