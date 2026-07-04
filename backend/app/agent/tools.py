"""AgentView tools: AgentScope ToolBase subclasses for the coding agent."""
import json
import asyncio
import time
from pathlib import Path
from typing import Any, AsyncGenerator

from agentscope.tool import ToolBase, ToolChunk
from agentscope.message import TextBlock, ToolResultState
from agentscope.permission import (
    PermissionContext,
    PermissionDecision,
    PermissionBehavior,
)

from app.config import settings
from app.constants import TOOL_TIMEOUT, SHELL_MAX_OUTPUT

# ---------------------------------------------------------------------------
#  Global process registry — maps project_dir -> {tool_call_id: proc_info}
#  Used to detach running processes to background from the frontend.
# ---------------------------------------------------------------------------
_process_registry: dict[str, dict[str, dict]] = {}

# Pending reservations: project_dir -> tool_call_id -> exec_id
# Set when TOOL_CALL_START is emitted, consumed by the tool's call() to bind
# the actual subprocess to the frontend-visible tool_call_id.
_pending_reservations: dict[str, dict[str, str]] = {}


def reserve_tool_call_id(project_dir: str, tool_call_id: str) -> str:
    """Reserve an exec_id for an upcoming run_shell tool call."""
    import shortuuid
    exec_id = shortuuid.uuid()[:8]
    if project_dir not in _pending_reservations:
        _pending_reservations[project_dir] = {}
    _pending_reservations[project_dir][tool_call_id] = exec_id
    return exec_id


def pop_reservation(project_dir: str, tool_call_id: str) -> str | None:
    """Consume a reservation for a tool_call_id."""
    return _pending_reservations.get(project_dir, {}).pop(tool_call_id, None)


def get_exec_id_for_tool_call(project_dir: str, tool_call_id: str) -> str | None:
    """Peek the reserved exec_id without consuming it."""
    return _pending_reservations.get(project_dir, {}).get(tool_call_id)


def register_running_proc(project_dir: str, tool_call_id: str, proc: asyncio.subprocess.Process, command: str):
    """Register a running subprocess for a project."""
    if project_dir not in _process_registry:
        _process_registry[project_dir] = {}
    _process_registry[project_dir][tool_call_id] = {
        "proc": proc,
        "command": command,
        "output_parts": [],
        "detached": False,
        "detached_event": asyncio.Event(),
    }


def mark_detached(project_dir: str, tool_call_id: str) -> bool:
    """Mark a running process as detached to background.

    Returns True if the process was found and marked, False otherwise.
    """
    info = _process_registry.get(project_dir, {}).get(tool_call_id)
    if not info:
        return False
    info["detached"] = True
    info["detached_event"].set()
    return True


def unregister_running_proc(project_dir: str, tool_call_id: str):
    """Unregister a running subprocess."""
    if project_dir in _process_registry:
        _process_registry[project_dir].pop(tool_call_id, None)


def get_running_proc_info(project_dir: str, tool_call_id: str) -> dict | None:
    """Get a running subprocess info by project_dir and tool_call_id."""
    return _process_registry.get(project_dir, {}).get(tool_call_id)


# ---------------------------------------------------------------------------
#  Constants
# ---------------------------------------------------------------------------
DEFAULT_IGNORE_PATTERNS = [
    "node_modules",
    ".git",
    "__pycache__",
    ".next",
    "dist",
    "build",
    ".venv",
    "venv",
]

