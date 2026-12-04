from __future__ import annotations

import queue
from typing import Any

import pytest
import speech_recognition as sr

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp
from tests.unit.conftest import FakeMessagebox, status_messages


class _FakeAudio:
    def __init__(self, size: int = 2000) -> None:
        self._size = size

    def get_raw_data(self) -> bytes:
        return b"\x00" * self._size


class _FakeMic:
    def __init__(self, enter_error: Exception | None = None) -> None:
        self.enter_error = enter_error

    def __enter__(self) -> str:
        if self.enter_error:
            raise self.enter_error
        return "source"

    def __exit__(self, *exc: object) -> None:
        return None


class _FakeRecognizer:
    """Delivers the scripted outcomes of listen(), then stops the app's loop."""

    def __init__(self, app: EntzunApp, outcomes: list[Any]) -> None:
        self._app = app
        self._outcomes = outcomes
        self.listen_calls: list[tuple[Any, dict[str, Any]]] = []
        self.adjust_calls: list[tuple[Any, dict[str, Any]]] = []
        self.energy_threshold = 0
        self.dynamic_energy_threshold = False
        self.thresholds_at_listen: list[tuple[int, bool]] = []

    def adjust_for_ambient_noise(self, source: Any, **kwargs: Any) -> None:
        self.adjust_calls.append((source, kwargs))

    def listen(self, source: Any, **kwargs: Any) -> Any:
        self.listen_calls.append((source, kwargs))
        self.thresholds_at_listen.append((self.energy_threshold, self.dynamic_energy_threshold))
        outcome = self._outcomes.pop(0)
        if not self._outcomes:
            self._app.is_listening = False
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def listening(app: EntzunApp, monkeypatch: pytest.MonkeyPatch) -> EntzunApp:
    app.is_listening = True
    app.mic = _FakeMic()  # type: ignore[assignment]
    handled: list[str] = []
    transcribed: list[Any] = []
    app.handled = handled  # type: ignore[attr-defined]
    app.transcribed = transcribed  # type: ignore[attr-defined]
    monkeypatch.setattr(app, "_handle_transcribed_text", handled.append)

    def google(audio: Any) -> str:
        transcribed.append(audio)
        return "google text"

    def whisper(audio: Any) -> str:
        transcribed.append(audio)
        return "whisper text"

    monkeypatch.setattr(app, "transcribe_with_google", google)
    monkeypatch.setattr(app, "transcribe_with_whisper", whisper)
    return app


def _script(app: EntzunApp, *outcomes: Any) -> _FakeRecognizer:
    recognizer = _FakeRecognizer(app, list(outcomes))
    app.recognizer = recognizer  # type: ignore[assignment]
    return recognizer


