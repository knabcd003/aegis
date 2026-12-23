import pytest
import litellm
import json
from unittest.mock import patch, MagicMock

from engines.system.llm_adapter import LLMAdapter, AllProvidersExhaustedError, AdapterResponse
from engines.system.llm_router.quota_tracker import QuotaTracker
from engines.system.llm_router.router import ProviderRouter

@pytest.fixture(autouse=True)
def isolate_quota(tmp_path, monkeypatch):
    original_init = QuotaTracker.__init__
    def patched_init(self, providers, persist_path=None):
        original_init(self, providers, persist_path=str(tmp_path / "test_llm_quota.json"))
    monkeypatch.setattr(QuotaTracker, "__init__", patched_init)


@pytest.fixture
def mock_yaml(tmp_path):
    yaml_db = tmp_path / "test_providers.yaml"
    content = """providers:
  - id: local/qwen3:8b
    model: qwen3:8b
    type: ollama
    litellm_model_string: ollama/qwen3:8b
    cost_per_1k_tokens: 0.0
    limits:
      rpd: null
      
  - id: groq/llama-4-scout
    model: llama-4-scout
    type: openai_compatible
    litellm_model_string: groq/llama-4-scout
    cost_per_1k_tokens: 0.05
    limits:
      rpd: 10
      
role_assignments:
  general:
    primary: groq/llama-4-scout
    fallback_chain: [local/qwen3:8b]
    
settings:
  claude_budget_total_usd: 20.0
"""
    yaml_db.write_text(content)
    return str(yaml_db)

@patch('litellm.completion')
def test_successful_invocation(mock_completion, mock_yaml):
    mock_response = MagicMock()
    mock_response.choices = [MagicMock()]
    mock_response.choices[0].message.content = "Success!"
    mock_response.usage.prompt_tokens = 10
    mock_response.usage.completion_tokens = 20
    mock_completion.return_value = mock_response

    adapter = LLMAdapter(config_path=mock_yaml)
    
    # 1. Quota should be untouched pre-call
    start_rpd = adapter.quota._usage.get("groq/llama-4-scout", 0)
    assert start_rpd == 0
    
    response = adapter.invoke([{"role": "user", "content": "hi"}], "general")
    
    assert response.content == "Success!"
    assert response.provider_id == "groq"
    assert response.prompt_tokens == 10
    assert response.completion_tokens == 20
    
    # Assert quota incremented on success
    end_rpd = adapter.quota._usage.get("groq/llama-4-scout", 0)
    assert end_rpd == 1

def _answer(text):
    reply = MagicMock()
    reply.choices = [MagicMock()]
    reply.choices[0].message.content = text
    return reply


def _busy():
    return litellm.RateLimitError(message="Slow down", llm_provider="", model="")


@patch("engines.system.llm_adapter.time.sleep")
@patch('litellm.completion')
def test_busy_provider_is_tried_again_after_a_wait(mock_completion, sleep, mock_yaml):
    mock_completion.side_effect = [_busy(), _answer("Second try")]
    response = LLMAdapter(config_path=mock_yaml).invoke([{"role": "user", "content": "hello"}], "general")
    assert response.provider_id == "groq" and response.content == "Second try"
    sleep.assert_called_once()


@patch("engines.system.llm_adapter.time.sleep")
@patch('litellm.completion')
def test_provider_that_stays_busy_hands_over_to_the_next(mock_completion, sleep, mock_yaml):
    mock_completion.side_effect = [_busy(), _busy(), _answer("From the backup")]
    adapter = LLMAdapter(config_path=mock_yaml)
    response = adapter.invoke([{"role": "user", "content": "hello"}], "general")
    assert response.provider_id == "local" and response.was_primary is False and response.content == "From the backup"
    assert adapter.quota.is_exhausted("groq/llama-4-scout")


@patch("engines.system.llm_adapter.time.sleep", new=MagicMock())
@patch('litellm.completion')
def test_all_providers_exhausted(mock_completion, mock_yaml):
    """
    Test that all providers exhausted -> AllProvidersExhaustedError is natively raised
    and we avoid recursion stack panics.
    """
    # Cause every provider in the chain to constantly throw 429
    mock_completion.side_effect = litellm.RateLimitError(message="Always blocked", llm_provider="", model="")
    
    adapter = LLMAdapter(config_path=mock_yaml)
    with pytest.raises(AllProvidersExhaustedError):
        adapter.invoke([{"role": "user", "content": "break everything"}], "general")
