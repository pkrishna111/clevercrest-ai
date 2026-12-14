from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.middleware import AuthRateLimitMiddleware, CsrfProtectionMiddleware
from app.api.routes.auth import router as auth_router
from app.api.routes.approvals import router as approvals_router
from app.api.routes.chat import router as chat_router
from app.api.routes.collections import router as collections_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.messages import router as messages_router
from app.api.routes.departments import router as departments_router
from app.api.routes.documents import router as documents_router
from app.api.routes.invitations import router as invitations_router
from app.api.routes.members import router as members_router
from app.api.routes.organizations import router as organizations_router
from app.api.routes.processing_jobs import router as processing_jobs_router
from app.api.routes.rag import router as rag_router
from app.api.routes.retrieval import router as retrieval_router
from app.api.routes.roles import router as roles_router
from app.api.routes.access_requests import router as access_requests_router
from app.api.routes.audit_logs import router as audit_logs_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.search import router as search_router
from app.api.routes.dashboard import router as dashboard_router
from app.api.routes.ai_analytics import router as ai_analytics_router
from app.core.config import settings
from app.db.session import engine


app = FastAPI(
    title=settings.app_name,
    description="CleverCrest AI backend API",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(CsrfProtectionMiddleware)
app.add_middleware(AuthRateLimitMiddleware)

app.include_router(auth_router)
app.include_router(organizations_router)
app.include_router(roles_router)
app.include_router(members_router)
app.include_router(invitations_router)
app.include_router(departments_router)
app.include_router(collections_router)
app.include_router(conversations_router)
app.include_router(messages_router)
app.include_router(chat_router)
app.include_router(documents_router)
app.include_router(approvals_router)
app.include_router(processing_jobs_router)
app.include_router(retrieval_router)
app.include_router(rag_router)
app.include_router(access_requests_router)
app.include_router(audit_logs_router)
app.include_router(notifications_router)
app.include_router(search_router)
app.include_router(dashboard_router)
app.include_router(ai_analytics_router)



@app.get("/")
def root():
    return {
        "message": "CleverCrest AI API is running",
        "environment": settings.app_env,
    }


@app.get("/health")
def health():
    return {
        "status": "healthy",
    }


@app.get("/health/database")
def database_health():
    with engine.connect() as connection:
        result = connection.execute(text("SELECT 1"))
        database_result = result.scalar()

    return {
        "status": "healthy",
        "database": "connected",
        "result": database_result,
    }