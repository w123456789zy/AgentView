"""Chat routes: SSE streaming conversation with the AI agent."""
import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, status, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.db import get_project_by_id, update_project_timestamp
from app.api.deps import get_current_user
from app.agent.agentview_agent import AgentViewSession

router = APIRouter()

# In-memory session store (in production, use Redis or similar)
sessions: dict[int, AgentViewSession] = {}


class ChatRequest(BaseModel):
    project_id: int
    message: str


class ResetRequest(BaseModel):
    project_id: int


def _get_or_create_session(project_id: int, project_dir: Path) -> AgentViewSession:
    """Get or create an agent session for a project."""
    if project_id not in sessions:
        sessions[project_id] = AgentViewSession(project_dir, project_id)
    return sessions[project_id]


async def _get_project(project_id: int, user_id: int):
    """Get project and verify ownership."""
    project = await get_project_by_id(project_id)
    if not project or project["user_id"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found",
        )
    return project


@router.post("")
async def chat(
    body: ChatRequest,
    request: Request,
    user: dict = Depends(get_current_user),
):
    """Send a message to the AI agent and stream the response via SSE."""
    project = await _get_project(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    if not project_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project directory not found",
        )

    session = _get_or_create_session(body.project_id, project_dir)

    async def event_stream():
        try:
            async for event in session.chat(body.message):
                # Check if client disconnected
                if await request.is_disconnected():
                    return
                yield event
        except Exception as e:
            yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"
        finally:
            # Update project timestamp
            await update_project_timestamp(body.project_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/history")
async def get_history(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """Get conversation history for a project."""
    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = _get_or_create_session(project_id, project_dir)
    return {"messages": session.messages}


@router.post("/stop")
async def stop_chat(
    body: ResetRequest,
    user: dict = Depends(get_current_user),
):
    """Stop the current chat generation for a project."""
    project = await _get_project(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = sessions.get(body.project_id)
    if session:
        session.stop()
    return {"message": "Stop requested"}


@router.post("/bg-process/stop")
async def stop_bg_process(
    body: dict,
    user: dict = Depends(get_current_user),
):
    """Stop a background process by task id."""
    project_id = body.get("project_id")
    bg_id = body.get("bg_id")
    if not project_id or not bg_id:
        raise HTTPException(status_code=400, detail="Missing project_id or bg_id")

    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = sessions.get(project_id)
    if not session:
        return {"success": False, "message": "Session not found"}

    success = session.stop_bg_process(bg_id)
    return {"success": success}


@router.post("/tool/{tool_call_id}/background")
async def move_tool_to_background(
    tool_call_id: str,
    body: dict,
    user: dict = Depends(get_current_user),
):
    """Move a running tool call to background.

    Supports both old run_shell (via process registry) and new terminal tools
    (via TerminalManager). The tool keeps running. When it finishes, its result
    is injected as a synthetic user message and the agent continues.
    """
    project_id = body.get("project_id")
    if not project_id:
        raise HTTPException(status_code=400, detail="Missing project_id")

    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = sessions.get(project_id)
    if not session:
        return {"success": False, "message": "Session not found"}

    # Try terminal session (new architecture) first
    terminal_session_id = body.get("session_id")
    if terminal_session_id:
        from app.agent.terminal import TerminalManager
        term_session = TerminalManager.get(terminal_session_id)
        if term_session and not term_session.is_finished:
            # CRITICAL: Cancel any running check_terminal task FIRST
            # to prevent two tasks from reading stdout simultaneously
            TerminalManager.cancel_check_task(terminal_session_id)
            # Give the task a chance to clean up
            import asyncio
            await asyncio.sleep(0.1)

            term_session.is_detached = True
            import shortuuid
            bg_id = shortuuid.uuid()[:8]
            session.start_background_monitor(
                bg_id=bg_id,
                proc=term_session.proc,
                command=term_session.command,
                tool_name="start_terminal",
                tool_call_id=tool_call_id,
            )
            return {
                "success": True,
                "bg_id": bg_id,
                "tool_call_id": tool_call_id,
                "command": term_session.command,
            }

    # Fallback: old process registry (run_shell)
    from app.agent.tools import get_running_proc_info, mark_detached

    project_dir_str = str(project_dir)
    proc_info = get_running_proc_info(project_dir_str, tool_call_id)
    if not proc_info:
        return {"success": False, "message": "No running process found"}

    marked = mark_detached(project_dir_str, tool_call_id)
    if not marked:
        return {"success": False, "message": "Failed to mark process as detached"}

    import shortuuid
    bg_id = shortuuid.uuid()[:8]
    session.start_background_monitor(
        bg_id=bg_id,
        proc=proc_info["proc"],
        command=proc_info["command"],
        tool_name="run_shell",
        tool_call_id=tool_call_id,
    )

    return {
        "success": True,
        "bg_id": bg_id,
        "tool_call_id": tool_call_id,
        "command": proc_info["command"],
    }


@router.get("/events")
async def chat_events(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """SSE endpoint for background task completions and resumed model output."""
    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = sessions.get(project_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    async def event_stream():
        try:
            async for event in session.background_task_events():
                yield event
        except Exception as e:
            yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/bg-process/list")
async def list_bg_processes(
    project_id: int,
    user: dict = Depends(get_current_user),
):
    """List background processes for a project."""
    project = await _get_project(project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = sessions.get(project_id)
    if not session:
        return {"processes": []}

    return {"processes": session.list_bg_processes()}


@router.post("/reset")
async def reset_chat(
    body: ResetRequest,
    user: dict = Depends(get_current_user),
):
    """Reset conversation history for a project."""
    project = await _get_project(body.project_id, user["id"])
    project_dir = Path(project["project_dir"])

    session = _get_or_create_session(body.project_id, project_dir)
    session.reset()
    return {"message": "Chat history reset successfully"}
