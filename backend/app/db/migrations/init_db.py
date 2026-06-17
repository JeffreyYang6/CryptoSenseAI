"""Bootstrap the database schema.

For now this is a lightweight alternative to Alembic: it creates all tables
from the SQLAlchemy metadata and (best-effort) converts `candles` into a
TimescaleDB hypertable. Swap in Alembic once the schema starts evolving.

Run with:  python -m app.db.migrations.init_db
"""
from __future__ import annotations

from sqlalchemy import text

from app.core.logging import get_logger
from app.db.base import Base
from app.db.session import engine

logger = get_logger(__name__)


def create_all() -> None:
    """Create every table defined on the metadata."""
    Base.metadata.create_all(bind=engine)
    logger.info("Created tables: %s", ", ".join(sorted(Base.metadata.tables)))


def enable_timescale() -> None:
    """Enable the TimescaleDB extension and turn `candles` into a hypertable.

    Safe to run repeatedly. No-op (with a warning) if TimescaleDB isn't
    available on the target Postgres.
    """
    with engine.begin() as conn:
        try:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS timescaledb;"))
            conn.execute(
                text(
                    "SELECT create_hypertable('candles', 'ts', "
                    "if_not_exists => TRUE, migrate_data => TRUE);"
                )
            )
            logger.info("TimescaleDB hypertable ready for 'candles'")
        except Exception as exc:  # pragma: no cover - depends on DB capabilities
            logger.warning("Skipping TimescaleDB setup: %s", exc)


def main() -> None:
    create_all()
    enable_timescale()


if __name__ == "__main__":
    main()
