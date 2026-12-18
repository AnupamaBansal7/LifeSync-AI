from contextlib import asynccontextmanager
import uuid
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.db.session import AsyncSessionLocal
from app.services.seed_service import seed_default_roles
from pgvector.sqlalchemy import Vector
from sqlalchemy.ext.compiler import compiles

# Ensure Vector compiles gracefully if pgvector c-extension is not present
try:
    @compiles(Vector, "postgresql")
    def _compile_vector(element, compiler, **kw):
        return "double precision[]"
except Exception:
    pass


def _get_cors_origins() -> list[str]:
    return settings.cors_origins_list


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce fail-fast security check in production environments
    settings.validate_production_security()
    try:
        async with AsyncSessionLocal() as db:
            await seed_default_roles(db)
    except Exception as e:
        if settings.is_production:
            raise
        print(f"Warning: Failed to seed default roles on startup: {e}")
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="5.0.0",
    description="LifeSync AI 5.0 — Adaptive Personal Intelligence OS API",
    lifespan=lifespan,
)

register_exception_handlers(app)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/", tags=["System"])
async def root():
    return {
        "message": "LifeSync AI 5.0 API is running",
        "docs": "/docs",
        "health": "/health",
        "ready": "/ready",
    }


@app.get("/health", tags=["System"])
async def health_check():
    return {
        "status": "healthy",
        "app": settings.APP_NAME,
        "environment": settings.APP_ENV,
    }


@app.get("/ready", tags=["System"])
async def readiness_check():
    db_ok = False
    redis_ok = False
    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text("SELECT 1"))
            db_ok = True
    except Exception:
        db_ok = False

    try:
        import redis.asyncio as aioredis
        r = aioredis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5)
        await r.ping()
        await r.aclose()
        redis_ok = True
    except Exception:
        redis_ok = False

    return {
        "ready": db_ok,
        "status": "ready" if (db_ok and redis_ok) else ("degraded" if db_ok else "unavailable"),
        "dependencies": {
            "database": "up" if db_ok else "down",
            "redis": "up" if redis_ok else "down",
        },
    }
