"""Which help a student gets next (proposal §3.1.2, eq. 3.3). No database or network here (#24).

For a misconception with n unresolved detections the level is min(5, n). A detection counts when the
model has confirmed the pattern and it is in the code: when it appears, and again if it is still (or
again) there ``REPEAT_WINDOWS`` active windows after the last help. It is resolved after
``RESOLVE_WINDOWS`` active windows without it. Only windows in which the student works are counted.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from backend.worker.analysis import Key, LiveSession
from backend.worker.hints import LEVELS

# Both from the 2021 data (docs/interventions.md); a window ends every 10 s.
REPEAT_WINDOWS = 12
RESOLVE_WINDOWS = 30


@dataclass(frozen=True)
class Given:
    """Unresolved help that the student had, in this or an earlier session."""

    label: str
    level: int
    at_ms: int | None  # None if it was in another session


@dataclass(frozen=True)
class Next:
    key: Key  # the episode it is about
    label: str
    level: int


def resolved(
    live: LiveSession, now: int, given: Collection[Given], rejected: Collection[Key]
) -> set[str]:
    """Misconceptions that stopped. ``rejected``: patterns that the model judged harmless."""
    out = set()
    for label in {g.label for g in given}:
        here = [g.at_ms for g in given if g.label == label and g.at_ms is not None]
        seen = live.last_seen(label, ignore=rejected)
        since = max([*here, *([] if seen is None else [seen])], default=None)
        if any(k[2] == label for k in live.present() - set(rejected)):
            continue
        if live.windows_since(since, now) >= RESOLVE_WINDOWS:
            out.add(label)
    return out


def next_help(
    live: LiveSession, now: int, given: Collection[Given], confirmed: dict[Key, str]
) -> Next | None:
    """At most one hint at a time, for the pattern that has been there longest."""
    for key in sorted(set(confirmed) & live.present()):
        label = confirmed[key]
        if label != key[2]:
            continue  # the help is about the detector's pattern, not about another label
        had = [g for g in given if g.label == label]
        level = max((g.level for g in had), default=0) + 1
        here = [g.at_ms for g in had if g.at_ms is not None]
        if level > LEVELS or (here and live.windows_since(max(here), now) < REPEAT_WINDOWS):
            continue
        return Next(key, label, level)
    return None
