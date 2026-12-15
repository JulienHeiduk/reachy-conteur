"""Répétition générale : liste tout ce que Reachy peut avoir à dire, pour le préparer à l'avance.

On fait jouer la partie à blanc au vrai conteur (toutes les scènes, toutes les annonces) en notant
les phrases au lieu de les synthétiser : la liste reste ainsi toujours fidèle au jeu.
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from concurrent.futures import Future

from .audio import Clip, NullSpeaker, silence
from .game import Storyteller
from .intents import Intent
from .state import GameState, Pending
from .tts import TTS

log = logging.getLogger(__name__)


class _StillBody:
    def __getattr__(self, name):
        return lambda *a, **k: None


class _Notebook:
    """Remplace la synthèse : note chaque phrase demandée, une seule fois."""

    def __init__(self, tts: TTS) -> None:
        self.tts = tts
        self.jobs: dict[str, tuple] = {}

    def voice_for(self, role: str):
        return self.tts.voice_for(role)

    def prefetch(self, text, voice, style=None) -> Future:
        if text.strip():
            self.jobs.setdefault(self.tts._key(text, voice, style).name, (text, voice, style))
        f: Future[Clip] = Future()
        f.set_result(silence(0))
        return f


class _Rehearsal(Storyteller):
    def _save(self) -> None: ...
    def _print(self, cue) -> None: ...
    def _wait_for_player(self, cue) -> None: ...


def all_lines(book, cfg: dict, tts: TTS, first: str | None = None) -> dict[str, tuple]:
    """{nom du fichier en cache: (texte, voix, style)}, en commençant par le lieu `first`."""
    cfg = copy.deepcopy(cfg)
    notes = _Notebook(tts)
    t = _Rehearsal(book, cfg, _StillBody(), NullSpeaker(), notes, state=GameState())
    t.greet()
    for name in ("wake", "help", "unknown", "where", "list", "repeat", "question", "undo", "cinematic"):
        t.dispatch(Intent(name, ""))
    t.state.pending = Pending("confirm", "")
    t.dispatch(Intent("no", ""))
    for n in range(1, 7):
        t.say(f"{n} !")
    for ch in sorted(book.chapters, key=lambda c: c.id != first):
        if ch.kind != "boss":
            t.state = GameState()
            t.arrive(ch)
            t.arrive(ch)
            t.dispatch(Intent("where", ""))
            t.greet()
        for sec in ch.sections:
            t.state = GameState(current=ch.id if ch.kind != "boss" else None)
            t.play_section(ch, sec)  # pose la question si le passage a une condition
            t.play_section(ch, sec, confirmed=True)
            t.play_section(ch, sec, confirmed=True)  # « déjà lu »
            t.list_actions(short=True)
        if ch.boss_number is not None:
            t.state = GameState()
            t.encounter(ch.boss_number)
            t.encounter(ch.boss_number)
    t.dispatch(Intent("undo", ""))
    t.dispatch(Intent("quit", ""))
    return notes.jobs


def missing(jobs: dict[str, tuple], tts: TTS) -> list[str]:
    return [name for name in jobs if not (tts.cache_dir / name).exists()]


class Warmup(threading.Thread):
    """Prépare les phrases manquantes, une à une, seulement quand Reachy n'a rien d'autre à faire."""

    def __init__(self, jobs: dict[str, tuple], tts: TTS, idle: threading.Event, stop, quiet_s: float = 15.0) -> None:
        super().__init__(daemon=True)
        self.jobs, self.tts, self.idle, self.stop_event, self.quiet_s = jobs, tts, idle, stop, quiet_s

    def _wait_quiet(self) -> None:
        since = None
        while not self.stop_event.is_set():
            if not self.idle.is_set():
                since = None
            elif since is None:
                since = time.monotonic()
            elif time.monotonic() - since >= self.quiet_s:
                return
            time.sleep(0.05)

    def run(self) -> None:
        for name, (text, voice, style) in self.jobs.items():
            if (self.tts.cache_dir / name).exists():
                continue
            self._wait_quiet()
            if self.stop_event.is_set():
                return
            try:
                self.tts.synth(text, voice, style)
            except Exception as exc:
                log.warning("Préparation impossible : %s", exc)
