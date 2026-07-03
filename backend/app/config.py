"""Central config. Everything comes from env (12-factor). One place to read defaults."""
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str

    # GitHub App
    github_app_id: str
    github_webhook_secret: str
    github_private_key_path: str = "/run/secrets/github_app_key.pem"

    # LLM (Groq)
    groq_api_key: str
    groq_model: str = "llama-3.3-70b-versatile"
    llm_input_cost_per_1m: float = 0.0
    llm_output_cost_per_1m: float = 0.0

    # Embeddings
    embed_model: str = "BAAI/bge-small-en-v1.5"
    embed_dim: int = 384

    # Review tuning
    min_comment_confidence: float = 0.6
    max_diff_bytes: int = 200_000

    def private_key(self) -> str:
        return Path(self.github_private_key_path).read_text()


settings = Settings()
