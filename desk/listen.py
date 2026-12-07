from dataclasses import dataclass

from desk.lock import require_locked_patch
from store import fail, identifier
from wiring.presets import preset_for_desk


@dataclass(frozen=True)
class ListeningPath:
    channel: str
    path: tuple[str, ...]
    limit_db: int
    revision_id: str
    order_id: str
    install_id: str
    opening_id: str


def resolve_installed_path(db, desk, session, channel):
    channel = identifier(channel, 'channel')
    patch = require_locked_patch(db, desk, session)
    preset = preset_for_desk(patch.revision.presets, desk)
    if channel not in preset.channels:
        fail(404, 'channel_not_installed', desk=desk, channel=channel)
    return ListeningPath(
        channel, patch.revision.paths[channel], preset.limit_db, patch.revision.revision_id,
        patch.order_id, patch.install_id, patch.opening_id,
    )
