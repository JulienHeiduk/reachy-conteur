"""Lecture et capture audio : haut-parleur/micros de Reachy Mini ou du PC."""

from __future__ import annotations

import logging
import tempfile
import threading
import time
import wave
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)


@dataclass
class Clip:
    samples: np.ndarray  # float32 mono [-1, 1]
    rate: int

    @property
    def duration(self) -> float:
        return len(self.samples) / float(self.rate)


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or len(x) == 0:
        return x.astype(np.float32)
    try:
        from scipy.signal import resample_poly  # filtre anti-repliement : voix plus nette

        # fréquences arrondies à 50 Hz pour garder des rapports de conversion simples
        return resample_poly(x, round(dst / 50), round(src / 50)).astype(np.float32)
    except ImportError:
        pass
    n = int(round(len(x) * dst / src))
    t_src = np.linspace(0.0, 1.0, num=len(x), endpoint=False)
    t_dst = np.linspace(0.0, 1.0, num=n, endpoint=False)
    return np.interp(t_dst, t_src, x).astype(np.float32)


def silence(seconds: float, rate: int = 16000) -> Clip:
    return Clip(np.zeros(int(seconds * rate), dtype=np.float32), rate)


# --------------------------------------------------------------------------------------
# Sorties
# --------------------------------------------------------------------------------------

class Speaker:
    """Interface de sortie audio. `play` bloque jusqu'à la fin (ou `stop()`)."""

    def __init__(self, volume: float = 1.0) -> None:
        self.volume = volume
        self._stop = threading.Event()
        self.playing = threading.Event()

    def play(self, clip: Clip) -> None:
        self._stop.clear()
        self.playing.set()
        try:
            self._play(clip)
        finally:
            self.playing.clear()

    def stop(self) -> None:
        self._stop.set()

    def _play(self, clip: Clip) -> None:
        raise NotImplementedError


class NullSpeaker(Speaker):
    def __init__(self, realtime: bool = False) -> None:
        super().__init__()
        self.realtime = realtime

    def _play(self, clip: Clip) -> None:
        if self.realtime:
            self._stop.wait(clip.duration)


class LocalSpeaker(Speaker):
    """Haut-parleurs de l'ordinateur (sounddevice)."""

    def _play(self, clip: Clip) -> None:
        import sounddevice as sd

        sd.play(np.clip(clip.samples * self.volume, -1, 1), clip.rate)
        if self._stop.wait(clip.duration + 0.05):
            sd.stop()
        else:
            sd.wait()


class RobotSpeaker(Speaker):
    """Haut-parleur de Reachy Mini. L'audio est poussé par blocs, au rythme réel, ce qui
    permet l'interruption et alimente le « wobbling » (la tête bouge avec la voix)."""

    CHUNK_S = 0.25
    LEAD_S = 0.35

    def __init__(self, mini, volume: float = 1.0) -> None:
        super().__init__(volume)
        self.mini = mini
        self.rate = mini.media.get_output_audio_samplerate() or 16000
        audio = getattr(mini.media, "audio", None)
        # Depuis un PC (WebRTC), le son envoyé en continu se perd parfois : on envoie plutôt
        # un fichier WAV que le robot joue lui-même.
        self.remote = type(audio).__name__ == "GstWebRTCClient"
        mini.media.start_playing()

    def _play_remote(self, data: np.ndarray) -> None:
        wav = Path(tempfile.gettempdir()) / "reachy_conteur.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes((data * 32767).astype(np.int16).tobytes())
        self.mini.media.play_sound(str(wav))
        if self._stop.wait(len(data) / self.rate + 0.1):
            self.mini.media.stop_playing()  # arrête aussi le fichier en cours côté robot

    def _play(self, clip: Clip) -> None:
        data = resample(np.clip(clip.samples * self.volume, -1, 1), clip.rate, self.rate)
        if self.remote:
            self._play_remote(data)
            return
        step = int(self.CHUNK_S * self.rate)
        t0 = time.monotonic()
        for i in range(0, len(data), step):
            if self._stop.is_set():
                break
            target = t0 + (i / self.rate) - self.LEAD_S
            delay = target - time.monotonic()
            if delay > 0 and self._stop.wait(delay):
                break
            self.mini.media.push_audio_sample(data[i:i + step])
        else:
            remaining = t0 + len(data) / self.rate - time.monotonic()
            if remaining > 0:
                self._stop.wait(remaining)
        if self._stop.is_set():
            audio = getattr(self.mini.media, "audio", None)
            if audio is not None and hasattr(audio, "clear_player"):
                audio.clear_player()


def make_speaker(cfg: dict, mini) -> Speaker:
    a = cfg.get("audio", {})
    out, vol = a.get("output", "robot"), float(a.get("volume", 1.0))
    if out == "robot" and mini is not None:
        try:
            return RobotSpeaker(mini, vol)
        except Exception as exc:
            log.warning("Haut-parleur du robot indisponible (%s) : sortie sur le PC.", exc)
            out = "local"
    if out in {"local", "robot"}:
        try:
            import sounddevice  # noqa: F401
            return LocalSpeaker(vol)
        except Exception as exc:
            log.warning("Sortie audio locale indisponible (%s) : texte seulement.", exc)
    return NullSpeaker()


# --------------------------------------------------------------------------------------
# Entrées micro + détection de parole (VAD par énergie, sans dépendance)
# --------------------------------------------------------------------------------------

