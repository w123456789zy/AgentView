"""Development server manager for Vite/Next.js-based projects."""
import asyncio
import json
import os
import platform
import re
import socket
import subprocess
from pathlib import Path
from typing import Optional

from app.constants import DEV_SERVER_PORT_START, DEV_SERVER_PORT_END


def _find_free_port() -> int:
    """Find a free port in the configured range."""
    for port in range(DEV_SERVER_PORT_START, DEV_SERVER_PORT_END):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("No free port found in range")


class DevServerManager:
    """Manages Vite dev server instances for projects."""

    def __init__(self):
        self._servers: dict[int, dict] = {}  # project_id -> {proc, port, status}

    def get_status(self, project_id: int) -> dict:
        """Get the status of a dev server."""
        if project_id in self._servers:
            info = self._servers[project_id]
            return {
                "running": info["proc"].returncode is None if info["proc"] else False,
                "port": info["port"],
            }
        return {"running": False, "port": None}

    def get_port(self, project_id: int) -> Optional[int]:
        """Get the port of a running dev server."""
        if project_id in self._servers:
            return self._servers[project_id]["port"]
        return None

    def get_base_path(self, project_id: int) -> Optional[str]:
        """Get the base path for the dev server (e.g. /preview/123/ for Vite)."""
        if project_id in self._servers:
            return self._servers[project_id].get("base_path")
        return None

    def _find_project_dir(self, project_dir: Path) -> Optional[Path]:
        """Find the actual project directory containing package.json with a 'dev' script.
        
        AI-generated projects often create subdirectories (e.g., todo-list/, my-app/).
        This method searches for the first subdirectory containing a valid package.json.
        """
        # First check root
        pkg = project_dir / "package.json"
        if pkg.exists():
            try:
                data = json.loads(pkg.read_text())
                if "dev" in data.get("scripts", {}):
                    return project_dir
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
        
        # Then check first-level subdirectories
        if project_dir.exists():
            try:
                for entry in project_dir.iterdir():
                    if entry.is_dir() and not entry.name.startswith(".") and entry.name not in (
                        "node_modules", ".git", "__pycache__", ".agentview", "dist", "build"
                    ):
                        pkg = entry / "package.json"
                        if pkg.exists():
                            try:
                                data = json.loads(pkg.read_text())
                                if "dev" in data.get("scripts", {}):
                                    return entry
                            except (json.JSONDecodeError, UnicodeDecodeError):
                                continue
            except PermissionError:
                pass
        
        return None

    def _inject_nextjs_basepath(self, project_dir: Path, base_path: str):
        """Inject basePath into Next.js config so assets route through the proxy.

        Reads next.config.{ts,mjs,js}, injects or updates basePath, and writes back.
        If no config file exists, creates a minimal next.config.js.
        """
        candidates = ["next.config.ts", "next.config.mjs", "next.config.js"]
        
        for config_name in candidates:
            config_path = project_dir / config_name
            if config_path.exists():
                content = config_path.read_text("utf-8")
                
                if "basePath" in content:
                    # Update existing basePath value
                    content = re.sub(
                        r'basePath\s*:\s*["\'][^"\']*["\']',
                        f'basePath: "{base_path}"',
                        content,
                    )
                else:
                    # Inject basePath after the opening brace of the config object
                    brace_match = re.search(r'(=\s*\{)', content)
                    if brace_match:
                        insert_pos = brace_match.end()
                        content = (
                            content[:insert_pos]
                            + f'\n  basePath: "{base_path}",'
                            + content[insert_pos:]
                        )
                
                config_path.write_text(content, "utf-8")
                print(f"[DevServer] Injected basePath={base_path} into {config_name}")
                return
            
        # No config file found — create a minimal one
        config_path = project_dir / "next.config.js"
        config_path.write_text(
            f'/** @type {{import("next").NextConfig}} */\n'
            f'const nextConfig = {{\n'
            f'  basePath: "{base_path}",\n'
            f'}};\n'
            f'module.exports = nextConfig;\n',
            "utf-8",
        )
        print(f"[DevServer] Created {config_path.name} with basePath={base_path}")

    async def start(self, project_id: int, project_dir: Path) -> dict:
        """Start a Vite dev server for the project."""
        # Check if already running
        if project_id in self._servers:
            info = self._servers[project_id]
            if info["proc"] and info["proc"].returncode is None:
                return {"status": "already_running", "port": info["port"]}

        # Find the actual project directory (may be a subdirectory)
        actual_dir = self._find_project_dir(project_dir)
        if actual_dir is None:
            return {"status": "error", "message": "No package.json with 'dev' script found in project root or subdirectories"}
        
        project_dir = actual_dir

        # Check if package.json exists
        package_json = project_dir / "package.json"
        if not package_json.exists():
            return {"status": "error", "message": "No package.json found"}

        # Check if node_modules exists
        node_modules = project_dir / "node_modules"
        if not node_modules.exists():
            return {"status": "error", "message": "node_modules not found. Run npm install first."}

        # Read package.json to check dev script
        try:
            pkg = json.loads(package_json.read_text())
            if "dev" not in pkg.get("scripts", {}):
                return {"status": "error", "message": "No 'dev' script in package.json"}
        except json.JSONDecodeError:
            return {"status": "error", "message": "Invalid package.json"}

        # Find a free port
        try:
            port = _find_free_port()
        except RuntimeError:
            return {"status": "error", "message": "No free port available"}

        # Detect framework to build the right command
        dev_script = pkg.get("scripts", {}).get("dev", "")
        dependencies = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        
        is_windows = platform.system() == "Windows"
        
        if "next" in dependencies or "next" in dev_script.lower():
            # Next.js: inject basePath into next.config so assets go through proxy
            base_path = f"/preview/{project_id}"
            self._inject_nextjs_basepath(project_dir, base_path)
            cmd = f"npm run dev -- --port {port}"
        elif "vite" in dependencies or "vite" in dev_script.lower():
            # Vite: --base ensures all asset URLs are prefixed (e.g. /preview/123/src/main.ts)
            # so they correctly route through the /preview/{project_id}/ proxy.
            # Vite requires trailing slash on --base; stored base_path omits it for proxy use.
            base_path = f"/preview/{project_id}"
            cmd = f"npm run dev -- --port {port} --host 0.0.0.0 --base {base_path}/"
        elif "react-scripts" in dependencies:
            # create-react-app: PORT env var
            cmd = "npm run dev"
            base_path = None
        else:
            # Generic fallback: try with --port only
            cmd = f"npm run dev -- --port {port}"
            base_path = None

        print(f"[DevServer] Starting dev server for project {project_id}: {cmd}")

        # Start the dev server
        try:
            # Set environment variables for port binding
            env = dict(os.environ)
            env["PORT"] = str(port)
            env["HOSTNAME"] = "0.0.0.0"
            
            proc = await asyncio.create_subprocess_shell(
                cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=str(project_dir),
                env=env,
            )

            # Read output while waiting for server to be ready
            # Try for up to 15 seconds (Next.js can be slow on first start)
            ready_patterns = [b"ready", b"Ready", b"started", b"Started", b"Local:", b"http://localhost"]
            output_buffer = b""
            ready = False
            for _ in range(30):  # 30 * 0.5s = 15s
                await asyncio.sleep(0.5)
                
                # Check if process exited early
                if proc.returncode is not None:
                    remaining = await proc.stdout.read() if proc.stdout else b""
                    output = (output_buffer + remaining).decode('utf-8', errors='replace')
                    print(f"[DevServer] Process exited with code {proc.returncode}: {output[:1000]}")
                    return {
                        "status": "error",
                        "message": f"Dev server failed to start: {output[:800]}",
                    }
                
                # Read available output
                try:
                    chunk = await asyncio.wait_for(proc.stdout.read(4096), timeout=0.5)
                    output_buffer += chunk
                    print(f"[DevServer] Output: {chunk.decode('utf-8', errors='replace').strip()[:200]}")
                    # Check for ready signal
                    if any(p in output_buffer for p in ready_patterns):
                        ready = True
                        break
                except asyncio.TimeoutError:
                    continue

            if not ready:
                # Process still running but no ready signal; keep it alive anyway
                print(f"[DevServer] No ready signal after 15s, but process is still running. Port: {port}")

            self._servers[project_id] = {
                "proc": proc,
                "port": port,
                "base_path": base_path,
                "output": output_buffer.decode('utf-8', errors='replace'),
            }

            print(f"[DevServer] Dev server registered for project {project_id} on port {port}")
            return {"status": "started", "port": port}

        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def stop(self, project_id: int):
        """Stop the dev server for a project."""
        if project_id in self._servers:
            info = self._servers[project_id]
            if info["proc"]:
                try:
                    info["proc"].kill()
                    await info["proc"].wait()
                except Exception:
                    pass
            del self._servers[project_id]


# Global instance
dev_server_manager = DevServerManager()