import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

import app.modules.handlers  # noqa: F401  (registers job handlers)
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.onboarding.app_router import router as app_router
from app.modules.onboarding.public_router import router as public_router
from app.modules.payments.router import router as webhook_router


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="Alcovia Onboarding Engine", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)
    for r in (auth_router, webhook_router, public_router, app_router, admin_router):
        app.include_router(r)
    if settings.demo_mode:
        from app.modules.demo.router import router as demo_router

        app.include_router(demo_router)
        logging.getLogger("app").warning("DEMO_MODE is on: /api/demo controls are enabled (admin only)")

    @app.get("/api/health")
    def health():
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok", "demo_mode": settings.demo_mode}

    return app


app = create_app()
