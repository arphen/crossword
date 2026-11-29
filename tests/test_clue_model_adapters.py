"""Tests for the clue-model adapters (G1).

Offline: ``requests.post`` is replaced everywhere. The properties that matter
are that the local request is unchanged, the cloud extension is off and
fail-closed by default, a dead provider degrades like any other failure, and
nothing answer-bearing or secret reaches the call trace.
"""

import json

import pytest
import requests

from crossword import clue_model as cm

ANSWER_MARKER = "XYLOPHONE"
SECRET = "sk-test-secret-value"
CLOUD_ENV = {
    "CROSSWORD_CLOUD_CLUE_ENABLED": "1",
    "CROSSWORD_CLOUD_CLUE_URL": "https://gateway.example.test/v1",
    "CROSSWORD_CLOUD_CLUE_API_KEY": SECRET,
}


class FakeResponse:
    def __init__(self, body, status=200):
        self._body = body
        self.status = status
        self.content = json.dumps(body).encode("utf-8")

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} error")

    def json(self):
        return self._body


def clue_messages(answer=ANSWER_MARKER):
    return [
        {"role": "system", "content": "Write one clue per entry."},
        {
            "role": "user",
            "content": json.dumps({"entries": [{"id": "1A", "answer": answer}]}),
        },
    ]


def call(**overrides):
    values = {
        "model": "llama3.2:3b",
        "messages": clue_messages(),
        "schema": {"type": "object"},
        "timeout": 5,
        "tokens": 10,
        "temperature": 0.5,
    }
    values.update(overrides)
    return cm.ChatCall(**values)


@pytest.fixture(autouse=True)
def _clean_state():
    cm.clear_trace()
    cm.clear_fixtures()
    yield
    cm.clear_trace()
    cm.clear_fixtures()


def test_plain_tags_resolve_to_the_local_runtime():
    assert isinstance(cm.resolve_adapter("llama3.2:3b"), cm.OllamaAdapter)
    assert isinstance(cm.resolve_adapter(None), cm.OllamaAdapter)
    assert isinstance(cm.resolve_adapter("gemma3:12b", {}), cm.OllamaAdapter)


def test_ollama_request_is_exactly_what_chat_always_sent(monkeypatch):
    seen = []

    def fake_post(url, timeout, json):
        seen.append((url, timeout, json))
        return FakeResponse({"message": {"content": "{}"}})

    monkeypatch.setattr(cm.requests, "post", fake_post)
    cm.OllamaAdapter().chat(call(seed=7, top_p=0.9, num_ctx=8192))
    url, timeout, body = seen[0]
    assert url == "http://127.0.0.1:11434/api/chat"
    assert timeout == (2, 5)
    assert body == {
        "model": "llama3.2:3b",
        "stream": False,
        "think": False,
        "format": {"type": "object"},
        "options": {
            "temperature": 0.5,
            "num_predict": 10,
            "top_p": 0.9,
            "num_ctx": 8192,
            "seed": 7,
        },
        "messages": clue_messages(),
    }
    cm.OllamaAdapter().chat(call())
    assert seen[1][2]["options"] == {"temperature": 0.5, "num_predict": 10}


def test_default_path_never_contacts_anything_but_loopback_ollama(monkeypatch):
    urls = []

    def fake_post(url, **_kwargs):
        urls.append(url)
        return FakeResponse({"message": {"content": "{}"}})

    monkeypatch.setattr(cm.requests, "post", fake_post)
    # Cloud variables set in the environment must not change what a plain tag does.
    for key, value in CLOUD_ENV.items():
        monkeypatch.setenv(key, value)
    adapter = cm.resolve_adapter("llama3.2:3b")
    cm.run_chat(adapter, call())
    assert urls == ["http://127.0.0.1:11434/api/chat"]


def test_cloud_is_off_unless_enabled_and_configured():
    with pytest.raises(cm.CloudDisabled):
        cm.resolve_adapter("cloud:muse", {})
    with pytest.raises(cm.CloudDisabled):
        cm.resolve_adapter("cloud:muse", {"CROSSWORD_CLOUD_CLUE_ENABLED": "0"})
    with pytest.raises(cm.CloudDisabled):
        cm.resolve_adapter("cloud:muse", {"CROSSWORD_CLOUD_CLUE_ENABLED": "1"})
    with pytest.raises(cm.CloudDisabled):
        cm.resolve_adapter("cloud:   ", CLOUD_ENV)
    assert isinstance(cm.resolve_adapter("cloud:muse", CLOUD_ENV), cm.OpenAICompatAdapter)


def test_configuration_errors_are_value_errors_so_callers_degrade():
    assert issubclass(cm.AdapterError, ValueError)
    assert issubclass(cm.CloudDisabled, cm.AdapterError)
    assert issubclass(cm.CloudPrivacyRefusal, cm.AdapterError)


@pytest.mark.parametrize(
    "url",
    [
        "http://gateway.example.test/v1",
        "https://user:pass@gateway.example.test/v1",
        "https://gateway.example.test/v1?token=abc",
        "ftp://gateway.example.test/v1",
        "not a url",
    ],
)
def test_cloud_endpoint_validation(url):
    env = {**CLOUD_ENV, "CROSSWORD_CLOUD_CLUE_URL": url}
    with pytest.raises(cm.AdapterError):
        cm.resolve_adapter("cloud:muse", env)


