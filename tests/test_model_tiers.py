"""Tests for the model tier registry (Q06).

Large tags exceed a 16 GB host; local-small tags are the lane this host can
run. Selection prefers large where installed and falls through to
local-small; sampling parameters are explicit per tier; failures name the
installable tags instead of demanding a 26 B model. Offline, no model.
"""

import json

import pytest

from crossword import private_puzzle_generation as generation
from crossword.runtime_readiness import preferred_model_tags


def test_tier_mapping():
    assert generation._model_tier("gemma4:26b") == "large"
    assert generation._model_tier("QWEN3.8:27B") == "large"
    for tag in (
        "gemma4:12b",
        "qwen3.5:9b",
        "qwen3:8b",
        "gemma4:e4b",
        "gemma3:12b",
        "llama3.1:8b",
        "qwen3:14b",
    ):
        assert generation._model_tier(tag) == "local-mid"
    for tag in ("qwen3.5:4b", "llama3.2:3b", "gemma3:4b"):
        assert generation._model_tier(tag) == "local-small"
    assert generation._model_tier("local-model") == "unlisted"
    assert generation._model_tier(None) == "unlisted"


def test_memory_ceilings_mark_large_inadmissible_here():
    ceilings = generation._MODEL_MEMORY_CEILINGS
    assert ceilings["llama3.2:3b"] < 4_000_000_000
    assert ceilings["gemma3:4b"] <= 4_500_000_000
    assert ceilings["qwen3.5:4b"] == 4_500_000_000
    assert ceilings["gemma4:e4b"] == 6_500_000_000
    assert ceilings["qwen3.5:9b"] == 7_500_000_000
    assert ceilings["gemma4:12b"] == 9_500_000_000
    for tag in ("gemma4:26b", "qwen3.8:27b", "gemma4:31b", "gemma3:27b"):
        assert ceilings[tag] > 10_000_000_000


def test_selection_prefers_large_then_mid_then_small(monkeypatch):
    monkeypatch.delenv("CROSSWORD_PUZZLE_MODEL", raising=False)
    monkeypatch.delenv("CROSSWORD_PROFILE_MODEL", raising=False)
    monkeypatch.setattr(
        generation,
        "_ollama_installed_models",
        lambda: {"gemma4:26b", "gemma4:12b", "llama3.2:3b"},
    )
    assert generation._installed_model() == "gemma4:26b"
    monkeypatch.setattr(
        generation,
        "_ollama_installed_models",
        lambda: {"gemma4:12b", "qwen3.5:9b", "qwen3.5:4b", "llama3.2:3b"},
    )
    assert generation._installed_model() == "gemma4:12b"
    monkeypatch.setattr(
        generation, "_ollama_installed_models", lambda: {"qwen3.5:4b", "llama3.2:3b"}
    )
    assert generation._installed_model() == "qwen3.5:4b"
    monkeypatch.setattr(
        generation, "_ollama_installed_models", lambda: {"llama3.2:3b", "gemma3:4b"}
    )
    assert generation._installed_model() == "llama3.2:3b"


def test_empty_registry_names_installable_tags(monkeypatch):
    monkeypatch.setattr(generation, "_ollama_installed_models", lambda: set())
    with pytest.raises(RuntimeError) as error:
        generation._installed_model()
    message = str(error.value)
    assert "ollama pull" in message
    assert "llama3.2:3b" in message
    assert "gemma4:12b" in message
    assert "Install Gemma 4 26B" not in message


def test_small_tags_have_explicit_policies():
    default_keys = set(generation._model_generation_policy("unlisted-tag").keys())
    for tag in ("qwen3.5:4b", "llama3.2:3b", "gemma3:4b"):
        assert set(generation._model_generation_policy(tag).keys()) == default_keys


def _fake_chat_response(payload):
    class FakeResponse:
        content = json.dumps(payload).encode("utf-8")

        def raise_for_status(self):
            return None

        def json(self):
            return {"message": {"content": json.dumps(payload)}}

    return FakeResponse()


def test_chat_sends_tier_num_ctx_only_for_small_tags(monkeypatch):
    calls = []

    def fake_post(url, timeout, json):
        calls.append(json)
        return _fake_chat_response({"ok": True})

    monkeypatch.setattr(generation.requests, "post", fake_post)
    schema = {"type": "object"}
    generation._chat("gemma4:26b", [], schema, timeout=5, tokens=10, temperature=0.5)
    generation._chat("llama3.2:3b", [], schema, timeout=5, tokens=10, temperature=0.5)
    large_options, small_options = (call["options"] for call in calls)
    assert large_options == {"temperature": 0.5, "num_predict": 10}
    assert small_options["num_ctx"] == 8192
    assert small_options["temperature"] == 0.5
    assert "seed" not in small_options


def test_chat_honors_explicit_seed_override(monkeypatch):
    calls = []

    def fake_post(url, timeout, json):
        calls.append(json)
        return _fake_chat_response({"ok": True})

    monkeypatch.setattr(generation.requests, "post", fake_post)
    generation._chat(
        "llama3.2:3b", [], {"type": "object"}, timeout=5, tokens=10, temperature=0.5, seed=42
    )
    assert calls[0]["options"]["seed"] == 42


