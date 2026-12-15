"""Synthèse vocale multi-voix avec cache disque.

Backends :
* ``edge``   : voix neuronales Microsoft via `edge-tts` (gratuit, nécessite Internet) ;
* ``piper``  : 100 % hors ligne (`piper-tts`), variations de hauteur pour diversifier les rôles ;
* ``openai`` : `gpt-4o-mini-tts`, qui accepte des indications de jeu (« murmure », « en colère »…) ;
* ``silent`` : aucun son (tests, mode texte).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import threading
import wave
import zlib
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

import numpy as np

from .audio import Clip, resample

log = logging.getLogger(__name__)


class Voice(dict):
    """Paramètres de voix d'un personnage pour le backend actif (simple dict)."""


def resolve_voice(cfg: dict, speaker: str, backend: str) -> Voice:
    """Voix d'un personnage : configuration dédiée, sinon voix stable tirée du « pool »."""
    chars = cfg.get("characters", {})
    entry = chars.get(speaker) or chars.get(speaker.upper()) or {}
    v = Voice(entry.get(backend, {}) or {})
    if not v.get("voice"):
        gender = entry.get("gender", "m")
        pool = (cfg.get("voice_pool", {}).get(backend, {}) or {}).get(gender) or \
            (cfg.get("voice_pool", {}).get(backend, {}) or {}).get("m") or []
        if pool:
            pick = pool[zlib.crc32(speaker.encode()) % len(pool)]
            v = Voice({**(pick if isinstance(pick, dict) else {"voice": pick}), **v})
        # Variation légère et stable pour distinguer deux personnages qui partagent une voix
        if backend == "edge" and "pitch" not in v:
            v["pitch"] = f"{(zlib.crc32(speaker.encode()) % 9) - 4:+d}Hz"
        if backend == "piper" and "semitones" not in v:
            v["semitones"] = ((zlib.crc32(speaker.encode()) % 5) - 2) * 0.5
    return v


