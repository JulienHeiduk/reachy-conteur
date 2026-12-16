"""Reconnaissance vocale locale (faster-whisper) et modes d'écoute."""

from __future__ import annotations

import logging
import sys
import threading
import time

import numpy as np

from .audio import Microphone

log = logging.getLogger(__name__)


def vocabulary(book) -> list[str]:
    """Noms propres du livre, pour aider Whisper."""
    return ["Reachy", "événement", "rencontre", "Bast", "Edel"] + \
        [c.title for c in book.chapters if c.kind == "location"] + list(book.speakers)[:12]


FRAMES_PER_S = 100
_window = threading.local()


def _short_windows() -> None:
    """Whisper complète toujours l'audio à 30 s, même pour une phrase de 2 s. On limite la fenêtre
    à la durée utile : plus de 3 fois plus rapide, sans perte de précision mesurée."""
    import faster_whisper.transcribe as fw

    original = fw.pad_or_trim
    if getattr(original, "reachy_conteur", False):
        return

    def pad_or_trim(array, *args, **kwargs):
        frames = getattr(_window, "frames", None)
        return original(array, frames) if frames and not args and not kwargs else original(array, *args, **kwargs)

    pad_or_trim.reachy_conteur = True
    fw.pad_or_trim = pad_or_trim


class Transcriber:
    SLOW_S = 2.5  # au-delà, pour analyser 8 s de son, on passe au modèle de secours

    def __init__(self, model: str = "small", device: str = "cpu", vocabulary: list[str] | None = None,
                 fallback: str | None = None) -> None:
        from faster_whisper import WhisperModel

        compute = "float16" if device == "cuda" else "int8"
        self.model = WhisperModel(model, device=device, compute_type=compute)
        _short_windows()
        self.min_window = 12.0 if model in {"tiny", "base"} else 16.0  # mesuré avec check_listening.py
        if fallback:
            spent = self._speed()
            print(f"⏱️  Écoute « {model} » : {spent:.1f} s")
            if spent > self.SLOW_S:
                self.model = WhisperModel(fallback, device=device, compute_type=compute)
                print(f"⏱️  Écoute « {fallback} » : {self._speed():.1f} s")
        # Le vocabulaire du livre (lieux, personnages) aide Whisper à bien orthographier.
        self.prompt = ("Partie de jeu de rôle avec Reachy. " + ", ".join(vocabulary or []))[:800]

    def _speed(self) -> float:
        features = np.zeros((self.model.model.n_mels, 8 * FRAMES_PER_S), dtype=np.float32)
        self.model.encode(features)  # premier passage : mise en route
        t0 = time.monotonic()
        self.model.encode(features)
        return time.monotonic() - t0

    def __call__(self, audio: np.ndarray) -> str:
        # Une voix lointaine arrive très faible : on la remonte (sans excès, pour ne pas amplifier du bruit)
        peak = float(np.percentile(np.abs(audio), 99.5)) if len(audio) else 0.0
        if 0 < peak < 0.5:
            audio = np.clip(audio * min(0.5 / peak, 30.0), -1, 1).astype(np.float32)
        seconds = len(audio) / 16000 + 1.0
        _window.frames = int(min(max(seconds, self.min_window), 30.0) * FRAMES_PER_S)
        try:
            # température fixe et longueur bornée : un bruit de table ne bloque pas Reachy
            segments, _ = self.model.transcribe(audio, language="fr", vad_filter=True, beam_size=3, temperature=0.0,
                                                max_new_tokens=60, without_timestamps=True,
                                                initial_prompt=self.prompt, condition_on_previous_text=False)
            return " ".join(s.text.strip() for s in segments).strip()
        finally:
            _window.frames = None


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
