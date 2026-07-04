"""Database initialization and connection management."""
import aiosqlite
from app.config import settings

DB_PATH = settings.database_url.replace("sqlite+aiosqlite:///", "")


async def get_db() -> aiosqlite.Connection:
    """Get a database connection."""
    db = await aiosqlite.connect(DB_PATH)
    db.row_factory = aiosqlite.Row
    return db


async def init_db():
    """Initialize database tables."""
    db = await get_db()
    try:
        # Users table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Projects table
        await db.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                project_dir TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)
        await db.commit()
    finally:
        await db.close()


async def get_user_by_username(username: str):
    """Get user by username."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM users WHERE username = ?", (username,))
        return await cursor.fetchone()
    finally:
        await db.close()


async def create_user(username: str, password_hash: str):
    """Create a new user."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, password_hash),
        )
        await db.commit()
        return cursor.lastrowid
    finally:
        await db.close()


async def create_project(user_id: int, name: str, project_dir: str):
    """Create a new project."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "INSERT INTO projects (user_id, name, project_dir) VALUES (?, ?, ?)",
            (user_id, name, project_dir),
        )
        await db.commit()
        return cursor.lastrowid
    finally:
        await db.close()


async def get_user_projects(user_id: int):
    """Get all projects for a user."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM projects WHERE user_id = ? ORDER BY updated_at DESC",
            (user_id,),
        )
        return await cursor.fetchall()
    finally:
        await db.close()


async def get_project_by_id(project_id: int):
    """Get a project by its ID."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT * FROM projects WHERE id = ?",
            (project_id,),
        )
        return await cursor.fetchone()
    finally:
        await db.close()


async def delete_project(project_id: int):
    """Delete a project by ID."""
    db = await get_db()
    try:
        await db.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        await db.commit()
    finally:
        await db.close()


async def update_project_timestamp(project_id: int):
    """Update the updated_at timestamp of a project."""
    db = await get_db()
    try:
        await db.execute(
            "UPDATE projects SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (project_id,),
        )
        await db.commit()
    finally:
        await db.close()