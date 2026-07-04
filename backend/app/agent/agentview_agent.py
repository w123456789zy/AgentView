"""AgentScope Agent wrapper for AgentView.

Provides a drop-in replacement for the old AgentSession, using AgentScope's
Agent, Toolkit, ContextConfig, and LocalWorkspace for:
- ReAct reasoning loop
- Tool calling with streaming events
- Auto context compression
- Skills/MCP auto-loading from .agentview/
- History persistence via AgentState
"""
import json
import asyncio
from pathlib import Path
from typing import Any, AsyncGenerator

from agentscope.agent import Agent, ContextConfig
from agentscope.model import OpenAIChatModel
from agentscope.credential import OpenAICredential
from agentscope.tool import Toolkit
from agentscope.workspace import LocalWorkspace
from agentscope.message import Msg, UserMsg
from agentscope.event import AgentEvent
from agentscope.state import AgentState

from app.config import settings
from app.constants import SHELL_MAX_OUTPUT
from app.agent.tools import build_toolkit


# ---------------------------------------------------------------------------
#  Helper: detect file-changing tool calls
# ---------------------------------------------------------------------------

_FILE_CHANGE_TOOLS = {"write_file", "edit_file", "AgentViewWriteFile", "AgentViewEditFile"}
_PREVIEW_TOOLS = {
    "start_dev_server",
    "AgentViewStartDevServer",
    "preview_static_html",
    "AgentViewPreviewStaticHtml",
}
_TERMINAL_TOOLS = {
    "start_terminal", "AgentViewStartTerminal",
    "check_terminal", "AgentViewCheckTerminal",
    "send_terminal_input", "AgentViewSendTerminalInput",
}


# ---------------------------------------------------------------------------
#  Module-level helpers
# ---------------------------------------------------------------------------

def _sse(event_type: str, data: dict | str) -> str:
    """Create a single SSE event string."""
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return f"event: {event_type}\ndata: {payload}\n\n"


def _get_attr(obj: Any, key: str, default: Any = None) -> Any:
    """Safely get an attribute from an object."""
    return getattr(obj, key, default) if hasattr(obj, key) else default


def _extract_text(msg: Any) -> str:
    """Extract text content from an AgentScope message (Msg or dict)."""
    # Handle dict (loaded from disk)
    if isinstance(msg, dict):
        content = msg.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict):
                    if block.get("type") == "text":
                        parts.append(block.get("text", ""))
                elif hasattr(block, "text"):
                    parts.append(block.text)
            return "\n".join(p for p in parts if p)
        return str(content)
    # Handle Msg object
    if hasattr(msg, "get_text_content"):
        return msg.get_text_content() or ""
    if hasattr(msg, "content"):
        c = msg.content
        if isinstance(c, str):
            return c
        if isinstance(c, list):
            parts = []
            for block in c:
                if hasattr(block, "type") and block.type == "text":
                    parts.append(getattr(block, "text", ""))
                elif hasattr(block, "text"):
                    parts.append(block.text)
            return "\n".join(p for p in parts if p)
    return ""


def _build_mcp_client(name: str, cfg: dict):
    """根据配置字典构建 MCPClient。返回 None 表示跳过。"""
    from agentscope.mcp import MCPClient, StdioMCPConfig, HttpMCPConfig
    transport = cfg.get("transport", "stdio")
    is_stateful = cfg.get("is_stateful", True)
    if transport == "http":
        url = cfg.get("url")
        if not url:
            print(f"[MCP] 跳过 {name}: HTTP 配置缺少 url")
            return None
        mcp_cfg = HttpMCPConfig(url=url, headers=cfg.get("headers"))
    else:
        command = cfg.get("command")
        if not command:
            print(f"[MCP] 跳过 {name}: stdio 配置缺少 command")
            return None
        mcp_cfg = StdioMCPConfig(command=command, args=list(cfg.get("args", [])))
    return MCPClient(name=name, is_stateful=is_stateful, mcp_config=mcp_cfg)


