"""Central configuration loaded from .env (pydantic-settings)."""
from __future__ import annotations

from datetime import date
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
    ruleset_version: str = "1.3.0"
    agent_max_iterations: int = 8

    # --- Renewals POC ---------------------------------------------------------------------------
    llm_model_renewal_agent: str = ""      # empty -> llm_default_model
    llm_model_eval_analyst: str = ""       # empty -> llm_default_model
    llm_compare_models: str = "claude-opus-5-5,gpt-5.2-1"
    azure_openai_endpoint: str = ""        # gpt-5.2-1 comparison runs only
    azure_openai_api_key: str = ""
    token_budget: int = 3_000_000          # hard stop for model calls (session)
    run_cost_limit: float = 0.50           # warn when a single run exceeds this
    cost_currency: str = "EUR"
    priority_w_expiry: float = 0.6
    priority_w_value: float = 0.4
    renewal_horizon_days: int = 180
    as_of_date: str = ""                   # ISO date; empty = today (set it for reproducible demos/evals)
    pricing_path: str = "./config/model_pricing.yaml"
    approvers_path: str = "./config/approvers.csv"

    def path(self, value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else ROOT / p

    @property
    def as_of(self) -> date:
        """The date used for days-to-expiry. Passed into the engine; the engine itself never reads a clock."""
        return date.fromisoformat(self.as_of_date) if self.as_of_date else date.today()

    def model_for(self, agent: str) -> str:
        """Per-agent deployment name; empty values fall back to LLM_DEFAULT_MODEL."""
        specific = {"renewal_agent": self.llm_model_renewal_agent, "eval_analyst": self.llm_model_eval_analyst}
        return specific.get(agent) or self.llm_default_model

    @property
    def compare_models(self) -> list[str]:
        return [m.strip() for m in self.llm_compare_models.split(",") if m.strip()]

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