class TTS:
    def __init__(self, cfg: dict) -> None:
        t = cfg.get("tts", {})
        self.cfg = cfg
        self.backend = t.get("backend", "edge")
        self.cache_dir = Path(t.get("cache_dir", "data/cache/tts"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._pool = ThreadPoolExecutor(max_workers=3)
        self._impl = self._make_impl(t)

    def _make_impl(self, t: dict):
        if self.backend == "edge":
            return _EdgeTTS()
        if self.backend == "piper":
            return _PiperTTS(Path(t.get("piper_voices_dir", "voices")))
        if self.backend == "openai":
            return _OpenAITTS(t.get("openai_model", "gpt-4o-mini-tts"))
        return _SilentTTS()

    def voice_for(self, speaker: str) -> Voice:
        return resolve_voice(self.cfg, speaker, self.backend)

    # ---- synthèse avec cache -------------------------------------------------------
    def _key(self, text: str, voice: Voice, style: str | None) -> Path:
        h = hashlib.sha1(json.dumps([self.backend, text, voice, style], sort_keys=True, ensure_ascii=False)
                         .encode()).hexdigest()[:20]
        return self.cache_dir / f"{self.backend}-{h}.wav"

    def synth(self, text: str, voice: Voice, style: str | None = None) -> Clip:
        if self.backend == "silent" or not text.strip():
            return _SilentTTS().synth(text, voice, style)
        path = self._key(text, voice, style)
        if path.exists():
            return _read_wav(path)
        clip = self._impl.synth(text, voice, style)
        if voice.get("voice") in getattr(self._impl, "_missing", ()):
            return clip  # voix de remplacement : on réessaiera la vraie la prochaine fois
        _write_wav(path, clip)
        return clip

    def prefetch(self, text: str, voice: Voice, style: str | None = None) -> Future:
        return self._pool.submit(self.synth, text, voice, style)


# --------------------------------------------------------------------------------------
# Backends
# --------------------------------------------------------------------------------------

class _SilentTTS:
    def synth(self, text: str, voice: Voice, style: str | None) -> Clip:
        # durée approximative de lecture (≈ 15 caractères / s) pour un rythme réaliste
        return Clip(np.zeros(int(16000 * min(len(text) / 15.0, 30.0)), dtype=np.float32), 16000)


class _EdgeTTS:
    def __init__(self) -> None:
        import edge_tts  # noqa: F401  (vérifie la présence du module)
        import miniaudio  # noqa: F401

    def synth(self, text: str, voice: Voice, style: str | None) -> Clip:
        import edge_tts
        import miniaudio

        async def _run() -> bytes:
            com = edge_tts.Communicate(text, voice.get("voice", "fr-FR-HenriNeural"),
                                       rate=voice.get("rate", "+0%"), pitch=voice.get("pitch", "+0Hz"),
                                       volume=voice.get("volume", "+0%"))
            out = bytearray()
            async for chunk in com.stream():
                if chunk["type"] == "audio":
                    out.extend(chunk["data"])
            return bytes(out)

        mp3 = asyncio.run(_run())
        dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.FLOAT32, nchannels=1, sample_rate=24000)
        return Clip(np.asarray(dec.samples, dtype=np.float32), 24000)


def _download_piper_voice(name: str, folder: Path) -> None:
    """Récupère une voix (ex. fr_FR-upmc-medium) ; le fichier n'apparaît qu'une fois complet."""
    import shutil

    from huggingface_hub import hf_hub_download

    locale, voice, quality = name.split("-")
    folder.mkdir(parents=True, exist_ok=True)
    for ext in (".onnx.json", ".onnx"):  # le modèle en dernier : sa présence vaut « prêt »
        src = hf_hub_download("rhasspy/piper-voices",
                              f"{locale.split('_')[0]}/{locale}/{voice}/{quality}/{name}{ext}")
        tmp = folder / f"{name}{ext}.part"
        shutil.copyfile(src, tmp)
        tmp.replace(folder / f"{name}{ext}")


class VoiceUnavailable(RuntimeError):
    pass


class _PiperTTS:
    def __init__(self, voices_dir: Path) -> None:
        try:
            from piper import PiperVoice, SynthesisConfig
        except ImportError as exc:
            raise RuntimeError("Piper absent : pip install piper-tts") from exc
        self._PiperVoice, self._SynthesisConfig = PiperVoice, SynthesisConfig
        self.voices_dir = voices_dir
        self._loaded: dict[str, object] = {}
        self._lock = threading.Lock()
        self._missing: set[str] = set()

    def _load(self, name: str):
        if name not in self._loaded:
            model = self.voices_dir / f"{name}.onnx"
            if not model.exists():
                print(f"⬇️  Téléchargement de la voix {name} (une seule fois)…")
                try:
                    _download_piper_voice(name, self.voices_dir)
                except Exception as exc:
                    log.warning("Téléchargement de %s impossible (%s)", name, exc)
                    raise VoiceUnavailable(name) from exc
            self._loaded[name] = self._PiperVoice.load(str(model))
        return self._loaded[name]

    def synth(self, text: str, voice: Voice, style: str | None) -> Clip:
        with self._lock:  # plusieurs répliques sont préparées en parallèle
            return self._synth(text, voice)

    def _stand_in(self, voice: Voice) -> Voice:
        """Voix déjà présente, légèrement décalée, quand celle demandée n'a pas pu être téléchargée."""
        present = sorted(p.stem for p in self.voices_dir.glob("*.onnx") if p.stem not in self._missing)
        if not present:
            raise VoiceUnavailable("aucune voix Piper disponible")
        female = voice.get("speaker") == 0 or "siwis" in voice.get("voice", "")
        wanted = "siwis" if female else "tom"
        pick = next((p for p in present if wanted in p), present[0])
        shifted = {**voice, "voice": pick, "semitones": float(voice.get("semitones", 0)) + 1.5}
        shifted.pop("speaker", None)
        return Voice(shifted)

    def _synth(self, text: str, voice: Voice) -> Clip:
        name = voice.get("voice", "fr_FR-siwis-medium")
        if name in self._missing:
            voice = self._stand_in(voice)
        try:
            pv = self._load(voice.get("voice", "fr_FR-siwis-medium"))
        except VoiceUnavailable:
            self._missing.add(name)
            voice = self._stand_in(voice)
            pv = self._load(voice["voice"])
        # Hauteur : on synthétise plus lentement puis on accélère (rééchantillonnage) -> voix plus aiguë
        factor = 2 ** (float(voice.get("semitones", 0.0)) / 12.0)
        length_scale = (1.0 / float(voice.get("speed", 1.0))) * factor
        conf = self._SynthesisConfig(speaker_id=voice.get("speaker"), length_scale=length_scale)
        chunks = list(pv.synthesize(text, conf))
        rate = chunks[0].sample_rate if chunks else 22050
        audio = np.concatenate([c.audio_float_array for c in chunks]) if chunks else np.zeros(1, np.float32)
        if abs(factor - 1.0) > 1e-3:
            audio = resample(audio, int(rate * factor), rate)
        return Clip(audio.astype(np.float32), rate)


class _OpenAITTS:
    def __init__(self, model: str) -> None:
        from openai import OpenAI

        self.client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
        self.model = model

    def synth(self, text: str, voice: Voice, style: str | None) -> Clip:
        instructions = " ".join(x for x in [voice.get("style"), style] if x) or None
        kwargs = dict(model=self.model, voice=voice.get("voice", "alloy"), input=text, response_format="pcm")
        if instructions:
            kwargs["instructions"] = f"Parle en français. {instructions}"
        resp = self.client.audio.speech.create(**kwargs)
        pcm = np.frombuffer(resp.read(), dtype=np.int16).astype(np.float32) / 32768.0
        return Clip(pcm, 24000)


# --------------------------------------------------------------------------------------
# WAV (stdlib)
# --------------------------------------------------------------------------------------

def _write_wav(path: Path, clip: Clip) -> None:
    pcm = (np.clip(clip.samples, -1, 1) * 32767).astype(np.int16)
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(clip.rate)
        w.writeframes(pcm.tobytes())
    tmp.replace(path)


def _read_wav(path: Path) -> Clip:
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    return Clip(data, rate)
