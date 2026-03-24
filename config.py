from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    anthropic_api_key: str
    anthropic_model: str = "claude-sonnet-4-6"
    miroshark_url: str = "http://localhost:5001/api"
    poll_interval_seconds: float = 5.0
    poll_max_attempts: int = 120
    output_dir: Path = Path("output")

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
