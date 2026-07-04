"""Terminal session management for long-running / interactive shell commands.

Architecture:
  start_terminal(command)  → session_id  (instant)
  check_terminal(session_id, max_wait=30)  → smart-blocking summary
  send_terminal_input(session_id, text)  → send keystrokes

check_terminal implements smart blocking:
  1. Interactive prompt detection (highest priority) → return immediately
  2. Process exit → return immediately
  3. Output stable for 3s → return snapshot
  4. Timeout → return with hint to call again
"""

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Optional

# ---------------------------------------------------------------------------
#  Interactive prompt detection patterns
#  (extensible — add new patterns here as needed)
# ---------------------------------------------------------------------------
INTERACTIVE_PATTERNS: list[tuple[str, str]] = [
    # (regex, prompt_type)
    (r'\(y/n\)',         'CONFIRM_YN'),
    (r'\[y/n\]',         'CONFIRM_YN'),
    (r'\(y/N\)',         'CONFIRM_YN'),
    (r'\[y/N\]',         'CONFIRM_YN'),
    (r'\(Y/n\)',         'CONFIRM_YN'),
    (r'\[Y/n\]',         'CONFIRM_YN'),
    (r'\(yes/no\)',      'CONFIRM_YESNO'),
    (r'\[yes/no\]',      'CONFIRM_YESNO'),
    (r'password:',       'PASSWORD_PROMPT'),
    (r'passphrase:',     'PASSPHRASE_PROMPT'),
    (r'select option',   'SELECT_OPTION'),
    (r'choose.*option',  'SELECT_OPTION'),
    (r'continue\?',      'CONTINUE_PROMPT'),
    (r'proceed\?',       'PROCEED_PROMPT'),
    (r'ok to proceed\?', 'PROCEED_PROMPT'),
    (r'(?:type|enter|input).*:', 'INPUT_PROMPT'),
    (r'press.*to continue', 'PRESS_KEY'),
    (r'hit enter',       'PRESS_KEY'),
    # More specific patterns to avoid false positives
    (r'\?\s*$(?!\s*(?:yes|no|help|more))', 'QUESTION_PROMPT'),
]

# Maximum chars to keep in output buffer (prevent memory bloat)
MAX_OUTPUT_BUFFER = 200_000

# Check interval for reading process output
READ_INTERVAL = 0.3

# Stability threshold: after this many seconds of no new output,
# consider the command "stable" and return a snapshot.
# NOTE: Too short causes premature return for commands with pauses
# (npm install, git clone). 10s is a reasonable balance.
STABILITY_THRESHOLD = 10.0

# Snapshot size returned to AI (chars from tail)
SNAPSHOT_CHARS = 1500


# ---------------------------------------------------------------------------
#  TerminalSession dataclass
# ---------------------------------------------------------------------------