def test_listen_loop_calibrates_then_listens_with_fixed_limits(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    recognizer = _script(listening, _FakeAudio())

    listening.listen_loop()

    assert recognizer.adjust_calls == [("source", {"duration": 2})]
    assert recognizer.listen_calls == [("source", {"phrase_time_limit": 10, "timeout": 5})]
    assert recognizer.thresholds_at_listen == [(300, True)]
    assert status_messages(listening)[:3] == [
        "[MIC] Adjusting ambient noise...",
        "[OK] Microphone ready. You can speak now...",
        "[LISTEN] Listening...",
    ]
    assert logs.messages[:3] == [
        "Starting listening loop",
        "[MIC] Adjusting ambient noise...",
        "[OK] Microphone ready. You can speak now...",
    ]
    assert "Microphone configured, waiting for audio" in logs.messages


@pytest.mark.parametrize(("size", "accepted"), [(999, False), (1000, True)])
def test_listen_loop_ignores_audio_shorter_than_one_thousand_bytes(
    listening: EntzunApp, logs: pytest.LogCaptureFixture, size: int, accepted: bool
) -> None:
    _script(listening, _FakeAudio(size))

    listening.listen_loop()

    assert listening.handled == (["google text"] if accepted else [])  # type: ignore[attr-defined]
    assert ("Audio too short, ignoring" in logs.messages) is not accepted


def test_listen_loop_transcribes_with_google_by_default(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    audio = _FakeAudio()
    _script(listening, audio)

    listening.listen_loop()

    assert listening.transcribed == [audio]  # type: ignore[attr-defined]
    assert "Transcribing with Google Speech..." in status_messages(listening)
    assert "Audio captured, transcribing..." in logs.messages
    assert "Texto transcrito: google text" in logs.messages
    assert listening.handled == ["google text"]  # type: ignore[attr-defined]


def test_listen_loop_skips_short_audio_and_keeps_listening(listening: EntzunApp) -> None:
    _script(listening, _FakeAudio(10), _FakeAudio())

    listening.listen_loop()

    assert listening.handled == ["google text"]  # type: ignore[attr-defined]


def test_listen_loop_transcribes_with_openai_when_selected(listening: EntzunApp) -> None:
    listening.use_whisper_api = True
    _script(listening, _FakeAudio())

    listening.listen_loop()

    assert "Transcribing with OpenAI gpt-transcribe..." in status_messages(listening)
    assert listening.handled == ["whisper text"]  # type: ignore[attr-defined]


def test_listen_loop_keeps_going_after_timeout_and_unintelligible_audio(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    recognizer = _script(listening, sr.WaitTimeoutError(), sr.UnknownValueError(), _FakeAudio())

    listening.listen_loop()

    assert len(recognizer.listen_calls) == 3
    assert "Timeout waiting for audio" in logs.messages
    assert "Audio could not be understood" in logs.messages
    assert listening.handled == ["google text"]  # type: ignore[attr-defined]


def test_listen_loop_reports_google_connection_errors_and_continues(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    recognizer = _script(listening, sr.RequestError("offline"), _FakeAudio())

    listening.listen_loop()

    assert len(recognizer.listen_calls) == 2
    assert "Connection error with Google Speech: offline" in logs.messages
    assert "[ERROR] Connection error to Google" in status_messages(listening)


def test_listen_loop_reports_unexpected_errors_truncated_and_continues(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    recognizer = _script(listening, RuntimeError("e" * 50), _FakeAudio())

    listening.listen_loop()

    assert len(recognizer.listen_calls) == 2
    assert f"Error in listen_loop: {'e' * 50}" in logs.messages
    assert f"[ERROR] Error: {'e' * 40}" in status_messages(listening)


def test_listen_loop_reports_fatal_microphone_error_in_dialog(
    listening: EntzunApp, logs: pytest.LogCaptureFixture, messagebox: FakeMessagebox
) -> None:
    listening.mic = _FakeMic(RuntimeError("m" * 50))  # type: ignore[assignment]

    listening.listen_loop()

    assert f"Fatal microphone error: {'m' * 50}" in logs.messages
    assert status_messages(listening)[-1] == f"[ERROR] Microphone error: {'m' * 40}"
    assert messagebox.calls == [("error", "Error", f"Microphone error:\n{'m' * 50}")]


class _ScriptedQueue:
    def __init__(self, app: EntzunApp, items: list[Any]) -> None:
        self._app = app
        self._items = items
        self.get_timeouts: list[float] = []
        self.task_done_calls = 0

    def empty(self) -> bool:
        return not self._items

    def get(self, timeout: float) -> Any:
        self.get_timeouts.append(timeout)
        item = self._items.pop(0)
        if not self._items:
            self._app.is_listening = False
        if isinstance(item, Exception):
            raise item
        return item

    def task_done(self) -> None:
        self.task_done_calls += 1


def _processing(app: EntzunApp, *items: Any) -> _ScriptedQueue:
    scripted = _ScriptedQueue(app, list(items))
    app.audio_queue = scripted  # type: ignore[assignment]
    return scripted


def test_processing_loop_transcribes_queued_audio_and_acknowledges_it(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    scripted = _processing(listening, "clip")

    listening.processing_loop()

    assert scripted.get_timeouts == [1]
    assert scripted.task_done_calls == 1
    assert listening.handled == ["google text"]  # type: ignore[attr-defined]
    assert status_messages(listening) == ["Transcribing..."]
    assert logs.messages == [
        "Starting audio processing loop",
        "Processing audio from queue...",
        "Transcribing...",
        "Transcribed text: google text",
        "Audio processing loop finished",
    ]


def test_processing_loop_uses_openai_when_selected(listening: EntzunApp) -> None:
    listening.use_whisper_api = True
    _processing(listening, "clip")

    listening.processing_loop()

    assert listening.transcribed == ["clip"]  # type: ignore[attr-defined]
    assert listening.handled == ["whisper text"]  # type: ignore[attr-defined]


def test_processing_loop_retries_when_queue_stays_empty(listening: EntzunApp) -> None:
    scripted = _processing(listening, queue.Empty(), "clip")

    listening.processing_loop()

    assert scripted.get_timeouts == [1, 1]
    assert scripted.task_done_calls == 1


def test_processing_loop_drains_queue_after_listening_stops(listening: EntzunApp) -> None:
    listening.is_listening = False
    scripted = _processing(listening, "a", "b")

    listening.processing_loop()

    assert scripted.task_done_calls == 2


def test_processing_loop_does_nothing_when_stopped_and_queue_empty(listening: EntzunApp) -> None:
    listening.is_listening = False
    scripted = _processing(listening)

    listening.processing_loop()

    assert scripted.get_timeouts == []


def test_processing_loop_reports_errors_truncated_and_continues(
    listening: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    scripted = _processing(listening, RuntimeError("p" * 50), "clip")

    listening.processing_loop()

    assert f"Error in processing_loop: {'p' * 50}" in logs.messages
    assert f"[ERROR] Error processing: {'p' * 40}" in status_messages(listening)
    assert scripted.task_done_calls == 1


class _FakeThread:
    created: list[_FakeThread] = []

    def __init__(self, target: Any, daemon: bool) -> None:
        self.target = target
        self.daemon = daemon
        self.started = False
        self.joins: list[float] = []
        self.alive = True
        _FakeThread.created.append(self)

    def start(self) -> None:
        self.started = True

    def is_alive(self) -> bool:
        return self.alive

    def join(self, timeout: float) -> None:
        self.joins.append(timeout)


@pytest.fixture
def threads(monkeypatch: pytest.MonkeyPatch) -> list[_FakeThread]:
    _FakeThread.created = []
    monkeypatch.setattr(app_module.threading, "Thread", _FakeThread)
    return _FakeThread.created


def test_start_begins_recording_with_two_daemon_threads(
    app: EntzunApp, logs: pytest.LogCaptureFixture, threads: list[_FakeThread]
) -> None:
    app.toggle_listening()

    assert app.is_listening is True
    assert app.btn_start.called("config") == [((), {"text": "[STOP] STOP", "bg": "#ff9999"})]  # type: ignore[attr-defined]
    assert status_messages(app) == ["[START] Recording started"]
    assert [(t.target, t.daemon, t.started) for t in threads] == [
        (app.listen_loop, True, True),
        (app.processing_loop, True, True),
    ]
    assert app.processing_thread is threads[1]
    assert logs.messages == [
        "User pressed START",
        "[START] Recording started",
        "Capture and processing threads started",
    ]


def test_stop_ends_recording_and_restores_start_button(
    app: EntzunApp, logs: pytest.LogCaptureFixture, threads: list[_FakeThread]
) -> None:
    app.is_listening = True

    app.toggle_listening()

    assert app.is_listening is False
    assert app.btn_start.called("config") == [((), {"text": "[PLAY] START", "bg": "#ccffcc"})]  # type: ignore[attr-defined]
    assert status_messages(app) == [
        "[STOP] Recording stopped",
        "[WAIT] Processing remaining audio...",
    ]
    assert threads == []
    assert logs.messages[0] == "User pressed STOP"


def test_closing_while_recording_waits_for_processing_then_destroys_window(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    thread = _FakeThread(target=None, daemon=True)
    app.processing_thread = thread  # type: ignore[assignment]
    app.is_listening = True

    app.on_closing()

    assert app.is_listening is False
    assert thread.joins == [5]
    assert app.root.events == ["quit", "destroy"]  # type: ignore[attr-defined]
    assert logs.messages == [
        "Closing application...",
        "Stopping recording...",
        "Waiting for processing to finish...",
        "Application closed correctly",
    ]


def test_closing_does_not_wait_for_a_finished_processing_thread(app: EntzunApp) -> None:
    thread = _FakeThread(target=None, daemon=True)
    thread.alive = False
    app.processing_thread = thread  # type: ignore[assignment]
    app.is_listening = True

    app.on_closing()

    assert thread.joins == []


def test_closing_while_idle_leaves_threads_alone(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    thread = _FakeThread(target=None, daemon=True)
    app.processing_thread = thread  # type: ignore[assignment]

    app.on_closing()

    assert thread.joins == []
    assert logs.messages == ["Closing application...", "Application closed correctly"]
