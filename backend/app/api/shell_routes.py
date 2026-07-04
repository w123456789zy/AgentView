"""Shell command execution with SSE streaming."""
import asyncio
import subprocess
from pathlib import Path

from fastapi import APIRouter, HTTPException, status, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.db import get_project_by_id, update_project_timestamp
from app.api.deps import get_current_user
from app.constants import SHELL_MAX_OUTPUT, TOOL_TIMEOUT

router = APIRouter()


class ShellExecRequest(BaseModel):
    project_id: int
    command: str
    timeout: int = Field(default=TOOL_TIMEOUT, ge=1, le=600)


async def get_project_by_id_sync(project_id: int, user_id: int):
    """Get project and verify ownership."""
    from app.db import get_project_by_id as gpb
    project = await gpb(project_id)
    if not project or project["user_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


async def event_generator(project_dir: Path, command: str, timeout: int):
    """Generate SSE events for shell command output."""
    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(project_dir),
        )

        output_buffer = ""
        total_output = 0

        try:
            while True:
                line = await asyncio.wait_for(
                    proc.stdout.readline(),
                    timeout=0.5,
                )
                if not line:
                    break

                decoded = line.decode("utf-8", errors="replace")
                output_buffer += decoded
                total_output += len(decoded)

                if total_output > SHELL_MAX_OUTPUT:
                    yield f"data: {output_buffer}\n\n"
                    yield f"data: [Output truncated at {SHELL_MAX_OUTPUT} characters]\n\n"
                    output_buffer = ""
                    proc.kill()
                    break

                yield f"data: {decoded}\n\n"

        except asyncio.TimeoutError:
            pass

        # Wait for process to finish
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            yield f"data: [Command timed out after {timeout}s]\n\n"

        exit_code = proc.returncode
        yield f"data: [Exit code: {exit_code}]\n\n"
        yield "event: done\ndata: {}\n\n"

    except Exception as e:
        yield f"data: [Error: {str(e)}]\n\n"
        yield "event: done\ndata: {}\n\n"


@router.post("/exec")
async def exec_shell(
    body: ShellExecRequest,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Execute a shell command in the project directory with SSE streaming output."""
    project = await get_project_by_id_sync(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    if not project_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project directory not found",
        )

    # Update project timestamp
    await update_project_timestamp(body.project_id)

    return StreamingResponse(
        event_generator(project_dir, body.command, body.timeout),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )