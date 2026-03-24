from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "gpt-oss:20b"
    miroshark_url: str = "http://localhost:5001/api"
    poll_interval_seconds: float = 5.0
    poll_max_attempts: int = 120
    output_dir: Path = Path("output")

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
