"""Agent session: ReAct loop with SSE streaming."""
import json
import asyncio
from pathlib import Path
from datetime import datetime
from typing import AsyncGenerator

from openai import AsyncOpenAI

from app.config import settings
from app.agent.toolkit import TOOL_DEFINITIONS, TOOL_HANDLERS


class AgentSession:
    """Manages a single agent conversation session."""

    def __init__(self, project_dir: Path, project_id: int):
        self.project_dir = project_dir
        self.project_id = project_id
        self.client = AsyncOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
        )
        self.messages: list[dict] = []
        self.history_dir = project_dir / ".agentview" / "history"
        self.history_dir.mkdir(parents=True, exist_ok=True)
        self._load_history()

    def _get_history_path(self) -> Path:
        return self.history_dir / "session.json"

    def _load_history(self):
        """Load conversation history from disk."""
        history_path = self._get_history_path()
        if history_path.exists():
            try:
                self.messages = json.loads(history_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, IOError):
                self.messages = []

    def _save_history(self):
        """Save conversation history to disk."""
        history_path = self._get_history_path()
        history_path.write_text(json.dumps(self.messages, ensure_ascii=False, indent=2), encoding="utf-8")

    def reset(self):
        """Reset the conversation history."""
        self.messages = []
        self._save_history()

    async def chat(self, user_message: str) -> AsyncGenerator[str, None]:
        """Process a user message and yield SSE events."""
        # Add user message and save immediately so history is preserved
        self.messages.append({"role": "user", "content": user_message})
        self._save_history()

        system_prompt = self._build_system_prompt()

        full_messages = [
            {"role": "system", "content": system_prompt},
            *self.messages,
        ]

        max_iterations = 50
        iteration = 0

        while iteration < max_iterations:
            iteration += 1

            try:
                response = await self.client.chat.completions.create(
                    model=settings.llm_model,
                    messages=full_messages,
                    tools=TOOL_DEFINITIONS,
                    tool_choice="auto",
                    stream=True,
                )
            except Exception as e:
                yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"
                self._save_history()
                break

            # Process streaming response
            content_buffer = ""
            tool_calls_buffer: dict[int, dict] = {}
            thinking = False
            think_buffer = ""

            async for chunk in response:
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta is None:
                    continue

                # Handle text content
                if delta.content:
                    text = delta.content
                    content_buffer += text
                    yield f"event: token\ndata: {json.dumps({'content': text})}\n\n"

                # Handle tool calls
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        idx = tc.index
                        if idx not in tool_calls_buffer:
                            tool_calls_buffer[idx] = {
                                "id": tc.id or "",
                                "name": "",
                                "arguments": "",
                            }
                            # Notify frontend that a tool call is starting
                            if tc.function and tc.function.name:
                                yield f"event: tool_call_start\ndata: {json.dumps({'name': tc.function.name})}\n\n"

                        if tc.id:
                            tool_calls_buffer[idx]["id"] = tc.id
                        if tc.function:
                            if tc.function.name:
                                tool_calls_buffer[idx]["name"] = tc.function.name
                            if tc.function.arguments:
                                tool_calls_buffer[idx]["arguments"] += tc.function.arguments

            # If there are tool calls, execute them
            if tool_calls_buffer:
                assistant_message = {
                    "role": "assistant",
                    "content": content_buffer if content_buffer else None,
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": tc["arguments"],
                            },
                        }
                        for tc in tool_calls_buffer.values()
                    ],
                }
                self.messages.append(assistant_message)
                full_messages.append(assistant_message)

                # Execute each tool call
                for tc in tool_calls_buffer.values():
                    tool_name = tc["name"]
                    tool_args = {}

                    try:
                        if tc["arguments"]:
                            tool_args = json.loads(tc["arguments"])
                    except json.JSONDecodeError:
                        tool_args = {}

                    # Send tool call event
                    yield f"event: tool_call\ndata: {json.dumps({'name': tool_name, 'arguments': tool_args})}\n\n"

                    # Execute tool
                    handler = TOOL_HANDLERS.get(tool_name)
                    if handler:
                        try:
                            result = await handler(project_dir=self.project_dir, **tool_args)
                        except Exception as e:
                            result = f"Error: {str(e)}"
                    else:
                        result = f"Unknown tool: {tool_name}"

                    # Send tool result
                    yield f"event: tool_result\ndata: {json.dumps({'name': tool_name, 'result': result})}\n\n"

                    # Check for file changes
                    if tool_name in ("write_file", "edit_file"):
                        file_path = tool_args.get("path", "")
                        yield f"event: file_changed\ndata: {json.dumps({'path': file_path})}\n\n"

                    # Check for dev server start
                    if tool_name == "start_dev_server" and "DEVSERVER_START_REQUESTED" in result:
                        yield f"event: preview_ready\ndata: {json.dumps({'project_id': self.project_id, 'type': 'dev_server'})}\n\n"

                    # Check for static HTML preview
                    if tool_name == "preview_static_html" and "Static HTML preview ready" in result:
                        html_path = tool_args.get("path", "index.html")
                        yield f"event: preview_ready\ndata: {json.dumps({'project_id': self.project_id, 'type': 'static_html', 'path': html_path})}\n\n"

                    # Add tool result to messages
                    tool_message = {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result,
                    }
                    self.messages.append(tool_message)
                    full_messages.append(tool_message)

                # Continue loop for next iteration
                continue

            # No tool calls - final response
            if content_buffer:
                self.messages.append({"role": "assistant", "content": content_buffer})

            self._save_history()
            yield f"event: done\ndata: {json.dumps({'iterations': iteration})}\n\n"
            return

        # Max iterations reached
        yield f"event: done\ndata: {json.dumps({'iterations': iteration, 'max_reached': True})}\n\n"

    def _build_system_prompt(self) -> str:
        return f"""You are an AI coding assistant that helps users build web applications. You operate in a project directory and can use tools to read, write, edit files, execute commands, and start dev servers.

## Guidelines:
1. **Understand First**: Use list_files and read_file to understand the project before making changes.
2. **Edit Precisely**: Use edit_file for small changes (preferred) and write_file for creating new files.
3. **Run Commands**: Use run_shell for npm install, git commands, etc. Commands run in the project directory.
4. **Start Preview**: After building a web app, use start_dev_server to start the Vite dev server for preview.
5. **Static HTML Preview**: For simple HTML/CSS/JS projects without package.json, use preview_static_html to serve a static HTML file directly.
6. **Be Concise**: Explain what you're doing briefly, then do it. Don't over-explain.
7. **File Paths**: All file paths are relative to the project root.

## Project directory: {self.project_dir}
"""