def test_policy_receipt_carries_tier_and_sampling():
    receipt = generation._model_runtime_policy_receipt("llama3.2:3b")
    assert receipt["tier"] == "local-small"
    assert receipt["memoryCeilingBytes"] == 3_000_000_000
    assert receipt["sampling"]["numCtx"] == 8192
    large = generation._model_runtime_policy_receipt("gemma4:26b")
    assert large["tier"] == "large"
    assert "num_ctx" not in str(large) or large["sampling"]["numCtx"] is None


def test_readiness_lists_mid_ahead_of_small_after_large():
    tags = preferred_model_tags({})
    assert tags[:4] == ["gemma4:26b", "qwen3.8:27b", "gemma4:31b", "gemma3:27b"]
    assert tags[4:11] == [
        "gemma4:12b",
        "qwen3.5:9b",
        "qwen3:8b",
        "gemma4:e4b",
        "gemma3:12b",
        "llama3.1:8b",
        "qwen3:14b",
    ]
    assert tags[11:] == ["qwen3.5:4b", "llama3.2:3b", "gemma3:4b"]


def test_readiness_tags_match_the_generation_registry():
    # The two lists are separate constants; this is the drift guard.
    assert preferred_model_tags({}) == list(generation._EXPLICIT_MODEL_TAGS)


def test_mid_tier_is_preferred_over_small_and_overrides_win(monkeypatch):
    for tag in (
        "gemma4:12b",
        "qwen3.5:9b",
        "qwen3:8b",
        "gemma4:e4b",
        "gemma3:12b",
        "llama3.1:8b",
        "qwen3:14b",
    ):
        assert generation._model_tier(tag) == "local-mid"
        assert tag in generation._EXPLICIT_MODEL_TAGS
        assert generation._tier_sampling(tag)["numCtx"] == 8192
        assert generation._MODEL_MEMORY_CEILINGS[tag] > 5_000_000_000
    assert generation._tier_sampling("qwen3.5:4b")["numCtx"] == 8192
    # With a mid and a small tag installed, automatic choice prefers mid.
    monkeypatch.setattr(
        generation, "_ollama_installed_models", lambda: {"gemma3:12b", "llama3.2:3b"}
    )
    monkeypatch.delenv("CROSSWORD_PUZZLE_MODEL", raising=False)
    monkeypatch.delenv("CROSSWORD_PROFILE_MODEL", raising=False)
    assert generation._installed_model() == "gemma3:12b"
    # Environment overrides keep highest priority.
    monkeypatch.setenv("CROSSWORD_PROFILE_MODEL", "llama3.2:3b")
    assert generation._installed_model() == "llama3.2:3b"
    monkeypatch.setenv("CROSSWORD_PUZZLE_MODEL", "gemma3:12b")
    assert generation._installed_model() == "gemma3:12b"
    assert generation._resolve_model_override("gemma3:12b") == "gemma3:12b"
    monkeypatch.setattr(
        generation, "_ollama_installed_models", lambda: {"gemma4:12b", "llama3.2:3b"}
    )
    assert generation._resolve_model_override("gemma4:12b") == "gemma4:12b"


def test_adapter_prefixed_tags_are_not_registry_tags():
    assert generation._model_tier("cloud:muse") == "cloud-extension"
    assert generation._model_tier("local:mlx-clue") == "local-openai"
    assert generation._model_tier("fixture:echo") == "fixture"
    for tag in ("cloud:muse", "local:mlx-clue", "fixture:echo"):
        assert tag not in generation._EXPLICIT_MODEL_TAGS
        with pytest.raises(ValueError):
            generation._resolve_model_override(tag)


def test_chat_routes_through_a_fixture_adapter_and_records_sampling(monkeypatch):
    from crossword import clue_model

    clue_model.clear_trace()
    clue_model.register_fixture("echo", lambda _call: json.dumps({"ok": True}))
    monkeypatch.setattr(
        generation.requests, "post", lambda *a, **k: pytest.fail("network used")
    )
    value = generation._chat(
        "fixture:echo", [], {"type": "object"}, timeout=5, tokens=10, temperature=0.4, seed=9,
        purpose="clue-draft",
    )
    assert value == {"ok": True}
    (record,) = clue_model.recent_calls()
    assert record["seed"] == 9 and record["purpose"] == "clue-draft"
    clue_model.clear_fixtures()
    clue_model.clear_trace()


def test_cloud_tag_is_refused_when_the_extension_is_off(monkeypatch):
    monkeypatch.delenv("CROSSWORD_CLOUD_CLUE_ENABLED", raising=False)
    monkeypatch.setattr(
        generation.requests, "post", lambda *a, **k: pytest.fail("network used")
    )
    with pytest.raises(ValueError):
        generation._chat(
            "cloud:muse", [], {"type": "object"}, timeout=5, tokens=10, temperature=0.4,
            purpose="clue-draft",
        )


def test_default_chat_with_cloud_unconfigured_only_reaches_loopback(monkeypatch):
    urls = []

    def fake_post(url, timeout, json):
        urls.append(url)
        return _fake_chat_response({"ok": True})

    monkeypatch.setattr(generation.requests, "post", fake_post)
    for key in ("CROSSWORD_CLOUD_CLUE_ENABLED", "CROSSWORD_CLOUD_CLUE_URL"):
        monkeypatch.delenv(key, raising=False)
    generation._chat("llama3.2:3b", [], {"type": "object"}, timeout=5, tokens=10, temperature=0.5)
    assert urls == ["http://127.0.0.1:11434/api/chat"]