FILE_LIST_MAX_CHARS = 10000  # 文件列表最大字符数限制


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _build_file_tree(directory: Path, ignore_patterns: list[str] | None = None) -> str:
    if ignore_patterns is None:
        ignore_patterns = DEFAULT_IGNORE_PATTERNS

    lines = []
    try:
        entries = sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except PermissionError:
        return ""

    for entry in entries:
        name = entry.name
        # WHITELIST: .agentview contains user-managed skills/MCPs and should be visible
        if name in ignore_patterns or (name.startswith(".") and name not in (".agentview",)):
            continue
        if entry.is_dir():
            lines.append(f"📁 {name}/")
            for child in sorted(entry.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                child_name = child.name
                if child_name in ignore_patterns or child_name.startswith("."):
                    continue
                prefix = "  ├── " if child.is_dir() else "  📄 "
                lines.append(f"{prefix}{child_name}")
        else:
            lines.append(f"📄 {name}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
#  Base class for AgentView tools (carries project_dir)
# ---------------------------------------------------------------------------

class _AgentViewToolBase(ToolBase):
    """Base for AgentView tools that need a project_dir."""

    is_concurrency_safe = False

    def __init__(
        self,
        project_dir: Path,
        project_id: int = 0,
        terminal_output_queue: "asyncio.Queue | None" = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.project_dir = project_dir
        self.project_id = project_id
        self._terminal_output_queue = terminal_output_queue


# ---------------------------------------------------------------------------
#  Tool: list_files
# ---------------------------------------------------------------------------

class AgentViewListFiles(_AgentViewToolBase):
    name = "list_files"
    description = "列出项目根目录下的所有文件和文件夹。用于了解项目结构。"
    input_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }
    is_read_only = True

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="列出文件是只读操作。",
        )

    async def call(self) -> ToolChunk:
        tree = _build_file_tree(self.project_dir)
        if len(tree) > FILE_LIST_MAX_CHARS:
            tree = tree[:FILE_LIST_MAX_CHARS] + "\n... (truncated)"
        return ToolChunk(content=[TextBlock(text=tree or "(empty directory)")])


# ---------------------------------------------------------------------------
#  Tool: read_file
# ---------------------------------------------------------------------------

class AgentViewReadFile(_AgentViewToolBase):
    name = "read_file"
    description = "读取文件内容，返回带行号的内容。"
    input_schema = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "要读取的文件相对路径。",
            },
        },
        "required": ["path"],
    }
    is_read_only = True

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="读取文件是只读操作。",
        )

    async def call(self, path: str) -> ToolChunk:
        from app.utils.safe_path import safe_resolve
        try:
            file_path = safe_resolve(self.project_dir, path)
        except ValueError as e:
            return ToolChunk(content=[TextBlock(text=f"Error: {str(e)}")])
        if not file_path.exists():
            return ToolChunk(content=[TextBlock(text=f"Error: File not found: {path}")])
        if not file_path.is_file():
            return ToolChunk(content=[TextBlock(text=f"Error: {path} is not a file")])
        try:
            content = file_path.read_text(encoding="utf-8")
            lines = content.split("\n")
            numbered = "\n".join(f"{i+1:4d} | {line}" for i, line in enumerate(lines))
            return ToolChunk(content=[TextBlock(text=numbered)])
        except UnicodeDecodeError:
            return ToolChunk(content=[TextBlock(text="Error: Cannot read binary file as text")])


# ---------------------------------------------------------------------------
#  Tool: write_file
# ---------------------------------------------------------------------------

class AgentViewWriteFile(_AgentViewToolBase):
    name = "write_file"
    description = "将内容写入文件。如果文件不存在则创建，如果存在则覆盖。"
    input_schema = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "要写入的文件相对路径。",
            },
            "content": {
                "type": "string",
                "description": "要写入文件的完整内容。",
            },
        },
        "required": ["path", "content"],
    }
    is_read_only = False

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="文件写入已允许。",
        )

    async def call(self, path: str, content: str) -> ToolChunk:
        from app.utils.safe_path import safe_resolve
        try:
            file_path = safe_resolve(self.project_dir, path)
        except ValueError as e:
            return ToolChunk(content=[TextBlock(text=f"Error: {str(e)}")])
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content, encoding="utf-8")
        return ToolChunk(content=[TextBlock(text=f"Successfully wrote to {path}")])


# ---------------------------------------------------------------------------
#  Tool: edit_file
# ---------------------------------------------------------------------------

