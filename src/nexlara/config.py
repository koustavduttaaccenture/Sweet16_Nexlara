"""Central configuration loaded from .env (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    azure_foundry_resource: str = ""
    azure_foundry_api_key: str = ""
    azure_foundry_anthropic_base_url: str = ""
    azure_foundry_openai_base_url: str = ""

    llm_default_model: str = "claude-sonnet-5"
    llm_reasoning_model: str = "claude-opus-5-5"
    llm_alt_model: str = "gpt-5.2-1"

    audit_db_path: str = "./audit.db"
    data_dir: str = "./data"
    rules_dir: str = "./rules"
    ruleset_version: str = "1.2.0"
    agent_max_iterations: int = 8

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    @property
    def available_models(self) -> list[str]:
        out: list[str] = []
        for m in (self.llm_default_model, self.llm_reasoning_model, self.llm_alt_model):
            if m and m not in out:
                out.append(m)
        return out

    @property
    def llm_configured(self) -> bool:
        has_endpoint = bool(
            self.azure_foundry_resource or self.azure_foundry_anthropic_base_url or self.azure_foundry_openai_base_url
        )
        return bool(self.azure_foundry_api_key and has_endpoint)


@lru_cache
def get_settings() -> Settings:
    return Settings()
