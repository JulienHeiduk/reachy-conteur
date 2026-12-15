"""Ligne de commande : `reachy-conteur <commande>`."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import load_config

log = logging.getLogger("reachy_conteur")


def _book_path(cfg: dict) -> Path:
    return Path(cfg.get("book", {}).get("json", "data/livre.json"))


def _load_book(cfg: dict):
    from .models import Book

    p = _book_path(cfg)
    if not p.exists():
        sys.exit(f"❌ {p} introuvable. Lancez d'abord : reachy-conteur parse")
    return Book.from_json(p)


# ------------------------------------------------------------------------------------------
def cmd_parse(args, cfg) -> None:
    from .parser import parse_pdf, summarize

    if args.pdf:
        book = parse_pdf(args.pdf)
    else:
        import tempfile

        from .fetch import OFFICIAL_URL, download_book

        print(f"⬇️  {OFFICIAL_URL}")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / Path(OFFICIAL_URL).name
            path.write_bytes(download_book())
            book = parse_pdf(path)
    out = Path(args.output) if args.output else _book_path(cfg)
    book.to_json(out)
    print(summarize(book))
    print(f"\n✅ Livre structuré enregistré dans {out}")


def cmd_info(args, cfg) -> None:
    from .parser import summarize

    print(summarize(_load_book(cfg)))


def cmd_cast(args, cfg) -> None:
    from .tts import resolve_voice

    book = _load_book(cfg)
    backend = args.backend or cfg["tts"]["backend"]
    print(f"Distribution ({backend}) :")
    for name in ["NARRATEUR", "MENEUR", *book.speakers.keys()]:
        v = resolve_voice(cfg, name, backend)
        n = book.speakers.get(name, "")
        print(f"  {name:14s} {str(n):>4s}  {dict(v)}")


def _build(args, cfg, need_audio: bool = True):
    from .audio import NullSpeaker, make_microphone, make_speaker
    from .robot import ConsoleBody, connect_reachy
    from .tts import TTS

    if args.text:
        cfg["tts"]["backend"] = "silent"
        cfg["listen"]["mode"] = "keyboard"
        cfg["robot"]["enabled"] = False
    if getattr(args, "sim", False):
        cfg["robot"]["enabled"] = False
    cfg["_verbose"] = args.verbose
    mini, body = connect_reachy(cfg)
    if isinstance(body, ConsoleBody):
        print("🧪 Mode simulation : aucun robot connecté (les gestes s'affichent avec -v).")
    speaker = NullSpeaker() if args.text or not need_audio else make_speaker(cfg, mini)
    tts = TTS(cfg)
    mic = None if cfg["listen"]["mode"] == "keyboard" else make_microphone(cfg, mini)
    return mini, body, speaker, tts, mic


def cmd_play(args, cfg) -> None:
    from .game import Storyteller
    from .llm import LLM
    from .state import GameState
    from .stt import Listener, Transcriber, vocabulary

    if args.listen:
        cfg["listen"]["mode"] = args.listen
    book = _load_book(cfg)
    mini, body, speaker, tts, mic = _build(args, cfg)
    save = Path(cfg["book"].get("save", "data/partie.json"))
    state = GameState() if args.new else GameState.load(save)

    stt = None
    lcfg = cfg["listen"]
    if lcfg["mode"] != "keyboard" and mic is not None:
        try:
            print("⏳ Chargement de la reconnaissance vocale…")
            stt = Transcriber(lcfg.get("stt_model", "small"), lcfg.get("stt_device", "cpu"), vocabulary(book))
        except Exception as exc:
            log.warning("faster-whisper indisponible (%s) : mode clavier.", exc)
    listener = Listener(lcfg["mode"], mic, stt, lcfg.get("silence_seconds", 0.8), lcfg.get("max_seconds", 10),
                        on_listen=lambda: body.gesture("listen"), on_think=lambda: body.gesture("think"))
    llm = LLM(cfg) if cfg.get("llm", {}).get("enabled") else None
    teller = Storyteller(book, cfg, body, speaker, tts, listener=listener, llm=llm, state=state, mini=mini)
    if mini is not None and cfg["robot"].get("wake_up", True):
        try:
            mini.wake_up()
        except Exception as exc:
            log.debug("wake_up : %s", exc)
    print("\n📚 Reachy Conteur — Ctrl+C pendant une lecture pour la passer, « au revoir » pour quitter.\n")
    try:
        teller.run()
    finally:
        body.settle(3)
        if mini is not None:
            try:
                mini.goto_sleep()
            except Exception:
                pass
            mini.__exit__(None, None, None)
        body.close()


def cmd_say(args, cfg) -> None:
    from .director import speakable

    _, body, speaker, tts, _ = _build(args, cfg)
    text, _ = speakable(args.text_to_say)
    role = args.role.upper()
    v = tts.voice_for(role)
    print(f"🔊 {role} ({dict(v)}) : {text}")
    speaker.play(tts.synth(text, v, args.style))
    body.close()


def cmd_send_voices(args, cfg) -> None:
    """Prépare les voix sur ce PC et les envoie à l'application installée sur le robot."""
    import requests

    from .rehearsal import all_lines
    from .robot import _ipv4
    from .tts import TTS

    host, _, port = (args.host or cfg["robot"].get("host", "reachy-mini.local")).partition(":")
    base = f"http://{_ipv4(host)}:{port or 8042}/api/voices"
    cfg["rules"]["heroes"] = "robot"  # le robot dira lui-même ce dont il a besoin
    tts = TTS(cfg)
    jobs = all_lines(_load_book(cfg), cfg, tts)

    def call(method: str, url: str, **kw):
        for left in (2, 1, 0):
            try:
                r = requests.request(method, url, timeout=30, **kw)
                break
            except requests.RequestException as exc:
                if not left:
                    raise SystemExit(f"Reachy ne répond pas ({exc}). L'application est-elle lancée ?") from exc
        if not r.ok:
            raise SystemExit(f"Reachy a répondu {r.status_code} : {r.text[:200]}. "
                             "Vérifiez que l'application est à jour et que le livre est chargé.")
        return r.json()

    wanted = call("GET", base)["missing"]
    todo = [n for n in wanted if n in jobs]
    print(f"📤 {len(todo)} phrases à envoyer…")
    for i, name in enumerate(todo, 1):
        tts.synth(*jobs[name])
        if (tts.cache_dir / name).exists():
            call("POST", f"{base}/{name}", data=(tts.cache_dir / name).read_bytes())
        if i % 50 == 0 or i == len(todo):
            print(f"   {i}/{len(todo)}")
    left = len(call("GET", base)["missing"])
    print("✅ Reachy a toutes ses voix." if not left else f"⚠️  {left} phrases restent à préparer par le robot.")