def test_cloud_call_requires_a_clue_purpose(monkeypatch):
    monkeypatch.setattr(cm.requests, "post", lambda *a, **k: pytest.fail("posted"))
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    for purpose in (None, "theme", "profile-narrative", "reflection"):
        with pytest.raises(cm.CloudPrivacyRefusal):
            adapter.chat(call(model="cloud:muse", purpose=purpose))


def test_cloud_payload_must_be_clue_shaped(monkeypatch):
    monkeypatch.setattr(cm.requests, "post", lambda *a, **k: pytest.fail("posted"))
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    leaky = [
        {"role": "user", "content": json.dumps({"entries": [], "profile": {"x": 1}})},
    ]
    prose = [{"role": "user", "content": "Tell me about the solver's week"}]
    listy = [{"role": "user", "content": json.dumps(["entries"])}]
    for messages in (leaky, prose, listy):
        with pytest.raises(cm.CloudPrivacyRefusal):
            adapter.chat(call(model="cloud:muse", purpose="clue-draft", messages=messages))


def test_cloud_call_posts_openai_shape_and_normalizes(monkeypatch):
    seen = []

    def fake_post(url, timeout, json, headers):
        seen.append((url, timeout, json, headers))
        return FakeResponse(
            {"choices": [{"message": {"content": '{"clues": []}'}}]}
        )

    monkeypatch.setattr(cm.requests, "post", fake_post)
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    response = adapter.chat(
        call(model="cloud:muse", purpose="clue-draft", seed=3, top_p=0.8)
    )
    url, timeout, body, headers = seen[0]
    assert url == "https://gateway.example.test/v1/chat/completions"
    assert timeout == (2, 5)
    assert body["model"] == "muse"
    assert body["max_tokens"] == 10
    assert body["seed"] == 3 and body["top_p"] == 0.8
    assert body["response_format"] == {"type": "json_object"}
    assert headers["Authorization"] == f"Bearer {SECRET}"
    assert response.json() == {"message": {"content": '{"clues": []}'}}
    assert response.content == b'{"clues": []}'


@pytest.mark.parametrize(
    "body",
    [{}, {"choices": []}, {"choices": [{"message": {}}]}, {"choices": [{"message": {"content": 5}}]}],
)
def test_malformed_cloud_responses_are_value_errors(monkeypatch, body):
    monkeypatch.setattr(cm.requests, "post", lambda *a, **k: FakeResponse(body))
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    with pytest.raises(ValueError):
        adapter.chat(call(model="cloud:muse", purpose="clue-draft"))


def test_oversized_cloud_response_is_refused(monkeypatch):
    big = {"choices": [{"message": {"content": "x" * (cm.MAX_RESPONSE_BYTES + 1)}}]}
    monkeypatch.setattr(cm.requests, "post", lambda *a, **k: FakeResponse(big))
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    with pytest.raises(ValueError):
        adapter.chat(call(model="cloud:muse", purpose="clue-draft"))


def test_a_dead_provider_raises_the_errors_callers_already_handle(monkeypatch):
    def down(*_args, **_kwargs):
        raise requests.ConnectionError("network unavailable")

    monkeypatch.setattr(cm.requests, "post", down)
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    with pytest.raises(requests.RequestException):
        cm.run_chat(adapter, call(model="cloud:muse", purpose="clue-draft"))
    monkeypatch.setattr(
        cm.requests, "post", lambda *a, **k: FakeResponse({"error": "gone"}, status=410)
    )
    with pytest.raises(requests.RequestException):
        cm.run_chat(adapter, call(model="cloud:muse", purpose="clue-draft"))
    assert [item["outcome"] for item in cm.recent_calls()] == ["ConnectionError", "HTTPError"]


def test_local_openai_server_must_be_loopback(monkeypatch):
    adapter = cm.resolve_adapter("local:mlx-clue", {})
    assert adapter.kind == "local"
    assert adapter.receipt()["endpointHost"] == "127.0.0.1:8080"
    for bad_url in (
        "https://example.test/v1",
        "http://0.0.0.0:8080/v1",
        "http://192.168.1.10:8080/v1",
        "http://user:pass@127.0.0.1:8080/v1",
        "http://127.0.0.1:8080/v1?token=abc",
        "ftp://127.0.0.1:8080/v1",
        "http://[::1/v1",
    ):
        with pytest.raises(cm.AdapterError):
            cm.resolve_adapter("local:x", {"CROSSWORD_LOCAL_OPENAI_URL": bad_url})
    with pytest.raises(cm.AdapterError):
        cm.OpenAICompatAdapter("https://example.test/v1", "x", kind="local")
    for good_url, expected_host in (
        ("http://127.0.0.1:8080/v1", "127.0.0.1:8080"),
        ("http://localhost:8080/v1", "localhost:8080"),
        ("http://[::1]:8080/v1", "[::1]:8080"),
    ):
        local = cm.resolve_adapter(
            "local:mlx-clue", {"CROSSWORD_LOCAL_OPENAI_URL": good_url}
        )
        assert local.receipt()["endpointHost"] == expected_host
    # A local server is not subject to the cloud payload guard.
    monkeypatch.setattr(
        cm.requests,
        "post",
        lambda *a, **k: FakeResponse({"choices": [{"message": {"content": "{}"}}]}),
    )
    prose = [{"role": "user", "content": "plain text"}]
    assert adapter.chat(call(model="local:mlx-clue", messages=prose)).json()


