from __future__ import annotations

from typing import Any

import pytest

from entzun.adapters.openai_client import OpenAIMeetingSummarizer, OpenAISentimentAnalyzer


class _FakeChoice:
    def __init__(self, content: str | None) -> None:
        self.message = type("Msg", (), {"content": content})


class _FakeChatCompletions:
    def __init__(self, content: str | None) -> None:
        self._content = content
        self.sent: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.sent.append(kwargs)
        return type("Resp", (), {"choices": [_FakeChoice(self._content)]})


class _FakeOpenAI:
    def __init__(self, content: str | None) -> None:
        self.chat = type("Chat", (), {"completions": _FakeChatCompletions(content)})

    @property
    def sent(self) -> list[dict[str, Any]]:
        return self.chat.completions.sent  # type: ignore[attr-defined, no-any-return]


def _analyzer(
    content: str | None = "SCORE: 1\nSUMMARY: fine",
    context: list[str] | None = None,
    max_items: int = 5,
) -> tuple[OpenAISentimentAnalyzer, _FakeOpenAI]:
    client = _FakeOpenAI(content)
    analyzer = OpenAISentimentAnalyzer(
        client=client,  # type: ignore[arg-type]
        recent_context=[] if context is None else context,
        max_context_items=max_items,
    )
    return analyzer, client


_TASK = (
    "Your task (strict format):\n"
    "1. Give a sentiment score from -10 (very hostile/angry) "
    "to +10 (very friendly/successful). 0 is neutral.\n"
    "2. Summarise what was said, TAKING INTO ACCOUNT the previous context.\n\n"
    "Respond ONLY in this format:\n"
    "SCORE: [Number]\n"
    "SUMMARY: [Text]"
)


def test_sentiment_prompt_without_context_or_language() -> None:
    analyzer, client = _analyzer()

    analyzer.analyze("We are happy.", [])

    assert client.sent == [
        {
            "model": "gpt-6-luna",
            "reasoning_effort": "none",
            "messages": [
                {
                    "role": "user",
                    "content": 'Analyse this meeting snippet: "We are happy."\n\n' + _TASK,
                }
            ],
        }
    ]


def test_sentiment_prompt_lists_previous_utterances_numbered_from_one() -> None:
    analyzer, client = _analyzer(context=["first", "second"])

    analyzer.analyze("third", [])

    assert client.sent[0]["messages"][0]["content"] == (
        'Analyse this meeting snippet: "third"\n'
        "\n\nConversation context (previous utterances):\n"
        "1. first\n"
        "2. second\n"
        "\n" + _TASK
    )


@pytest.mark.parametrize(
    ("language", "instruction"),
    [
        (
            "es",
            "\n\nIMPORTANT: Write the SUMMARY in NEUTRAL BUSINESS SPANISH. Do not mix languages.",
        ),
        (
            "en",
            "\n\nIMPORTANT: Write the SUMMARY in PROFESSIONAL INTERNATIONAL ENGLISH. "
            "Do not mix languages.",
        ),
        ("auto", ""),
        (None, ""),
    ],
)
def test_sentiment_prompt_asks_for_summary_in_selected_language(
    language: str | None, instruction: str
) -> None:
    analyzer, client = _analyzer()

    analyzer.analyze("We are happy.", [], language=language)

    prompt = client.sent[0]["messages"][0]["content"]
    assert prompt.endswith("SUMMARY: [Text]" + instruction)


def test_sentiment_prompt_lists_a_single_previous_utterance() -> None:
    analyzer, client = _analyzer(context=["first"])

    analyzer.analyze("second", [])

    assert "1. first\n" in client.sent[0]["messages"][0]["content"]


def test_sentiment_analyzer_keeps_only_the_most_recent_utterances() -> None:
    context: list[str] = []
    analyzer, _ = _analyzer(context=context, max_items=2)

    analyzer.analyze("first one", [])
    analyzer.analyze("second one", [])
    assert context == ["first one", "second one"]
    analyzer.analyze("third one", [])

    assert context == ["second one", "third one"]


