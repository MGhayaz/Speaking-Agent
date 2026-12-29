from types import SimpleNamespace

import pytest
from google.genai import types

from core.errors import LLMError
from models.schemas import (
    LLMCallRecord,
    PendingAction,
    PendingIntent,
    SpeechResult,
    ToolResult,
    UsageSnapshot,
    ToolCallRecord,
)
from workflow import action_confirmation, chat_loop, turn_persistence


def speech(text: str) -> SpeechResult:
    return SpeechResult(success=True, text=text)


def make_response(text: str = "Hi") -> SimpleNamespace:
    content = types.Content(role="model", parts=[types.Part(text=text)])
    return SimpleNamespace(
        function_calls=[], text=text, candidates=[SimpleNamespace(content=content)]
    )


def make_call() -> LLMCallRecord:
    return LLMCallRecord(
        iteration=1, usage=UsageSnapshot(source="estimated"), latency_ms=1
    )


@pytest.fixture
def harness(monkeypatch):
    h = SimpleNamespace(utterances=[], saved=[], spoken=[])
    monkeypatch.setattr(chat_loop.microphone, "calibrate_microphone", lambda: None)
    monkeypatch.setattr(chat_loop.microphone, "record_audio", lambda: object())
    monkeypatch.setattr(
        chat_loop.stt, "speech_to_text", lambda audio: h.utterances.pop(0)
    )
    monkeypatch.setattr(turn_persistence, "save_turn", h.saved.append)
    monkeypatch.setattr(
        chat_loop,
        "_speak_response",
        lambda final_content, spoken_message: h.spoken.append(final_content),
    )
    monkeypatch.setattr(
        chat_loop.chat,
        "generate_content",
        lambda **kwargs: (make_response(), make_call()),
    )
    return h


def test_normal_turn_is_spoken_and_saved(harness):
    harness.utterances[:] = [speech("hello"), speech("exit")]

    chat_loop.run_conversation()

    assert [r.user_message for r in harness.saved] == ["hello"]
    assert harness.saved[0].status == "success"
    assert harness.saved[0].assistant_message == "Hi"
    assert harness.spoken == ["Hi"]


def test_unrecognised_speech_does_not_start_a_turn(harness):
    harness.utterances[:] = [
        SpeechResult(success=False, error="repeat please"),
        speech("hello"),
        speech("exit"),
    ]

    chat_loop.run_conversation()

    assert len(harness.saved) == 1


def test_llm_failure_is_saved_and_apologised(harness, monkeypatch):
    def fail(**kwargs):
        raise LLMError("down")

    monkeypatch.setattr(chat_loop.chat, "generate_content", fail)
    harness.utterances[:] = [speech("hello"), speech("exit")]

    chat_loop.run_conversation()

    assert harness.saved[0].status == "failed"
    assert harness.spoken == [chat_loop.FAILED_REPLY]


# ---------- confirmation gate ----------

PENDING = PendingAction(tool_name="delete_path", arguments={"path": "/ghost"})


@pytest.fixture
def gated(harness, monkeypatch):
    """First tool loop asks for confirmation, later ones finish normally."""
    state = SimpleNamespace(calls=0)

    def fake_loop(**kwargs):
        state.calls += 1
        gate = state.calls == 1
        return SimpleNamespace(
            response=make_response(),
            history=kwargs["history"],
            requires_confirmation=gate,
            pending_action=PENDING if gate else None,
        )

    monkeypatch.setattr(chat_loop, "run_tool_loop", fake_loop)
    return harness


def _classify_other(monkeypatch):
    monkeypatch.setattr(
        action_confirmation,
        "classify_pending_reply",
        lambda user_text, action_summary: PendingIntent(intent="other", remaining_query=""),
    )


