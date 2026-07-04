"""Preview proxy routes: reverse proxy to the Vite dev server and static HTML preview."""
import httpx
from pathlib import Path

from fastapi import APIRouter, HTTPException, status, Depends, Request, Query
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, Response

from app.db import get_project_by_id
from app.api.deps import get_current_user
from app.services.dev_server import dev_server_manager
from app.utils.safe_path import safe_resolve

router = APIRouter()

# HTTP client for proxying
client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))


async def _get_project(project_id: int, user_id: int):
    """Get project and verify ownership."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


@router.get("/static/{path:path}")
async def preview_static_html(
    path: str,
    project_id: int = Query(...),
    user: dict = Depends(get_current_user),
):
    """Serve a static HTML file directly for preview."""
    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File not found: {path} (resolved: {file_path}, project_dir: {project_dir})",
        )

    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Path is not a file",
        )

    if file_path.suffix.lower() != ".html":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only HTML files can be previewed with this endpoint",
        )

    return FileResponse(file_path, media_type="text/html")


@router.get("/status")
async def dev_status(
    project_id: int = Query(...),
    user: dict = Depends(get_current_user),
):
    """Get the dev server status for a project."""
    project = await _get_project(project_id, user["id"])
    status_info = dev_server_manager.get_status(project_id)
    return status_info


@router.post("/start")
async def start_dev_server(
    project_id: int = Query(...),
    user: dict = Depends(get_current_user),
):
    """Start the Vite dev server for a project."""
    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    if not project_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project directory not found",
        )

    result = await dev_server_manager.start(project_id, project_dir)
    return result


@router.post("/stop")
async def stop_dev_server(
    project_id: int = Query(...),
    user: dict = Depends(get_current_user),
):
    """Stop the Vite dev server for a project."""
    project = await _get_project(project_id, user["id"])
    await dev_server_manager.stop(project_id)
    return {"message": "Dev server stopped"}


@router.api_route("/{project_id:int}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"])
async def proxy_preview(
    project_id: int,
    path: str,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Proxy requests to the Vite dev server."""
    project = await _get_project(project_id, user["id"])

    port = dev_server_manager.get_port(project_id)
    if port is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dev server is not running. Ask the AI to start it.",
        )

    base_path = dev_server_manager.get_base_path(project_id)
    if base_path:
        # Vite/Next.js with base config: requests come in as /preview/{id}/<path>
        # path is everything after /preview/{id}/, e.g. "src/main.ts" or "_next/static/..."
        # base_path is "/preview/{id}" (no trailing slash).
        # Always keep a trailing slash on the base for the index request; Vite
        # serves the app at /preview/{id}/ and returns 404 for /preview/{id}.
        target_url = (
            f"http://127.0.0.1:{port}{base_path}/{path}"
            if path
            else f"http://127.0.0.1:{port}{base_path}/"
        )
    else:
        # Non-Vite/Next.js: no base prefix, proxy path directly
        target_url = f"http://127.0.0.1:{port}/{path}" if path else f"http://127.0.0.1:{port}/"
    if request.url.query:
        target_url += f"?{request.url.query}"

    try:
        # Forward the request
        headers = {k: v for k, v in request.headers.items() if k.lower() not in {
            "host", "content-length", "accept-encoding", "connection"
        }}

        body = await request.body()

        response = await client.request(
            method=request.method,
            url=target_url,
            headers=headers,
            content=body if body else None,
            follow_redirects=True,
        )

        # Drop hop-by-hop / encoding headers so the browser doesn't try to
        # decode an already-decoded body.
        resp_headers = {
            k: v for k, v in response.headers.items()
            if k.lower() not in {"content-encoding", "transfer-encoding", "connection", "content-length"}
        }

        content = await response.aread()

        # For non-Vite/Next.js servers, inject a <base> tag so that root-relative
        # asset paths resolve through the /preview/{project_id}/ proxy.
        # Vite projects already set --base, so skip injection to avoid double-prefixing.
        content_type = response.headers.get("content-type", "")
        if base_path is None and "text/html" in content_type and b"<base" not in content:
            base_tag = f'<base href="/preview/{project_id}/">'.encode("utf-8")
            # Insert right after <head> (case-insensitive)
            head_pos = content.lower().find(b"<head>")
            if head_pos != -1:
                insert_pos = head_pos + len(b"<head>")
                content = content[:insert_pos] + base_tag + content[insert_pos:]
            else:
                # Fallback: prepend to the very beginning
                content = base_tag + content

        return Response(
            content=content,
            status_code=response.status_code,
            headers=resp_headers,
        )
    except httpx.ConnectError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Cannot connect to dev server. It may still be starting.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Dev server request timed out",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Proxy error: {str(e)}",
        )
