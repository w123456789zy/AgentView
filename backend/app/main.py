"""AgentView - FastAPI application entry point."""
import sys
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: startup and shutdown events."""
    # Startup
    await init_db()
    # Ensure projects directory exists
    projects_path = Path(settings.projects_dir)
    projects_path.mkdir(parents=True, exist_ok=True)
    print(f"[AgentView] Projects directory: {projects_path.absolute()}")
    print(f"[AgentView] Server starting on {settings.server_host}:{settings.server_port}")
    yield
    # Shutdown
    print("[AgentView] Server shutting down...")


app = FastAPI(
    title="AgentView API",
    description="Web Coding Agent - Build apps with AI",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS - allow frontend dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Health check
@app.get("/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}


# Import and register route modules
from app.api.auth_routes import router as auth_router
from app.api.project_routes import router as project_router
from app.api.files_routes import router as files_router
from app.api.shell_routes import router as shell_router
from app.api.chat_routes import router as chat_router
from app.api.preview_routes import router as preview_router

app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(project_router, prefix="/projects", tags=["projects"])
app.include_router(files_router, prefix="/files", tags=["files"])
app.include_router(shell_router, prefix="/shell", tags=["shell"])
app.include_router(chat_router, prefix="/chat", tags=["chat"])
app.include_router(preview_router, prefix="/preview", tags=["preview"])
app.include_router(preview_router, prefix="/dev", tags=["dev"])


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}"},
    )