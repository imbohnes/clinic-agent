import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes.appointments import router as appointments_router
from app.api.routes.health import router as health_router
from app.core.config import get_settings, validate_security_settings


settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_security_settings(settings)
    yield


def create_app() -> FastAPI:
    application = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description=(
            "Persian-language clinic assistant backend with patient-scoped "
            "appointment management."
        ),
        lifespan=lifespan,
    )

    application.include_router(health_router)
    application.include_router(appointments_router)

    @application.exception_handler(SQLAlchemyError)
    async def handle_database_error(
        request: Request,
        exc: SQLAlchemyError,
    ) -> JSONResponse:
        logger.exception(
            "Database operation failed for %s %s",
            request.method,
            request.url.path,
            exc_info=exc,
        )
        return JSONResponse(
            status_code=503,
            content={"detail": "Database operation failed"},
        )

    return application


app = create_app()
