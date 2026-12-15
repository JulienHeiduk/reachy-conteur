"""Corps du conteur : pilotage de Reachy Mini (ou simulation console).

Les mouvements s'exécutent dans un fil dédié pour ne jamais bloquer la voix :
`Body.pose(...)` et `Body.gesture(...)` mettent des mouvements en file d'attente.
"""

from __future__ import annotations

import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass
class Look:
    yaw: float = 0.0  # degrés, > 0 = gauche du robot
    pitch: float = 0.0  # degrés, > 0 = vers le bas
    roll: float = 0.0


# Posture des antennes selon l'humeur du personnage : (gauche, droite) en radians.
MOODS: dict[str, tuple[float, float]] = {
    "calm": (0.0, 0.0),
    "energetic": (0.35, -0.35),
    "villain": (-0.8, 0.8),
    "comic": (0.6, 0.1),
    "mysterious": (-0.4, 0.4),
    "royal": (0.25, -0.25),
    "sad": (-1.0, 1.0),
}

# Un geste = suite d'images clés (dyaw, dpitch, droll, antenne_g, antenne_d, durée) relatives à la pose de base.
Key = tuple[float, float, float, float | None, float | None, float]
GESTURES: dict[str, list[Key]] = {
    "nod": [(0, 8, 0, None, None, 0.18), (0, -2, 0, None, None, 0.18), (0, 6, 0, None, None, 0.15),
            (0, 0, 0, None, None, 0.2)],
    "shake": [(12, 0, 0, None, None, 0.15), (-12, 0, 0, None, None, 0.2), (8, 0, 0, None, None, 0.15),
              (0, 0, 0, None, None, 0.15)],
    "laugh": [(0, -6, 6, 0.6, -0.6, 0.12), (0, -4, -6, -0.2, 0.2, 0.12), (0, -6, 6, 0.6, -0.6, 0.12),
              (0, 0, 0, None, None, 0.2)],
    "tremble": [(2, 0, 3, -0.3, 0.3, 0.06), (-2, 0, -3, -0.2, 0.2, 0.06)] * 4 + [(0, 0, 0, None, None, 0.2)],
    "recoil": [(0, -14, 0, -1.2, 1.2, 0.15), (0, -6, 0, None, None, 0.4), (0, 0, 0, None, None, 0.5)],
    "freeze": [(0, 2, 0, -0.6, 0.6, 1.0)],
    "sigh": [(0, 10, 0, -0.9, 0.9, 0.9), (0, 4, 0, None, None, 0.7)],
    "smile": [(0, -3, 8, 0.5, -0.5, 0.4), (0, 0, 0, None, None, 0.4)],
    "dance": [(10, 0, 10, 0.7, -0.2, 0.25), (-10, 0, -10, 0.2, -0.7, 0.25)] * 3 + [(0, 0, 0, None, None, 0.3)],
    "peer": [(0, 6, 0, 0.2, -0.2, 0.6), (0, 0, 0, None, None, 0.6)],
    "lean_in": [(0, 10, 0, -0.3, 0.3, 0.8)],
    "battle": [(0, 4, 0, -0.9, 0.9, 0.3), (6, 4, 0, None, None, 0.25), (-6, 4, 0, None, None, 0.25), (0, 2, 0, None, None, 0.2)],
    "look_up": [(0, -18, 0, 0.6, -0.6, 0.6), (0, -10, 0, None, None, 0.6)],
    "look_around": [(30, -5, 0, 0.3, -0.3, 0.8), (-30, -5, 0, None, None, 1.2), (0, 0, 0, 0.0, 0.0, 0.7)],
    "listen": [(0, -4, 12, 0.7, -0.7, 0.4)],
    "think": [(8, -10, -8, 0.4, -0.1, 0.5)],
    "confused": [(0, 0, 14, 0.6, -0.1, 0.3), (0, 0, -10, None, None, 0.35), (0, 0, 0, None, None, 0.3)],
    "dice": [(0, 6, 0, None, None, 0.15), (10, 4, 10, 0.8, -0.8, 0.12), (-10, 4, -10, -0.2, 0.2, 0.12),
             (10, 4, 10, 0.8, -0.8, 0.12), (0, 18, 0, 0.0, 0.0, 0.4)],
    "bow": [(0, 20, 0, -0.5, 0.5, 0.8), (0, 0, 0, 0.0, 0.0, 0.8)],
}