def _event_to_sse(
    event: AgentEvent,
    project_id: int,
    project_dir: Path,
    tool_state: dict[str, dict],
    seq_counter: list[int],
) -> list[str]:
    """将 AgentScope AgentEvent 转换为 SSE 字符串列表。

    返回的有序 SSE 事件列表，前端按顺序渲染。
    tool_state 按 tool_call_id 跟踪每个工具调用的生命周期。
    seq_counter 是长度为1的列表，用作单调递增序列号。
    """
    etype = event.type if hasattr(event, "type") else ""
    results: list[str] = []

    def next_seq() -> int:
        seq_counter[0] += 1
        return seq_counter[0]

    # --- 模型调用生命周期 (不输出到前端，仅调试用) ---
    if etype in ("REPLY_START", "MODEL_CALL_START", "MODEL_CALL_END"):
        return results

    # --- 思考过程 ---
    elif etype == "THINKING_BLOCK_DELTA":
        delta = _get_attr(event, "delta", "")
        if delta:
            results.append(_sse("thinking", {"seq": next_seq(), "content": delta}))

    elif etype in ("THINKING_BLOCK_START", "THINKING_BLOCK_END"):
        pass

    # --- 文本流式输出 ---
    elif etype == "TEXT_BLOCK_DELTA":
        delta = _get_attr(event, "delta", "")
        if delta:
            results.append(_sse("token", {"seq": next_seq(), "content": delta}))

    elif etype in ("TEXT_BLOCK_START", "TEXT_BLOCK_END"):
        pass

    # --- 工具调用生命周期 ---
    elif etype == "TOOL_CALL_START":
        tool_call_id = _get_attr(event, "tool_call_id", "") or f"tc_{next_seq()}"
        tool_name = _get_attr(event, "tool_call_name", "")
        tool_state[tool_call_id] = {
            "name": tool_name,
            "input": "",
            "result": "",
            "status": "running",
        }
        results.append(_sse("tool_call_start", {
            "seq": next_seq(),
            "id": tool_call_id,
            "name": tool_name,
        }))

    elif etype == "TOOL_CALL_DELTA":
        tool_call_id = _get_attr(event, "tool_call_id", "")
        delta = _get_attr(event, "delta", "")
        if tool_call_id in tool_state:
            tool_state[tool_call_id]["input"] += delta

    elif etype == "TOOL_CALL_END":
        tool_call_id = _get_attr(event, "tool_call_id", "")
        ts = tool_state.get(tool_call_id, {})
        name = ts.get("name", "")
        input_str = ts.get("input", "{}")
        try:
            args = json.loads(input_str) if input_str else {}
        except (json.JSONDecodeError, TypeError):
            args = {}
        results.append(_sse("tool_call", {
            "seq": next_seq(),
            "id": tool_call_id,
            "name": name,
            "arguments": args,
        }))

    # --- 工具结果生命周期 ---
    elif etype == "TOOL_RESULT_START":
        tool_call_id = _get_attr(event, "tool_call_id", "")
        tool_name = _get_attr(event, "tool_call_name", "")
        if tool_call_id in tool_state:
            if not tool_state[tool_call_id].get("name"):
                tool_state[tool_call_id]["name"] = tool_name
        else:
            tool_state[tool_call_id] = {
                "name": tool_name,
                "input": "",
                "result": "",
                "status": "running",
            }

    elif etype == "TOOL_RESULT_TEXT_DELTA":
        # 工具执行结果流式增量
        tool_call_id = _get_attr(event, "tool_call_id", "")
        delta = _get_attr(event, "delta", "")
        if tool_call_id in tool_state and delta:
            tool_state[tool_call_id]["result"] += delta
            # 流式输出到前端，让用户看到命令实时进度
            results.append(_sse("tool_result", {
                "seq": next_seq(),
                "id": tool_call_id,
                "name": tool_state[tool_call_id].get("name", ""),
                "result": delta,
                "streaming": True,
            }))

    elif etype == "TOOL_RESULT_END":
        tool_call_id = _get_attr(event, "tool_call_id", "")
        ts = tool_state.get(tool_call_id, {})
        name = ts.get("name", "")
        result_text = ts.get("result", "")
        input_str = ts.get("input", "{}")
        # 获取最终状态（从事件中或根据是否有 Error 文本推断）
        final_status = "success"
        # 检查事件中是否有状态信息
        if hasattr(event, "state"):
            state_val = event.state
            if state_val == "error" or str(state_val).lower() == "error":
                final_status = "error"
        # 也检查 result 文本中是否包含 Error
        if result_text.strip().startswith("Error:"):
            final_status = "error"

        results.append(_sse("tool_result_end", {
            "seq": next_seq(),
            "id": tool_call_id,
            "name": name,
            "result": result_text,
            "status": final_status,
        }))

        # --- 预览工具：发送 preview_ready 事件 ---
        if name in _PREVIEW_TOOLS and final_status == "success":
            try:
                args = json.loads(input_str) if input_str else {}
            except (json.JSONDecodeError, TypeError):
                args = {}
            if name in ("preview_static_html", "AgentViewPreviewStaticHtml"):
                results.append(_sse("preview_ready", {
                    "type": "static_html",
                    "path": args.get("path", "index.html"),
                }))
            elif name in ("start_dev_server", "AgentViewStartDevServer"):
                results.append(_sse("preview_ready", {
                    "type": "dev_server",
                }))

        # --- 文件变更工具：发送 file_changed 事件 ---
        if name in _FILE_CHANGE_TOOLS and final_status == "success":
            try:
                args = json.loads(input_str) if input_str else {}
            except (json.JSONDecodeError, TypeError):
                args = {}
            file_path = args.get("path", "")
            if file_path:
                results.append(_sse("file_changed", {"path": file_path}))

        # 清理已完成的工具状态
        if tool_call_id in tool_state:
            del tool_state[tool_call_id]

    return results


