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


# Columns and constraints added to tables that may already exist. `create_all`
# never alters an existing table, so these are applied by hand until Alembic
# is in place.
_ADDED_COLUMNS = [
    "ALTER TABLE trades ADD COLUMN IF NOT EXISTS fee DOUBLE PRECISION NOT NULL DEFAULT 0",
    "ALTER TABLE trades ADD COLUMN IF NOT EXISTS reason VARCHAR(16)",
    # Same name as the model's UniqueConstraint, so it's skipped on fresh DBs.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_trade_candle ON trades (symbol, ts, paper)",
]


def ensure_schema() -> None:
    """Idempotent: create missing tables and add missing columns."""
    create_all()
    if engine.dialect.name != "postgresql":  # ADD COLUMN IF NOT EXISTS is Postgres syntax
        return
    with engine.begin() as conn:
        for stmt in _ADDED_COLUMNS:
            conn.execute(text(stmt))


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
    ensure_schema()
    enable_timescale()


if __name__ == "__main__":
    main()