@pytest.mark.parametrize("status_code", [400, 422])
def test_local_openai_retries_without_response_format_on_schema_rejection(
    monkeypatch, status_code
):
    bodies = []

    def fake_post(url, timeout, json, headers):
        bodies.append(json)
        if len(bodies) == 1:
            resp = FakeResponse({"error": "json_schema unsupported"}, status=status_code)
            resp.status_code = status_code
            return resp
        return FakeResponse({"choices": [{"message": {"content": '{"clues": []}'}}]})

    monkeypatch.setattr(cm.requests, "post", fake_post)
    adapter = cm.resolve_adapter("local:mlx-clue", {})
    response = adapter.chat(call(model="local:mlx-clue", schema={"type": "object"}))
    assert len(bodies) == 2
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert "response_format" not in bodies[1]
    assert response.json() == {"message": {"content": '{"clues": []}'}}


def test_local_openai_raises_if_retry_also_fails_and_cloud_does_not_retry(monkeypatch):
    calls = []

    def fake_post(url, timeout, json, headers):
        calls.append(json)
        return FakeResponse({"error": "bad request"}, status=422)

    monkeypatch.setattr(cm.requests, "post", fake_post)
    local = cm.resolve_adapter("local:mlx-clue", {})
    with pytest.raises(requests.HTTPError):
        local.chat(call(model="local:mlx-clue"))
    assert len(calls) == 2

    calls.clear()
    cloud = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    with pytest.raises(requests.HTTPError):
        cloud.chat(call(model="cloud:muse", purpose="clue-draft"))
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("raw_content", "expected"),
    [
        (
            '<think>Let me analyze the answer.</think>\n{"clues": ["One"]}',
            '{"clues": ["One"]}',
        ),
        (
            '<THINK>\nstep 1\nstep 2\n</THINK>\n\n  {"clues": ["Two"]}  ',
            '{"clues": ["Two"]}',
        ),
        (
            'prefilled reasoning without opening tag\n</think>\n{"clues": ["Three"]}',
            '{"clues": ["Three"]}',
        ),
        (
            '{"clues": ["Four"]}\n<think>truncated tail',
            '{"clues": ["Four"]}',
        ),
    ],
)
def test_local_openai_strips_think_blocks_before_normalizing(
    monkeypatch, raw_content, expected
):
    monkeypatch.setattr(
        cm.requests,
        "post",
        lambda *a, **k: FakeResponse({"choices": [{"message": {"content": raw_content}}]}),
    )
    adapter = cm.resolve_adapter("local:qwen3.5-9b", {})
    response = adapter.chat(call(model="local:qwen3.5-9b"))
    assert response.json() == {"message": {"content": expected}}
    assert response.content == expected.encode("utf-8")


def test_fixture_adapter_runs_without_a_network(monkeypatch):
    monkeypatch.setattr(cm.requests, "post", lambda *a, **k: pytest.fail("network used"))
    cm.register_fixture("echo", lambda c: json.dumps({"clues": [], "model": c.model}))
    adapter = cm.resolve_adapter("fixture:echo")
    response = cm.run_chat(adapter, call(model="fixture:echo"))
    assert json.loads(response.json()["message"]["content"])["model"] == "fixture:echo"
    with pytest.raises(cm.AdapterError):
        cm.resolve_adapter("fixture:missing")


def test_trace_records_sampling_but_never_content_or_secrets(monkeypatch):
    monkeypatch.setattr(
        cm.requests,
        "post",
        lambda *a, **k: FakeResponse({"choices": [{"message": {"content": "{}"}}]}),
    )
    adapter = cm.resolve_adapter("cloud:muse", CLOUD_ENV)
    cm.run_chat(adapter, call(model="cloud:muse", purpose="clue-draft", seed=11))
    (record,) = cm.recent_calls()
    assert record["seed"] == 11
    assert record["purpose"] == "clue-draft"
    assert record["keyPresent"] is True
    assert record["endpointHost"] == "gateway.example.test"
    dumped = json.dumps(record)
    assert SECRET not in dumped
    assert ANSWER_MARKER not in dumped
    assert "gateway.example.test/v1" not in dumped


def test_trace_is_bounded():
    cm.register_fixture("quiet", lambda _c: "{}")
    adapter = cm.resolve_adapter("fixture:quiet")
    for _ in range(cm.TRACE_LIMIT + 20):
        cm.run_chat(adapter, call(model="fixture:quiet"))
    assert len(cm.recent_calls()) == cm.TRACE_LIMIT
    assert len(cm.recent_calls(3)) == 3
