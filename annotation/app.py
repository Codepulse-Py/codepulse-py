"""Local web tool for labelling the verification sample (#10).

    python scripts/annotate.py serve --annotator A            # the author: every item
    python scripts/annotate.py serve --annotator B --shared   # second annotator: shared subset

Each annotator's labels go to data/labels/annotations_<annotator>.csv and are
written on every click, so the tool can be closed and resumed at any time.
Annotators never see each other's labels.
"""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from annotation.codebook import CODEBOOK, LABELS

FIELDS = ["item_id", "label", "note", "annotator", "labelled_at"]


class Label(BaseModel):
    item_id: str
    label: str
    note: str = ""


class Store:
    """One annotator's labels, persisted to CSV after every change."""

    def __init__(self, path: Path, annotator: str):
        self.path, self.annotator = path, annotator
        self.labels: dict[str, dict] = {}
        if path.exists():
            with path.open(newline="") as f:
                for row in csv.DictReader(f):
                    self.labels[row["item_id"]] = row

    def put(self, item_id: str, label: str, note: str) -> None:
        self.labels[item_id] = {
            "item_id": item_id,
            "label": label,
            "note": note,
            "annotator": self.annotator,
            "labelled_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", newline="") as f:
            writer = csv.DictWriter(f, FIELDS)
            writer.writeheader()
            writer.writerows(self.labels.values())
        tmp.replace(self.path)


def create_app(items_path: Path, labels_dir: Path, annotator: str, shared_only: bool) -> FastAPI:
    items = [json.loads(line) for line in items_path.read_text().splitlines() if line.strip()]
    if shared_only:
        items = [i for i in items if i.get("shared")]
    order = [i["item_id"] for i in items]
    by_id = {i["item_id"]: i for i in items}
    store = Store(labels_dir / f"annotations_{annotator}.csv", annotator)
    app = FastAPI(title=f"CodePulse-Py annotation ({annotator})")

    @app.get("/", response_class=HTMLResponse)
    def page() -> HTMLResponse:
        return HTMLResponse(PAGE, headers={"Cache-Control": "no-store"})

    @app.get("/api/meta")
    def meta() -> dict:
        return {
            "annotator": annotator,
            "shared_only": shared_only,
            "total": len(order),
            "done": sum(i in store.labels for i in order),
            "labels": LABELS,
            "codebook": {k: {"title": t, "yes": y, "no": n} for k, (t, y, n) in CODEBOOK.items()},
            "first_open": next(
                (i for i in order if i not in store.labels), order[0] if order else None
            ),
        }

    @app.get("/api/item/{item_id}")
    def item(item_id: str) -> dict:
        if item_id not in by_id:
            raise HTTPException(404, "unknown item")
        i = order.index(item_id)
        content = {k: v for k, v in by_id[item_id].items() if k != "shared"}
        return {
            **content,
            "position": i + 1,
            "previous": order[i - 1] if i > 0 else None,
            "next": order[i + 1] if i + 1 < len(order) else None,
            "next_open": next(
                (x for x in order[i + 1 :] + order[:i] if x not in store.labels), None
            ),
            "saved": store.labels.get(item_id),
        }

    @app.post("/api/label")
    def label(body: Label) -> dict:
        if body.item_id not in by_id:
            raise HTTPException(404, "unknown item")
        if body.label not in LABELS:
            raise HTTPException(422, f"label must be one of {LABELS}")
        store.put(body.item_id, body.label, body.note)
        return {"ok": True, "done": sum(i in store.labels for i in order)}

    return app


PAGE = (Path(__file__).with_name("index.html")).read_text()
