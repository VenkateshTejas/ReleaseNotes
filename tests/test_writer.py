"""The API tests run the real Anthropic SDK against a fake server. The Claude Code tests run a fake
`claude` program, so nothing here needs an account."""

import json
import sys

import anthropic
import httpx2 as httpx
import pytest

from relnotes.demo import SavedWriter
from relnotes.writer import MODEL, ApiWriter, ClaudeCodeWriter, WriterError


def sse(text, stop_reason="end_turn"):
    usage = {"input_tokens": 1, "output_tokens": 1}
    message = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": MODEL, "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": usage,
    }
    events = [{"type": "message_start", "message": message}]
    if text:
        events += [
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}},
            {"type": "content_block_stop", "index": 0},
        ]
    events += [
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None}, "usage": usage},
        {"type": "message_stop"},
    ]
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


@pytest.fixture
def fake_claude():
    def build(*answers):
        sent, queue = [], list(answers)

        def handler(request):
            sent.append(json.loads(request.content))
            return queue.pop(0)

        http = anthropic.DefaultHttpxClient(transport=httpx.MockTransport(handler))
        client = anthropic.Anthropic(api_key="test", http_client=http, max_retries=0)
        return ApiWriter(client), sent

    return build


def test_external_request_never_contains_hidden_tickets(gather, fake_claude):
    release = gather()
    expected = SavedWriter().external(release)
    writer, sent = fake_claude(sse(expected.model_dump_json()))
    assert writer.external(release.without_labels(frozenset({"internal-only"}))) == expected
    body = json.dumps(sent[0])
    assert "SHELF-201" in body
    assert "SHELF-207" not in body and "redis" not in body.lower()
    assert sent[0]["model"] == MODEL
    assert sent[0]["output_config"]["format"]["type"] == "json_schema"
    assert sent[0]["output_config"]["effort"] == "medium"


def test_internal_notes_use_their_own_schema(gather, fake_claude):
    release = gather()
    expected = SavedWriter().internal(release)
    writer, sent = fake_claude(sse(expected.model_dump_json()))
    assert writer.internal(release) == expected
    assert "deployment_notes" in sent[0]["output_config"]["format"]["schema"]["properties"]


def test_output_that_misses_the_schema_is_requested_again(gather, fake_claude):
    release = gather()
    good = SavedWriter().external(release)
    writer, sent = fake_claude(sse("", "schema_enforcement_failed"), sse(good.model_dump_json()))
    assert writer.external(release) == good
    assert len(sent) == 2


@pytest.mark.parametrize("answer", [
    sse("", "refusal"),
    sse('{"summary": "cut', "max_tokens"),
    httpx.Response(401, json={"type": "error", "error": {"type": "authentication_error", "message": "no"}}),
    httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}),
])
def test_failures_become_readable_errors(gather, fake_claude, answer):
    writer, _ = fake_claude(answer)
    with pytest.raises(WriterError):
        writer.external(gather())


@pytest.fixture
def fake_claude_code(tmp_path):
    """Install a stand-in `claude` that records how it was called and prints a set answer."""

    def build(answer):
        record, program = tmp_path / "call.json", tmp_path / "claude"
        program.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "call = {'args': sys.argv[1:], 'stdin': sys.stdin.read(), 'env': list(os.environ)}\n"
            f"open({str(record)!r}, 'w').write(json.dumps(call))\n"
            f"print({answer!r})\n"
        )
        program.chmod(0o755)
        return ClaudeCodeWriter(str(program)), lambda: json.loads(record.read_text())

    return build


def test_claude_code_writes_notes_without_tools_or_api_key(gather, fake_claude_code, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    release = gather()
    expected = SavedWriter().external(release)
    answer = {"is_error": False, "structured_output": expected.model_dump()}
    writer, call = fake_claude_code(json.dumps(answer))
    assert writer.external(release.without_labels(frozenset({"internal-only"}))) == expected
    sent = call()
    assert sent["args"][sent["args"].index("--tools") + 1] == ""
    assert "--safe-mode" in sent["args"]
    assert "ANTHROPIC_API_KEY" not in sent["env"]
    assert "SHELF-201" in sent["stdin"] and "SHELF-207" not in sent["stdin"]


@pytest.mark.parametrize(("answer", "message"), [
    (json.dumps({"is_error": True, "result": "Run `claude auth login`"}), "claude auth login"),
    (json.dumps({"is_error": False, "result": "No."}), "no usable text"),
    (json.dumps({"is_error": False, "structured_output": {"summary": "x"}}), "incomplete"),
    ("not json", "failed"),
])
def test_claude_code_failures_become_readable_errors(gather, fake_claude_code, answer, message):
    writer, _ = fake_claude_code(answer)
    with pytest.raises(WriterError, match=message):
        writer.external(gather())


def test_missing_claude_code_is_explained():
    with pytest.raises(WriterError, match="isn't installed"):
        ClaudeCodeWriter("no-such-program")


def test_missing_api_sign_in_is_explained(gather, monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("ANTHROPIC_CONFIG_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(WriterError, match="ant auth login"):
        ApiWriter().external(gather())


def test_stray_backslashes_are_removed(gather, fake_claude):
    written = SavedWriter().external(gather())
    written.summary = r'It answered \"not valid\" twice.'
    writer, _ = fake_claude(sse(written.model_dump_json()))
    assert writer.external(gather()).summary == 'It answered "not valid" twice.'
