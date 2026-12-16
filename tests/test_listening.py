"""Détection de la voix et retour donné aux joueurs (sans micro ni robot)."""

import threading

import numpy as np
import pytest

from reachy_conteur.audio import Microphone
from reachy_conteur.intents import IntentParser

RATE = 16000


class FakeMic(Microphone):
    def __init__(self, sound, block):
        self.sound, self.block, self.pos = sound, block, 0

    def read(self):
        out = self.sound[self.pos:self.pos + self.block]
        self.pos += self.block
        return out if len(out) else None

    def finished(self):
        return self.pos > len(self.sound) + RATE


def table(level, before=1.0, seconds=1.0, noise=0.001):
    rng = np.random.default_rng(0)
    x = rng.normal(0, noise, int((before + seconds + 2) * RATE))
    a = int(before * RATE)
    x[a:a + int(seconds * RATE)] += rng.normal(0, level, int(seconds * RATE))
    return x.astype(np.float32)


@pytest.mark.parametrize("block", [160, 1024, 40000])
@pytest.mark.parametrize("level", [0.05, 0.008])
def test_keeps_start_of_sentence(block, level):
    mic, calls = FakeMic(table(level), block), []
    audio = mic.record_utterance(should_stop=mic.finished, on_voice=lambda: calls.append(1))
    assert audio is not None and calls == [1]
    start = np.argmax(np.abs(audio) > level * 1.5) / RATE
    assert 0.3 < start < 0.6  # la voix commence après un peu de silence : rien n'est coupé
    assert 2.0 < len(audio) / RATE < 2.6


def test_ignores_noise_and_clicks():
    assert (m := FakeMic(table(0.0), 160)).record_utterance(should_stop=m.finished) is None
    click = table(0.2, seconds=0.03)
    assert (m := FakeMic(click, 160)).record_utterance(should_stop=m.finished) is None


@pytest.mark.parametrize("text", ["Riquet, qu'est-ce qu'on peut faire ?", "Ric, événement 3", "Ritchi, où on est ?",
                                  "Qu'est-ce qu'on peut faire, Reachy ?"])
def test_wake_word_as_whisper_hears_it(book, text):
    from reachy_conteur.config import load_config

    parser = IntentParser(book, load_config()["listen"]["wake_words"])
    assert parser.strip_wake_word(text)[1]
    assert not parser.strip_wake_word("Richard arrive au lac")[1]


def test_listener_reports_what_it_heard():
    pytest.importorskip("reachy_mini")
    from reachy_conteur.main import AppListener

    states = []

    class Mic:
        def record_utterance(self, *a, on_voice=None, **k):
            states.append((listener.ear, self.keep_pending))
            on_voice()
            states.append(listener.ear)
            return np.zeros(RATE, dtype=np.float32)

    def stt(audio):
        states.append(listener.ear)
        return "passe le sel"

    listener = AppListener(Mic(), stt, {}, threading.Event())
    assert listener.next() == "passe le sel"
    assert states == [("écoute", False), "entend", "réfléchit"]
    assert listener.heard == {"text": "passe le sel", "outcome": "compris"}
    listener.ignored("passe le sel")
    assert listener.heard["outcome"] == "ignoré"
    listener.next()
    assert states[3] == ("écoute", True)  # Reachy n'a rien dit : on garde ce qui a été dit entre-temps
