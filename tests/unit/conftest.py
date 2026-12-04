from __future__ import annotations

import datetime as real_datetime
import logging
import types
from collections.abc import Callable
from typing import Any

import pytest

from entzun.ui import app as app_module
from entzun.ui.app import EntzunApp

FIXED_NOW = real_datetime.datetime(2026, 1, 2, 3, 4, 5)


class FakeSentimentAnalyzer:
    def __init__(self, score: int = 5, summary: str = "summary") -> None:
        self.score = score
        self.summary = summary
        self.error: Exception | None = None
        self.calls: list[tuple[str, list[str], str | None]] = []

    def analyze(
        self, text: str, context: list[str] | None = None, language: str | None = None
    ) -> tuple[int, str]:
        if self.error:
            raise self.error
        self.calls.append((text, list(context or []), language))
        return self.score, self.summary


class FakeVar:
    def __init__(self, value: str = "") -> None:
        self._value = value

    def get(self) -> str:
        return self._value

    def set(self, value: str) -> None:
        self._value = value


class FakeWidget:
    def __init__(self, kind: str, args: tuple[Any, ...], kwargs: dict[str, Any]) -> None:
        self.kind = kind
        self.args = args
        self.kwargs = kwargs
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def record(*args: Any, **kwargs: Any) -> FakeWidget:
            self.calls.append((name, args, kwargs))
            return self

        return record

    def called(self, name: str) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
        return [(a, k) for n, a, k in self.calls if n == name]


class RunawayLoopError(BaseException):
    """Raised past the app's own handlers when a loop keeps logging without end."""


class StatusBox(FakeWidget):
    limit = 200

    def insert(self, *args: Any) -> FakeWidget:
        if len(self.called("insert")) >= self.limit:
            raise RunawayLoopError
        return self.__getattr__("insert")(*args)  # type: ignore[no-any-return]


class FakeTk:
    END = "end"
    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"
    Y = "y"
    WORD = "word"
    DISABLED = "disabled"

    def __init__(self) -> None:
        self.widgets: list[FakeWidget] = []
        for kind in ("Frame", "Label", "Radiobutton", "Button", "Toplevel", "ScrolledText"):
            setattr(self, kind, self._factory(kind))
        self.StringVar = FakeVar

    def _factory(self, kind: str) -> Callable[..., FakeWidget]:
        def create(*args: Any, **kwargs: Any) -> FakeWidget:
            widget = FakeWidget(kind, args, kwargs)
            self.widgets.append(widget)
            return widget

        return create

    def of(self, kind: str) -> list[FakeWidget]:
        return [w for w in self.widgets if w.kind == kind]


class FakeRoot:
    def __init__(self) -> None:
        self.after_calls: list[tuple[int, Callable[[], None]]] = []
        self.events: list[str] = []
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    def after(self, delay: int, callback: Callable[[], None]) -> None:
        self.after_calls.append((delay, callback))

    def run_scheduled(self) -> None:
        for _, callback in self.after_calls:
            callback()

    def title(self, *args: Any) -> None:
        self.calls.append(("title", args))

    def geometry(self, *args: Any) -> None:
        self.calls.append(("geometry", args))

    def protocol(self, *args: Any) -> None:
        self.calls.append(("protocol", args))

    def quit(self) -> None:
        self.events.append("quit")

    def destroy(self) -> None:
        self.events.append("destroy")


class FakeMessagebox:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str]] = []

    def showerror(self, title: str, message: str) -> None:
        self.calls.append(("error", title, message))

    def showwarning(self, title: str, message: str) -> None:
        self.calls.append(("warning", title, message))

    def showinfo(self, title: str, message: str) -> None:
        self.calls.append(("info", title, message))


class _FakeDatetime(real_datetime.datetime):
    @classmethod
    def now(cls, tz: Any = None) -> _FakeDatetime:  # noqa: ARG003
        return cls(2026, 1, 2, 3, 4, 5)


@pytest.fixture(autouse=True)
def messagebox(monkeypatch: pytest.MonkeyPatch) -> FakeMessagebox:
    fake = FakeMessagebox()
    monkeypatch.setattr(app_module, "messagebox", fake)
    return fake


@pytest.fixture
def fake_tk(monkeypatch: pytest.MonkeyPatch) -> FakeTk:
    fake = FakeTk()
    monkeypatch.setattr(app_module, "tk", fake)
    monkeypatch.setattr(app_module, "scrolledtext", fake)
    return fake


@pytest.fixture(autouse=True)
def _fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "datetime", types.SimpleNamespace(datetime=_FakeDatetime))


@pytest.fixture
def logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG, logger=app_module.logger.name)
    return caplog


@pytest.fixture
def app() -> EntzunApp:
    instance = EntzunApp.__new__(EntzunApp)  # type: ignore[call-arg]
    instance.recent_context = []
    instance.sentiment_analyzer = FakeSentimentAnalyzer()  # type: ignore[assignment]
    instance.lang_var = FakeVar("en")  # type: ignore[assignment]
    instance.root = FakeRoot()  # type: ignore[assignment]
    instance.txt_status = StatusBox("status", (), {})  # type: ignore[assignment]
    instance.txt_transcript = FakeWidget("transcript", (), {})  # type: ignore[assignment]
    instance.txt_summary = FakeWidget("summary", (), {})  # type: ignore[assignment]
    instance.btn_start = FakeWidget("btn_start", (), {})  # type: ignore[assignment]
    instance.is_listening = False
    instance.use_whisper_api = False
    instance.current_language = "es-ES"
    instance.transcript_full = ""
    instance.summary_text = ""
    instance.final_summary = ""
    instance.sentiment_history = []
    instance.processing_thread = None
    return instance


def status_messages(app: EntzunApp) -> list[str]:
    """Texts shown in the status box, without their timestamp."""
    widget: FakeWidget = app.txt_status  # type: ignore[assignment]
    return [args[1].split("] ", 1)[1].removesuffix("\n") for args, _ in widget.called("insert")]


def stub_log_status(app: EntzunApp) -> list[str]:
    messages: list[str] = []
    app.log_status = messages.append  # type: ignore[method-assign]
    return messages
