"""FastAPI application entry point.

Run:  uvicorn app.main:app --reload --port 8000   (from the backend/ directory)
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import (academic, admin, ai, assessments, assignments, auth, conversational, curriculum, documents,
                            notifications, rl, students, subjects, teacher)
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.database.indexes import init_database
from app.database.mongo import close_client, get_database

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_settings()
    configure_logging(s.log_level)
    try:
        db = get_database()
        db.command("ping")
        init_database(db)
    except Exception as exc:  # noqa: BLE001
        log.error("Cannot connect to MongoDB at MONGODB_URI (%s). Is MongoDB running? Error: %s", s.mongodb_db, exc)
        raise SystemExit(1) from None
    log.info("CORS allowed origins: %s", s.cors_origin_list)
    if s.environment.lower() == "production" and all("localhost" in o or "127.0.0.1" in o for o in s.cors_origin_list):
        log.warning("ENVIRONMENT=production but CORS_ORIGINS only allows localhost - set it to your Vercel URL")
    if not s.groq_configured:
        log.warning("GROQ_API_KEY is not set - AI features will return 503 until it is configured in backend/.env")
    log.info("Startup complete (model=%s, rl=%s)", s.groq_model, s.rl_strategy)
    yield
    close_client()


def create_app(use_lifespan: bool = True) -> FastAPI:
    s = get_settings()
    prod = s.environment.lower() == "production"
    app = FastAPI(
        title=s.app_name,
        version="1.0.0",
        description="Agentic AI + Reinforcement Learning + RAG adaptive learning platform API.",
        lifespan=lifespan if use_lifespan else None,
        # Interactive API docs are a development aid; hide them in production.
        docs_url=None if prod else "/docs",
        redoc_url=None if prod else "/redoc",
        openapi_url=None if prod else "/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=s.cors_origin_list, allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"], allow_headers=["Authorization", "Content-Type"],
    )
    register_error_handlers(app)
    for r in (auth.router, subjects.router, students.router, assessments.router, curriculum.router, assignments.router,
              ai.router, documents.router, rl.router, rl.activities, teacher.router, teacher.feedback_router, admin.router,
              notifications.router, conversational.router, academic.router):
        app.include_router(r)

    @app.get("/api/health", tags=["System"])
    def health():
        try:
            get_database().command("ping")
            db_ok = True
        except Exception:  # noqa: BLE001
            db_ok = False
        return {"status": "ok" if db_ok else "degraded", "database": db_ok, "ai_configured": s.groq_configured}

    return app


app = create_app()
