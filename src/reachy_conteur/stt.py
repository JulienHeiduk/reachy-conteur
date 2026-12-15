"""Reconnaissance vocale locale (faster-whisper) et modes d'écoute."""

from __future__ import annotations

import logging
import sys

import numpy as np

from .audio import Microphone

log = logging.getLogger(__name__)


def vocabulary(book) -> list[str]:
    """Noms propres du livre, pour aider Whisper."""
    return ["Reachy", "événement", "rencontre", "Bast", "Edel"] + \
        [c.title for c in book.chapters if c.kind == "location"] + list(book.speakers)[:12]


class Transcriber:
    def __init__(self, model: str = "small", device: str = "cpu", vocabulary: list[str] | None = None) -> None:
        from faster_whisper import WhisperModel

        compute = "float16" if device == "cuda" else "int8"
        self.model = WhisperModel(model, device=device, compute_type=compute)
        # Le vocabulaire du livre (lieux, personnages) aide Whisper à bien orthographier.
        self.prompt = ("Partie de jeu de rôle avec Reachy. " + ", ".join(vocabulary or []))[:800]

    def __call__(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(audio, language="fr", vad_filter=True, beam_size=3,
                                            initial_prompt=self.prompt, condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segments).strip()


class Listener:
    """Fournit la prochaine demande des joueurs, quel que soit le mode."""

    def __init__(self, mode: str, mic: Microphone | None = None, stt: Transcriber | None = None,
                 silence_s: float = 0.8, max_s: float = 10.0, on_listen=None, on_think=None) -> None:
        if mode != "keyboard" and (mic is None or stt is None):
            log.warning("Micro ou reconnaissance vocale indisponible : mode clavier.")
            mode = "keyboard"
        self.mode, self.mic, self.stt = mode, mic, stt
        self.silence_s, self.max_s = silence_s, max_s
        self.on_listen, self.on_think = on_listen, on_think

    def next(self, prompt: str = "🎲 > ") -> str | None:
        """Retourne le texte entendu/tapé, ou None si rien (ex. timeout en mode auto)."""
        if self.mode == "keyboard":
            try:
                return input(prompt)
            except EOFError:
                return "au revoir"
        if self.mode == "ptt":
            try:
                typed = input("⏎ Entrée pour parler (ou tapez votre demande) > ")
            except EOFError:
                return "au revoir"
            if typed.strip():
                return typed
            return self._hear(start_timeout=6.0)
        return self._hear(start_timeout=None)

    def _hear(self, start_timeout: float | None) -> str | None:
        assert self.mic is not None and self.stt is not None
        if self.on_listen and self.mode == "ptt":  # en écoute continue, il gigoterait sans cesse
            self.on_listen()
        sys.stdout.write("🎙️  … ")
        sys.stdout.flush()
        audio = self.mic.record_utterance(self.silence_s, self.max_s, start_timeout=start_timeout)
        if audio is None or len(audio) < 16000 * 0.3:
            print("(rien entendu)")
            return None
        if self.on_think and self.mode == "ptt":
            self.on_think()
        text = self.stt(audio)
        print(f"« {text} »")
        return text or None