class Microphone:
    rate = 16000

    def start(self) -> None: ...
    def stop(self) -> None: ...

    def read(self) -> np.ndarray | None:
        """Bloc mono float32 à 16 kHz (ou None)."""
        raise NotImplementedError

    FRAME = 480  # 30 ms : mesure régulière, quelle que soit la taille des blocs livrés par le micro
    PRE_ROLL = 17  # ~0,5 s gardées avant le début de la voix
    min_rms = 0.004  # en dessous, jamais considéré comme une voix
    keep_pending = False  # vrai : garder ce que le micro a capté depuis la dernière écoute

    def record_utterance(self, silence_s: float = 0.8, max_s: float = 10.0, start_timeout: float | None = None,
                         should_stop=None, on_voice=None) -> np.ndarray | None:
        """Attend une prise de parole puis enregistre jusqu'au silence. Les durées sont comptées dans le
        son lui-même, car le micro peut livrer d'un coup plusieurs secondes mises en attente.
        `on_voice` est appelé dès qu'une voix est détectée."""
        self.start()
        try:
            if not hasattr(self, "_noise"):
                self._noise: deque[float] = deque(maxlen=100)  # ~3 s, conservées d'une écoute à l'autre
            frames: list[np.ndarray] = []
            pre: deque[np.ndarray] = deque(maxlen=self.PRE_ROLL)
            recent: deque[bool] = deque(maxlen=5)
            rest = np.zeros(0, dtype=np.float32)
            voiced, quiet = False, 0
            t0 = last_data = time.monotonic()
            while True:
                if should_stop is not None and should_stop():
                    return None
                block = self.read()
                now = time.monotonic()
                if not voiced and start_timeout is not None and now - t0 > start_timeout:
                    return None
                if block is None or len(block) == 0:
                    if voiced and now - last_data > 2.0:  # micro coupé : on garde ce qu'on a
                        return np.concatenate(frames).astype(np.float32)
                    time.sleep(0.01)
                    continue
                last_data = now
                rest = np.concatenate([rest, block])
                while len(rest) >= self.FRAME:
                    frame, rest = rest[:self.FRAME], rest[self.FRAME:]
                    rms = float(np.sqrt(np.mean(frame ** 2)))
                    # bruit de fond = les moments les plus calmes, pour qu'une voix ne le fasse pas monter
                    floor = float(np.percentile(self._noise, 20)) if self._noise else 0.0
                    if voiced:
                        frames.append(frame)
                        quiet = 0 if rms > max(self.min_rms * 0.7, floor * 1.8) else quiet + 1
                        seconds = self.FRAME / self.rate
                        if quiet * seconds > silence_s or len(frames) * seconds > max_s:
                            return np.concatenate(frames).astype(np.float32)
                        continue
                    pre.append(frame)
                    recent.append(len(self._noise) >= 10 and rms > max(self.min_rms, floor * 2.5))
                    self._noise.append(rms)
                    if sum(recent) >= 3:  # 3 trames sur 5 : un dé qui roule une fois ne suffit pas
                        voiced = True
                        frames.extend(pre)
                        if on_voice is not None:
                            on_voice()
        finally:
            self.stop()


class LocalMicrophone(Microphone):
    def __init__(self) -> None:
        import sounddevice as sd

        self._sd = sd
        self._stream = None
        self._buf: list[np.ndarray] = []
        self._lock = threading.Lock()

    def _cb(self, indata, frames, t, status) -> None:
        with self._lock:
            self._buf.append(indata[:, 0].copy())

    def start(self) -> None:
        if self._stream is None:
            self._buf = []
            self._stream = self._sd.InputStream(samplerate=self.rate, channels=1, dtype="float32",
                                                blocksize=1024, callback=self._cb)
            self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def read(self) -> np.ndarray | None:
        with self._lock:
            if not self._buf:
                return None
            data, self._buf = np.concatenate(self._buf), []
        return data


class RobotMicrophone(Microphone):
    def __init__(self, mini) -> None:
        self.mini = mini
        self.src_rate = mini.media.get_input_audio_samplerate() or 16000
        self._started = False

    def start(self) -> None:
        if not self._started:
            self.mini.media.start_recording()
            self._started = True
            return
        if self.keep_pending:
            return
        # Le micro reste ouvert : on jette ce qu'il a capté pendant que Reachy parlait.
        for _ in range(400):
            s = self.mini.media.get_audio_sample()
            if s is None or len(s) == 0:
                break

    def stop(self) -> None:
        """Ne rien arrêter : sur le robot, micro et haut-parleur partagent le même pipeline, et
        `stop_recording()` rendrait Reachy muet pour toutes les phrases suivantes."""

    def read(self) -> np.ndarray | None:
        s = self.mini.media.get_audio_sample()
        if s is None or len(s) == 0:
            return None
        mono = s.mean(axis=1) if s.ndim == 2 else s
        return resample(mono.astype(np.float32), self.src_rate, self.rate)


def make_microphone(cfg: dict, mini) -> Microphone | None:
    src = cfg.get("audio", {}).get("input", "local")
    try:
        if src == "robot" and mini is not None:
            return RobotMicrophone(mini)
        return LocalMicrophone()
    except Exception as exc:
        log.warning("Micro indisponible (%s).", exc)
        return None
