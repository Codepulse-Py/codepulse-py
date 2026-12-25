"""The live analysis (docs/pipeline.md) and the hint ladder (docs/interventions.md) for one page.

The worker of the server version does this for all sessions, with a database and a queue. Here the
student's own browser does it for one session, with the same code, and asks the gateway about what
it found. JSON in, JSON out: the caller is JavaScript.
"""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

from backend.worker.analysis import Key, LiveSession
from backend.worker.hints import build, checked_question, question_prompt
from backend.worker.ladder import Given, next_help, resolved

COMMON = {"id", "t", "file", "kind"}


def _key(d: dict) -> Key:
    return (d["start_ms"], d["file"], d["detector"], d["rule"])


class Page:
    def __init__(self) -> None:
        self.live = LiveSession()

    def feed(self, events: str) -> None:
        """The next recorded events (``frontend/src/recorder.ts``)."""
        self.live.feed(
            [
                SimpleNamespace(
                    event_id=e["id"],
                    t_ms=e["t"],
                    file=e["file"],
                    kind=e["kind"],
                    data={k: v for k, v in e.items() if k not in COMMON},
                )
                for e in json.loads(events)
            ]
        )

    def look(self, now: int, detections: str) -> str:
        """Patterns to ask about, apart from those that ``detections`` already holds."""
        step = self.live.step(now, {_key(d) for d in json.loads(detections)})
        found = []
        for c in step.ready:
            start_ms, file, detector, rule = c.key
            here = self.live.finding(c.key)
            found.append(
                {
                    "start_ms": start_ms,
                    "file": file,
                    "detector": detector,
                    "rule": rule,
                    "line": c.line,
                    "present": c.present,
                    "probs": c.probs,
                    "prompt": {
                        "classify": c.messages,
                        "question": question_prompt(*here) if here else None,
                    },
                }
            )
        return json.dumps({"ready": found, "next_ms": step.next_ms})

    def help(self, now: int, detections: str, given: str) -> str:
        """Which misconceptions are over, and the next hint if it is time for one.

        ``given``: the student's open hints, with ``at_ms`` null for those of other sessions.
        """
        judged = {_key(d): d for d in json.loads(detections) if d["status"] == "answered"}
        had = [Given(g["label"], g["level"], g["at_ms"]) for g in json.loads(given)]
        rejected = {k for k, d in judged.items() if not d["flagged"]}
        over = resolved(self.live, now, had, rejected)
        had = [g for g in had if g.label not in over]
        flagged = {k: d["label"] for k, d in judged.items() if d["flagged"]}
        return json.dumps({"resolved": sorted(over), "hint": self._hint(now, had, flagged, judged)})

    def _hint(self, now: int, had: list[Given], flagged: dict, judged: dict) -> dict | None:
        chosen = next_help(self.live, now, had, flagged)
        found = self.live.finding(chosen.key) if chosen else None
        if found is None:
            return None  # nothing to help with, or the code does not parse at the moment
        source, f = found
        d = judged[chosen.key]
        hint, by_model = build(chosen.level, source, f), False
        if chosen.level == 1 and (question := checked_question(d.get("question") or "", f)):
            hint, by_model = replace(hint, text=question), True
        return {
            "detection": d["id"],
            "label": chosen.label,
            "level": chosen.level,
            "at_ms": now,
            "line": f.line,
            "content": hint.content(),
            "by_model": by_model,
        }