# ---------------------------------------------------------------------------
#  AgentViewSession: main class
# ---------------------------------------------------------------------------

class AgentViewSession:
    """AgentScope-based agent session, compatible with chat_routes.py."""

    def __init__(self, project_dir: Path, project_id: int):
        self.project_dir = project_dir
        self.project_id = project_id
        self.history_dir = project_dir / ".agentview" / "history"
        self.history_dir.mkdir(parents=True, exist_ok=True)

        # Cancellation flag — set to True to stop the current chat loop
        self._cancelled = False

        # Background shell processes (for long-running commands detached by user)
        # key: bg_task_id, value: {proc, command, output_parts, started_at, tool_name, tool_call_id}
        self._bg_processes: dict[str, dict] = {}

        # Event queue for background task completions and resumed model output.
        # Shared across the session; SSE consumers read from it.
        self._bg_event_queue: asyncio.Queue[str] = asyncio.Queue()

        # Terminal output queue: check_terminal pushes raw output here,
        # _run_agent drains it and emits terminal_output SSE events to frontend.
        # AI context never sees these raw outputs — only the summary from ToolChunk.
        self._terminal_output_queue: asyncio.Queue[tuple] = asyncio.Queue(maxsize=200)

        # Build model
        credential = OpenAICredential(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
        )
        self.model = OpenAIChatModel(
            credential=credential,
            model=settings.llm_model,
        )

        # Build workspace for offloading
        self.workspace = LocalWorkspace(workdir=str(self.history_dir))

        # Build tools
        self._tools = build_toolkit(project_dir, self._terminal_output_queue, project_id)

        # Build toolkit with skills and MCPs
        self._skills = self._load_skills()
        self._mcps = self._load_mcps()

        self.toolkit = Toolkit(
            tools=self._tools,
            skills_or_loaders=self._skills,
            mcps=self._mcps,
        )

        # Context compression config
        self.context_config = ContextConfig(
            trigger_ratio=settings.context_trigger_ratio,
            reserve_ratio=settings.context_reserve_ratio,
            tool_result_limit=settings.context_tool_result_limit,
        )

        # Per-session tool call state tracking (NOT module-level)
        self._tool_state: dict[str, dict] = {}
        self._seq_counter = [0]  # mutable counter for sequence numbers

        # Try to load saved state
        state = self._load_state()

        # Build agent
        self.agent = Agent(
            name="AgentView",
            system_prompt=self._build_system_prompt(),
            model=self.model,
            toolkit=self.toolkit,
            context_config=self.context_config,
            offloader=self.workspace,
            state=state,
        )

        # Message history for frontend compatibility
        try:
            self.messages: list[dict] = self._state_to_messages(state)
        except Exception:
            self.messages = []

    # ------------------------------------------------------------------
    #  Skills / MCP loading
    # ------------------------------------------------------------------

    def _load_skills(self) -> list:
        """Load skills from .agentview/skills/ directory."""
        from agentscope.skill import LocalSkillLoader
        skills_dir = self.project_dir / ".agentview" / "skills"
        if skills_dir.is_dir() and any(skills_dir.rglob("SKILL.md")):
            return [LocalSkillLoader(directory=str(skills_dir), scan_subdir=True)]
        return []

    def _load_mcps(self) -> list:
        """从 .agentview/mcp.json 加载 MCP 客户端。"""
        mcp_json_path = self.project_dir / ".agentview" / "mcp.json"
        if not mcp_json_path.exists():
            return []
        try:
            data = json.loads(mcp_json_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, IOError):
            return []

        clients = []

        def _add(name: str, cfg: dict) -> None:
            try:
                client = _build_mcp_client(name, cfg)
                if client is not None:
                    clients.append(client)
            except Exception as e:
                print(f"[MCP] 跳过 {name}: {e}")

        if isinstance(data, dict) and "mcpServers" in data and isinstance(data["mcpServers"], dict):
            for name, cfg in data["mcpServers"].items():
                if isinstance(cfg, dict):
                    _add(name, cfg)
        elif isinstance(data, list):
            for i, cfg in enumerate(data):
                if isinstance(cfg, dict):
                    _add(cfg.get("name", f"mcp_{i}"), cfg)
        elif isinstance(data, dict):
            for name, cfg in data.items():
                if isinstance(cfg, dict):
                    _add(name, cfg)

        return clients

    # ------------------------------------------------------------------
    #  State persistence (AgentState ↔ JSON)
    # ------------------------------------------------------------------

    def _state_path(self) -> Path:
        return self.history_dir / "session.json"

    def _load_state(self) -> AgentState | None:
        """Load AgentState from disk."""
        state_path = self._state_path()
        if state_path.exists():
            try:
                data = json.loads(state_path.read_text(encoding="utf-8"))
                return AgentState.model_validate(data)
            except Exception:
                return None
        return None

    def _save_state(self) -> None:
        """Save AgentState to disk."""
        state_path = self._state_path()
        try:
            state_path.write_text(
                self.agent.state.model_dump_json(exclude_none=True),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _state_to_messages(self, state: AgentState | None) -> list[dict]:
        """Convert AgentState context to frontend-compatible messages.

        Preserves chronological order via a 'blocks' array so the frontend
        can render tool calls and text in the order they occurred.
        Tool execution results are matched back to their tool_call blocks.
        """
        if state is None:
            return []
        context = getattr(state, "context", None)
        if not context:
            return []

        # Pre-pass: collect all tool results by tool_call_id
        tool_results: dict[str, str] = {}
        for msg in context:
            if getattr(msg, "role", None) == "tool":
                tool_call_id = getattr(msg, "tool_call_id", "")
                if tool_call_id:
                    tool_results[tool_call_id] = _extract_text(msg)

        # Second pass: build messages with ordered blocks
        msgs: list[dict] = []
        for msg in context:
            if not hasattr(msg, "role"):
                continue
            role = msg.role
            if role == "user":
                text = ""
                if hasattr(msg, "get_text_content"):
                    text = msg.get_text_content() or ""
                elif hasattr(msg, "content"):
                    text = str(msg.content)
                msgs.append({"role": "user", "content": text})
            elif role == "assistant":
                entry: dict = {"role": "assistant", "content": ""}
                ordered_blocks: list[dict] = []
                seq = 0
                content = getattr(msg, "content", None) or []
                for block in content:
                    block_type = getattr(block, "type", None)
                    if block_type == "text":
                        txt = getattr(block, "text", "")
                        if txt:
                            seq += 1
                            entry["content"] += txt
                            ordered_blocks.append({
                                "seq": seq,
                                "type": "text",
                                "text": txt,
                            })
                    elif block_type == "tool_call":
                        block_id = getattr(block, "id", "")
                        block_name = getattr(block, "name", "")
                        block_input = getattr(block, "input", "")
                        seq += 1
                        ordered_blocks.append({
                            "seq": seq,
                            "type": "tool",
                            "id": block_id,
                            "name": block_name,
                            "arguments": block_input if isinstance(block_input, str) else json.dumps(block_input),
                            "status": "success",
                            "result": tool_results.get(block_id, ""),
                        })
                if ordered_blocks:
                    entry["blocks"] = ordered_blocks
                msgs.append(entry)
            # Skip tool messages — their content is already in tool_results
        return msgs

    def _build_system_prompt(self) -> str:
        return f"""You are an AI coding assistant that helps users build web applications. You operate in a project directory and can use tools to read, write, edit files, execute commands, and start dev servers.

## Guidelines:
1. **Understand First**: Use list_files and read_file to understand the project before making changes.
2. **Edit Precisely**: Use edit_file for small changes (preferred) and write_file for creating new files.
3. **Execute Commands**: Use the terminal tool group for all shell commands:
   - `start_terminal(command)`: Launch a command, returns a session_id. Works for ALL commands including npm install, npx create-*, git, etc.
   - `check_terminal(session_id, max_wait=30)`: Smart-blocking status check. This will automatically wait for a meaningful state change — do NOT poll or add delays yourself. It returns one of:
     - DONE: Process finished with exit code
     - WAITING_FOR_*: Interactive prompt detected — use `send_terminal_input` to respond
     - STABLE: Still running, output stable — snapshot provided
     - TIMEOUT: max_wait reached — call again if needed
   - `send_terminal_input(session_id, text)`: Send input to an interactive prompt (e.g., "y\\n").
4. **Non-Interactive First**: For known interactive commands (npx create-*, npm init, etc.), always add flags like `--yes`, `-y`, `--non-interactive` to the command in `start_terminal` to skip prompts.
5. **check_terminal is Smart**: It blocks until a meaningful state change occurs. Never call it in a loop with fixed delays. Only call it again if it returns TIMEOUT or STABLE.
6. **WAITING_FOR_* responses**: If check_terminal returns WAITING_FOR_CONFIRM_YN, immediately call send_terminal_input with "y\\n". If WAITING_FOR_* appears with the same prompt after retrying with non-interactive flags, kill and retry with `--yes` or similar.
7. **Start Preview**: After building a web app, use start_dev_server to start the Vite dev server for preview.
8. **Static HTML Preview**: For simple HTML/CSS/JS projects without package.json, use preview_static_html to serve a static HTML file directly.
9. **Be Concise**: Explain what you're doing briefly, then do it. Don't over-explain.
10. **File Paths**: All file paths are relative to the project root.

## Project directory: {self.project_dir}
"""

    # ------------------------------------------------------------------
    #  Public API (compatible with old AgentSession)
    # ------------------------------------------------------------------

    async def chat(self, user_message: str) -> AsyncGenerator[str, None]:
        """Process a user message and yield SSE events."""
        async for sse in self._run_agent(UserMsg(name="user", content=user_message)):
            yield sse

    async def _run_agent(self, input_msg: Msg) -> AsyncGenerator[str, None]:
        """Run the agent with an input message and yield SSE events.

        Handles cancellation, state persistence, and the final done event.
        Also drains terminal_output events from the queue during tool execution
        so the frontend sees real-time command output.
        """
        self._cancelled = False
        pending_terminal: list[str] = []

        async def drain_terminal() -> None:
            """Background task: continuously pull from terminal output queue."""
            nonlocal pending_terminal
            while not self._cancelled:
                try:
                    event_tuple = await asyncio.wait_for(
                        self._terminal_output_queue.get(), timeout=0.15
                    )
                    event_type, data = event_tuple
                    pending_terminal.append(_sse(event_type, data))
                except asyncio.TimeoutError:
                    pass

        # Also drain any leftover events from previous runs
        while not self._terminal_output_queue.empty():
            try:
                self._terminal_output_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

        drain_task = asyncio.create_task(drain_terminal())

        try:
            async for event in self.agent.reply_stream(input_msg):
                # Yield any pending terminal output events first
                while pending_terminal:
                    yield pending_terminal.pop(0)

                if self._cancelled:
                    yield _sse("stopped", {"reason": "user_cancelled"})
                    break

                sse_list = _event_to_sse(
                    event,
                    self.project_id,
                    self.project_dir,
                    self._tool_state,
                    self._seq_counter,
                )
                for sse in sse_list:
                    yield sse

                if self._cancelled:
                    yield _sse("stopped", {"reason": "user_cancelled"})
                    break
        except Exception as e:
            yield _sse("error", {"message": str(e)})
        finally:
            drain_task.cancel()
            try:
                await drain_task
            except asyncio.CancelledError:
                pass
            # Drain any remaining terminal events
            while pending_terminal:
                yield pending_terminal.pop(0)

            self._save_state()
            self.messages = self._state_to_messages(self.agent.state)
            self._tool_state.clear()
            if not self._cancelled:
                yield _sse("done", {})
            self._cancelled = False

    def stop(self):
        """Request the current chat loop to stop."""
        self._cancelled = True
        # Cancel any running check_terminal tasks so they don't block
        from app.agent.terminal import TerminalManager
        # Use public method to get active tasks
        for session_id in list(TerminalManager._sessions.keys()):
            TerminalManager.cancel_check_task(session_id)

    def reset(self):
        """Reset the conversation."""
        self._cancelled = True
        # Kill any background processes
        for bg_id, bg in list(self._bg_processes.items()):
            try:
                bg["proc"].kill()
            except Exception:
                pass
        self._bg_processes.clear()

        # Kill all terminal sessions and cancel check tasks
        from app.agent.terminal import TerminalManager
        TerminalManager.kill_all()

        self.agent.state = AgentState()
        self.messages = []
        self._tool_state.clear()
        self._save_state()

    def get_history(self) -> list[dict]:
        """Get conversation history for frontend."""
        return self.messages

    # ------------------------------------------------------------------
    #  Background process management
    # ------------------------------------------------------------------

    def register_bg_process(self, bg_id: str, proc: asyncio.subprocess.Process, command: str):
        """Register a background process (e.g. dev server)."""
        self._bg_processes[bg_id] = {
            "proc": proc,
            "command": command,
            "output_parts": [],
            "started_at": asyncio.get_event_loop().time(),
        }

    def stop_bg_process(self, bg_id: str) -> bool:
        """Stop a background process by id. Returns True if found."""
        bg = self._bg_processes.pop(bg_id, None)
        if bg:
            try:
                bg["proc"].kill()
            except Exception:
                pass
            return True
        return False

    def list_bg_processes(self) -> list[dict]:
        """List all background processes."""
        return [
            {
                "id": bg_id,
                "command": bg["command"],
                "started_at": bg["started_at"],
            }
            for bg_id, bg in self._bg_processes.items()
        ]

    # ------------------------------------------------------------------
    #  Background task lifecycle
    # ------------------------------------------------------------------

    async def background_task_events(self) -> AsyncGenerator[str, None]:
        """Yield SSE events from the background task queue.

        This is consumed by a dedicated SSE endpoint. When a background task
        finishes, the queue receives:
        1. tool_call_finish event
        2. The model's resumed response (because we inject a synthetic user
           message containing the tool result and run the agent again).
        """
        while True:
            try:
                event = await asyncio.wait_for(self._bg_event_queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                # Send a keep-alive comment so the connection stays alive
                yield ":keep-alive\n\n"
                continue
            if event is None:
                break
            yield event

    async def _monitor_background_task(
        self,
        bg_id: str,
        proc: asyncio.subprocess.Process,
        command: str,
        tool_name: str,
        tool_call_id: str,
    ) -> None:
        """Monitor a detached process and resume the agent when it finishes."""
        from agentscope.message import UserMsg

        def _decode(raw: bytes) -> str:
            """Decode shell output with Windows GBK/CP936 fallback."""
            if not raw:
                return ""
            try:
                return raw.decode("utf-8")
            except UnicodeDecodeError:
                pass
            import platform
            if platform.system() == "Windows":
                for enc in ("cp936", "gbk", "gb2312", "mbcs"):
                    try:
                        return raw.decode(enc)
                    except (UnicodeDecodeError, LookupError):
                        continue
            return raw.decode("utf-8", errors="replace")

        output_parts: list[str] = []
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                decoded = _decode(line)
                output_parts.append(decoded)

            await proc.wait()
        except Exception as e:
            output_parts.append(f"\n[Background task error: {e}]")
        finally:
            self._bg_processes.pop(bg_id, None)

        output = "".join(output_parts)
        if len(output) > SHELL_MAX_OUTPUT:
            output = output[:SHELL_MAX_OUTPUT] + "\n... (output truncated)"

        # Notify frontend that the background tool has finished
        self._seq_counter[0] += 1
        self._bg_event_queue.put_nowait(_sse("tool_call_finish", {
            "seq": self._seq_counter[0],
            "bg_id": bg_id,
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "command": command,
            "result": output,
            "status": "success" if proc.returncode == 0 else "error",
        }))

        # Inject the result as a synthetic user message so the model continues
        prompt = (
            f"之前有一个工具调用在后台运行，现在已经完成。\n"
            f"工具: {tool_name}\n"
            f"命令: {command}\n"
            f"退出码: {proc.returncode}\n"
            f"输出:\n{output}\n\n"
            f"请根据以上结果继续完成用户请求。"
        )

        # Run the agent again and push all SSE events into the queue
        async for sse in self._run_agent(UserMsg(name="user", content=prompt)):
            self._bg_event_queue.put_nowait(sse)

    def start_background_monitor(
        self,
        bg_id: str,
        proc: asyncio.subprocess.Process,
        command: str,
        tool_name: str = "run_shell",
        tool_call_id: str = "",
    ) -> None:
        """Start monitoring a process in the background."""
        self._bg_processes[bg_id] = {
            "proc": proc,
            "command": command,
            "output_parts": [],
            "started_at": asyncio.get_event_loop().time(),
            "tool_name": tool_name,
            "tool_call_id": tool_call_id,
        }
        asyncio.create_task(
            self._monitor_background_task(
                bg_id, proc, command, tool_name, tool_call_id
            )
        )
