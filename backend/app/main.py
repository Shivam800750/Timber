from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .bootstrap import bootstrap
from .db import engine
from .routers import (admin, applications, audit, auth, chat, documents, fraud, grievances, model, monitoring,
                      evidence, policies, privacy, reviews)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Brings the database to the current schema, adopting a pre-migration database without losing its rows.
    bootstrap(engine)
    yield


app = FastAPI(title="Timber API", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


for r in (auth.router, applications.router, chat.router, grievances.router, audit.router, model.router,
          admin.router, reviews.router, documents.router, policies.router, monitoring.router, fraud.router,
          privacy.router, evidence.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"ok": True}


DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if DIST.exists():  # serve the built React app from the same origin (production-style)
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
