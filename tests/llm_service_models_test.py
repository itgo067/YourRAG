import asyncio
import importlib
from pathlib import Path
import sys
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {"data": [{"id": "upstream-model"}]}


class FakeAsyncClient:
    calls = []
    fail_on_use = False

    def __init__(self, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def get(self, url, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "timeout": timeout})
        if self.fail_on_use:
            raise AssertionError("upstream should not be called")
        return FakeResponse()


httpx = types.ModuleType("httpx")
httpx.AsyncClient = FakeAsyncClient
sys.modules["httpx"] = httpx

config = types.ModuleType("config")
config.LLM_API_URL = "https://api.openai.com/v1/chat/completions"
config.LLM_API_KEY = ""
config.LLM_MODEL_NAME = "gpt-4o-mini"
config.LLM_MODELS_REQUEST_TIMEOUT = 2.0
sys.modules["config"] = config


class FakeConfigService:
    values = {}

    def get_value(self, key, default=""):
        return self.values.get(key, default)


config_service_module = types.ModuleType("config_service")
config_service_module.config_service = FakeConfigService()
sys.modules["config_service"] = config_service_module

llm_service = importlib.import_module("llm_service")


async def test_default_openai_without_key_returns_default_without_network():
    FakeAsyncClient.calls.clear()
    FakeAsyncClient.fail_on_use = True
    config_service_module.config_service.values = {}

    models = await llm_service.LLMService().list_models()

    assert models == [
        {
            "id": "gpt-4o-mini",
            "object": "model",
            "created": 1677610602,
            "owned_by": "system",
        }
    ]
    assert FakeAsyncClient.calls == []


async def test_configured_upstream_uses_short_models_timeout():
    FakeAsyncClient.calls.clear()
    FakeAsyncClient.fail_on_use = False
    config_service_module.config_service.values = {
        "LLM_API_KEY": "test-key",
        "LLM_MODELS_REQUEST_TIMEOUT": "2",
    }

    models = await llm_service.LLMService().list_models()

    assert models == [{"id": "upstream-model"}]
    assert FakeAsyncClient.calls[0]["url"] == "https://api.openai.com/v1/models"
    assert FakeAsyncClient.calls[0]["headers"]["Authorization"] == "Bearer test-key"
    assert FakeAsyncClient.calls[0]["timeout"] == 2.0


async def main():
    await test_default_openai_without_key_returns_default_without_network()
    await test_configured_upstream_uses_short_models_timeout()
    print("llm service models tests passed")


if __name__ == "__main__":
    asyncio.run(main())
