from __future__ import annotations

import io
from typing import cast

import speech_recognition as sr
from openai import Omit, OpenAI, omit
from pydub import AudioSegment

from entzun.application.ports import TranscriptionPort


class GoogleTranscriptionAdapter(TranscriptionPort):
    def __init__(self, recognizer: sr.Recognizer) -> None:
        self._recognizer = recognizer

    def transcribe(self, audio: sr.AudioData, language_code: str | None) -> str:
        if language_code:
            result = self._recognizer.recognize_google(audio, language=language_code)
        else:
            result = self._recognizer.recognize_google(audio)
        # cast only informs the type checker
        return cast(str, result)  # pragma: no mutate


class WhisperTranscriptionAdapter(TranscriptionPort):
    def __init__(self, client: OpenAI) -> None:
        self._client = client

    def transcribe(self, audio: sr.AudioData, language_code: str | None) -> str:
        audio_data = io.BytesIO(audio.get_wav_data())
        audio_segment = AudioSegment.from_wav(audio_data)

        mp3_buffer = io.BytesIO()
        audio_segment.export(mp3_buffer, format="mp3")
        mp3_buffer.seek(0)
        mp3_buffer.name = "audio.mp3"

        languages: list[str] | Omit = omit
        if language_code and language_code != "auto":
            languages = [language_code[:2]]

        transcript = self._client.audio.transcriptions.create(
            file=mp3_buffer,
            model="gpt-transcribe",
            response_format="json",
            languages=languages,
        )

        return transcript.text.strip()