def test_doubtful_reply_is_a_regular_turn_and_drops_the_pending_action(gated, monkeypatch):
    _classify_other(monkeypatch)
    seen = []

    def generate(**kwargs):
        seen.append(kwargs["history"][-1].parts[0].text)
        return make_response(), make_call()

    monkeypatch.setattr(chat_loop.chat, "generate_content", generate)
    gated.utterances[:] = [speech("delete ghost"), speech("hmm maybe"), speech("exit")]

    chat_loop.run_conversation()

    assert [r.status for r in gated.saved] == ["awaiting_confirmation", "success"]
    assert gated.saved[1].user_message == "hmm maybe"
    assert seen[-1] == "hmm maybe"


def test_repeat_request_goes_to_the_model_like_any_message(gated, monkeypatch):
    _classify_other(monkeypatch)
    gated.utterances[:] = [speech("delete ghost"), speech("can you repeat"), speech("exit")]

    chat_loop.run_conversation()

    assert [r.status for r in gated.saved] == ["awaiting_confirmation", "success"]
    assert gated.saved[1].user_message == "can you repeat"


def test_yes_after_a_clarification_does_not_run_the_old_action(gated, monkeypatch):
    _classify_other(monkeypatch)

    def unexpected(action):
        pytest.fail("The old pending action must not run after a clarification")

    monkeypatch.setattr(action_confirmation, "execute_pending_action", unexpected)
    gated.utterances[:] = [
        speech("delete ghost"),
        speech("what will it delete"),
        speech("yes please"),
        speech("exit"),
    ]

    chat_loop.run_conversation()

    assert [r.status for r in gated.saved] == ["awaiting_confirmation", "success", "success"]
    assert gated.saved[2].user_message == "yes please"

def test_classified_confirm_runs_action_and_forwards_extra_request(gated, monkeypatch):
    monkeypatch.setattr(
        action_confirmation,
        "classify_pending_reply",
        lambda user_text, action_summary: PendingIntent(
            intent="confirm", remaining_query="list the files"
        ),
    )
    monkeypatch.setattr(
        action_confirmation,
        "execute_pending_action",
        lambda action: ToolResult(success=True, result="Deleted /ghost."),
    )
    seen = []

    def generate(**kwargs):
        seen.append(kwargs["history"][-1].parts[0].text)
        return make_response(), make_call()

    monkeypatch.setattr(chat_loop.chat, "generate_content", generate)
    gated.utterances[:] = [
        speech("delete ghost"),
        speech("haan kar do aur files dikhao"),
        speech("exit"),
    ]

    chat_loop.run_conversation()

    assert [r.status for r in gated.saved] == ["awaiting_confirmation", "success"]
    assert gated.saved[1].tool_calls[0].tool_name == "delete_path"
    assert seen[-1].endswith("The user also said: list the files")

def test_end_session_tool_stops_the_loop_after_the_reply(harness, monkeypatch):
    def fake_loop(**kwargs):
        kwargs["tool_records"].append(
            ToolCallRecord(tool_name="end_session", arguments={}, status="success", latency_ms=1)
        )
        return SimpleNamespace(
            response=make_response(),
            history=kwargs["history"],
            requires_confirmation=False,
            pending_action=None,
        )

    monkeypatch.setattr(chat_loop, "run_tool_loop", fake_loop)
    harness.utterances[:] = [speech("ok that is all"), speech("must not be read")]

    chat_loop.run_conversation()

    assert len(harness.saved) == 1
    assert harness.spoken == ["Hi"]
    assert len(harness.utterances) == 1  # dusra utterance padha hi nahi gaya

def test_context_build_failure_falls_back_to_empty_history(harness, monkeypatch):
    real_build = chat_loop.build_context
    calls = {"n": 0}

    def flaky(state, text, params):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("Built context must start with a user text content.")
        return real_build(state, text, params)

    monkeypatch.setattr(chat_loop, "build_context", flaky)
    harness.utterances[:] = [speech("hello"), speech("exit")]

    chat_loop.run_conversation()

    assert [r.status for r in harness.saved] == ["success"]    