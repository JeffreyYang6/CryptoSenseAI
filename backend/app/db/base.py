"""SQLAlchemy declarative base.

Import all model modules here so that `Base.metadata` is fully populated for
migrations / `create_all`.
"""
from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all ORM models."""


# Ensure models are registered on Base.metadata.
# (kept at the bottom to avoid circular imports)
from app.db import models  # noqa: E402,F401
