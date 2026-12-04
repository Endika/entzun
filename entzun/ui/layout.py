from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from tkinter import scrolledtext
from typing import Any

import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

START_BUTTON_IDLE = {"text": "[PLAY] START", "bg": "#ccffcc"}
START_BUTTON_RECORDING = {"text": "[STOP] STOP", "bg": "#ff9999"}


@dataclass
class Commands:
    on_service_change: Callable[[], None]
    on_language_change: Callable[[], None]
    on_toggle: Callable[[], None]
    on_summary: Callable[[], None]
    on_report: Callable[[], None]


@dataclass
class Widgets:
    txt_transcript: scrolledtext.ScrolledText
    txt_summary: scrolledtext.ScrolledText
    txt_status: scrolledtext.ScrolledText
    fig: Any
    ax: Any
    line: Any
    canvas: FigureCanvasTkAgg
    transcription_var: tk.StringVar
    lang_var: tk.StringVar
    btn_start: tk.Button


def build_window(root: tk.Tk, commands: Commands, on_close: Callable[[], None]) -> Widgets:
    root.title("Entzun - Meeting Sentiment & Summary")
    root.geometry("1100x750")
    root.protocol("WM_DELETE_WINDOW", on_close)

    frame_left = tk.Frame(root)
    frame_left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)

    frame_right = tk.Frame(root, width=400)
    frame_right.pack(side=tk.RIGHT, fill=tk.Y, padx=10, pady=10)

    tk.Label(
        frame_left,
        text="👂 Live Transcription:",
        font=("Arial", 10, "bold"),
    ).pack(anchor="w")
    txt_transcript = scrolledtext.ScrolledText(frame_left, height=10)
    txt_transcript.pack(fill=tk.BOTH, expand=True, pady=5)

    tk.Label(
        frame_left,
        text="🧠 Smart Summary:",
        font=("Arial", 10, "bold"),
        fg="blue",
    ).pack(anchor="w")
    txt_summary = scrolledtext.ScrolledText(frame_left, height=10, bg="#f0f8ff")
    txt_summary.pack(fill=tk.BOTH, expand=True, pady=5)

    tk.Label(
        frame_right,
        text="🌡️ Sentiment Thermometer",
        font=("Arial", 10, "bold"),
    ).pack(pady=5)
    fig, ax = plt.subplots(figsize=(4, 3), dpi=100)
    ax.set_ylim(-10, 10)
    ax.axhline(y=0, color="gray", linestyle="--")
    (line,) = ax.plot([], [], "r-")
    canvas = FigureCanvasTkAgg(fig, master=frame_right)
    canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

    tk.Label(
        frame_right,
        text="Transcription Service",
        font=("Arial", 10, "bold"),
    ).pack(pady=5)

    transcription_var = tk.StringVar(value="google")

    frame_transcription = tk.Frame(frame_right)
    frame_transcription.pack(fill="x", pady=5)

    rb_google = tk.Radiobutton(
        frame_transcription,
        text="Google (Gratis)",
        variable=transcription_var,
        value="google",
        command=commands.on_service_change,
    )
    rb_google.pack(side=tk.LEFT, padx=5)

    rb_whisper = tk.Radiobutton(
        frame_transcription,
        text="OpenAI gpt-transcribe (Pago)",
        variable=transcription_var,
        value="whisper",
        command=commands.on_service_change,
    )
    rb_whisper.pack(side=tk.LEFT, padx=5)

    tk.Label(frame_right, text="Language", font=("Arial", 10, "bold")).pack(pady=5)

    frame_lang = tk.Frame(frame_right)
    frame_lang.pack(fill="x", pady=5)

    lang_var = tk.StringVar(value="es")

    rb_spanish = tk.Radiobutton(
        frame_lang,
        text="Spanish",
        variable=lang_var,
        value="es",
        command=commands.on_language_change,
    )
    rb_spanish.pack(side=tk.LEFT, padx=10)

    rb_english = tk.Radiobutton(
        frame_lang,
        text="English",
        variable=lang_var,
        value="en",
        command=commands.on_language_change,
    )
    rb_english.pack(side=tk.LEFT, padx=10)

    rb_auto = tk.Radiobutton(
        frame_lang,
        text="Auto",
        variable=lang_var,
        value="auto",
        command=commands.on_language_change,
    )
    rb_auto.pack(side=tk.LEFT, padx=10)

    btn_start = tk.Button(
        frame_right,
        text="[PLAY] START",
        command=commands.on_toggle,
        bg="#ccffcc",
        height=2,
    )
    btn_start.pack(fill="x", pady=5)

    btn_summary = tk.Button(
        frame_right,
        text="[SUMMARY] FINAL SUMMARY",
        command=commands.on_summary,
        bg="#87ceeb",
        height=2,
    )
    btn_summary.pack(fill="x", pady=5)

    btn_export = tk.Button(
        frame_right,
        text="[PDF] SAVE PDF",
        command=commands.on_report,
        bg="#ffd700",
        height=2,
    )
    btn_export.pack(fill="x", pady=5)

    tk.Label(
        frame_right,
        text="System Status",
        font=("Arial", 10, "bold"),
    ).pack(pady=5)
    txt_status = scrolledtext.ScrolledText(
        frame_right,
        height=8,
        bg="#f5f5f5",
        fg="#333",
    )
    txt_status.pack(fill=tk.BOTH, expand=True, pady=5)

    return Widgets(
        txt_transcript=txt_transcript,
        txt_summary=txt_summary,
        txt_status=txt_status,
        fig=fig,
        ax=ax,
        line=line,
        canvas=canvas,
        transcription_var=transcription_var,
        lang_var=lang_var,
        btn_start=btn_start,
    )


def show_start_button_state(button: tk.Button, listening: bool) -> None:
    button.config(**(START_BUTTON_RECORDING if listening else START_BUTTON_IDLE))


def draw_sentiment(line: Any, ax: Any, canvas: Any, history: Sequence[int], color: str) -> None:
    line.set_data(range(len(history)), history)
    ax.set_xlim(0, max(10, len(history)))
    line.set_color(color)
    canvas.draw()


def show_summary_window(root: tk.Tk, window_title: str, header_text: str, text: str) -> None:
    summary_window = tk.Toplevel(root)
    summary_window.title(window_title)
    summary_window.geometry("700x600")

    tk.Label(
        summary_window,
        text=header_text,
        font=("Arial", 14, "bold"),
    ).pack(pady=10)

    summary_text_widget = scrolledtext.ScrolledText(
        summary_window,
        wrap=tk.WORD,
        font=("Arial", 10),
    )
    summary_text_widget.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
    summary_text_widget.insert(tk.END, text)
    summary_text_widget.config(state=tk.DISABLED)

    close_button = tk.Button(
        summary_window,
        text="Close",
        command=summary_window.destroy,
        bg="#cccccc",
    )
    close_button.pack(pady=10)