@pytest.mark.parametrize("text", ["", "  ", "ok", "  ok  ", "\n\t"])
def test_sentiment_analyzer_ignores_text_shorter_than_three_characters(text: str) -> None:
    context: list[str] = []
    analyzer, client = _analyzer(context=context)

    assert analyzer.analyze(text, []) == (0, "")
    assert client.sent == []
    assert context == []


def test_sentiment_analyzer_accepts_exactly_three_characters() -> None:
    analyzer, client = _analyzer()

    assert analyzer.analyze(" abc ", []) == (1, "fine")
    assert len(client.sent) == 1


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("SCORE: 5\nSUMMARY: Team is optimistic.", (5, "Team is optimistic.")),
        ("SCORE: -7\nSUMMARY:  tense \n", (-7, "tense")),
        ("SCORE: high\nSUMMARY: odd", (0, "odd")),
        ("SCORE: 4", (0, "")),
        ("SUMMARY: only text", (0, "")),
        ("no format at all", (0, "")),
        ("", (0, "")),
        (None, (0, "")),
    ],
)
def test_sentiment_analyzer_parses_score_and_summary(
    content: str | None, expected: tuple[int, str]
) -> None:
    analyzer, _ = _analyzer(content)

    assert analyzer.analyze("We are happy.", []) == expected


_SUMMARY_PROMPT = (
    "You are an expert assistant for analysing meetings. "
    "Analyse the following FULL meeting transcript:\n\n"
    "TRANSCRIPT:\n"
    "Alice: hi\n\n"
    "ADDITIONAL DATA:\n"
    "- Number of utterances: 3\n"
    "- Average sentiment: 1.5/10\n\n"
    "Generate a professional executive summary with:\n\n"
    "1. OVERALL SUMMARY (2-3 paragraphs):\n"
    "- Main topic of the meeting\n"
    "- Key points discussed\n\n"
    "2. DECISIONS MADE:\n"
    "- List of decisions or agreements (if any)\n\n"
    "3. PENDING ACTIONS:\n"
    "- Tasks or next steps identified (if any)\n\n"
    "4. OVERALL TONE:\n"
    "- Analysis of the atmosphere of the meeting "
    "(constructive, tense, productive, etc.)\n\n"
    "5. HIGHLIGHTS:\n"
    "- 3-5 of the most important points mentioned\n\n"
    "Be concise but complete. Use a clear format with well-defined sections."
)


@pytest.mark.parametrize(
    ("language", "instruction"),
    [
        (
            "es",
            "\n\nIMPORTANT: Write the entire summary in NEUTRAL BUSINESS SPANISH. "
            "Do not mix languages.",
        ),
        (
            "en",
            "\n\nIMPORTANT: Write the entire summary in PROFESSIONAL INTERNATIONAL ENGLISH. "
            "Do not mix languages.",
        ),
        ("auto", ""),
        (None, ""),
    ],
)
def test_meeting_summarizer_sends_full_prompt_in_selected_language(
    language: str | None, instruction: str
) -> None:
    client = _FakeOpenAI("This is a synthetic executive summary.")
    summarizer = OpenAIMeetingSummarizer(client=client)  # type: ignore[arg-type]

    result = summarizer.summarize_full(
        "Alice: hi", avg_sentiment=1.46, num_utterances=3, language=language
    )

    assert result == "This is a synthetic executive summary."
    assert client.sent == [
        {
            "model": "gpt-6-luna",
            "reasoning_effort": "none",
            "messages": [{"role": "user", "content": _SUMMARY_PROMPT + instruction}],
            "temperature": 0.3,
        }
    ]


def test_meeting_summarizer_returns_empty_text_when_model_sends_no_content() -> None:
    summarizer = OpenAIMeetingSummarizer(client=_FakeOpenAI(None))  # type: ignore[arg-type]

    assert summarizer.summarize_full("Transcript", avg_sentiment=0, num_utterances=0) == ""