class AgentViewEditFile(_AgentViewToolBase):
    name = "edit_file"
    description = "通过替换精确字符串来编辑文件。old_string 必须在文件中唯一。"
    input_schema = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "要编辑的文件相对路径。",
            },
            "old_string": {
                "type": "string",
                "description": "要替换的精确文本。必须在文件中唯一。",
            },
            "new_string": {
                "type": "string",
                "description": "替换后的新文本。",
            },
        },
        "required": ["path", "old_string", "new_string"],
    }
    is_read_only = False

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="文件编辑已允许。",
        )

    async def call(self, path: str, old_string: str, new_string: str) -> ToolChunk:
        from app.utils.safe_path import safe_resolve
        try:
            file_path = safe_resolve(self.project_dir, path)
        except ValueError as e:
            return ToolChunk(content=[TextBlock(text=f"Error: {str(e)}")])
        if not file_path.exists():
            return ToolChunk(content=[TextBlock(text=f"Error: File not found: {path}")])
        content = file_path.read_text(encoding="utf-8")
        count = content.count(old_string)
        if count == 0:
            return ToolChunk(content=[TextBlock(text=f"Error: old_string not found in {path}")])
        if count > 1:
            return ToolChunk(content=[TextBlock(text=f"Error: old_string found {count} times in {path}. Must be unique. Provide more context.")])
        new_content = content.replace(old_string, new_string, 1)
        file_path.write_text(new_content, encoding="utf-8")
        return ToolChunk(content=[TextBlock(text=f"Successfully edited {path}")])


# ---------------------------------------------------------------------------
#  Tool: start_terminal — launch a long-running command
# ---------------------------------------------------------------------------

class AgentViewStartTerminal(_AgentViewToolBase):
    name = "start_terminal"
    description = (
        "在项目目录中启动一个 shell 命令并立即返回会话 ID。"
        "适用于 npm install、npx create-*、git clone 等可能耗时较长的命令。"
        "启动后必须使用 check_terminal 检查状态，不要自行轮询。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "description": "要执行的 shell 命令。",
            },
        },
        "required": ["command"],
    }
    is_read_only = False

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="命令执行已允许。",
        )

    async def call(self, command: str) -> ToolChunk:
        import shortuuid
        from app.agent.terminal import TerminalManager

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.PIPE,
                cwd=str(self.project_dir),
            )
        except Exception as e:
            return ToolChunk(
                content=[TextBlock(text=f"Error: Failed to start command: {str(e)}")],
                state=ToolResultState.ERROR,
            )

        session_id = shortuuid.uuid()[:8]
        queue = self._terminal_output_queue or asyncio.Queue()
        TerminalManager.create(
            session_id=session_id,
            proc=proc,
            command=command,
            project_dir=str(self.project_dir),
            output_queue=queue,
        )

        return ToolChunk(
            content=[TextBlock(
                text=(
                    f"Terminal session started.\n"
                    f"session_id: {session_id}\n"
                    f"command: {command}\n\n"
                    f"Next: call check_terminal(session_id=\"{session_id}\") to monitor progress."
                ),
            )],
            state=ToolResultState.SUCCESS,
        )


# ---------------------------------------------------------------------------
#  Tool: check_terminal — smart-blocking status check
# ---------------------------------------------------------------------------

