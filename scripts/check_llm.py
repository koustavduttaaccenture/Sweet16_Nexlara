"""Smoke test: round-trip each configured model through Azure AI Foundry via Microsoft Agent Framework.

Usage:  .venv/Scripts/python scripts/check_llm.py [model ...]
"""
import asyncio
import sys
import time

from agent_framework import Agent

from nexlara.config import get_settings
from nexlara.llm import make_chat_client


async def check(model: str) -> None:
    t0 = time.perf_counter()
    try:
        agent = Agent(client=make_chat_client(model), instructions="Reply with exactly: OK", name="ping")
        resp = await agent.run("ping")
        print(f"[PASS] {model:<18} {time.perf_counter() - t0:5.1f}s  -> {resp.text!r}")
    except Exception as e:  # noqa: BLE001
        print(f"[FAIL] {model:<18} {e.__class__.__name__}: {e}")


async def main(models: list[str]) -> None:
    for m in models:
        await check(m)


if __name__ == "__main__":
    s = get_settings()
    if not s.llm_configured:
        sys.exit("Azure Foundry not configured: set AZURE_FOUNDRY_API_KEY and AZURE_FOUNDRY_RESOURCE in .env")
    asyncio.run(main(sys.argv[1:] or s.available_models))
