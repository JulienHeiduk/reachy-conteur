"""Application Reachy Mini (installable depuis le tableau de bord du robot / Hugging Face).

La page de réglages (port 8042) permet de récupérer le livre (site officiel ou PDF), de suivre la
partie et de taper une demande quand le micro a mal compris. Le livre ne quitte jamais la machine.
"""

from __future__ import annotations

import logging
import os
import queue
import tempfile
import threading
from collections import deque
from pathlib import Path

from . import win_gst_fix  # noqa: F401  isort: skip  (avant reachy_mini)
from fastapi import Body, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from reachy_mini import ReachyMini, ReachyMiniApp

from .config import load_config
from .models import Book
from .state import GameState

log = logging.getLogger("reachy_mini.app.conteur")

MAX_PDF = 200 * 1024 * 1024


def data_dir() -> Path:
    d = Path(os.environ.get("REACHY_CONTEUR_HOME", Path.home() / ".reachy_conteur"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def app_config(home: Path) -> dict:
    """Configuration par défaut de l'app, complétée par `~/.reachy_conteur/config.yaml`."""
    user = home / "config.yaml"
    cfg = load_config(user if user.exists() else home / "absent.yaml")
    cfg["book"] = {"json": str(home / "livre.json"), "save": str(home / "partie.json")}
    cfg["tts"]["cache_dir"] = str(home / "cache")
    cfg["tts"]["piper_voices_dir"] = str(home / "voices")
    cfg["audio"].update(input="robot", output="robot")
    cfg["listen"]["mode"] = "auto"
    if not user.exists():
        cfg["listen"]["stt_model"] = "base"  # le calculateur du robot est modeste
    return cfg


class AppListener:
    """Micro du robot + demandes tapées sur la page web."""

    def __init__(self, mic, stt, lcfg: dict, stop_event: threading.Event) -> None:
        self.mic, self.stt, self.lcfg, self.stop_event = mic, stt, lcfg, stop_event
        self.typed: queue.Queue[str] = queue.Queue()
        self.last_was_typed = False
        self.reset = threading.Event()  # nouvelle partie / nouveau livre

    def _interrupted(self) -> bool:
        return self.stop_event.is_set() or self.reset.is_set() or not self.typed.empty()

    def next(self) -> str | None:
        self.last_was_typed = False
        audio = None
        if not self._interrupted():
            audio = self.mic.record_utterance(self.lcfg.get("silence_seconds", 0.8), self.lcfg.get("max_seconds", 10),
                                              should_stop=self._interrupted)
        try:
            text = self.typed.get_nowait()
            self.last_was_typed = True
            return text
        except queue.Empty:
            pass
        if audio is None or len(audio) < 16000 * 0.3:
            return None
        return self.stt(audio) or None


class _AnyEvent:
    """Vrai dès que l'un des événements est levé."""

    def __init__(self, *events: threading.Event) -> None:
        self.events = events

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


class ReachyConteur(ReachyMiniApp):
    custom_app_url: str | None = "http://0.0.0.0:8042"
    request_media_backend: str | None = None

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.home = data_dir()
        self.phase = "démarrage"
        self.history: deque[dict] = deque(maxlen=200)
        self.seq = 0
        self.teller = None
        self.listener: AppListener | None = None
        self.book_ready = threading.Event()
        self.new_game = threading.Event()
        if (self.home / "livre.json").exists():
            self.book_ready.set()
        if self.settings_app is not None:
            self._routes(self.settings_app)

    # -- page web ---------------------------------------------------------------------
    def note(self, role: str, text: str) -> None:
        self.seq += 1
        self.history.append({"id": self.seq, "role": role, "text": text})

    def status(self, after: int = 0) -> dict:
        t = self.teller
        ch = t.book.chapter(t.state.current) if t and t.state.current else None
        return {
            "phase": self.phase,
            "book": self.book_ready.is_set(),
            "place": ch.title if ch else None,
            "question": t.state.pending.question if t and t.state.pending else None,
            "lines": [x for x in list(self.history) if x["id"] > after],
        }

    def load_book(self, pdf: bytes) -> int:
        """Analyse un PDF et remplace le livre courant. Retourne le nombre de chapitres."""
        from .parser import parse_pdf

        fd, tmp = tempfile.mkstemp(suffix=".pdf")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(pdf)
            book = parse_pdf(tmp)
        finally:
            os.unlink(tmp)
        if not book.chapters:
            raise ValueError("Aucun lieu reconnu dans ce PDF.")
        book.to_json(self.home / "livre.json")
        self.book_ready.set()
        self._restart()
        return len(book.chapters)

    def _restart(self) -> None:
        self.new_game.set()
        if self.listener:
            self.listener.reset.set()
        if self.teller:
            self.teller.skip()

    def _routes(self, app) -> None:
        @app.get("/api/status")
        def status(after: int = 0) -> dict:
            return self.status(after)

        @app.post("/api/book")
        async def book(request: Request) -> dict:
            if int(request.headers.get("content-length") or 0) > MAX_PDF:
                raise HTTPException(413, "PDF trop volumineux.")
            data = await request.body()
            if not data.startswith(b"%PDF"):
                raise HTTPException(400, "Ce fichier n'est pas un PDF.")
            try:
                return {"chapters": await run_in_threadpool(self.load_book, data)}
            except Exception as exc:
                log.exception("Lecture du PDF")
                raise HTTPException(422, f"Livre illisible : {exc}") from exc

        @app.post("/api/book/official")
        def official_book() -> dict:
            from .fetch import download_book

            try:
                return {"chapters": self.load_book(download_book())}
            except Exception as exc:
                log.exception("Téléchargement du livre")
                raise HTTPException(502, str(exc)) from exc

        @app.post("/api/say")
        def say(text: str = Body(embed=True, max_length=300)) -> dict:
            if self.listener is None:
                raise HTTPException(409, "Reachy n'est pas encore prêt.")
            self.listener.typed.put(text)
            return {"ok": True}

        @app.post("/api/skip")
        def skip() -> dict:
            if self.teller:
                self.teller.skip()
            return {"ok": True}

        @app.post("/api/new")
        def new() -> dict:
            self._restart()
            return {"ok": True}

    # -- robot ------------------------------------------------------------------------
    def run(self, reachy_mini: ReachyMini, stop_event: threading.Event) -> None:
        from .audio import RobotMicrophone, RobotSpeaker
        from .game import Storyteller
        from .robot import ReachyBody
        from .stt import Transcriber, vocabulary
        from .tts import TTS

        cfg = app_config(self.home)
        if cfg["robot"].get("wobble_when_speaking", True):
            reachy_mini.enable_wobbling()
        body = ReachyBody(reachy_mini)
        stt = None
        try:
            while not stop_event.is_set():
                if not self.book_ready.wait(0.5):
                    self.phase = "en attente du livre"
                    continue
                if stt is None:
                    self.phase = "préparation des voix et de l'écoute"
                    speaker = RobotSpeaker(reachy_mini, float(cfg["audio"].get("volume", 1.0)))
                    tts = TTS(cfg)
                book = Book.from_json(cfg["book"]["json"])
                if stt is None:
                    stt = Transcriber(cfg["listen"]["stt_model"], cfg["listen"]["stt_device"], vocabulary(book))
                save = Path(cfg["book"]["save"])
                state = GameState() if self.new_game.is_set() else GameState.load(save)
                self.new_game.clear()
                self.listener = AppListener(RobotMicrophone(reachy_mini), stt, cfg["listen"], stop_event)
                self.teller = Storyteller(book, cfg, body, speaker, tts, listener=self.listener, state=state,
                                          mini=reachy_mini)
                self.teller.on_line = self.note
                threading.Thread(target=self._skip_on_stop, args=(stop_event, self.teller), daemon=True).start()
                self.phase = "en jeu"
                self.teller.run(_AnyEvent(stop_event, self.listener.reset))
                if not self.listener.reset.is_set():
                    break  # « au revoir »
        finally:
            self.phase = "terminé"
            body.settle(3)
            body.close()

    @staticmethod
    def _skip_on_stop(stop_event: threading.Event, teller) -> None:
        stop_event.wait()
        teller.skip()


if __name__ == "__main__":
    app = ReachyConteur()
    try:
        app.wrapped_run()
    except KeyboardInterrupt:
        app.stop()
