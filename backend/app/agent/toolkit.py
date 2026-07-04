"""Agent toolkit: tools that the AI agent can use."""
import json
import asyncio
from pathlib import Path
from typing import Any

from app.constants import FILE_LIST_MAX_CHARS, SHELL_MAX_OUTPUT, TOOL_TIMEOUT, DEFAULT_IGNORE_PATTERNS


def _build_file_tree(directory: Path, ignore_patterns: list[str] | None = None) -> str:
    """Build a file tree string for the agent."""
    if ignore_patterns is None:
        ignore_patterns = DEFAULT_IGNORE_PATTERNS

    lines = []
    try:
        entries = sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except PermissionError:
        return ""

    for entry in entries:
        name = entry.name
        if name in ignore_patterns or name.startswith("."):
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


async def tool_list_files(project_dir: Path, **kwargs) -> str:
    """List files in the project directory."""
    tree = _build_file_tree(project_dir)
    if len(tree) > FILE_LIST_MAX_CHARS:
        tree = tree[:FILE_LIST_MAX_CHARS] + "\n... (truncated)"
    return tree if tree else "(empty directory)"


async def tool_read_file(project_dir: Path, path: str, **kwargs) -> str:
    """Read a file's contents."""
    from app.utils.safe_path import safe_resolve

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        return f"Error: {str(e)}"

    if not file_path.exists():
        return f"Error: File not found: {path}"

    if not file_path.is_file():
        return f"Error: {path} is not a file"

    try:
        content = file_path.read_text(encoding="utf-8")
        # Add line numbers
        lines = content.split("\n")
        numbered = [f"{i+1:4d} | {line}" for i, line in enumerate(lines)]
        return "\n".join(numbered)
    except UnicodeDecodeError:
        return f"Error: Cannot read binary file as text"


async def tool_write_file(project_dir: Path, path: str, content: str, **kwargs) -> str:
    """Write content to a file."""
    from app.utils.safe_path import safe_resolve

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        return f"Error: {str(e)}"

    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    return f"Successfully wrote to {path}"


async def tool_edit_file(project_dir: Path, path: str, old_string: str, new_string: str, **kwargs) -> str:
    """Edit a file by replacing old_string with new_string."""
    from app.utils.safe_path import safe_resolve

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        return f"Error: {str(e)}"

    if not file_path.exists():
        return f"Error: File not found: {path}"

    content = file_path.read_text(encoding="utf-8")
    count = content.count(old_string)

    if count == 0:
        return f"Error: old_string not found in {path}"
    if count > 1:
        return f"Error: old_string found {count} times in {path}. Must be unique. Provide more context."

    new_content = content.replace(old_string, new_string, 1)
    file_path.write_text(new_content, encoding="utf-8")
    return f"Successfully edited {path}"


async def tool_run_shell(project_dir: Path, command: str, timeout: int = TOOL_TIMEOUT, **kwargs) -> str:
    """Execute a shell command."""
    try:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(project_dir),
        )

        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return f"Command timed out after {timeout}s"

        output = stdout.decode("utf-8", errors="replace")
        if len(output) > SHELL_MAX_OUTPUT:
            output = output[:SHELL_MAX_OUTPUT] + "\n... (output truncated)"

        return f"Exit code: {proc.returncode}\n\n{output}" if output.strip() else f"Exit code: {proc.returncode} (no output)"
    except Exception as e:
        return f"Error executing command: {str(e)}"


async def tool_start_dev_server(project_dir: Path, **kwargs) -> str:
    """Start a Vite dev server for preview."""
    # Check if package.json exists
    package_json = project_dir / "package.json"
    if not package_json.exists():
        return "Error: No package.json found. Please create a project first with 'npm create vite@latest .' or similar."

    # Check if node_modules exists
    node_modules = project_dir / "node_modules"
    if not node_modules.exists():
        return "Error: node_modules not found. Please run 'npm install' first."

    # Check if there's a dev script
    try:
        pkg = json.loads(package_json.read_text())
        scripts = pkg.get("scripts", {})
        if "dev" not in scripts:
            return "Error: No 'dev' script found in package.json"
    except json.JSONDecodeError:
        return "Error: Invalid package.json"

    return "DEVSERVER_START_REQUESTED"


async def tool_preview_static_html(project_dir: Path, path: str = "index.html", **kwargs) -> str:
    """Generate a preview URL for a static HTML file.

    This tool is useful when the project is a simple HTML/CSS/JS project
    without a framework (no package.json / npm dev server).
    The returned URL can be shown to the user for preview.
    """
    from app.utils.safe_path import safe_resolve

    try:
        file_path = safe_resolve(project_dir, path)
    except ValueError as e:
        return f"Error: {str(e)}"

    if not file_path.exists():
        return f"Error: File not found: {path}"

    if not file_path.is_file():
        return f"Error: {path} is not a file"

    if file_path.suffix.lower() != ".html":
        return f"Error: {path} is not an HTML file"

    return f"Static HTML preview ready. Open the following URL in the browser preview panel: /preview/static/{path}"


# Tool definitions for the LLM
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List all files and directories in the project root. Use this to understand the project structure.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the contents of a file. Returns the file content with line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "The relative path to the file to read.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write content to a file. Creates the file if it doesn't exist, overwrites if it does.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "The relative path to write the file to.",
                    },
                    "content": {
                        "type": "string",
                        "description": "The complete content to write to the file.",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Edit a file by replacing a specific string. The old_string must be unique in the file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "The relative path to the file to edit.",
                    },
                    "old_string": {
                        "type": "string",
                        "description": "The exact text to replace. Must be unique in the file.",
                    },
                    "new_string": {
                        "type": "string",
                        "description": "The new text to replace it with.",
                    },
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Execute a shell command in the project directory. Use this for npm install, git, etc.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The shell command to execute.",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_dev_server",
            "description": "Start the Vite development server to preview the project. Only works after npm install.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "preview_static_html",
            "description": "Generate a preview URL for a plain static HTML file. Use this for simple HTML/CSS/JS pages that do not need npm/Vite. The returned URL can be opened in the preview panel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative path to the HTML file to preview. Defaults to index.html.",
                    },
                },
                "required": [],
            },
        },
    },
]

# Map tool names to their implementations
TOOL_HANDLERS = {
    "list_files": tool_list_files,
    "read_file": tool_read_file,
    "write_file": tool_write_file,
    "edit_file": tool_edit_file,
    "run_shell": tool_run_shell,
    "start_dev_server": tool_start_dev_server,
    "preview_static_html": tool_preview_static_html,
}