class AgentViewCheckTerminal(_AgentViewToolBase):
    name = "check_terminal"
    description = (
        "检查终端会话的状态。这是一个智能阻塞调用——它会自动等待到有意义的"
        "状态变化才返回，你不需要自行轮询或添加延迟。\n"
        "返回状态包括:\n"
        "- DONE: 进程已完成，附带退出码\n"
        "- WAITING_FOR_*: 检测到交互式提示，需要 send_terminal_input 回复\n"
        "- STABLE: 命令仍在运行但输出已稳定，附带最近输出快照\n"
        "- TIMEOUT: 达到 max_wait 上限，命令仍在运行，可再次调用继续监控"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "start_terminal 返回的会话 ID。",
            },
            "max_wait": {
                "type": "integer",
                "description": "最大等待秒数（默认 30）。",
                "default": 30,
            },
        },
        "required": ["session_id"],
    }
    is_read_only = True

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="终端状态检查是只读操作。",
        )

    async def call(self, session_id: str, max_wait: int = 30) -> AsyncGenerator[ToolChunk, None]:
        import platform
        from app.agent.terminal import TerminalManager, STABILITY_THRESHOLD, SNAPSHOT_CHARS

        session = TerminalManager.get(session_id)
        if not session:
            yield ToolChunk(
                content=[TextBlock(text=f"Error: Session '{session_id}' not found. It may have already finished.")],
                state=ToolResultState.ERROR,
                is_last=True,
            )
            return

        if session.is_finished:
            yield ToolChunk(
                content=[TextBlock(
                    text=f"Session already finished.\nExit code: {session.returncode}\n\n{session.get_tail_output(SNAPSHOT_CHARS)}"
                )],
                state=ToolResultState.SUCCESS if session.returncode == 0 else ToolResultState.ERROR,
                is_last=True,
            )
            return

        is_windows = platform.system() == "Windows"

        def _decode(raw: bytes) -> str:
            if not raw:
                return ""
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                pass
            if is_windows:
                for enc in ("cp936", "gbk", "gb2312", "mbcs"):
                    try:
                        return raw.decode(enc)
                    except (UnicodeDecodeError, LookupError):
                        continue
            return raw.decode("utf-8", errors="replace")

        start_time = time.monotonic()
        # Reset stability tracking: use the time of the first check, not the
        # session creation time. Otherwise the very first call would immediately
        # trigger "stable" because last_output_time was set at start_terminal.
        last_output_time = start_time
        got_new_output = False

        # Register this task so it can be cancelled on stop()
        current_task = asyncio.current_task()
        if current_task:
            TerminalManager.register_check_task(session_id, current_task)

        try:
            while True:
                # --- check: user detached this session to background ---
                if session.is_detached:
                    yield ToolChunk(
                        content=[TextBlock(
                            text=(
                                f"⏳ 会话已移至后台运行\n"
                                f"session_id: {session_id}\n"
                                f"命令: {session.command}\n\n"
                                f"该命令将在后台继续执行，完成后会自动通知并继续下一步。"
                            ),
                        )],
                        state=ToolResultState.SUCCESS,
                        is_last=True,
                    )
                    return

                # --- read available output ---
                try:
                    line = await asyncio.wait_for(
                        session.proc.stdout.readline(),
                        timeout=0.3,
                    )
                except asyncio.TimeoutError:
                    line = None

                if line:
                    decoded = _decode(line)
                    session.append_output(decoded)
                    # Push raw output to SSE for frontend (not to AI context)
                    if self._terminal_output_queue is not None:
                        try:
                            self._terminal_output_queue.put_nowait(
                                ("terminal_output", {
                                    "session_id": session_id,
                                    "text": decoded,
                                })
                            )
                        except asyncio.QueueFull:
                            pass
                    last_output_time = time.monotonic()
                    got_new_output = True

                # --- check: process ended ---
                # Check both returncode and if readline returned empty (EOF)
                if session.proc.returncode is not None or (not line and session.proc.stdout.at_eof()):
                    # Wait a bit for returncode to be set if not already
                    if session.proc.returncode is None:
                        try:
                            await asyncio.wait_for(session.proc.wait(), timeout=0.5)
                        except asyncio.TimeoutError:
                            pass
                    session.is_finished = True
                    session.returncode = session.proc.returncode if session.proc.returncode is not None else -1
                    break
                
                # If line is empty but not EOF, continue (readline timeout)
                if not line:
                    await asyncio.sleep(0.05)  # Small yield to prevent busy loop
                    continue

                # --- check: interactive prompt (only when new output arrived) ---
                if got_new_output:
                    is_interactive, prompt_type, context = session.detect_interaction()
                    if is_interactive:
                        yield ToolChunk(
                            content=[TextBlock(
                                text=(
                                    f"⚠️ WAITING_FOR_{prompt_type}\n"
                                    f"会话 {session_id} 正在等待用户输入。\n\n"
                                    f"检测到的提示:\n```\n{context}\n```\n\n"
                                    f"请使用 send_terminal_input(session_id=\"{session_id}\", text=\"你的回复\") 来响应。"
                                ),
                            )],
                            state=ToolResultState.SUCCESS,
                            is_last=True,
                        )
                        return
                    got_new_output = False

                # --- check: stability ---
                # Only trigger stability after at least one output AND enough time passed
                # This prevents immediate return on first call with no output
                stable_duration = time.monotonic() - last_output_time
                if got_new_output and stable_duration >= STABILITY_THRESHOLD:
                    elapsed = time.monotonic() - start_time
                    yield ToolChunk(
                        content=[TextBlock(
                            text=(
                                f"⏳ Running ({elapsed:.0f}s elapsed, stable)\n"
                                f"会话 {session_id} 仍在运行，输出已稳定 {stable_duration:.0f}秒。\n\n"
                                f"最近输出:\n```\n{session.get_tail_output(SNAPSHOT_CHARS)}\n```\n\n"
                                f"命令仍在后台运行。如需继续监控，请间隔一段时间（建议至少 5 秒）后再次调用 check_terminal。"
                            ),
                        )],
                        state=ToolResultState.SUCCESS,
                        is_last=True,
                    )
                    return
                elif not got_new_output and stable_duration >= 5.0:
                    # No output at all for 5 seconds, just continue waiting
                    # Don't return STABLE until we've seen at least some output
                    pass

                # --- check: timeout ---
                elapsed = time.monotonic() - start_time
                if elapsed >= max_wait:
                    yield ToolChunk(
                        content=[TextBlock(
                            text=(
                                f"⏳ Still running after {elapsed:.0f}s\n"
                                f"会话 {session_id} 仍在运行，已超过 max_wait={max_wait}s。\n\n"
                                f"最近输出:\n```\n{session.get_tail_output(SNAPSHOT_CHARS)}\n```\n\n"
                                f"如需继续监控，请再次调用 check_terminal。"
                            ),
                        )],
                        state=ToolResultState.SUCCESS,
                        is_last=True,
                    )
                    return

            # Process ended
            output = session.get_tail_output(SNAPSHOT_CHARS)
            yield ToolChunk(
                content=[TextBlock(
                    text=(
                        f"DONE — 进程已退出。\n"
                        f"Exit code: {session.returncode}\n\n"
                        f"最终输出:\n```\n{output}\n```"
                    ),
                )],
                state=ToolResultState.SUCCESS if session.returncode == 0 else ToolResultState.ERROR,
                is_last=True,
            )

        except asyncio.CancelledError:
            # Task was cancelled (e.g., by stop()) - clean up and re-raise
            raise
        except Exception as e:
            yield ToolChunk(
                content=[TextBlock(text=f"Error checking terminal: {str(e)}")],
                state=ToolResultState.ERROR,
                is_last=True,
            )
        finally:
            # Unregister the task when done
            TerminalManager.unregister_check_task(session_id)


