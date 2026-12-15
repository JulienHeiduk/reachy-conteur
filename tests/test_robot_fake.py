"""Vérifie les appels au SDK Reachy Mini avec un faux robot (pas besoin du matériel)."""

import sys
import time
import types

import numpy as np

from reachy_conteur.audio import Clip, RobotSpeaker


class FakeMedia:
    def __init__(self):
        self.pushed = []
        self.audio = types.SimpleNamespace(clear_player=lambda: self.pushed.append("CLEAR"))

    def get_output_audio_samplerate(self):
        return 16000

    def start_playing(self):
        pass

    def push_audio_sample(self, data):
        assert data.dtype == np.float32 and data.ndim == 1
        self.pushed.append(len(data))


class FakeMini:
    def __init__(self):
        self.media = FakeMedia()
        self.moves = []

    def goto_target(self, head=None, antennas=None, duration=0.5, method="minjerk", body_yaw=0.0):
        assert head.shape == (4, 4) and len(antennas) == 2 and body_yaw is None
        self.moves.append((antennas, duration))


def test_robot_body_and_speaker(monkeypatch):
    utils = types.ModuleType("reachy_mini.utils")
    utils.create_head_pose = lambda **kw: np.eye(4)
    monkeypatch.setitem(sys.modules, "reachy_mini", types.ModuleType("reachy_mini"))
    monkeypatch.setitem(sys.modules, "reachy_mini.utils", utils)
    from reachy_conteur.robot import Look, ReachyBody

    mini = FakeMini()
    body = ReachyBody(mini)
    body.pose(Look(30, 5), (0.3, -0.3), 0.2)
    body.gesture("nod")
    body.settle()
    time.sleep(0.1)
    body.close()
    assert len(mini.moves) >= 5
    assert mini.moves[0][0] == [-0.3, 0.3]  # [droite, gauche]

    sp = RobotSpeaker(mini)
    sp.LEAD_S = 10  # pas d'attente en test
    sp.play(Clip(np.zeros(24000, dtype=np.float32), 24000))  # 1 s à 24 kHz -> 16 kHz
    assert sum(x for x in mini.media.pushed if isinstance(x, int)) == 16000
