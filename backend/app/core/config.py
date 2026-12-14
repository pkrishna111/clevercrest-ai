from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


_BOOLEAN_TRUTHY = {"true", "1", "yes", "on", "release"}
_BOOLEAN_FALSY = {"false", "0", "no", "off"}


class Settings(BaseSettings):
    app_name: str = "CleverCrest AI"
    app_env: str = "development"
    debug: bool = True

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "clevercrest_dev"
    db_user: str = "postgres"
    db_password: str

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str
    smtp_password: str
    smtp_use_tls: bool = True
    email_from: str

    frontend_url: str = "http://localhost:5173"

    auth_cookie_name: str = "clevercrest_access_token"
    auth_cookie_secure: bool = False
    auth_cookie_samesite: str = "lax"

    email_verification_token_expire_hours: int = 24
    password_reset_token_expire_minutes: int = 30
    invitation_token_expire_days: int = 7
    csrf_token_expire_minutes: int = 480

    auth_rate_limit_enabled: bool = True
    auth_rate_limit_requests: int = 5
    auth_rate_limit_window_seconds: int = 60

    storage_type: str = "local"
    storage_local_root: str = "storage_data/documents"
    max_upload_file_size_bytes: int = 50 * 1024 * 1024

    # Module 11: Document Processing Engine Settings
    tesseract_cmd: str | None = None
    ocr_enabled: bool = True
    ocr_timeout_seconds: int = 30
    ocr_default_language: str = "eng"
    chunk_target_size: int = 1000
    chunk_target_overlap: int = 150
    chunk_max_size: int = 1500

    # Module 12: Embedding Layer Settings
    embedding_provider: str = "fastembed"
    embedding_model_name: str = "BAAI/bge-small-en-v1.5"
    embedding_dimensions: int = 384
    embedding_batch_size: int = 64
    embedding_cache_dir: str | None = None

    # Module 13: Vector Store and Indexing Settings
    vector_store_type: str = "chroma"
    vector_store_path: str = "storage_data/vector_store"
    vector_collection_name: str = "clevercrest_knowledge"

    # Module 15: RAG Service & LLM Provider Settings
    llm_provider: str = "openrouter"
    llm_model_name: str = "meta-llama/llama-3.1-8b-instruct:free"
    llm_api_key: str | None = None
    llm_api_base_url: str | None = None
    llm_temperature: float = 0.0
    llm_timeout_seconds: int = 30
    llm_max_output_tokens: int = 2048
    rag_max_context_chars: int = 6000
    rag_default_top_k: int = 5
    rag_default_min_score: float = 0.52

    # OpenRouter LLM Gateway Settings
    openrouter_api_key: str | None = None
    openrouter_model_name: str = "meta-llama/llama-3.1-8b-instruct:free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Groq LLM Gateway Settings
    groq_api_key: str | None = None
    groq_model_name: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_boolean_env_fields(cls, values):
        if not isinstance(values, dict):
            return values

        boolean_fields = {
            "debug",
            "auth_cookie_secure",
            "smtp_use_tls",
            "auth_rate_limit_enabled",
            "ocr_enabled",
        }

        for field in boolean_fields:
            raw = values.get(field)
            if isinstance(raw, str):
                normalized = raw.strip().lower()
                if normalized in _BOOLEAN_TRUTHY:
                    values[field] = True
                elif normalized in _BOOLEAN_FALSY:
                    values[field] = False

        return values

    @property
    def effective_auth_cookie_secure(self) -> bool:
        if self.app_env in ("development", "test"):
            return self.auth_cookie_secure
        return True


settings = Settings()
