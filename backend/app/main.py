from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.agent import router as agent_router
from backend.app.api.datasets import router as datasets_router
from backend.app.api.health import router as health_router
from backend.app.api.settings import router as settings_router
from backend.app.api.sql import router as sql_router
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging
from backend.app.db.metadata import init_metadata_db
from backend.app.db.warehouse import init_warehouse


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    init_warehouse()
    init_metadata_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )
    application.include_router(health_router)
    application.include_router(datasets_router)
    application.include_router(sql_router)
    application.include_router(agent_router)
    application.include_router(settings_router)
    return application


app = create_app()