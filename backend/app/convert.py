"""Stored live events -> the replay events every algorithm in this repo reads (#20, for #23).

Not imported by the API itself: its image does not carry ``replay``.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from replay.engine import Edit
from replay.progsnap import Event

if TYPE_CHECKING:  # the hosted platform runs this in the browser, without SQLAlchemy
    from backend.app.db import StoredEvent

KINDS = {"edit": "edit", "run_start": "run"}  # the rest is "other", as in the 2021 loader


def to_replay_events(rows: Iterable[StoredEvent], clock: int = 0) -> list[Event]:
    """``rows`` in event-id order; ``clock`` is the time of the event before them, if any.

    A student's clock can step backwards, and replay needs time order. The event id is the true
    order, so a timestamp earlier than one before it is raised to that one.
    """
    out = []
    for r in rows:
        clock = max(clock, r.t_ms)
        edit = None
        if r.kind == "edit":
            edit = Edit(r.event_id, r.data["offset"], r.data["insert"], r.data["delete"])
        out.append(Event(r.event_id, clock, r.file, KINDS.get(r.kind, "other"), edit=edit))
    return out
