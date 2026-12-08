"""FastAPI app: dashboard API + coach chat + static frontend.

Single-owner app. Hosted mode requires configured authentication.
"""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import api, chat, imports, nutrition, postgres, tracking
from .security import install_security

WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


class SpaStaticFiles(StaticFiles):
    """Serve the built SPA; unknown paths fall back to index.html for client routing."""

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404:
                return FileResponse(WEB_DIST / "index.html")
            raise
        if response.status_code == 404:
            return FileResponse(WEB_DIST / "index.html")
        return response


def create_app() -> FastAPI:
    if os.getenv("RENDER") and not postgres.enabled():
        raise RuntimeError("Render requires persistent DATABASE_URL storage")
    if postgres.enabled():
        postgres.initialize()
    app = FastAPI(title="garmin-coach", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],  # vite dev
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_security(app)

    @app.get("/healthz")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(api.router)
    app.include_router(chat.router)
    app.include_router(tracking.router)
    app.include_router(imports.router)
    app.include_router(nutrition.router)
    if WEB_DIST.exists():
        app.mount("/", SpaStaticFiles(directory=WEB_DIST, html=True), name="frontend")
    return app


def main() -> None:
    uvicorn.run(
        create_app(),
        host="127.0.0.1" if os.getenv("GARMIN_COACH_ENV") == "local" else "0.0.0.0",
        port=int(os.getenv("PORT", "8787")),
    )


if __name__ == "__main__":
    main()
