import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from kita.config import get_settings


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    stop = None
    if get_settings().worker == "inprocess":
        from kita.worker import start_in_process

        stop = start_in_process()
    yield
    if stop is not None:
        stop.set()


def create_app() -> FastAPI:
    app = FastAPI(
        lifespan=lifespan,
        title="Kita API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    root = APIRouter(prefix="/api/v1")

    @root.get("/health")
    def health() -> dict[str, str]:
        # Render sets RENDER_GIT_COMMIT; the deploy workflow waits for it to match.
        return {"status": "ok", "commit": os.environ.get("RENDER_GIT_COMMIT", "")}

    app.include_router(root)

    from kita.api import (
        connect,
        copilot,
        demo_files,
        imports,
        ledger,
        lender,
        overview,
        products,
        recon,
        taxes,
        tiktok,
        xero,
    )
    from kita.auth import routes as auth_routes

    app.include_router(auth_routes.router, prefix="/api/v1")
    app.include_router(overview.router, prefix="/api/v1")
    app.include_router(ledger.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(demo_files.router, prefix="/api/v1")
    app.include_router(recon.router, prefix="/api/v1")
    app.include_router(taxes.router, prefix="/api/v1")
    app.include_router(copilot.router, prefix="/api/v1")
    app.include_router(lender.router, prefix="/api/v1")
    app.include_router(products.router, prefix="/api/v1")
    app.include_router(connect.router, prefix="/api/v1")
    app.include_router(xero.router, prefix="/api/v1")
    app.include_router(tiktok.router, prefix="/api/v1")
    return app


app = create_app()