class Body:
    """Interface commune. Les angles sont en degrés (tête) et radians (antennes)."""

    def __init__(self) -> None:
        self.base = Look()
        self.base_antennas: tuple[float, float] = (0.0, 0.0)
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    # -- API publique ---------------------------------------------------------------
    def pose(self, look: Look, antennas: tuple[float, float] | None = None, duration: float = 0.6) -> None:
        self.base = look
        if antennas is not None:
            self.base_antennas = antennas
        self._q.put(("goto", look.yaw, look.pitch, look.roll, *self.base_antennas, duration))

    def gesture(self, name: str) -> None:
        keys = GESTURES.get(name)
        if not keys:
            return
        self._announce(name)
        a_l, a_r = self.base_antennas
        for dyaw, dpitch, droll, al, ar, d in keys:
            self._q.put(("goto", self.base.yaw + dyaw, self.base.pitch + dpitch, self.base.roll + droll,
                         a_l if al is None else al, a_r if ar is None else ar, d))

    def settle(self, timeout: float = 5.0) -> None:
        """Attend la fin des mouvements en file."""
        t0 = time.monotonic()
        while not self._q.empty() and time.monotonic() - t0 < timeout:
            time.sleep(0.05)

    def clear(self) -> None:
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

    def close(self) -> None:
        self._stop.set()

    # -- à implémenter --------------------------------------------------------------
    def _goto(self, yaw: float, pitch: float, roll: float, al: float, ar: float, duration: float) -> None:
        raise NotImplementedError

    def _announce(self, name: str) -> None:
        pass

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                cmd = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if cmd[0] == "goto":
                    self._goto(*cmd[1:])
            except Exception as exc:  # un mouvement raté ne doit jamais interrompre l'histoire
                log.debug("Mouvement ignoré : %s", exc)


class ConsoleBody(Body):
    """Simulation : affiche les gestes au lieu de bouger un robot."""

    def __init__(self, verbose: bool = False) -> None:
        self.verbose = verbose
        super().__init__()

    def _goto(self, yaw, pitch, roll, al, ar, duration) -> None:
        if self.verbose:
            print(f"      🤖 tête(yaw={yaw:+.0f}°, pitch={pitch:+.0f}°, roll={roll:+.0f}°) antennes({al:+.1f},{ar:+.1f})")
        time.sleep(min(duration, 0.05))

    def _announce(self, name: str) -> None:
        if self.verbose:
            print(f"      🤖 geste : {name}")


class ReachyBody(Body):
    """Pilote un vrai Reachy Mini via le SDK `reachy_mini`."""

    def __init__(self, mini) -> None:  # mini : reachy_mini.ReachyMini
        from reachy_mini.utils import create_head_pose

        self.mini = mini
        self._create_head_pose = create_head_pose
        super().__init__()

    def _goto(self, yaw, pitch, roll, al, ar, duration) -> None:
        head = self._create_head_pose(roll=roll, pitch=pitch, yaw=yaw, degrees=True)
        # Le SDK attend [antenne_droite, antenne_gauche]
        self.mini.goto_target(head=head, antennas=[ar, al], duration=max(0.05, duration), body_yaw=None)


def _ipv4(host: str) -> str:
    """Sous Windows, « reachy-mini.local » essaie d'abord l'IPv6 et perd ~2 s par requête."""
    try:
        return socket.getaddrinfo(host, None, socket.AF_INET)[0][4][0]
    except OSError:
        return host


def connect_reachy(cfg: dict):
    """Ouvre la connexion au robot. Retourne (mini, body) ou (None, ConsoleBody) en cas d'échec."""
    rcfg = cfg.get("robot", {})
    if not rcfg.get("enabled", True):
        return None, ConsoleBody(verbose=cfg.get("_verbose", False))
    try:
        from . import win_gst_fix  # noqa: F401  (avant reachy_mini)
        from reachy_mini import ReachyMini
    except ImportError:
        log.warning("SDK reachy_mini absent (pip install 'reachy-conteur[robot]') : mode simulation.")
        return None, ConsoleBody(verbose=cfg.get("_verbose", False))
    media = "default" if cfg.get("audio", {}).get("output") == "robot" or cfg.get("audio", {}).get("input") == "robot" \
        else "no_media"
    try:
        mini = ReachyMini(host=_ipv4(rcfg.get("host", "reachy-mini.local")),
                          connection_mode=rcfg.get("connection_mode", "auto"),
                          media_backend=media)
        mini.__enter__()
    except Exception as exc:
        log.warning("Connexion à Reachy Mini impossible (%s) : mode simulation.", exc)
        return None, ConsoleBody(verbose=cfg.get("_verbose", False))
    if rcfg.get("wobble_when_speaking", True):
        try:
            mini.enable_wobbling()
        except Exception as exc:
            log.debug("Wobbling indisponible : %s", exc)
    return mini, ReachyBody(mini)
