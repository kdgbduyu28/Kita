from fastapi import APIRouter, FastAPI


def create_app() -> FastAPI:
    app = FastAPI(
        title="Kita API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json"
    )
    root = APIRouter(prefix="/api/v1")

    @root.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(root)

    from kita.api import (
        copilot,
        demo_files,
        imports,
        ledger,
        lender,
        overview,
        products,
        recon,
        taxes,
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
    return app


app = create_app()
