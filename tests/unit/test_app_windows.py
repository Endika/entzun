from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp
from tests.unit.conftest import (
    FakeMessagebox,
    FakeTk,
    FakeVar,
    status_messages,
)


class _FakeSummarizer:
    def __init__(self, result: str = "FINAL", error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def summarize_full(self, **kwargs: Any) -> str:
        if self.error:
            raise self.error
        self.calls.append(kwargs)
        return self.result


@pytest.fixture
def summarising(app: EntzunApp) -> EntzunApp:
    app.meeting_summarizer = _FakeSummarizer()  # type: ignore[assignment]
    app.transcript_full = "one\ntwo\n\n  \nthree\n"
    return app


@pytest.mark.parametrize("transcript", ["", "  \n "])
def test_final_summary_warns_when_there_is_nothing_to_summarise(
    app: EntzunApp, messagebox: FakeMessagebox, transcript: str
) -> None:
    app.transcript_full = transcript
    app.meeting_summarizer = _FakeSummarizer()  # type: ignore[assignment]

    app.generate_final_summary()

    assert messagebox.calls == [("warning", "Warning", "There is no transcription to summarize.")]
    assert app.meeting_summarizer.calls == []  # type: ignore[attr-defined]


def test_final_summary_passes_transcript_count_average_and_language(
    summarising: EntzunApp, fake_tk: FakeTk, logs: pytest.LogCaptureFixture
) -> None:
    summarising.sentiment_history = [2, 4, 9]
    summarising.lang_var = FakeVar("es")  # type: ignore[assignment]

    summarising.generate_final_summary()

    assert summarising.final_summary == "FINAL"
    assert summarising.meeting_summarizer.calls == [  # type: ignore[attr-defined]
        {
            "transcript": "one\ntwo\n\n  \nthree\n",
            "avg_sentiment": 5,
            "num_utterances": 3,
            "language": "es",
        }
    ]
    assert status_messages(summarising) == [
        "[SUMMARY] Generating final summary...",
        "[OK] Final summary generated",
    ]
    assert logs.messages == [
        "Generating final summary of the full meeting",
        "[SUMMARY] Generating final summary...",
        "Final summary generated correctly",
        "[OK] Final summary generated",
    ]


def test_final_summary_averages_to_zero_without_sentiment_history(
    summarising: EntzunApp, fake_tk: FakeTk
) -> None:
    summarising.lang_var = FakeVar("auto")  # type: ignore[assignment]

    summarising.generate_final_summary()

    call = summarising.meeting_summarizer.calls[0]  # type: ignore[attr-defined]
    assert call["avg_sentiment"] == 0
    assert call["language"] is None


@pytest.mark.parametrize(
    ("lang", "title", "header"),
    [
        ("es", "Resumen ejecutivo de la reunión", "Resumen ejecutivo"),
        ("en", "Executive Meeting Summary", "Executive Summary"),
        ("auto", "Executive Meeting Summary", "Executive Summary"),
    ],
)
def test_final_summary_window_is_titled_in_the_summary_language(
    summarising: EntzunApp, fake_tk: FakeTk, lang: str, title: str, header: str
) -> None:
    summarising.lang_var = FakeVar(lang)  # type: ignore[assignment]

    summarising.generate_final_summary()

    (window,) = fake_tk.of("Toplevel")
    assert window.args == (summarising.root,)
    assert window.called("title") == [((title,), {})]
    assert window.called("geometry") == [(("700x600",), {})]
    (label,) = fake_tk.of("Label")
    assert (label.args, label.kwargs) == (
        (window,),
        {"text": header, "font": ("Arial", 14, "bold")},
    )
    assert label.called("pack") == [((), {"pady": 10})]


def test_final_summary_window_shows_read_only_text_and_a_close_button(
    summarising: EntzunApp, fake_tk: FakeTk
) -> None:
    summarising.generate_final_summary()

    (window,) = fake_tk.of("Toplevel")
    (text,) = fake_tk.of("ScrolledText")
    assert (text.args, text.kwargs) == ((window,), {"wrap": "word", "font": ("Arial", 10)})
    assert text.called("pack") == [((), {"fill": "both", "expand": True, "padx": 10, "pady": 10})]
    assert text.calls[1:] == [
        ("insert", ("end", "FINAL"), {}),
        ("config", (), {"state": "disabled"}),
    ]
    (button,) = fake_tk.of("Button")
    assert button.args == (window,)
    assert {k: v for k, v in button.kwargs.items() if k != "command"} == {
        "text": "Close",
        "bg": "#cccccc",
    }
    button.kwargs["command"]()
    assert window.called("destroy") == [((), {})]
    assert button.called("pack") == [((), {"pady": 10})]


def test_final_summary_failure_is_reported_in_log_status_and_dialog(
    summarising: EntzunApp,
    fake_tk: FakeTk,
    messagebox: FakeMessagebox,
    logs: pytest.LogCaptureFixture,
) -> None:
    summarising.meeting_summarizer = _FakeSummarizer(error=RuntimeError("s" * 50))  # type: ignore[assignment]

    summarising.generate_final_summary()

    assert fake_tk.widgets == []
    assert status_messages(summarising)[-1] == f"[ERROR] Error generating summary: {'s' * 40}"
    assert messagebox.calls == [("error", "Error", f"Error generating summary:\n{'s' * 50}")]
    assert f"Error generating final summary: {'s' * 50}" in logs.messages


class _FakeFigure:
    def __init__(self) -> None:
        self.saved: list[tuple[str, dict[str, Any]]] = []

    def savefig(self, path: str, **kwargs: Any) -> None:
        self.saved.append((path, kwargs))


class _FakePdf:
    instances: list[_FakePdf] = []
    output_error: Exception | None = None

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []
        _FakePdf.instances.append(self)

    def get_y(self) -> int:
        return 42

    def output(self, path: str) -> None:
        if _FakePdf.output_error:
            raise _FakePdf.output_error
        self.calls.append(("output", (path,), {}))

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((name, args, kwargs))

        return record


@pytest.fixture
def reporting(
    app: EntzunApp,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    messagebox: FakeMessagebox,  # noqa: ARG001
) -> EntzunApp:
    _FakePdf.instances = []
    _FakePdf.output_error = None
    monkeypatch.setattr(app_module, "FPDF", _FakePdf)
    monkeypatch.chdir(tmp_path)
    app.fig = _FakeFigure()  # type: ignore[assignment]
    app.transcript_full = "Hello wörld ✓\n"
    return app


def _pdf() -> _FakePdf:
    (pdf,) = _FakePdf.instances
    return pdf


def test_report_without_transcript_warns_and_writes_nothing(
    app: EntzunApp, messagebox: FakeMessagebox, logs: pytest.LogCaptureFixture
) -> None:
    app.generate_report()

    assert messagebox.calls == [("warning", "Warning", "There is no data to save.")]
    assert status_messages(app) == ["[PDF] Generating report..."]
    assert logs.messages == [
        "Generating PDF report",
        "[PDF] Generating report...",
        "No data available to generate report",
    ]


def test_report_with_final_summary_lays_out_the_pdf(reporting: EntzunApp) -> None:
    reporting.final_summary = "Final ✓ summary"
    reporting.lang_var = FakeVar("en")  # type: ignore[assignment]

    reporting.generate_report()

    assert reporting.fig.saved == [  # type: ignore[attr-defined]
        ("temp_graph.png", {"dpi": 150, "bbox_inches": "tight"})
    ]
    assert _pdf().calls == [
        ("add_page", (), {}),
        ("set_font", ("Arial", "B", 18), {}),
        ("cell", (0, 15), {"txt": "Meeting Report", "ln": 1, "align": "C"}),
        ("set_font", ("Arial", "", 12), {}),
        ("cell", (0, 8), {"txt": "02/01/2026 03:04:05", "ln": 1, "align": "C"}),
        ("ln", (5,), {}),
        ("set_font", ("Arial", "B", 14), {}),
        ("cell", (0, 10), {"txt": "Sentiment Chart", "ln": 1}),
        ("ln", (2,), {}),
        ("image", ("temp_graph.png",), {"x": 30, "y": 42, "w": 150}),
        ("ln", (95,), {}),
        ("set_font", ("Arial", "B", 14), {}),
        ("cell", (0, 10), {"txt": "Executive Summary", "ln": 1}),
        ("ln", (2,), {}),
        ("set_font", ("Arial", "", 11), {}),
        ("multi_cell", (0, 6, "Final ? summary"), {}),
        ("add_page", (), {}),
        ("set_font", ("Arial", "B", 14), {}),
        ("cell", (0, 10), {"txt": "Full Transcription", "ln": 1}),
        ("ln", (2,), {}),
        ("set_font", ("Arial", "", 10), {}),
        ("multi_cell", (0, 5, "Hello wörld ?\n"), {}),
        ("output", ("Meeting_20260102_030405.pdf",), {}),
    ]


def test_report_titles_are_spanish_when_language_is_spanish(reporting: EntzunApp) -> None:
    reporting.final_summary = "Final"
    reporting.lang_var = FakeVar("es")  # type: ignore[assignment]

    reporting.generate_report()

    titles = [k["txt"] for n, _, k in _pdf().calls if n == "cell" and "txt" in k]
    assert titles == [
        "Informe de reunión",
        "02/01/2026 03:04:05",
        "Gráfico de sentimiento",
        "Resumen ejecutivo",
        "Transcripción completa",
    ]


def test_report_without_final_summary_shows_fragmented_notes_in_english(
    reporting: EntzunApp,
) -> None:
    reporting.summary_text = "- note ✓\n"

    reporting.generate_report()

    calls = _pdf().calls
    start = calls.index(("set_font", ("Arial", "", 11), {}))
    assert calls[start + 1 : start + 6] == [
        ("set_font", ("Arial", "I", 10), {}),
        (
            "cell",
            (0, 6),
            {
                "txt": "(Fragmented summary - use FINAL SUMMARY for a complete analysis)",
                "ln": 1,
            },
        ),
        ("ln", (2,), {}),
        ("set_font", ("Arial", "", 11), {}),
        ("multi_cell", (0, 6, "- note ?\n"), {}),
    ]


def test_report_fragmented_note_is_spanish_when_language_is_spanish(reporting: EntzunApp) -> None:
    reporting.summary_text = "- nota\n"
    reporting.lang_var = FakeVar("es")  # type: ignore[assignment]

    reporting.generate_report()

    assert "(Resumen fragmentado - use FINAL SUMMARY para un análisis completo)" in [
        k.get("txt") for _, _, k in _pdf().calls
    ]


@pytest.mark.parametrize(
    ("lang", "text"), [("en", "No summary available."), ("es", "No hay resumen disponible.")]
)
def test_report_without_any_summary_says_so(reporting: EntzunApp, lang: str, text: str) -> None:
    reporting.lang_var = FakeVar(lang)  # type: ignore[assignment]

    reporting.generate_report()

    assert ("cell", (0, 6), {"txt": text, "ln": 1}) in _pdf().calls


def test_report_writes_the_transcript_as_utf8(
    reporting: EntzunApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[tuple[str, dict[str, Any]]] = []
    real_open = open

    def recording_open(path: str, mode: str = "r", **kwargs: Any) -> Any:
        opened.append((mode, kwargs))
        return real_open(path, mode, **kwargs)

    monkeypatch.setattr(app_module, "open", recording_open, raising=False)

    reporting.generate_report()

    assert opened == [("w", {"encoding": "utf-8"})]


def test_report_saves_pdf_and_transcript_and_announces_both(
    reporting: EntzunApp,
    messagebox: FakeMessagebox,
    tmp_path: Path,
    logs: pytest.LogCaptureFixture,
) -> None:
    reporting.generate_report()

    assert (tmp_path / "Transcription_20260102_030405.txt").read_text(encoding="utf-8") == (
        "Hello wörld ✓\n"
    )
    assert status_messages(reporting) == [
        "[PDF] Generating report...",
        "[OK] Saved: Meeting_20260102_030405.pdf",
    ]
    assert messagebox.calls == [
        (
            "info",
            "Success",
            "Files saved:\nMeeting_20260102_030405.pdf\nTranscription_20260102_030405.txt",
        )
    ]
    assert logs.messages == [
        "Generating PDF report",
        "[PDF] Generating report...",
        "Graph saved as temp_graph.png",
        "PDF saved: Meeting_20260102_030405.pdf",
        "Transcription saved: Transcription_20260102_030405.txt",
        "[OK] Saved: Meeting_20260102_030405.pdf",
    ]


def test_report_failure_is_reported_in_log_status_and_dialog(
    reporting: EntzunApp,
    messagebox: FakeMessagebox,
    tmp_path: Path,
    logs: pytest.LogCaptureFixture,
) -> None:
    _FakePdf.output_error = OSError("d" * 50)

    reporting.generate_report()

    assert status_messages(reporting)[-1] == f"[ERROR] Error saving: {'d' * 40}"
    assert messagebox.calls == [("error", "Error", f"Error generating report:\n{'d' * 50}")]
    assert f"Error generating report: {'d' * 50}" in logs.messages
    assert list(tmp_path.glob("Transcription_*")) == []
