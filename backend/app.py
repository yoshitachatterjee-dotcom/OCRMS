"""FastAPI application entrypoint for ClassFlow Online Class Routine Management System."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIR
from backend.db import init_db
from backend.routers import auth, notifications, portals, reports, routines


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize SQLite schema and Sem 1-8 academic data when the server starts."""
    init_db()
    yield


app = FastAPI(
    title="ClassFlow — Online Class Routine Management System",
    version="2.0.0",
    docs_url="/api/docs",
    redoc_url=None,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Return user-friendly validation errors without exposing internal pydantic details."""
    errors = exc.errors()
    first = errors[0] if errors else {}
    loc = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    msg = first.get("msg", "Invalid input provided.")
    friendly = f"{loc}: {msg}" if loc else msg
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": {"message": friendly, "code": "VALIDATION_ERROR"}},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    """Normalize HTTPException responses consistently."""
    detail = exc.detail
    if isinstance(detail, str):
        detail = {"message": detail, "code": "HTTP_ERROR"}
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, __: Exception) -> JSONResponse:
    """Ensure unhandled server errors never leak stack traces or internal paths."""
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": {
                "message": "An unexpected internal error occurred. Please try again or contact the Coordinator.",
                "code": "INTERNAL_ERROR",
            }
        },
    )


app.include_router(auth.router)
app.include_router(portals.router)
app.include_router(routines.router)
app.include_router(notifications.router)
app.include_router(reports.router)


@app.get("/api/health")
def health_check() -> dict[str, str]:
    """Health check endpoint for monitoring and launcher readiness."""
    return {"status": "ok", "app": "ClassFlow"}


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    """Serve the single-page web application."""
    return FileResponse(str(FRONTEND_DIR / "index.html"))
