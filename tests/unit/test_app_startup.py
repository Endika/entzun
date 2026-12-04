from __future__ import annotations

from typing import Any

import pytest
import speech_recognition as sr

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp
from tests.unit.conftest import FakeMessagebox, FakeRoot, FakeTk, FakeWidget, status_messages


class _FakeAxes:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        self.line = object()

    def set_ylim(self, *args: Any) -> None:
        self.calls.append(("set_ylim", args, {}))

    def axhline(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(("axhline", args, kwargs))

    def plot(self, *args: Any, **kwargs: Any) -> list[object]:
        self.calls.append(("plot", args, kwargs))
        return [self.line]


class _FakePlt:
    def __init__(self) -> None:
        self.figure = object()
        self.axes = _FakeAxes()
        self.subplots_calls: list[dict[str, Any]] = []

    def subplots(self, **kwargs: Any) -> tuple[object, _FakeAxes]:
        self.subplots_calls.append(kwargs)
        return self.figure, self.axes


class _FakeCanvas:
    created: list[_FakeCanvas] = []

    def __init__(self, figure: object, master: object) -> None:
        self.figure = figure
        self.master = master
        self.tk_widget = FakeWidget("tk_widget", (), {})
        _FakeCanvas.created.append(self)

    def get_tk_widget(self) -> FakeWidget:
        return self.tk_widget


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
def startup(
    monkeypatch: pytest.MonkeyPatch, fake_tk: FakeTk, messagebox: FakeMessagebox
) -> _FakePlt:
    plt = _FakePlt()
    _FakeCanvas.created = []
    _FakeOpenAI.created = []
    _FakeOpenAI.error = None
    _FakeMicrophone.names = ["Studio mic", "Other"]
    _FakeMicrophone.error = None
    monkeypatch.setattr(app_module, "plt", plt)
    monkeypatch.setattr(app_module, "FigureCanvasTkAgg", _FakeCanvas)
    monkeypatch.setattr(app_module, "OpenAI", _FakeOpenAI)
    monkeypatch.setattr(app_module.sr, "Microphone", _FakeMicrophone)
    monkeypatch.setattr(app_module, "API_KEY", "sk-test")
    return plt


def _start() -> tuple[EntzunApp, FakeRoot]:
    root = FakeRoot()
    return EntzunApp(root), root  # type: ignore[arg-type]


def test_window_is_titled_sized_and_closes_through_on_closing(startup: _FakePlt) -> None:
    app, root = _start()

    assert root.calls == [
        ("title", ("Entzun - Meeting Sentiment & Summary",)),
        ("geometry", ("1100x750",)),
        ("protocol", ("WM_DELETE_WINDOW", app.on_closing)),
    ]


def test_missing_api_key_shows_configuration_error_and_exits(
    startup: _FakePlt,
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
    startup: _FakePlt, messagebox: FakeMessagebox, logs: pytest.LogCaptureFixture
) -> None:
    _FakeOpenAI.error = ValueError("bad key")

    with pytest.raises(SystemExit) as exit_info:
        _start()

    assert exit_info.value.code == 1
    assert messagebox.calls == [("error", "Error", "Error connecting to OpenAI:\nbad key")]
    assert logs.messages[-1] == "Error initialising OpenAI client: bad key"


def test_startup_state_and_wiring(startup: _FakePlt, logs: pytest.LogCaptureFixture) -> None:
    app, _ = _start()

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


def test_startup_announces_first_microphone(startup: _FakePlt) -> None:
    app, _ = _start()

    assert status_messages(app) == [
        "[OK] System started correctly",
        "[MIC] Microphone: Studio mic",
        "[WAIT] Press START to begin",
    ]


def test_startup_without_microphones_says_not_detected(startup: _FakePlt) -> None:
    _FakeMicrophone.names = []

    app, _ = _start()

    assert status_messages(app)[1] == "[MIC] Microphone: Not detected"


def test_unavailable_microphone_is_reported_but_the_app_still_starts(
    startup: _FakePlt, messagebox: FakeMessagebox, logs: pytest.LogCaptureFixture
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


def test_sentiment_chart_is_prepared_with_fixed_scale_and_zero_line(startup: _FakePlt) -> None:
    app, _ = _start()

    assert startup.subplots_calls == [{"figsize": (4, 3), "dpi": 100}]
    assert startup.axes.calls == [
        ("set_ylim", (-10, 10), {}),
        ("axhline", (), {"y": 0, "color": "gray", "linestyle": "--"}),
        ("plot", ([], [], "r-"), {}),
    ]
    assert app.fig is startup.figure
    assert app.ax is startup.axes
    assert app.line is startup.axes.line
    (canvas,) = _FakeCanvas.created
    assert app.canvas is canvas
    assert canvas.figure is startup.figure
    assert canvas.tk_widget.called("pack") == [((), {"fill": "both", "expand": True})]


_BOLD = ("Arial", 10, "bold")
_FILL = {"fill": "both", "expand": True, "pady": 5}

_LAYOUT = [
    ("Frame", "root", {}, {"side": "left", "fill": "both", "expand": True, "padx": 10, "pady": 10}),
    (
        "Frame",
        "root",
        {"width": 400},
        {"side": "right", "fill": "y", "padx": 10, "pady": 10},
    ),
    ("Label", "left", {"text": "👂 Live Transcription:", "font": _BOLD}, {"anchor": "w"}),
    ("ScrolledText", "left", {"height": 10}, _FILL),
    (
        "Label",
        "left",
        {"text": "🧠 Smart Summary:", "font": _BOLD, "fg": "blue"},
        {"anchor": "w"},
    ),
    ("ScrolledText", "left", {"height": 10, "bg": "#f0f8ff"}, _FILL),
    ("Label", "right", {"text": "🌡️ Sentiment Thermometer", "font": _BOLD}, {"pady": 5}),
    ("Label", "right", {"text": "Transcription Service", "font": _BOLD}, {"pady": 5}),
    ("Frame", "right", {}, {"fill": "x", "pady": 5}),
    (
        "Radiobutton",
        "transcription",
        {"text": "Google (Gratis)", "value": "google"},
        {"side": "left", "padx": 5},
    ),
    (
        "Radiobutton",
        "transcription",
        {"text": "OpenAI gpt-transcribe (Pago)", "value": "whisper"},
        {"side": "left", "padx": 5},
    ),
    ("Label", "right", {"text": "Language", "font": _BOLD}, {"pady": 5}),
    ("Frame", "right", {}, {"fill": "x", "pady": 5}),
    ("Radiobutton", "lang", {"text": "Spanish", "value": "es"}, {"side": "left", "padx": 10}),
    ("Radiobutton", "lang", {"text": "English", "value": "en"}, {"side": "left", "padx": 10}),
    ("Radiobutton", "lang", {"text": "Auto", "value": "auto"}, {"side": "left", "padx": 10}),
    (
        "Button",
        "right",
        {"text": "[PLAY] START", "bg": "#ccffcc", "height": 2},
        {"fill": "x", "pady": 5},
    ),
    (
        "Button",
        "right",
        {"text": "[SUMMARY] FINAL SUMMARY", "bg": "#87ceeb", "height": 2},
        {"fill": "x", "pady": 5},
    ),
    (
        "Button",
        "right",
        {"text": "[PDF] SAVE PDF", "bg": "#ffd700", "height": 2},
        {"fill": "x", "pady": 5},
    ),
    ("Label", "right", {"text": "System Status", "font": _BOLD}, {"pady": 5}),
    ("ScrolledText", "right", {"height": 8, "bg": "#f5f5f5", "fg": "#333"}, _FILL),
]


def test_widgets_are_laid_out_in_two_columns(startup: _FakePlt, fake_tk: FakeTk) -> None:
    _, root = _start()

    names: dict[int, str] = {id(root): "root"}
    frame_names = iter(["left", "right", "transcription", "lang"])
    layout = []
    for widget in fake_tk.widgets:
        if widget.kind == "Frame":
            names[id(widget)] = next(frame_names)
        options = {k: v for k, v in widget.kwargs.items() if k not in ("command", "variable")}
        ((_, pack_options),) = widget.called("pack")
        layout.append((widget.kind, names[id(widget.args[0])], options, pack_options))
    assert layout == _LAYOUT


def test_chart_canvas_is_attached_to_the_right_frame(startup: _FakePlt, fake_tk: FakeTk) -> None:
    _start()

    right = fake_tk.of("Frame")[1]
    (canvas,) = _FakeCanvas.created
    assert canvas.master is right


def _by_text(fake_tk: FakeTk, kind: str) -> dict[str, FakeWidget]:
    return {w.kwargs["text"]: w for w in fake_tk.of(kind)}


def test_buttons_run_the_matching_actions(startup: _FakePlt, fake_tk: FakeTk) -> None:
    app, _ = _start()

    buttons = _by_text(fake_tk, "Button")
    assert buttons["[PLAY] START"].kwargs["command"] == app.toggle_listening
    assert buttons["[SUMMARY] FINAL SUMMARY"].kwargs["command"] == app.generate_final_summary
    assert buttons["[PDF] SAVE PDF"].kwargs["command"] == app.generate_report
    assert app.btn_start is buttons["[PLAY] START"]


def test_radio_buttons_offer_services_and_languages(startup: _FakePlt, fake_tk: FakeTk) -> None:
    app, _ = _start()

    radios = _by_text(fake_tk, "Radiobutton")
    assert app.transcription_var.get() == "google"
    assert app.lang_var.get() == "es"
    for text in ("Google (Gratis)", "OpenAI gpt-transcribe (Pago)"):
        assert radios[text].kwargs["variable"] is app.transcription_var
        assert radios[text].kwargs["command"] == app.change_transcription_service
    for text in ("Spanish", "English", "Auto"):
        assert radios[text].kwargs["variable"] is app.lang_var
        assert radios[text].kwargs["command"] == app.change_language
