"""REST for the notification panel (backend/notifications.py holds the rows).

  GET  /api/notifications?limit=50     newest first
  POST /api/notifications/read {ids?}  mark read (no ids = all); returns {changed}
  POST /api/notifications/clear        remove every row; returns {removed}

Plain `def` handlers: FastAPI runs them on its worker pool (the store is a small in-process list).
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from backend import notifications

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class ReadBody(BaseModel):
    ids: Optional[List[str]] = None


@router.get("")
def list_notifications(limit: int = 50):
    return {"notifications": notifications.list_rows(limit)}


@router.post("/read")
def read_notifications(body: Optional[ReadBody] = None):
    return {"changed": notifications.mark_read(body.ids if body else None)}


@router.post("/clear")
def clear_notifications():
    return {"removed": notifications.clear()}
