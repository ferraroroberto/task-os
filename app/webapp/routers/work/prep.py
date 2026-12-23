"""A label's prep: buckets, order, notes and covered ticks for one review.

Every route answers the whole prep (``GET /api/labels/{id}/prep``'s shape), so
the client redraws from one answer after each write. The rules are
``src/tasks/prep.py``'s; this module only shapes requests.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src import tasks_repo as repo
from src.core.db import get_db

router = APIRouter(prefix="/api/labels/{label_id}/prep", tags=["prep"])


class PrepNote(BaseModel):
    note: str = ""


class BucketCreate(BaseModel):
    name: str
    colour: str | None = None


class BucketUpdate(BaseModel):
    name: str | None = None
    colour: str | None = None
    note: str | None = None


class BucketOrder(BaseModel):
    ids: list[int] = Field(max_length=100)


class Placement(BaseModel):
    task_id: int
    #: None puts the task back in *Not sorted*
    bucket_id: int | None = None
    #: its place among the column's tasks; None = at the end
    index: int | None = None


class PrepTask(BaseModel):
    note: str | None = None
    covered: bool | None = None


@router.get("")
def get_prep(label_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.get_prep(db, label_id)


@router.patch("")
def set_prep_note(label_id: int, body: PrepNote, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.set_prep_note(db, label_id, body.note)


@router.delete("")
def clear_prep(label_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.clear_prep(db, label_id)


@router.post("/buckets", status_code=201)
def add_bucket(label_id: int, body: BucketCreate, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.add_bucket(db, label_id, body.name, colour=body.colour)


@router.put("/buckets/order")
def order_buckets(label_id: int, body: BucketOrder, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.order_buckets(db, label_id, body.ids)


@router.patch("/buckets/{bucket_id}")
def update_bucket(
    label_id: int, bucket_id: int, body: BucketUpdate, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.update_bucket(db, label_id, bucket_id, name=body.name, colour=body.colour, note=body.note)


@router.delete("/buckets/{bucket_id}")
def remove_bucket(label_id: int, bucket_id: int, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.remove_bucket(db, label_id, bucket_id)


@router.put("/place")
def place_task(label_id: int, body: Placement, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    return repo.place_task(db, label_id, body.task_id, body.bucket_id, body.index)


@router.patch("/tasks/{task_id}")
def update_prep_task(
    label_id: int, task_id: int, body: PrepTask, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    return repo.update_prep_task(db, label_id, task_id, note=body.note, covered=body.covered)
