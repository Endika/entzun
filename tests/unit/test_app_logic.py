from __future__ import annotations

from typing import Any

import pytest

from entzun.ui.app import EntzunApp
from tests.unit.conftest import FakeSentimentAnalyzer, FakeVar, FakeWidget, status_messages


class _FakeLine:
    def __init__(self) -> None:
        self.data: tuple[list[int], list[int]] | None = None
        self.color: str | None = None

    def set_data(self, x_data: Any, y_data: Any) -> None:
        self.data = (list(x_data), list(y_data))

    def set_color(self, color: str) -> None:
        self.color = color


class _FakeAxis:
    def __init__(self) -> None:
        self.xlim: tuple[int, int] | None = None

    def set_xlim(self, left: int, right: int) -> None:
        self.xlim = (left, right)


class _FakeCanvas:
    def __init__(self) -> None:
        self.draw_calls = 0

    def draw(self) -> None:
        self.draw_calls += 1


class _FakeTranscriber:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, str | None]] = []

    def transcribe(self, audio: Any, language_code: str | None) -> str:
        self.calls.append((audio, language_code))
        return "transcribed"


def test_log_status_shows_timestamped_line_and_scrolls_to_end(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    app.log_status("[OK] done ✓")

    status: FakeWidget = app.txt_status  # type: ignore[assignment]
    assert status.calls == [
        ("insert", ("end", "[03:04:05] [OK] done ✓\n"), {}),
        ("see", ("end",), {}),
    ]
    assert logs.messages == ["[OK] done "]


def test_analyze_text_returns_analyzer_result_and_logs(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    app.recent_context = ["earlier"]

    score, summary = app.analyze_text("Some long enough text")

    assert (score, summary) == (5, "summary")
    analyzer: FakeSentimentAnalyzer = app.sentiment_analyzer  # type: ignore[assignment]
    assert analyzer.calls == [("Some long enough text", ["earlier"], "en")]
    assert status_messages(app) == [
        "[AI] Analysing with AI...",
        "[OK] Analysis completed (Score: 5)",
    ]
    assert logs.messages == [
        "Analysing text: Some long enough text... (context: 1 sentences)",
        "[AI] Analysing with AI...",
        "[OK] Analysis completed (Score: 5)",
    ]


def test_analyze_text_truncates_text_in_log_to_fifty_characters(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    app.analyze_text("x" * 60)

    assert logs.messages[0] == f"Analysing text: {'x' * 50}... (context: 0 sentences)"


def test_analyze_text_without_summary_does_not_announce_completion(app: EntzunApp) -> None:
    app.sentiment_analyzer = FakeSentimentAnalyzer(0, "")  # type: ignore[assignment]

    assert app.analyze_text("Some long enough text") == (0, "")
    assert status_messages(app) == ["[AI] Analysing with AI..."]


@pytest.mark.parametrize(
    ("lang", "expected"), [("es", "es"), ("en", "en"), ("auto", None), ("fr", None)]
)
def test_summary_language_is_only_es_or_en(app: EntzunApp, lang: str, expected: str | None) -> None:
    app.lang_var = FakeVar(lang)  # type: ignore[assignment]

    assert app._summary_language() == expected


def test_analyze_text_handles_exceptions(app: EntzunApp, logs: pytest.LogCaptureFixture) -> None:
    analyzer: FakeSentimentAnalyzer = app.sentiment_analyzer  # type: ignore[assignment]
    analyzer.error = RuntimeError("b" * 60)

    score, summary = app.analyze_text("Some long enough text")

    assert (score, summary) == (0, "Error while analysing.")
    assert status_messages(app)[-1] == f"[ERROR] Error analysing: {'b' * 50}"
    assert logs.messages[-2] == f"AI error: {'b' * 60}"


@pytest.mark.parametrize(
    ("history", "color"),
    [
        ([3], "green"),
        ([-3], "red"),
        ([0], "red"),
        ([-5, -5, 4], "green"),
        ([-5, 5, 4, -1], "green"),
        ([5, 5, -1, -4, 0], "red"),
        ([-9, 1, 1, -1], "green"),
        ([9, -2, 2, -4], "red"),
        ([9, -1, 1, 0], "red"),
    ],
)
def test_update_graph_colours_line_by_mean_of_last_three_scores(
    app: EntzunApp, history: list[int], color: str
) -> None:
    app.sentiment_history = []
    app.line = _FakeLine()  # type: ignore[assignment]
    app.ax = _FakeAxis()  # type: ignore[assignment]
    app.canvas = _FakeCanvas()  # type: ignore[assignment]

    for score in history:
        app.update_graph(score)

    assert app.line.color == color  # type: ignore[attr-defined]


def test_update_graph_appends_and_sets_data_limits_and_redraws(app: EntzunApp) -> None:
    app.line = _FakeLine()  # type: ignore[assignment]
    app.ax = _FakeAxis()  # type: ignore[assignment]
    app.canvas = _FakeCanvas()  # type: ignore[assignment]

    for score in [3, -2, 5]:
        app.update_graph(score)

    assert app.sentiment_history == [3, -2, 5]
    assert app.line.data == ([0, 1, 2], [3, -2, 5])  # type: ignore[attr-defined]
    assert app.ax.xlim == (0, 10)  # type: ignore[attr-defined]
    assert app.canvas.draw_calls == 3  # type: ignore[attr-defined]


@pytest.mark.parametrize(("points", "right_limit"), [(10, 10), (11, 11)])
def test_update_graph_widens_x_axis_beyond_ten_points(
    app: EntzunApp, points: int, right_limit: int
) -> None:
    app.line = _FakeLine()  # type: ignore[assignment]
    app.ax = _FakeAxis()  # type: ignore[assignment]
    app.canvas = _FakeCanvas()  # type: ignore[assignment]

    for _ in range(points):
        app.update_graph(1)

    assert app.ax.xlim == (0, right_limit)  # type: ignore[attr-defined]


def test_change_transcription_service_to_google_logs_free_service(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    app.transcription_var = FakeVar("google")  # type: ignore[assignment]
    app.use_whisper_api = True

    app.change_transcription_service()

    assert app.use_whisper_api is False
    assert status_messages(app) == ["[SERVICE] Google Speech (Free)"]
    assert logs.messages[0] == "Transcription service changed to: Google Speech (Free)"


def test_change_transcription_service_to_openai_logs_paid_service_and_price(
    app: EntzunApp, logs: pytest.LogCaptureFixture
) -> None:
    app.transcription_var = FakeVar("whisper")  # type: ignore[assignment]

    app.change_transcription_service()

    assert app.use_whisper_api is True
    assert status_messages(app) == [
        "[SERVICE] OpenAI gpt-transcribe API (Paid, Legal usage)",
        "[INFO] gpt-transcribe: ~$0.0045/min (~$0.27/hour)",
    ]
    assert logs.messages[0] == (
        "Transcription service changed to: OpenAI gpt-transcribe API (Paid, Legal usage)"
    )


@pytest.mark.parametrize(
    ("code", "name"),
    [("es", "Spanish"), ("en", "English"), ("auto", "Automatic detection"), ("eu", "eu")],
)
def test_change_language_sets_current_language_and_logs_its_name(
    app: EntzunApp, logs: pytest.LogCaptureFixture, code: str, name: str
) -> None:
    app.lang_var = FakeVar(code)  # type: ignore[assignment]

    app.change_language()

    assert app.current_language == code
    assert status_messages(app) == [f"[LANG] Language: {name}"]
    assert logs.messages[0] == f"Language changed to: {name}"


@pytest.mark.parametrize(
    ("current", "expected"),
    [("es", "es-ES"), ("en", "en-US"), ("auto", None), ("eu", "es-ES")],
)
def test_transcribe_with_google_maps_language_to_google_code(
    app: EntzunApp, current: str, expected: str | None
) -> None:
    transcriber = _FakeTranscriber()
    app.google_transcriber = transcriber  # type: ignore[assignment]
    app.current_language = current
    audio = object()

    assert app.transcribe_with_google(audio) == "transcribed"  # type: ignore[arg-type]
    assert transcriber.calls == [(audio, expected)]


def test_transcribe_with_whisper_passes_selected_language(app: EntzunApp) -> None:
    transcriber = _FakeTranscriber()
    app.whisper_transcriber = transcriber  # type: ignore[assignment]
    app.lang_var = FakeVar("auto")  # type: ignore[assignment]
    audio = object()

    assert app.transcribe_with_whisper(audio) == "transcribed"  # type: ignore[arg-type]
    assert transcriber.calls == [(audio, "auto")]


@pytest.mark.parametrize(("whisper", "engine"), [(True, "whisper"), (False, "google")])
def test_transcribe_uses_selected_service(
    app: EntzunApp, monkeypatch: pytest.MonkeyPatch, whisper: bool, engine: str
) -> None:
    app.use_whisper_api = whisper
    monkeypatch.setattr(app, "transcribe_with_whisper", lambda a: f"whisper:{a}")
    monkeypatch.setattr(app, "transcribe_with_google", lambda a: f"google:{a}")

    assert app._transcribe("clip") == f"{engine}:clip"  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["", "   ", "ab", "  ab  ", " a "])
def test_handle_transcribed_text_skips_empty_or_very_short_text(
    app: EntzunApp, logs: pytest.LogCaptureFixture, text: str
) -> None:
    app._handle_transcribed_text(text)

    assert app.transcript_full == ""
    assert app.root.after_calls == []  # type: ignore[attr-defined]
    assert status_messages(app) == ["[SKIP] Very short text, skipped"]
    assert logs.messages[0] == "Empty or very short text, ignoring"


def test_handle_transcribed_text_records_transcript_summary_and_graph_update(
    app: EntzunApp, monkeypatch: pytest.MonkeyPatch, fake_tk: Any
) -> None:
    app.transcript_full = "first\n"
    app.summary_text = "- old\n"
    app.txt_transcript = FakeWidget("transcript", (), {})  # type: ignore[assignment]
    app.txt_summary = FakeWidget("summary", (), {})  # type: ignore[assignment]
    graph: list[int] = []
    monkeypatch.setattr(app, "update_graph", graph.append)

    app._handle_transcribed_text("abc and more text that is long enough")

    assert app.transcript_full == "first\nabc and more text that is long enough\n"
    assert app.summary_text == "- old\n- summary\n"
    assert status_messages(app) == [
        "[OK] Transcribed: abc and more text that is long...",
        "[AI] Analysing with AI...",
        "[OK] Analysis completed (Score: 5)",
    ]
    assert [delay for delay, _ in app.root.after_calls] == [0, 0, 0]  # type: ignore[attr-defined]
    app.root.run_scheduled()  # type: ignore[attr-defined]
    assert app.txt_transcript.called("insert") == [  # type: ignore[attr-defined]
        (("end", "- abc and more text that is long enough\n"), {})
    ]
    assert app.txt_summary.called("insert") == [(("end", "• summary\n"), {})]  # type: ignore[attr-defined]
    assert graph == [5]


@pytest.mark.parametrize("summary", ["", "Error analizando."])
def test_handle_transcribed_text_keeps_transcript_but_not_summary_when_unusable(
    app: EntzunApp, summary: str
) -> None:
    app.sentiment_analyzer = FakeSentimentAnalyzer(4, summary)  # type: ignore[assignment]

    app._handle_transcribed_text("abc")

    assert app.transcript_full == "abc\n"
    assert app.summary_text == ""
    assert len(app.root.after_calls) == 1  # type: ignore[attr-defined]
