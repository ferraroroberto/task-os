"""Labels (#1020): the owner's tags, managed in Settings → Labels.

``/api/labels`` lists, creates, renames (a clash merges), recolours, reorders,
deletes and clears them; ``/api/labels/restore`` is the Undo of a delete or a
clear. A task's own labels are set through ``PUT /api/tasks/{id}/labels``; a
selection's ride ``POST /api/tasks/bulk`` (``labels``) with the other row
actions. The rules are
``src/tasks/labels.py``'s; this module only shapes requests.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from app.webapp.routers._helpers import resolve_actor
from src import tasks_repo as repo
from src.db import get_db

router = APIRouter(prefix="/api", tags=["labels"])


class LabelCreate(BaseModel):
    name: str
    colour: str | None = None


class LabelUpdate(BaseModel):
    name: str | None = None
    colour: str | None = None
    actor: str | None = None


class LabelOrder(BaseModel):
    ids: list[int]


class LabelClear(BaseModel):
    closed_only: bool = False
    actor: str | None = None


class LabelRestore(BaseModel):
    task_ids: list[int] = Field(max_length=5000)
    #: the label still exists (the Undo of a clear) …
    label_id: int | None = None
    #: … or it is recreated as it was (the Undo of a delete)
    name: str | None = None
    colour: str | None = None
    position: int | None = None
    actor: str | None = None


class TaskLabels(BaseModel):
    ids: list[int]
    actor: str | None = None


@router.get("/labels")
def list_labels(db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"items": repo.list_labels(db), "colours": list(repo.LABEL_COLOURS)}


@router.post("/labels", status_code=201)
def create_label(body: LabelCreate, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.create_label(db, body.name, colour=body.colour)


@router.put("/labels/order")
def reorder_labels(body: LabelOrder, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return {"items": repo.reorder_labels(db, body.ids)}


@router.post("/labels/restore")
def restore_label(
    body: LabelRestore, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    if body.label_id is None and not body.name:
        raise repo.ValidationError("restore needs the label's id, or its name to recreate it")
    return repo.restore_label(
        db,
        task_ids=body.task_ids,
        label_id=body.label_id,
        name=body.name,
        colour=body.colour,
        position=body.position,
        actor=resolve_actor(request, body.actor),
    )


@router.patch("/labels/{label_id}")
def update_label(
    label_id: int, body: LabelUpdate, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.update_label(
        db, label_id, name=body.name, colour=body.colour, actor=resolve_actor(request, body.actor)
    )


@router.delete("/labels/{label_id}")
def delete_label(label_id: int, request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.delete_label(db, label_id, actor=resolve_actor(request))


@router.post("/labels/{label_id}/clear")
def clear_label(
    label_id: int, body: LabelClear, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.clear_label(
        db, label_id, closed_only=body.closed_only, actor=resolve_actor(request, body.actor)
    )


@router.put("/tasks/{task_id}/labels")
def set_task_labels(
    task_id: int, body: TaskLabels, request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    repo.set_task_labels(db, task_id, body.ids, actor=resolve_actor(request, body.actor))
    return repo.get_task(db, task_id)
