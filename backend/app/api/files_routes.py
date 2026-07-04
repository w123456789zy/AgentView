"""File operation routes: tree, read, write, edit."""
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException, status, Depends, Query, UploadFile, File, Form
from pydantic import BaseModel, Field

from app.config import settings
from app.constants import DEFAULT_IGNORE_PATTERNS, FILE_LIST_MAX_CHARS
from app.db import get_project_by_id, update_project_timestamp
from app.api.deps import get_current_user
from app.utils.safe_path import safe_resolve

router = APIRouter()


class WriteFileRequest(BaseModel):
    project_id: int
    path: str
    content: str


class EditFileRequest(BaseModel):
    project_id: int
    path: str
    old_string: str
    new_string: str


def _get_project_dir(project_id: int, user_id: int) -> Path:
    """Get and validate project directory."""
    project = get_project_by_id_sync(project_id, user_id)
    return Path(project["project_dir"])


async def get_project_by_id_sync(project_id: int, user_id: int):
    """Get project and verify ownership."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


def _build_file_tree(directory: Path, root: Path | None = None, ignore_patterns: list[str] | None = None) -> list[dict]:
    """Build a file tree structure recursively."""
    if root is None:
        root = directory
    if ignore_patterns is None:
        ignore_patterns = DEFAULT_IGNORE_PATTERNS

    items = []
    try:
        entries = sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except PermissionError:
        return items

    for entry in entries:
        name = entry.name
        if name in ignore_patterns or name.startswith("."):
            continue

        if entry.is_dir():
            children = _build_file_tree(entry, root, ignore_patterns)
            items.append({
                "name": name,
                "type": "directory",
                "path": str(entry.relative_to(root)).replace("\\", "/"),
                "children": children,
            })
        else:
            items.append({
                "name": name,
                "type": "file",
                "path": str(entry.relative_to(root)).replace("\\", "/"),
                "size": entry.stat().st_size,
            })

    return items


@router.get("/tree")
async def get_file_tree(
    project_id: int = Query(...),
    user: dict = Depends(get_current_user),
):
    """Get the file tree of a project."""
    project = await get_project_by_id_sync(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    if not project_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project directory not found",
        )

    tree = _build_file_tree(project_dir)
    return {"tree": tree, "project_id": project_id}


@router.get("/read")
async def read_file(
    project_id: int = Query(...),
    path: str = Query(...),
    user: dict = Depends(get_current_user),
):
    """Read a file's content."""
    project = await get_project_by_id_sync(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    if not file_path.is_file():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Path is not a file")

    try:
        content = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # Try reading as binary for non-text files
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot read binary file as text",
        )

    return {
        "path": path,
        "content": content,
        "size": file_path.stat().st_size,
    }


@router.post("/write")
async def write_file(
    body: WriteFileRequest,
    user: dict = Depends(get_current_user),
):
    """Write content to a file (create or overwrite)."""
    project = await get_project_by_id_sync(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    try:
        file_path = safe_resolve(project_dir, body.path)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    # Create parent directories if needed
    file_path.parent.mkdir(parents=True, exist_ok=True)

    # Write the file
    file_path.write_text(body.content, encoding="utf-8")

    # Update project timestamp
    await update_project_timestamp(body.project_id)

    return {
        "path": body.path,
        "message": "File written successfully",
        "size": file_path.stat().st_size,
    }


@router.post("/edit")
async def edit_file(
    body: EditFileRequest,
    user: dict = Depends(get_current_user),
):
    """Edit a file by replacing old_string with new_string."""
    project = await get_project_by_id_sync(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    try:
        file_path = safe_resolve(project_dir, body.path)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")

    content = file_path.read_text(encoding="utf-8")

    # Count occurrences
    count = content.count(body.old_string)
    if count == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="old_string not found in file",
        )
    if count > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"old_string found {count} times, must be unique. Please provide more context.",
        )

    new_content = content.replace(body.old_string, body.new_string, 1)
    file_path.write_text(new_content, encoding="utf-8")

    await update_project_timestamp(body.project_id)

    return {
        "path": body.path,
        "message": "File edited successfully",
    }


@router.post("/upload")
async def upload_file(
    project_id: int = Form(...),
    folder: str = Form(default=""),
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
):
    """Upload a file to a project folder."""
    project = await get_project_by_id_sync(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    # Determine the target directory
    if folder:
        try:
            target_dir = safe_resolve(project_dir, folder)
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid folder path: {e}",
            )
    else:
        target_dir = project_dir

    if not target_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target folder does not exist: {folder or '/'}",
        )

    if not target_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target path is not a directory",
        )

    # Validate filename (prevent path traversal in filename)
    filename = Path(file.filename or "untitled").name
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename",
        )

    file_path = target_dir / filename

    # Write the uploaded file
    content = await file.read()
    file_path.write_bytes(content)

    # Update project timestamp
    await update_project_timestamp(project_id)

    return {
        "path": str(file_path.relative_to(project_dir)).replace("\\", "/"),
        "filename": filename,
        "size": file_path.stat().st_size,
        "message": "File uploaded successfully",
    }


@router.post("/mkdir")
async def create_directory(
    project_id: int = Query(...),
    path: str = Query(...),
    user: dict = Depends(get_current_user),
):
    """Create a new directory in the project."""
    project = await get_project_by_id_sync(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    try:
        target_path = safe_resolve(project_dir, path)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    if target_path.exists():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Path already exists: {path}",
        )

    target_path.mkdir(parents=True)

    await update_project_timestamp(project_id)

    return {
        "path": str(target_path.relative_to(project_dir)).replace("\\", "/"),
        "message": "Directory created successfully",
    }