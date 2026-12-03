import asyncio
import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import router as auth_router
from app.api.conversations import router as conversations_router
from app.api.tickets import router as tickets_router
from app.database import engine
from app.services.message_email import deliver_message_emails, smtp_settings
from app.api.attachments import router as attachments_router
from app.api.analytics import router as analytics_router
from app.api.feedback import router as feedback_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = smtp_settings()
    stop = asyncio.Event()
    delivery = asyncio.create_task(deliver_message_emails(engine, settings, stop)) if settings else None
    with httpx.Client(timeout=5.0) as client:
        app.state.auth_http = client
        try:
            yield
        finally:
            if delivery:
                stop.set()
                await delivery


api = FastAPI(title="Intelligent IT Help Desk API", version="0.1.0", lifespan=lifespan)
api.include_router(auth_router)
api.include_router(tickets_router)
api.include_router(conversations_router)
api.include_router(attachments_router)
api.include_router(analytics_router)
api.include_router(feedback_router)


@api.exception_handler(SQLAlchemyError)
async def database_error(_request: Request, exc: SQLAlchemyError):
    logger.error("Ticket database operation failed (%s)", type(exc).__name__)
    return JSONResponse(status_code=503, content={"detail": "Ticket storage is unavailable."})


@api.get("/")
async def root():
    return {"message": "Hello from backend"}


@api.get("/health")
def health():
    return {"status": "ok", "service": "Intelligent IT Help Desk API"}


# Let approved browsers receive the status of unexpected server errors too.
app = CORSMiddleware(
    api,
    allow_origins=[origin.strip() for origin in os.getenv(
        "FRONTEND_URL", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
