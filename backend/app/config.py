"""Application configuration using pydantic-settings."""
from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    # LLM
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o"
    llm_provider: str = "openai"  # openai, dashscope, deepseek, anthropic, etc.

    # AgentScope Context Compression
    context_trigger_ratio: float = 0.7
    context_reserve_ratio: float = 0.2
    context_tool_result_limit: int = 3000

    # JWT
    jwt_secret: str = "change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080  # 7 days

    # Server
    server_host: str = "0.0.0.0"
    server_port: int = 8000

    # Projects
    projects_dir: str = "./projects"

    # Database
    database_url: str = "sqlite+aiosqlite:///./agentview.db"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()