# ---------------------------------------------------------------------------
#  Tool: send_terminal_input — respond to interactive prompts
# ---------------------------------------------------------------------------

class AgentViewSendTerminalInput(_AgentViewToolBase):
    name = "send_terminal_input"
    description = (
        "向运行中的终端会话发送输入文本。"
        "用于响应交互式提示（如 yes/no 确认、密码输入等）。"
        "仅在 check_terminal 返回 WAITING_FOR_* 状态时使用。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "start_terminal 返回的会话 ID。",
            },
            "text": {
                "type": "string",
                "description": "要发送的文本（通常以 \\n 结尾以模拟回车）。例如 'y\\n' 或 'yes\\n'。",
            },
        },
        "required": ["session_id", "text"],
    }
    is_read_only = False

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="发送终端输入已允许。",
        )

    async def call(self, session_id: str, text: str) -> ToolChunk:
        from app.agent.terminal import TerminalManager

        session = TerminalManager.get(session_id)
        if not session:
            return ToolChunk(
                content=[TextBlock(text=f"Error: Session '{session_id}' not found.")],
                state=ToolResultState.ERROR,
            )

        if session.is_finished:
            return ToolChunk(
                content=[TextBlock(text=f"Error: Session '{session_id}' has already finished.")],
                state=ToolResultState.ERROR,
            )

        try:
            stdin = session.proc.stdin
            if stdin is None:
                return ToolChunk(
                    content=[TextBlock(text=f"Error: Session '{session_id}' has no stdin.")],
                    state=ToolResultState.ERROR,
                )
            # Check if stdin is closed
            if stdin.at_eof():
                return ToolChunk(
                    content=[TextBlock(text=f"Error: Session '{session_id}' stdin is closed.")],
                    state=ToolResultState.ERROR,
                )
            stdin.write(text.encode("utf-8"))
            await stdin.drain()
            return ToolChunk(
                content=[TextBlock(text=f"Sent input to session '{session_id}': {repr(text)}")],
                state=ToolResultState.SUCCESS,
            )
        except BrokenPipeError:
            return ToolChunk(
                content=[TextBlock(text=f"Error: Session '{session_id}' stdin pipe is broken.")],
                state=ToolResultState.ERROR,
            )
        except Exception as e:
            return ToolChunk(
                content=[TextBlock(text=f"Error sending input: {str(e)}")],
                state=ToolResultState.ERROR,
            )


