"""Voix préparées à l'avance, micro du robot et fenêtre d'écoute."""

import threading
import types

import numpy as np
import pytest

from reachy_conteur.audio import NullSpeaker, RobotMicrophone, silence
from reachy_conteur.config import load_config
from reachy_conteur.game import Storyteller
from reachy_conteur.rehearsal import Warmup, _StillBody, all_lines, missing
from reachy_conteur.state import GameState
from reachy_conteur.tts import TTS


@pytest.fixture
def cfg(tmp_path):
    c = load_config(tmp_path / "absent.yaml")
    c["tts"].update(backend="silent", cache_dir=str(tmp_path / "cache"))
    c["book"]["save"] = str(tmp_path / "partie.json")
    return c


def test_everything_said_in_a_game_was_rehearsed(book, cfg, tmp_path):
    tts = TTS(cfg)
    jobs = all_lines(book, cfg, tts, first="lac-bleu")
    assert not (tmp_path / "partie.json").exists()  # la répétition ne touche pas à la partie
    said = []
    real = tts.prefetch
    tts.prefetch = lambda *a: said.append(tts._key(*a).name) or real(*a)
    t = Storyteller(book, cfg, _StillBody(), NullSpeaker(), tts, state=GameState())
    t.greet()
    for phrase in ("on arrive au village Pomme", "oui", "on parle aux habitants", "on examine le puits", "oui",
                   "on arrive au lac Bleu", "on est où ?", "annule", "événement 2", "aide", "blabla", "au revoir"):
        t.handle(phrase)
    assert len(said) > 15 and [n for n in said if n not in jobs] == []


def test_warmup_waits_for_quiet(tmp_path):
    made = []
    tts = types.SimpleNamespace(cache_dir=tmp_path, synth=lambda *a: made.append(a))
    idle, stop = threading.Event(), threading.Event()
    w = Warmup({"a.wav": ("a", {}, None)}, tts, idle, stop, quiet_s=0.1)
    w.start()
    w.join(0.4)
    assert made == [] and missing(w.jobs, tts) == ["a.wav"]  # Reachy est occupé
    idle.set()
    w.join(3)
    assert len(made) == 1


def test_robot_microphone_never_stops_the_shared_pipeline():
    class Media:
        stopped, started, backlog = 0, 0, 5

        def get_input_audio_samplerate(self): return 16000
        def start_recording(self): self.started += 1
        def stop_recording(self): self.stopped += 1

        def get_audio_sample(self):
            if not self.backlog:
                return None
            self.backlog -= 1
            return np.zeros((160, 2), np.float32)

    media = Media()
    mic = RobotMicrophone(types.SimpleNamespace(media=media))
    for _ in range(3):
        mic.start()
        mic.stop()
    assert (media.started, media.stopped, media.backlog) == (1, 0, 0)


def test_receive_voices(book, tmp_path, monkeypatch, cfg):
    pytest.importorskip("reachy_mini")
    from fastapi.testclient import TestClient

    from reachy_conteur import main

    monkeypatch.setenv("REACHY_CONTEUR_HOME", str(tmp_path))
    app = main.ReachyConteur()
    web = TestClient(app.settings_app, base_url="http://localhost:8042")
    assert web.get("/api/voices").status_code == 409
    name = "piper-" + "a" * 20 + ".wav"
    app.tts, app.jobs = TTS(cfg), {name: ("a", {}, None)}
    assert web.get("/api/voices").json()["missing"] == [name]
    assert web.post("/api/voices/piper-" + "b" * 20 + ".wav", content=b"RIFF").status_code == 404
    assert web.post("/api/voices/..%2F..%2Fx.wav", content=b"RIFF").status_code == 404
    assert web.post(f"/api/voices/{name}", content=b"pas un wav").status_code == 400
    assert web.post(f"/api/voices/{name}", content=b"RIFF\0\0\0\0WAVEfmt ").status_code == 200
    assert web.get("/api/voices").json()["missing"] == []
    assert silence(0).duration == 0