@dataclass
class TerminalSession:
    """Represents a running terminal session."""

    session_id: str
    proc: asyncio.subprocess.Process
    command: str
    project_dir: str
    output_queue: asyncio.Queue  # for SSE push to frontend
    start_time: float = field(default_factory=time.monotonic)
    output_buffer: list[str] = field(default_factory=list)
    last_output_time: float = field(default_factory=time.monotonic)
    is_finished: bool = False
    returncode: Optional[int] = None
    is_detached: bool = False

    # ------------------------------------------------------------------
    #  Output management
    # ------------------------------------------------------------------

    def append_output(self, text: str) -> None:
        """Append output text to the rolling buffer."""
        self.output_buffer.append(text)
        self.last_output_time = time.monotonic()
        # Trim buffer if too large (keep the more recent half)
        total = sum(len(s) for s in self.output_buffer)
        while total > MAX_OUTPUT_BUFFER and len(self.output_buffer) > 1:
            removed = self.output_buffer.pop(0)
            total -= len(removed)

    def get_tail_output(self, max_chars: int = SNAPSHOT_CHARS) -> str:
        """Get the last *max_chars* of output (summary for AI)."""
        result: list[str] = []
        remaining = max_chars
        for chunk in reversed(self.output_buffer):
            if remaining <= 0:
                break
            if len(chunk) <= remaining:
                result.append(chunk)
                remaining -= len(chunk)
            else:
                result.append(chunk[-remaining:])
                remaining = 0
        text = "".join(reversed(result))
        total = sum(len(s) for s in self.output_buffer)
        if total > max_chars + len(text):
            text = "...(earlier output truncated)\n" + text
        return text

    def get_full_output(self) -> str:
        """Get all buffered output."""
        return "".join(self.output_buffer)

    # ------------------------------------------------------------------
    #  Interactive detection
    # ------------------------------------------------------------------

    def detect_interaction(self, tail_chars: int = 1200) -> tuple[bool, str, str]:
        """Check whether the tail of the output contains an interactive prompt.

        Returns:
            (is_interactive, prompt_type, matched_context)
        """
        tail = self.get_tail_output(tail_chars)
        for pattern, prompt_type in INTERACTIVE_PATTERNS:
            match = re.search(pattern, tail, re.IGNORECASE)
            if match:
                start = max(0, match.start() - 150)
                end = min(len(tail), match.end() + 300)
                context = tail[start:end]
                return True, prompt_type, context
        return False, "", ""

    # ------------------------------------------------------------------
    #  Cleanup
    # ------------------------------------------------------------------

    def kill(self) -> None:
        """Kill the underlying process."""
        try:
            self.proc.kill()
        except Exception:
            pass
        self.is_finished = True


# ---------------------------------------------------------------------------
#  TerminalManager — global registry
# ---------------------------------------------------------------------------

class TerminalManager:
    """Global registry for TerminalSession instances."""

    _sessions: dict[str, TerminalSession] = {}
    # Track active check_terminal tasks so they can be cancelled on stop()
    _check_tasks: dict[str, asyncio.Task] = {}

    @classmethod
    def create(
        cls,
        session_id: str,
        proc: asyncio.subprocess.Process,
        command: str,
        project_dir: str,
        output_queue: asyncio.Queue,
    ) -> TerminalSession:
        session = TerminalSession(
            session_id=session_id,
            proc=proc,
            command=command,
            project_dir=project_dir,
            output_queue=output_queue,
        )
        cls._sessions[session_id] = session
        return session

    @classmethod
    def get(cls, session_id: str) -> Optional[TerminalSession]:
        return cls._sessions.get(session_id)

    @classmethod
    def remove(cls, session_id: str) -> Optional[TerminalSession]:
        cls._check_tasks.pop(session_id, None)
        return cls._sessions.pop(session_id, None)

    @classmethod
    def kill(cls, session_id: str) -> bool:
        cls._check_tasks.pop(session_id, None)
        session = cls._sessions.pop(session_id, None)
        if session:
            session.kill()
            return True
        return False

    @classmethod
    def get_active_check_task(cls, session_id: str) -> Optional[asyncio.Task]:
        """Get the active check_terminal task for a session (if any)."""
        return cls._check_tasks.get(session_id)

    @classmethod
    def register_check_task(cls, session_id: str, task: asyncio.Task) -> None:
        """Register the asyncio.Task running check_terminal for a session."""
        cls._check_tasks[session_id] = task

    @classmethod
    def unregister_check_task(cls, session_id: str) -> None:
        """Unregister a check_terminal task (called when it completes)."""
        cls._check_tasks.pop(session_id, None)

    @classmethod
    def cancel_check_task(cls, session_id: str) -> bool:
        """Cancel the check_terminal task for a session. Returns True if found."""
        task = cls._check_tasks.pop(session_id, None)
        if task and not task.done():
            task.cancel()
            return True
        return False

    @classmethod
    def kill_all(cls) -> None:
        """Kill all sessions and cancel all check tasks. Called on reset()."""
        for session_id in list(cls._sessions.keys()):
            cls.kill(session_id)
        for task in list(cls._check_tasks.values()):
            if not task.done():
                task.cancel()
        cls._check_tasks.clear()