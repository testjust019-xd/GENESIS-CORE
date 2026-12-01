import pytest

from genesis_core.agent_protocol import _decode_action, _partial_final_message


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            '{"action":"final","message":"Hello"}',
            {"action": "final", "message": "Hello"},
        ),
        (
            '{"action":"create_file","path":"note.txt","content":"hello"}',
            {
                "action": "tool",
                "tool": "write_text_file",
                "arguments": {"path": "note.txt", "content": "hello"},
            },
        ),
        (
            r'{"action":"tool_call","name":"read_file","arguments":"{\"path\":\"note.txt\"}"}',
            {
                "action": "tool",
                "tool": "read_text_file",
                "arguments": {"path": "note.txt"},
            },
        ),
        (
            '{"response":"Plain model response"}',
            {"action": "final", "message": "Plain model response"},
        ),
    ],
)
def test_decode_action_normalizes_supported_model_formats(raw, expected):
    assert _decode_action(raw) == expected


def test_decode_action_accepts_json_fenced_in_markdown():
    raw = ' ```json\n{"action":"final","message":"Done"}\n``` '
    assert _decode_action(raw) == {"action": "final", "message": "Done"}


@pytest.mark.parametrize("raw", ["", "not json", "[]", "null"])
def test_decode_action_returns_none_for_non_action_payloads(raw):
    assert _decode_action(raw) is None


def test_partial_final_message_decodes_streamed_json_prefix():
    raw = '{"action":"final","message":"Bonjour \\"GENESIS\\"'
    assert _partial_final_message(raw) == 'Bonjour "GENESIS"'


def test_partial_final_message_ignores_non_final_actions():
    assert _partial_final_message('{"action":"tool","message":"ignored"}') == ""
