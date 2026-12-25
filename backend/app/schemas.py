"""Wire format of the ingest API: sessions, consent and keystroke events (#20).

Offsets are 0-based **character** (Unicode code point) offsets into the file, as in the 2021
dataset, with ``\\n`` line endings. JavaScript string offsets count UTF-16 units, so the editor
(#21) must convert them for text outside the Basic Multilingual Plane.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

BATCH_MS = 100  # how often the editor flushes its buffer
MAX_BATCH = 500  # events per batch; a reconnecting client resends in chunks
MAX_TEXT = 100_000  # characters in one insert or delete
MAX_PROGRAM = 200_000  # characters in all files of one run


def _no_nul(text: str) -> str:
    if "\x00" in text:
        raise ValueError("NUL characters are not allowed")  # PostgreSQL cannot store them
    return text


Text = Annotated[str, Field(max_length=MAX_TEXT), AfterValidator(_no_nul)]
Name = Annotated[str, Field(min_length=1, max_length=255), AfterValidator(_no_nul)]
# A pseudonymous code. The pattern also keeps out e-mail addresses and full names.
Code = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Offset = Annotated[int, Field(ge=0, le=10_000_000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


# ---------------------------------------------------------------- sessions


class ConsentIn(Strict):
    accepted: Literal[True]
    version: Literal["2026-12d"]  # change it when the consent text changes


class SessionIn(Strict):
    participant: Code
    assignment: Code
    consent: ConsentIn


class SessionOut(BaseModel):
    session_id: str
    token: str  # shown once; only its hash is stored
    batch_ms: int = BATCH_MS
    max_batch: int = MAX_BATCH


# ---------------------------------------------------------------- events


class _Event(Strict):
    id: int = Field(ge=1, le=2**53 - 1)  # 1, 2, 3, ... within the session
    t: int = Field(ge=0, le=2**53 - 1)  # client clock, ms since the epoch
    file: Name


class EditEvent(_Event):
    """Delete ``delete`` at ``offset``, then insert ``insert`` there."""

    kind: Literal["edit"]
    offset: Offset
    insert: Text = ""
    delete: Text = ""
    pasted: bool = False

    @model_validator(mode="after")
    def _changes_something(self):
        if not (self.insert or self.delete):
            raise ValueError("an edit must insert or delete text")
        return self


class KeyEvent(_Event):
    kind: Literal["key"]
    key: Annotated[str, Field(min_length=1, max_length=32), AfterValidator(_no_nul)]


class CursorEvent(_Event):
    kind: Literal["cursor"]
    offset: Offset


class RunStartEvent(_Event):
    kind: Literal["run_start"]


class RunEndEvent(_Event):
    kind: Literal["run_end"]
    exit_code: int = Field(ge=-(2**31), le=2**31 - 1)
    error_type: Annotated[str, Field(max_length=100), AfterValidator(_no_nul)] = ""


EventIn = Annotated[
    EditEvent | KeyEvent | CursorEvent | RunStartEvent | RunEndEvent, Field(discriminator="kind")
]


class Batch(Strict):
    events: Annotated[list[EventIn], Field(min_length=1, max_length=MAX_BATCH)]

    @model_validator(mode="after")
    def _consecutive(self):
        ids = [e.id for e in self.events]
        if ids != list(range(ids[0], ids[0] + len(ids))):
            raise ValueError("event ids must be consecutive")
        return self


BATCH = TypeAdapter(Batch)


# ---------------------------------------------------------------- runs

# A relative path. No part may start with a dot or a dash.
Path = Annotated[
    str, Field(max_length=255, pattern=r"^[A-Za-z0-9_][\w .-]*(/[A-Za-z0-9_][\w .-]*)*$")
]


class RunIn(Strict):
    """Run ``entry`` with the session's files around it."""

    id: int = Field(ge=1, le=2**53 - 1)  # of the ``run_start`` event
    entry: Path
    files: Annotated[dict[Path, Text], Field(min_length=1, max_length=50)]
    stdin: Text = ""

    @model_validator(mode="after")
    def _runnable(self):
        if self.entry not in self.files:
            raise ValueError("entry must be one of the files")
        if sum(map(len, self.files.values())) > MAX_PROGRAM:
            raise ValueError(f"the files have more than {MAX_PROGRAM} characters")
        if any(a.startswith(f"{b}/") for a in self.files for b in self.files):
            raise ValueError("a name is both a file and a folder")
        return self


RUN = TypeAdapter(RunIn)
