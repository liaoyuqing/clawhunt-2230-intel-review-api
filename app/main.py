from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import get_engine, get_session
from .errors import register_error_handlers
from .routers import intel


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_engine()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Intel Review API",
        version="1.0.0",
        description=("Employee review endpoints for the intel brief queue: field level check items with source "
                     "sentences, summary regeneration, item tags, match removal, a 30 minute review lock and a "
                     "submit gate that lists every unfinished item."),
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(intel.router)

    @app.get("/healthz", tags=["ops"])
    def healthz(session: Session = Depends(get_session)) -> dict:
        session.execute(text("SELECT 1"))
        dialect = session.get_bind().dialect.name
        version = ""
        if dialect == "postgresql":
            version = session.execute(text("SHOW server_version")).scalar_one()
        return {"status": "ok", "database": dialect, "server_version": version}

    return app


app = create_app()
