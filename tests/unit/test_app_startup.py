from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import speech_recognition as sr

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp
from tests.unit.conftest import FakeMessagebox, FakeRoot, FakeVar, StatusBox, status_messages


class _FakeLayout:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, Any, Any]] = []
        self.widgets = SimpleNamespace(
            **{
                name: object()
                for name in ("txt_transcript", "txt_summary", "fig", "ax", "line", "canvas")
            },
            txt_status=StatusBox("status", (), {}),
            transcription_var=FakeVar("google"),
            lang_var=FakeVar("es"),
            btn_start=object(),
        )

    def build_window(self, root: Any, commands: Any, on_close: Any) -> Any:
        self.calls.append((root, commands, on_close))
        return self.widgets


class _FakeOpenAI:
    created: list[str] = []
    error: Exception | None = None

    def __init__(self, api_key: str) -> None:
        if _FakeOpenAI.error:
            raise _FakeOpenAI.error
        _FakeOpenAI.created.append(api_key)


class _FakeMicrophone:
    names: list[str] = ["Studio mic", "Other"]
    error: Exception | None = None

    def __init__(self) -> None:
        if _FakeMicrophone.error:
            raise _FakeMicrophone.error

    @staticmethod
    def list_microphone_names() -> list[str]:
        return _FakeMicrophone.names


@pytest.fixture
def startup(monkeypatch: pytest.MonkeyPatch, messagebox: FakeMessagebox) -> _FakeLayout:
    fake_layout = _FakeLayout()
    _FakeOpenAI.created = []
    _FakeOpenAI.error = None
    _FakeMicrophone.names = ["Studio mic", "Other"]
    _FakeMicrophone.error = None
    monkeypatch.setattr(app_module.layout, "build_window", fake_layout.build_window)
    monkeypatch.setattr(app_module, "OpenAI", _FakeOpenAI)
    monkeypatch.setattr(app_module.sr, "Microphone", _FakeMicrophone)
    monkeypatch.setattr(app_module, "API_KEY", "sk-test")
    return fake_layout


def _start() -> tuple[EntzunApp, FakeRoot]:
    root = FakeRoot()
    return EntzunApp(root), root  # type: ignore[arg-type]


def test_missing_api_key_shows_configuration_error_and_exits(
    startup: _FakeLayout,
    monkeypatch: pytest.MonkeyPatch,
    messagebox: FakeMessagebox,
    logs: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(app_module, "API_KEY", "")

    with pytest.raises(SystemExit) as exit_info:
        _start()

    assert exit_info.value.code == 1
    assert messagebox.calls == [
        (
            "error",
            "Configuration error",
            "OPENAI_API_KEY is not configured.\n"
            "Set the OPENAI_API_KEY environment variable "
            "or use a non-versioned .env file.",
        )
    ]
    assert logs.messages == [
        "=== Starting Entzun application ===",
        "OPENAI_API_KEY not configured in environment.",
    ]


def test_failing_openai_client_shows_error_and_exits(
    startup: _FakeLayout, messagebox: FakeMessagebox, logs: pytest.LogCaptureFixture
) -> None:
    _FakeOpenAI.error = ValueError("bad key")

    with pytest.raises(SystemExit) as exit_info:
        _start()

    assert exit_info.value.code == 1
    assert messagebox.calls == [("error", "Error", "Error connecting to OpenAI:\nbad key")]
    assert logs.messages[-1] == "Error initialising OpenAI client: bad key"


def test_startup_state_and_wiring(startup: _FakeLayout, logs: pytest.LogCaptureFixture) -> None:
    app, root = _start()

    assert app.root is root
    assert _FakeOpenAI.created == ["sk-test"]
    assert (app.is_listening, app.use_whisper_api) == (False, False)
    assert (app.transcript_full, app.summary_text, app.final_summary) == ("", "", "")
    assert app.sentiment_history == []
    assert isinstance(app.recognizer, sr.Recognizer)
    assert app.recent_context == []
    assert app.current_language == "es-ES"
    assert app.max_context_items == 5
    assert app.processing_thread is None
    assert app.audio_queue.empty()
    assert app.sentiment_analyzer._client is app.client  # type: ignore[attr-defined]
    assert app.sentiment_analyzer._recent_context is app.recent_context  # type: ignore[attr-defined]
    assert app.sentiment_analyzer._max_context_items == 5  # type: ignore[attr-defined]
    assert app.meeting_summarizer._client is app.client  # type: ignore[attr-defined]
    assert app.google_transcriber._recognizer is app.recognizer  # type: ignore[attr-defined]
    assert app.whisper_transcriber._client is app.client  # type: ignore[attr-defined]
    assert logs.messages[:3] == [
        "=== Starting Entzun application ===",
        "OpenAI client initialised correctly",
        "Detected microphone: ['Studio mic', 'Other']",
    ]
    assert logs.messages[-1] == "UI initialised"


def test_startup_announces_first_microphone(startup: _FakeLayout) -> None:
    app, _ = _start()

    assert status_messages(app) == [
        "[OK] System started correctly",
        "[MIC] Microphone: Studio mic",
        "[WAIT] Press START to begin",
    ]


def test_startup_without_microphones_says_not_detected(startup: _FakeLayout) -> None:
    _FakeMicrophone.names = []

    app, _ = _start()

    assert status_messages(app)[1] == "[MIC] Microphone: Not detected"


def test_unavailable_microphone_is_reported_but_the_app_still_starts(
    startup: _FakeLayout, messagebox: FakeMessagebox, logs: pytest.LogCaptureFixture
) -> None:
    _FakeMicrophone.error = OSError("no device")

    app, _ = _start()

    assert not hasattr(app, "mic")
    assert messagebox.calls == [
        (
            "error",
            "Error",
            "No microphone detected:\nno device\n\nMake sure a microphone is connected.",
        )
    ]
    assert "Error detecting microphone: no device" in logs.messages
    assert status_messages(app)[0] == "[OK] System started correctly"


def test_startup_builds_the_window_and_keeps_its_widgets(startup: _FakeLayout) -> None:
    app, root = _start()

    ((built_root, commands, on_close),) = startup.calls
    assert built_root is root
    assert on_close == app.on_closing
    assert commands.on_service_change == app.change_transcription_service
    assert commands.on_language_change == app.change_language
    assert commands.on_toggle == app.toggle_listening
    assert commands.on_summary == app.generate_final_summary
    assert commands.on_report == app.generate_report
    for name, value in vars(startup.widgets).items():
        assert getattr(app, name) is value
