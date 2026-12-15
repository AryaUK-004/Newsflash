from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    app_env: str = "development"
    secret_key: str = "dev-secret-change-in-production"
    admin_username: str = "admin"
    admin_password: str = "newsflash-admin"
    base_url: str = "http://localhost:8000"
    database_url: str = "sqlite:///./data/newsflash_local.db"
    groq_api_key: str = ""
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    max_llm_calls_per_run: int = 60
    llm_rpm_delay_seconds: float = 2.0
    guardian_api_key: str = ""
    nyt_api_key: str = ""
    gnews_api_key: str = ""
    resend_api_key: str = ""
    email_from: str = "Newsflash <onboarding@resend.dev>"
    admin_email: str = ""
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    github_token: str = ""
    github_repo: str = ""
    text_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    nli_model: str = "cross-encoder/nli-deberta-v3-small"
    enable_multimodal_audio: bool = True
    enable_multimodal_vision: bool = True
    dedup_cosine_threshold: float = 0.92
    article_retention_days: int = 30
    contradiction_threshold: float = 0.72
    data_dir: str = "./data"

    @property
    def sqlalchemy_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return url.replace("postgres://", "postgresql+psycopg://", 1)
        if url.startswith("postgresql://") and "+psycopg" not in url:
            return url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache
def get_settings() -> Settings:
    return Settings()