from unittest.mock import Mock

import pytest

from agent_commons.compat import Compat, RequestLimit


def test_strip_fields_individually_preserving_nested_content_and_caller_request():
    sdk = Mock()
    body = {
        "model": "example",
        "cache_control": {},
        "thinking": {"type": "adaptive"},
        "tool_choice": {"type": "auto", "disable_parallel_tool_use": True},
        "messages": [{"cache_control": "retain"}],
        "extra_body": {"thinking": {}, "other": 1},
    }

    stream = Compat(
        sdk, ["strip-thinking", "strip-cache", "strip-parallel"]
    ).messages.stream(**body)

    assert stream is sdk.messages.stream.return_value
    assert sdk.messages.stream.call_args.kwargs == {
        "model": "example",
        "tool_choice": {"type": "auto"},
        "messages": body["messages"],
        "extra_body": {"other": 1},
    }
    assert (
        body["tool_choice"]["disable_parallel_tool_use"]
        and "thinking" in body["extra_body"]
    )
    Compat(sdk, ["strip-cache"]).messages.stream(**body)
    assert sdk.messages.stream.call_args.kwargs == {
        k: v for k, v in body.items() if k != "cache_control"
    }


def test_budget_counts_stream_attempts_even_if_the_endpoint_refuses():
    sdk = Mock()
    sdk.messages.stream.side_effect = ValueError("refused")
    adapter = Compat(sdk, max_requests=1)

    with pytest.raises(ValueError, match="refused"):
        adapter.messages.stream()
    with pytest.raises(RequestLimit):
        adapter.messages.stream()

    assert sdk.messages.stream.call_count == adapter.requests == 1
    assert adapter.stopped.is_set()


@pytest.mark.asyncio
async def test_public_sdk_sends_stripped_request_to_configured_endpoint(monkeypatch):
    import json

    import httpx
    from anthropic import AsyncAnthropic

    seen = []
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://synthetic-endpoint")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic-test-value")

    def endpoint(req):
        seen.append(json.loads(req.content))
        assert req.url.host == "synthetic-endpoint" and req.url.path == "/v1/messages"
        events = [
            {
                "type": "message_start",
                "message": {
                    "id": "test",
                    "type": "message",
                    "role": "assistant",
                    "model": "synthetic",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 1, "output_tokens": 0},
                },
            },
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 0},
            },
            {"type": "message_stop"},
        ]
        stream = "".join(
            f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events
        )
        return httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, text=stream
        )

    async with AsyncAnthropic(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(endpoint))
    ) as sdk:
        compat = Compat(sdk, ["strip-thinking", "strip-cache", "strip-parallel"])
        async with compat.messages.stream(
            model="synthetic",
            max_tokens=10,
            messages=[{"role": "user", "content": "hi"}],
            thinking={"type": "adaptive"},
            cache_control={"type": "ephemeral"},
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
        ) as stream:
            message = await stream.get_final_message()

    assert message.stop_reason == "end_turn"
    assert (
        len(seen) == 1 and "thinking" not in seen[0] and "cache_control" not in seen[0]
    )
    assert seen[0]["tool_choice"] == {"type": "auto"}
