"""Trading bot endpoints: status (public read) and pause/resume + manual run (keyed).

Writes need the `X-API-Key` header to equal API_SECRET. With API_SECRET
unset, writes are refused outright rather than left open.
"""
from __future__ import annotations

import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.trading import executor

router = APIRouter(prefix="/trading", tags=["Trading"])


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    if not settings.api_secret:
        raise HTTPException(403, "Bot control is disabled: set API_SECRET in backend/.env")
    if not x_api_key or not hmac.compare_digest(x_api_key, settings.api_secret):
        raise HTTPException(401, "Invalid API key")


class EnabledBody(BaseModel):
    enabled: bool


@router.get("/status")
def trading_status(db: Session = Depends(get_db)) -> dict:
    return executor.status(db)


@router.post("/enabled", dependencies=[Depends(require_key)])
def set_enabled(body: EnabledBody, db: Session = Depends(get_db)) -> dict:
    executor.set_enabled(db, body.enabled)
    return executor.status(db)


@router.post("/run", dependencies=[Depends(require_key)])
async def run_now() -> dict:
    """Run the daily decision now. Never trades twice on the same candle."""
    result = await run_in_threadpool(executor.run_tick)
    return result.as_dict()
