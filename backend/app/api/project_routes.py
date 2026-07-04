"""Project management routes."""
import io
import os
import json
import shutil
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, status, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.db import (
    create_project,
    get_user_projects,
    get_project_by_id,
    delete_project,
)
from app.api.deps import get_current_user

router = APIRouter()


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)


class ProjectResponse(BaseModel):
    id: int
    name: str
    project_dir: str
    created_at: str
    updated_at: str


def _init_agentview_dir(project_dir: Path):
    """Initialize the .agentview directory structure for a project."""
    agentview_dir = project_dir / ".agentview"
    agentview_dir.mkdir(parents=True, exist_ok=True)

    # Create subdirectories
    (agentview_dir / "agents").mkdir(exist_ok=True)
    (agentview_dir / "skills").mkdir(exist_ok=True)
    (agentview_dir / "history").mkdir(exist_ok=True)

    # Create default mcp.json
    mcp_path = agentview_dir / "mcp.json"
    if not mcp_path.exists():
        default_mcp = {
            "mcpServers": {},
            "description": "MCP server configurations for this project"
        }
        mcp_path.write_text(json.dumps(default_mcp, indent=2, ensure_ascii=False))


def _project_to_response(row) -> ProjectResponse:
    """Convert a database row to a ProjectResponse."""
    return ProjectResponse(
        id=row["id"],
        name=row["name"],
        project_dir=row["project_dir"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


@router.get("", response_model=list[ProjectResponse])
async def list_projects(user: dict = Depends(get_current_user)):
    """List all projects for the current user."""
    projects = await get_user_projects(user["id"])
    return [_project_to_response(p) for p in projects]


@router.post("", response_model=ProjectResponse)
async def create_new_project(
    body: CreateProjectRequest,
    user: dict = Depends(get_current_user),
):
    """Create a new project."""
    # Sanitize project name for directory
    safe_name = "".join(c for c in body.name if c.isalnum() or c in " _-")
    if not safe_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid project name",
        )

    # Create project directory
    projects_base = Path(settings.projects_dir)
    project_dir_name = f"user_{user['id']}_{safe_name}"
    project_path = projects_base / project_dir_name

    # Ensure unique directory name
    counter = 0
    while project_path.exists():
        counter += 1
        project_path = projects_base / f"{project_dir_name}_{counter}"

    project_path.mkdir(parents=True, exist_ok=True)

    # Initialize .agentview
    _init_agentview_dir(project_path)

    # Create initial README
    readme_path = project_path / "README.md"
    readme_path.write_text(f"# {body.name}\n\nCreated with AgentView\n", encoding="utf-8")

    # Save to database
    project_id = await create_project(
        user_id=user["id"],
        name=body.name,
        project_dir=str(project_path.absolute()),
    )

    project = await get_project_by_id(project_id)
    return _project_to_response(project)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """Get a single project by ID."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return _project_to_response(project)


@router.delete("/{project_id}")
async def delete_project_endpoint(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """Delete a project and its files."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    # Delete project directory
    project_path = Path(project["project_dir"])
    if project_path.exists():
        shutil.rmtree(project_path)

    # Delete from database
    await delete_project(project_id)

    return {"message": "Project deleted successfully"}


@router.post("/{project_id}/open")
async def open_project(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """Open a project - returns project info and ensures directory exists."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    project_path = Path(project["project_dir"])
    if not project_path.exists():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Project directory does not exist",
        )

    # Ensure .agentview exists
    _init_agentview_dir(project_path)

    return {
        "message": "Project opened",
        "project": _project_to_response(project).model_dump(),
    }


@router.get("/{project_id}/download")
async def download_project(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """Download the entire project as a ZIP archive."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )

    project_path = Path(project["project_dir"])
    if not project_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project directory not found",
        )

    exclude_names = {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".next",
        "dist",
        "build",
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in project_path.rglob("*"):
            if not file_path.is_file():
                continue
            rel_path = file_path.relative_to(project_path)
            if any(part in exclude_names for part in rel_path.parts):
                continue
            zf.write(file_path, rel_path)

    buf.seek(0)
    filename = f"{project_path.name}.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )