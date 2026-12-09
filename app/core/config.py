from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or a .env file."""

    app_name: str = 'PeerStream Signaling API'
    app_version: str = '0.1.0'
    environment: str = 'development'
    api_prefix: str = '/api'
    cors_origins: list[str] = ['http://localhost:4200']
    host: str = '127.0.0.1'
    port: int = 8080
    stun_urls: list[str] = [
        'stun:stun.l.google.com:19302',
        'stun:stun1.l.google.com:19302',
    ]
    turn_urls: list[str] = []
    turn_username: str | None = None
    turn_credential: str | None = None

    model_config = SettingsConfigDict(
        env_file='.env',
        env_file_encoding='utf-8',
        extra='ignore',
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance so .env is parsed once."""
    return Settings()
