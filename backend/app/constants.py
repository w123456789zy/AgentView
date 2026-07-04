"""Global constants for AgentView."""

# Tool execution timeout (seconds)
TOOL_TIMEOUT = 330

# Max output chars for shell commands
SHELL_MAX_OUTPUT = 4000

# Max output chars for file listing
FILE_LIST_MAX_CHARS = 8000

# Dev server port range
DEV_SERVER_PORT_START = 5100
DEV_SERVER_PORT_END = 6100

# Default ignore patterns for file tree
DEFAULT_IGNORE_PATTERNS = [
    "node_modules",
    ".git",
    "__pycache__",
    ".agentview",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".cache",
]

# Preview proxy base path
PREVIEW_BASE = "/preview"