def cmd_prerender(args, cfg) -> None:
    from .rehearsal import all_lines
    from .tts import TTS

    tts = TTS(cfg)
    jobs = [tts.prefetch(*job) for job in all_lines(_load_book(cfg), cfg, tts).values()]
    print(f"⏳ Pré-synthèse de {len(jobs)} répliques ({cfg['tts']['backend']})…")
    errors = 0
    for i, j in enumerate(jobs, 1):
        try:
            j.result()
        except Exception as exc:
            errors += 1
            log.warning("%s", exc)
        if i % 25 == 0 or i == len(jobs):
            print(f"   {i}/{len(jobs)}")
    print(f"✅ Terminé ({errors} erreur(s)). Les lectures seront instantanées pendant la partie.")


def cmd_moves(args, cfg) -> None:
    import time

    from .robot import GESTURES, MOODS, Look

    args.text = False
    cfg["audio"]["output"] = "none"
    cfg["audio"]["input"] = "local"
    _, body, *_ = _build(args, cfg, need_audio=False)
    for spot in ["narrateur", "meneur", "bast", "edel", "pnj"]:
        t = cfg["table"][spot]
        print(f"👀 regard : {spot}")
        body.pose(Look(t["yaw"], t["pitch"]), MOODS["calm"], 0.8)
        body.settle()
        time.sleep(0.6)
    for mood, ant in MOODS.items():
        print(f"📡 humeur : {mood}")
        body.pose(Look(0, 0), ant, 0.6)
        body.settle()
        time.sleep(0.4)
    for name in (args.only or GESTURES):
        print(f"🎭 geste : {name}")
        body.pose(Look(0, 0), MOODS["calm"], 0.4)
        body.gesture(name)
        body.settle()
        time.sleep(0.5)
    body.close()


def cmd_reset(args, cfg) -> None:
    p = Path(cfg["book"].get("save", "data/partie.json"))
    if p.exists():
        p.unlink()
    print("🧹 Nouvelle partie : progression effacée.")


# ------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="reachy-conteur", description="Reachy Mini, conteur de livre d'aventure.")
    ap.add_argument("-c", "--config", help="fichier de configuration (défaut : ./config.yaml)")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="extraire la structure du PDF vers JSON")
    p.add_argument("pdf", nargs="?", help="votre PDF (par défaut : téléchargé sur le site officiel de Bôken)")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_parse)

    sub.add_parser("info", help="résumé du livre parsé").set_defaults(func=cmd_info)

    p = sub.add_parser("cast", help="voix attribuées à chaque personnage")
    p.add_argument("--backend")
    p.set_defaults(func=cmd_cast)

    p = sub.add_parser("play", help="lancer une partie")
    p.add_argument("--text", action="store_true", help="tout en texte : clavier, pas de son ni de robot")
    p.add_argument("--sim", action="store_true", help="sans robot (son sur le PC)")
    p.add_argument("--new", action="store_true", help="nouvelle partie")
    p.add_argument("--listen", choices=["keyboard", "ptt", "auto"])
    p.set_defaults(func=cmd_play)

    p = sub.add_parser("say", help="tester une voix")
    p.add_argument("text_to_say")
    p.add_argument("--as", dest="role", default="NARRATEUR")
    p.add_argument("--style")
    p.add_argument("--sim", action="store_true")
    p.set_defaults(func=cmd_say, text=False)

    sub.add_parser("prerender", help="pré-synthétiser toutes les répliques (cache)").set_defaults(func=cmd_prerender)

    p = sub.add_parser("send-voices", help="préparer les voix sur ce PC et les envoyer à l'app du robot")
    p.add_argument("--host", help="adresse du robot (défaut : celle de config.yaml)")
    p.set_defaults(func=cmd_send_voices)

    p = sub.add_parser("moves", help="démonstration des regards, humeurs et gestes")
    p.add_argument("only", nargs="*")
    p.add_argument("--sim", action="store_true")
    p.set_defaults(func=cmd_moves, text=False)

    sub.add_parser("reset", help="effacer la progression").set_defaults(func=cmd_reset)

    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    cfg = load_config(args.config)
    args.func(args, cfg)


if __name__ == "__main__":
    main()
