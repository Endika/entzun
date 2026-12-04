from __future__ import annotations

from typing import Any

import pytest

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp
from tests.unit.conftest import FakeSentimentAnalyzer, FakeVar, FakeWidget, status_messages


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


def test_analyze_text_handles_exceptions(app: EntzunApp, logs: pytest.LogCaptureFixture) -> None:
    analyzer: FakeSentimentAnalyzer = app.sentiment_analyzer  # type: ignore[assignment]
    analyzer.error = RuntimeError("b" * 60)

    score, summary = app.analyze_text("Some long enough text")

    assert (score, summary) == (0, "Error while analysing.")
    assert status_messages(app)[-1] == f"[ERROR] Error analysing: {'b' * 50}"
    assert logs.messages[-2] == f"AI error: {'b' * 60}"


@pytest.fixture
def drawn(app: EntzunApp, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    calls: list[tuple[Any, ...]] = []
    app.line, app.ax, app.canvas = "line", "ax", "canvas"  # type: ignore[assignment]
    monkeypatch.setattr(
        app_module.layout,
        "draw_sentiment",
        lambda line, ax, canvas, history, color: calls.append(
            (line, ax, canvas, list(history), color)
        ),
    )
    return calls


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
    app: EntzunApp, drawn: list[tuple[Any, ...]], history: list[int], color: str
) -> None:
    for score in history:
        app.update_graph(score)

    assert drawn[-1] == ("line", "ax", "canvas", history, color)
    assert app.sentiment_history == history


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
    app: EntzunApp, monkeypatch: pytest.MonkeyPatch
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


@pytest.mark.parametrize("error", [None, RuntimeError("boom")])
def test_handle_transcribed_text_keeps_transcript_but_not_summary_when_unusable(
    app: EntzunApp, error: Exception | None
) -> None:
    analyzer = FakeSentimentAnalyzer(4, "")
    analyzer.error = error
    app.sentiment_analyzer = analyzer  # type: ignore[assignment]

    app._handle_transcribed_text("abc")

    assert app.transcript_full == "abc\n"
    assert app.summary_text == ""
    assert len(app.root.after_calls) == 1  # type: ignore[attr-defined]
