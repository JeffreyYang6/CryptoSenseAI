from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router
from app.core.logging import get_logger
from app.core.scheduler import start_scheduler, stop_scheduler
from app.db.migrations.init_db import ensure_schema

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    logger.info("Starting up...")
    try:
        # Idempotent: adds the bot_state table and new trades columns.
        ensure_schema()
    except Exception:
        logger.exception("Schema check failed; trading endpoints may not work")
    start_scheduler()
    yield
    # --- Shutdown ---
    logger.info("Shutting down...")
    stop_scheduler()


app = FastAPI(
    title="Crypto Trading Bot",
    description="ML-powered BUY/SELL/HOLD signals for crypto",
    version="0.1.0",
    lifespan=lifespan,
)

# --- CORS ---
# Allows Next.js dev server to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Routes ---
app.include_router(router, prefix="/api/v1")


# --- Health Check ---
@app.get("/health", tags=["Health"])
async def health():
    return {"status": "ok", "version": "0.1.0"}