# ---------------------------------------------------------------------------
#  Tool: start_dev_server
# ---------------------------------------------------------------------------

class AgentViewStartDevServer(_AgentViewToolBase):
    name = "start_dev_server"
    description = "为项目启动 Vite 开发服务器以进行预览。仅在 npm install 完成后有效。"
    input_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }
    is_read_only = False

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="启动开发服务器已允许。",
        )

    async def call(self) -> ToolChunk:
        import os
        from pathlib import Path
        
        # Search for package.json: first in root, then in first-level subdirectories
        # (AI-generated projects often create a sub-project like todo-list/, my-app/, etc.)
        candidate_dirs = [self.project_dir]
        if self.project_dir.exists():
            # Also check first-level subdirectories
            try:
                for entry in self.project_dir.iterdir():
                    if entry.is_dir() and not entry.name.startswith(".") and entry.name not in (
                        "node_modules", ".git", "__pycache__", ".agentview", "dist", "build"
                    ):
                        candidate_dirs.append(entry)
            except PermissionError:
                pass
        
        # Find the first directory containing package.json with a 'dev' script
        target_dir = None
        for d in candidate_dirs:
            pkg_path = d / "package.json"
            if pkg_path.exists():
                try:
                    with open(pkg_path, "r", encoding="utf-8") as f:
                        pkg = json.load(f)
                    if "dev" in pkg.get("scripts", {}):
                        target_dir = d
                        break
                except (json.JSONDecodeError, UnicodeDecodeError):
                    continue
        
        if target_dir is None:
            # Build error message with search info
            searched = ", ".join(str(d) for d in candidate_dirs)
            return ToolChunk(
                content=[TextBlock(
                    text=(
                        f"Error: No package.json with a 'dev' script found.\n"
                        f"Searched in: {searched}\n\n"
                        f"Please create a frontend project first (e.g., with create-vite, create-react-app, or create-next-app)."
                    )
                )],
                state=ToolResultState.ERROR,
            )
        
        package_json = target_dir / "package.json"
        node_modules = target_dir / "node_modules"
        if not node_modules.exists():
            return ToolChunk(
                content=[TextBlock(
                    text=f"Error: node_modules not found at {node_modules}. Please run 'npm install' first."
                )],
                state=ToolResultState.ERROR,
            )
        try:
            pkg = json.loads(package_json.read_text())
            if "dev" not in pkg.get("scripts", {}):
                return ToolChunk(content=[TextBlock(text="Error: No 'dev' script found in package.json")])
        except json.JSONDecodeError:
            return ToolChunk(content=[TextBlock(text="Error: Invalid package.json")])
        
        # Actually start the dev server
        from app.services.dev_server import dev_server_manager
        result = await dev_server_manager.start(self.project_id, target_dir)
        
        if result["status"] == "started":
            return ToolChunk(
                content=[TextBlock(
                    text=f"DEVSERVER_START_REQUESTED\nDev server started on port {result['port']}"
                )],
                state=ToolResultState.SUCCESS,
            )
        elif result["status"] == "already_running":
            return ToolChunk(
                content=[TextBlock(
                    text=f"DEVSERVER_START_REQUESTED\nDev server already running on port {result['port']}"
                )],
                state=ToolResultState.SUCCESS,
            )
        else:
            return ToolChunk(
                content=[TextBlock(text=f"Error: Failed to start dev server: {result.get('message', 'Unknown error')}")],
                state=ToolResultState.ERROR,
            )


