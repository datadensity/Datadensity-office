"""The Claude adapters against a fake HTTP transport: what we send, how
replies and failures are read. No network, nothing billed."""

import asyncio
import json

import anthropic
import httpx2 as httpx
import pytest

from app.copilot.understanding import CopilotUnavailable, Intent, Turn
from app.documents.extraction import ReadError
from app.integrations.claude_copilot import ClaudeCopilot
from app.integrations.claude_reader import ClaudeDocumentReader


def message(text: str, stop_reason: str = "end_turn") -> dict:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    }


class FakeApi:
    def __init__(self, status: int = 200, body: dict | None = None) -> None:
        self.status = status
        self.body = body or message("{}")
        self.requests: list[httpx.Request] = []

    def client(self) -> anthropic.AsyncAnthropic:
        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.status != 200:
                error = {"type": "error", "error": {"type": "api_error", "message": "nope"}}
                return httpx.Response(self.status, json=error)
            return httpx.Response(200, json=self.body)

        return anthropic.AsyncAnthropic(
            api_key="test-key",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
        )

    @property
    def sent(self) -> dict:
        return json.loads(self.requests[-1].content)


def run(coro):
    return asyncio.run(coro)


def copilot(api: FakeApi) -> ClaudeCopilot:
    return ClaudeCopilot(api.client(), model="claude-opus-5-5", effort="medium")


def test_understand_sends_schema_fallback_and_context():
    reading = {"intent": "create_invoice", "customer_name": "ABC", "amount": "25000"}
    api = FakeApi(body=message(json.dumps(reading)))
    history = [Turn(role="user", text="earlier"), Turn(role="assistant", text="ok")]
    u = run(copilot(api).understand("Invoice ABC", history, context="Today is X."))
    assert u.intent == Intent.CREATE_INVOICE and u.amount == "25000"

    sent = api.sent
    assert sent["model"] == "claude-opus-5-5" and sent["fallbacks"] == "default"
    assert sent["thinking"] == {"type": "adaptive"}
    assert sent["output_config"]["effort"] == "medium"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert "server-side-fallback" in api.requests[-1].headers["anthropic-beta"]
    text = sent["messages"][0]["content"]
    assert "Today is X." in text and "user: earlier" in text and "Invoice ABC" in text


def test_answer_is_plain_text_from_findings():
    api = FakeApi(body=message("You owe INR 500."))
    reply = run(copilot(api).answer("owe?", "Owed (INR): 500", context="c"))
    assert reply == "You owe INR 500."
    assert "<findings>" in api.sent["messages"][0]["content"]
    assert api.sent["output_config"] == {"effort": "low"}


@pytest.mark.parametrize(
    ("api", "match"),
    [
        (FakeApi(body=message("", "refusal")), "declined"),
        (FakeApi(body=message("{", "end_turn")), "unexpected"),
        (FakeApi(body=message("{}", "max_tokens")), "too long"),
        (FakeApi(status=401), "credentials"),
        (FakeApi(status=529), "failed"),
    ],
)
def test_copilot_failures_become_unavailable(api, match):
    with pytest.raises(CopilotUnavailable, match=match):
        run(copilot(api).understand("x", [], context="c"))


def test_reader_maps_errors_with_retry_hints():
    reader = ClaudeDocumentReader(FakeApi(status=529).client(), model="m", effort="high")
    with pytest.raises(ReadError) as busy:
        run(reader.read(b"%PDF", "application/pdf", organization_name="o", base_currency="INR"))
    assert busy.value.retryable

    reader = ClaudeDocumentReader(FakeApi(status=401).client(), model="m", effort="high")
    with pytest.raises(ReadError) as denied:
        run(reader.read(b"%PDF", "application/pdf", organization_name="o", base_currency="INR"))
    assert not denied.value.retryable
