"""Azure AI Foundry chat-client factory for Microsoft Agent Framework.

* Claude models (claude-*)  -> agent_framework.anthropic.AnthropicFoundryClient (Anthropic-compatible Foundry endpoint)
* GPT models  (gpt-*)       -> agent_framework.openai.OpenAIChatCompletionClient (Foundry OpenAI v1 endpoint)
"""
from __future__ import annotations

from nexlara.config import get_settings


class LLMNotConfigured(RuntimeError):
    pass


def provider_for(model: str) -> str:
    return "anthropic" if model.lower().startswith("claude") else "openai"


def make_chat_client(model: str | None = None, middleware: list | None = None):
    s = get_settings()
    model = model or s.llm_default_model
    if not s.llm_configured:
        raise LLMNotConfigured("Set AZURE_FOUNDRY_API_KEY and AZURE_FOUNDRY_RESOURCE (or explicit base URLs) in .env")

    if provider_for(model) == "anthropic":
        from agent_framework.anthropic import AnthropicFoundryClient

        kwargs = {"model": model, "api_key": s.azure_foundry_api_key, "middleware": middleware}
        if s.azure_foundry_anthropic_base_url:
            kwargs["base_url"] = s.azure_foundry_anthropic_base_url
        else:
            kwargs["resource"] = s.azure_foundry_resource
        return AnthropicFoundryClient(**kwargs)

    from agent_framework.openai import OpenAIChatCompletionClient

    base_url = s.azure_foundry_openai_base_url or f"https://{s.azure_foundry_resource}.services.ai.azure.com/openai/v1/"
    return OpenAIChatCompletionClient(model=model, api_key=s.azure_foundry_api_key, base_url=base_url,
                                      middleware=middleware)