# ---------------------------------------------------------------------------
#  Tool: preview_static_html
# ---------------------------------------------------------------------------

class AgentViewPreviewStaticHtml(_AgentViewToolBase):
    name = "preview_static_html"
    description = "为纯静态 HTML 文件生成预览 URL。用于不需要 npm/Vite 的简单 HTML/CSS/JS 页面。返回的 URL 可在预览面板中打开。"
    input_schema = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "要预览的 HTML 文件相对路径。默认为 index.html。",
            },
        },
        "required": [],
    }
    is_read_only = True

    async def check_permissions(
        self, tool_input: dict, context: PermissionContext,
    ) -> PermissionDecision:
        return PermissionDecision(
            behavior=PermissionBehavior.ALLOW,
            message="静态 HTML 预览是只读操作。",
        )

    async def call(self, path: str = "index.html") -> ToolChunk:
        import os
        from app.utils.safe_path import safe_resolve

        # 检查项目目录是否存在
        if not self.project_dir or not self.project_dir.exists():
            return ToolChunk(
                content=[TextBlock(
                    text=f"[AgentView] 项目目录不存在: {self.project_dir}",
                )],
            )

        try:
            file_path = safe_resolve(self.project_dir, path)
        except ValueError as e:
            return ToolChunk(
                content=[TextBlock(text=f"[AgentView] 路径错误: {str(e)}")],
            )

        # 检查文件是否存在
        if not file_path.exists():
            # 列出项目目录中的文件以帮助诊断
            try:
                files = list(self.project_dir.glob("*.html"))
                file_list = ", ".join(f.name for f in files[:10])
            except Exception:
                file_list = "(无法列出文件)"
            return ToolChunk(
                content=[TextBlock(
                    text=(
                        f"[AgentView] 文件未找到: {path}\n"
                        f"  解析路径: {file_path}\n"
                        f"  项目目录: {self.project_dir}\n"
                        f"  目录中的HTML文件: {file_list}"
                    ),
                )],
            )

        if not file_path.is_file():
            return ToolChunk(
                content=[TextBlock(text=f"[AgentView] 路径不是文件: {path}")],
            )

        if file_path.suffix.lower() != ".html":
            return ToolChunk(
                content=[TextBlock(text=f"[AgentView] 文件不是HTML格式: {path}")],
            )

        return ToolChunk(
            content=[TextBlock(
                text=(
                    f"Static HTML preview ready. "
                    f"Open the following URL in the browser preview panel: "
                    f"/preview/static/{path}"
                ),
            )],
        )


# ---------------------------------------------------------------------------
#  Convenience: build toolkit
# ---------------------------------------------------------------------------

def build_toolkit(project_dir: Path, terminal_output_queue: "asyncio.Queue | None" = None, project_id: int = 0) -> list:
    """Create all AgentView tools for a given project directory."""
    return [
        AgentViewListFiles(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewReadFile(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewWriteFile(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewEditFile(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewStartTerminal(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewCheckTerminal(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewSendTerminalInput(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewStartDevServer(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
        AgentViewPreviewStaticHtml(project_dir=project_dir, project_id=project_id, terminal_output_queue=terminal_output_queue),
    ]