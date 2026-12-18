"""FastAPI application.

Run locally from the backend/ folder:
    uv run uvicorn app.main:app --reload
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from qdrant_client import AsyncQdrantClient
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import agents, attempts, auth, courses, documents, exams, health, search, sessions
from app.config import get_settings
from app.ingest.embedding import GeminiEmbedder
from app.services.storage import Storage
from app.services.vectors import VectorStore

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Open connections once at startup, share them via app.state, close them at shutdown."""
    settings = get_settings()

    app.state.db_engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    app.state.db_sessionmaker = async_sessionmaker(app.state.db_engine, expire_on_commit=False)
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.qdrant = AsyncQdrantClient(url=settings.qdrant_url)
    app.state.storage = Storage(settings)
    app.state.vectors = VectorStore(app.state.qdrant, settings.collection_name, settings.embed_dimensions)
    app.state.embedder = GeminiEmbedder(settings)  # for search queries; connects on first use

    # Don't crash on startup if a store is down; /health will report it as failing.
    try:
        await app.state.storage.ensure_bucket()
    except Exception:
        logger.exception("Could not create storage bucket %r", settings.s3_bucket)
    try:
        await app.state.vectors.ensure_collection()
    except Exception:
        logger.exception("Could not create Qdrant collection %r", settings.collection_name)

    yield

    await app.state.redis.aclose()
    await app.state.qdrant.close()
    await app.state.db_engine.dispose()


app = FastAPI(title="Exam Study Agent API", lifespan=lifespan)
# The web app (another port, same site) calls the API from the browser with the login cookie.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in get_settings().cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(health.router)
app.include_router(auth.router)
app.include_router(courses.router)
app.include_router(sessions.router)
app.include_router(documents.router)
app.include_router(search.router)
app.include_router(exams.router)
app.include_router(attempts.router)
app.include_router(agents.router)
