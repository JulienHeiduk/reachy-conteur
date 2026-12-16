"""Le Conteur : applique les règles de lecture du livre et met en scène les paragraphes."""

from __future__ import annotations

import copy
import logging
import random
import textwrap
import threading
import time
import zlib
from concurrent.futures import Future
from pathlib import Path

from .audio import NullSpeaker, Speaker
from .director import HOST, NARRATOR, Cue, goto_question, speakable, stage
from .intents import Intent, IntentParser
from .models import Book, Chapter, Section
from .robot import MOODS, Body, Look
from .state import GameState, Pending
from .tts import TTS

log = logging.getLogger(__name__)

PENDING_FRESH_S = 60.0  # après ce délai, un « oui » entre joueurs n'est plus une réponse à Reachy
ADDRESSED_S = 12.0  # après un simple « Reachy ? », la phrase suivante lui est destinée
STORY_INTENTS = {"location", "section", "event", "encounter", "victory", "cinematic", "yes"}

ICONS = {NARRATOR: "📖", HOST: "🤖"}


class Storyteller:
    def __init__(self, book: Book, cfg: dict, body: Body, speaker: Speaker, tts: TTS, listener=None, llm=None,
                 state: GameState | None = None, mini=None) -> None:
        self.book, self.cfg, self.body, self.speaker, self.tts = book, cfg, body, speaker, tts
        self.listener, self.llm, self.mini = listener, llm, mini
        rules = cfg.get("rules", {})
        self.strict = bool(rules.get("strict", True))
        self.read_rules = bool(rules.get("read_rules", True))
        self.list_on_arrival = bool(rules.get("list_actions_on_arrival", True))
        self.heroes_by_players = rules.get("heroes", "robot") == "players"
        self.save_path = Path(cfg.get("book", {}).get("save", "data/partie.json"))
        self.state = state if state is not None else GameState()
        self.parser = IntentParser(book, cfg.get("listen", {}).get("wake_words", []))
        self.listen_mode = cfg.get("listen", {}).get("mode", "keyboard")
        self.react_to_keywords = cfg.get("listen", {}).get("react", "keywords") == "keywords"
        self.on_ignored = None  # rappel facultatif (texte) : phrase entendue mais laissée aux joueurs
        self.on_line = None  # rappel facultatif (rôle, texte), pour la page web
        self._skip = threading.Event()
        self._undo: GameState | None = None
        self._asked_at = 0.0
        self._addressed_until = 0.0
        # Événements jamais cités par un autre paragraphe (ex. jackpot du casino, renvoyé par
        # une illustration) : toujours accessibles.
        self.referenced_events = {e for ch in book.chapters for s in ch.sections for e in s.gotos}

    # ==================================================================================
    # Voix + corps
    # ==================================================================================
    def _look_for(self, role: str) -> tuple[Look, tuple[float, float]]:
        chars = self.cfg.get("characters", {})
        entry = chars.get(role, {}) or {}
        default_look = {NARRATOR: "narrateur", HOST: "meneur", "BAST": "bast", "EDEL": "edel"}.get(role, "pnj")
        spot = (self.cfg.get("table", {}) or {}).get(entry.get("look", default_look), {}) or {}
        yaw, pitch = float(spot.get("yaw", 0)), float(spot.get("pitch", 0))
        if entry.get("look", default_look) == "pnj":
            yaw += (zlib.crc32(role.encode()) % 21) - 10  # chaque PNJ a « sa » place
        mood = MOODS.get(entry.get("mood", "calm"), MOODS["calm"])
        return Look(yaw=yaw, pitch=pitch), mood

    def say(self, text: str, role: str = HOST, gestures: list[str] | None = None, style: str | None = None) -> bool:
        spoken, _ = speakable(text)
        return self.perform([Cue(role=role, text=spoken, display=text, style=style, gestures=gestures or [])])

    def perform(self, cues: list[Cue]) -> bool:
        """Joue une suite de répliques. Retourne False si interrompu (Ctrl+C ou `skip()`)."""
        self._skip.clear()
        futures: list[Future | None] = []
        for c in cues:
            if c.is_hero:
                futures.append(None)
            else:
                futures.append(self.tts.prefetch(c.text, self.tts.voice_for(c.role), c.style))
        try:
            for cue, fut in zip(cues, futures, strict=True):
                if self._skip.is_set():
                    raise KeyboardInterrupt
                look, mood = self._look_for(cue.role)
                self.body.pose(look, mood, duration=0.5)
                self._print(cue)
                if cue.is_hero:
                    self._wait_for_player(cue)
                    continue
                try:
                    clip = fut.result()  # type: ignore[union-attr]
                except Exception as exc:
                    log.error("Synthèse vocale impossible (%s) : %s", cue.role, exc)
                    continue
                for g in cue.gestures:
                    self.body.gesture(g)
                if self._skip.is_set():
                    raise KeyboardInterrupt
                self.speaker.play(clip)
                if cue.pause_after and not isinstance(self.speaker, NullSpeaker):
                    time.sleep(cue.pause_after)
            return True
        except KeyboardInterrupt:
            self.speaker.stop()
            self.body.clear()
            for f in futures:
                if f is not None:
                    f.cancel()
            print("\n   ⏭️  (passé)")
            return False

    def skip(self) -> None:
        """Interrompt la lecture en cours (appelable depuis un autre fil)."""
        self._skip.set()
        self.speaker.stop()

    def _print(self, cue: Cue) -> None:
        if self.on_line:
            self.on_line(cue.role, cue.display)
        icon = ICONS.get(cue.role, "🗣️")
        who = "" if cue.role in ICONS else f"{cue.role.title() if cue.role != '?' else '???'} : "
        wrap = textwrap.fill(f"{icon} {who}{cue.display}", width=100, subsequent_indent="     ")
        print(wrap)

    def _wait_for_player(self, cue: Cue) -> None:
        print(f"     👉 À {cue.role.title()} de lire sa réplique !")
        mic = getattr(self.listener, "mic", None)
        if self.listen_mode == "auto" and mic is not None:
            mic.record_utterance(start_timeout=15.0, silence_s=1.0, max_s=20.0, should_stop=self._skip.is_set)
        else:
            try:
                input("     (Entrée quand c'est lu) ")
            except EOFError:
                pass

    # ==================================================================================
    # Règles du livre
    # ==================================================================================
    def arrive(self, ch: Chapter) -> None:
        if ch.kind == "boss":
            return self.encounter(ch.boss_number or 0)
        first = self.state.visit(ch.id)
        self.state.boss, self.state.pending = None, None
        self.body.gesture("look_around")
        cine = ch.cinematic
        if first and cine is not None:
            self.say(f"{ch.title} !", gestures=[])
            self.play_section(ch, cine)
        else:
            self.say(f"Vous êtes de retour : {ch.title}." if not first else f"Vous arrivez : {ch.title}.")
        if self.list_on_arrival and self.state.pending is None:
            self.list_actions(short=True)
        self._save()

    def play_section(self, ch: Chapter, sec: Section, force: bool = False, confirmed: bool = False) -> None:
        st = self.state
        if self.strict and not force:
            if sec.kind == "cinematic" and sec.id in st.read:
                self.say("La cinématique de ce lieu ne se joue qu'une seule fois, et vous l'avez déjà vue. "
                         "Dites « répète » juste après une lecture si vous l'avez manquée.")
                return
            if sec.once and sec.id in st.read:
                self.say("Ce paragraphe ne peut être lu qu'une seule fois, et c'est déjà fait.")
                return
            if sec.condition and not confirmed and sec.trigger is None:
                cond, _ = speakable(sec.condition)
                cond = cond.rstrip(" .")
                if cond.lower().startswith("si "):
                    q = f"Ce passage se lit seulement {cond[0].lower()}{cond[1:]}. C'est bien le cas ?"
                else:
                    q = f"Condition de lecture : {cond[0].lower()}{cond[1:]}. C'est bon pour vous ?"
                st.pending = Pending("confirm", q, section_id=sec.id)
                self.say(q, gestures=["think"])
                return
        if ch.kind == "boss":
            st.boss = ch.id
        elif st.current != ch.id:
            st.current = ch.id
            if ch.id not in st.visited:
                st.visited.append(ch.id)
        st.pending = None
        completed = self.perform(stage(sec.lines, self.read_rules, self.heroes_by_players))
        st.mark_read(sec.id)
        st.unlock(sec.gotos)
        if completed and sec.gotos:
            last = next(ln for ln in reversed(sec.lines) if ln.kind == "goto")
            _, question = goto_question(last)
            st.pending = Pending("goto", question, event=last.event)
            self.say(question, gestures=["listen"])
        self._save()

    def event(self, n: int) -> None:
        found = self.book.event(n)
        if not found:
            self.say(f"Je ne trouve pas d'événement {n} dans le livre.", gestures=["confused"])
            return
        ch, sec = found
        if self.strict and n in self.referenced_events and n not in self.state.unlocked_events:
            self.say(f"L'événement {n} n'est pas encore accessible : un autre paragraphe doit d'abord vous y envoyer.",
                     gestures=["shake"])
            return
        self.play_section(ch, sec, confirmed=True)

    def encounter(self, n: int) -> None:
        ch = self.book.boss(n)
        if ch is None:
            self.say(f"La rencontre {n} n'a pas de scène spéciale dans le livre. Bon combat !", gestures=["battle"])
            return
        sec = next((s for s in ch.sections if s.trigger == "encounter"), None)
        self.state.boss = ch.id
        if sec is None:
            self.say("Bon combat !", gestures=["battle"])
            return
        if self.strict and sec.id in self.state.read:
            self.say("Cette scène a déjà été jouée. Bon combat !", gestures=["battle"])
            return
        self.body.gesture("battle")
        self.play_section(ch, sec, confirmed=True)

    def victory(self, section_id: str | None = None, number: int | None = None) -> None:
        target: tuple[Chapter, Section] | None = None
        if section_id:
            target = self.book.find_section(section_id)
        else:
            ch = self.book.boss(number) if number else (self.book.chapter(self.state.boss) if self.state.boss else None)
            if ch:
                sec = next((s for s in ch.sections if s.trigger == "victory" and s.id not in self.state.read), None)
                target = (ch, sec) if sec else None
        if not target:
            self.say("Bravo pour cette victoire ! Le livre n'a pas de scène pour ce combat.", gestures=["smile"])
            return
        if self.strict and target[1].id in self.state.read:
            self.say("Cette victoire a déjà été racontée. Bravo quand même !", gestures=["smile"])
            return
        self.play_section(*target, confirmed=True)

    def list_actions(self, short: bool = False) -> None:
        ch = self.book.chapter(self.state.current) if self.state.current else None
        if ch is None:
            self.say("Dites-moi d'abord où vous êtes, par exemple : on arrive à la tour de Babelico.")
            return
        items = []
        for s in ch.actions:
            if s.once and s.id in self.state.read:
                continue
            items.append(s.title[0].lower() + s.title[1:] + (" (sous condition)" if s.condition else ""))
        if not items:
            if not short:
                self.say("Il n'y a pas d'autre paragraphe à lire ici. Bonne exploration !")
            return
        joined = items[0] if len(items) == 1 else ", ".join(items[:-1]) + " ou " + items[-1]
        self.say(f"Ici, vous pouvez choisir : {joined}.")

    # ==================================================================================
    # Boucle de jeu
    # ==================================================================================
    def handle(self, utterance: str) -> bool:
        """Traite une demande. Retourne False pour quitter."""
        intent = self.parser.parse(utterance, self.state)
        if intent.name == "unknown" and self.llm is not None:
            intent = self._route_with_llm(utterance) or intent
        log.debug("Intent : %s", intent)
        return self.dispatch(intent)

    def dispatch(self, it: Intent) -> bool:
        st = self.state
        name = it.name
        if name in STORY_INTENTS:
            self._undo = copy.deepcopy(st)
        if name == "undo":
            if self._undo is None:
                self.say("Il n'y a rien à annuler.")
            else:
                self.state, self._undo = self._undo, None
                self.say("C'est annulé, on fait comme si je n'avais rien dit.", gestures=["nod"])
            self._save()
            return True
        if name == "quit":
            self.say("Fin de la séance ! Votre progression est sauvegardée. À bientôt, aventuriers.", gestures=["bow"])
            self._save()
            return False
        if name == "wake":
            self.body.gesture("listen")
            self.say("Oui ?")
            self._addressed_until = time.monotonic() + ADDRESSED_S
        elif name == "yes" and st.pending:
            p = st.pending
            st.pending = None
            if p.kind == "goto" and p.event is not None:
                self.event(p.event)
            elif p.kind == "confirm" and p.section_id:
                found = self.book.find_section(p.section_id)
                if found:
                    self.play_section(*found, confirmed=True)
            elif p.kind == "clarify":
                st.pending = p
                self.say(p.question)
        elif name == "no" and st.pending:
            st.pending = None
            self.say("D'accord, on laisse ça de côté.", gestures=["nod"])
        elif name == "location" and it.chapter_id:
            st.pending = None
            ch = self.book.chapter(it.chapter_id)
            if ch:
                self.arrive(ch)
        elif name == "clarify":
            titles = [self.book.chapter(c).title for c in it.options if self.book.chapter(c)]
            q = "Lequel ? " + (", ".join(titles[:-1]) + " ou " + titles[-1] if len(titles) > 1 else titles[0]) + " ?"
            st.pending = Pending("clarify", q, options=it.options)
            self.say(q, gestures=["think"])
        elif name == "section" and it.section_id:
            found = self.book.find_section(it.section_id)
            if found:
                self.play_section(*found)
        elif name == "cinematic":
            ch = self.book.chapter(st.current) if st.current else None
            if ch and ch.cinematic:
                self.play_section(ch, ch.cinematic)
            else:
                self.say("Il n'y a pas de cinématique ici.")
        elif name == "event" and it.number is not None:
            self.event(it.number)
        elif name == "encounter" and it.number is not None:
            self.encounter(it.number)
        elif name == "victory":
            self.victory(it.section_id, it.number)
        elif name == "repeat":
            found = self.book.find_section(st.last_section) if st.last_section else None
            if found:
                self.play_section(*found, force=True)
            else:
                self.say("Je n'ai encore rien lu !")
        elif name == "dice":
            self.roll(*(it.dice or (1, 6)))
        elif name == "list":
            self.list_actions()
        elif name == "where":
            ch = self.book.chapter(st.current) if st.current else None
            self.say(f"Vous êtes à : {ch.title}." if ch else "Vous n'êtes encore nulle part. Où arrivez-vous ?")
        elif name == "help":
            self.say("Dites-moi où vous arrivez, par exemple « on arrive au lac Maho ». "
                     "Ensuite, demandez un paragraphe du lieu, comme « on parle aux habitants », "
                     "ou un événement : « événement 3 ». Pour un boss : « on révèle la rencontre 2 », "
                     "puis « on a vaincu Gonos ». Je peux aussi lancer les dés, répéter, "
                     "ou vous dire ce qu'il y a à faire ici. Si je me trompe, dites « annule ».")
        elif name == "question":
            self.answer(it.text)
        elif name == "stop":
            pass
        else:
            self.body.gesture("confused")
            if st.pending:
                self.say(st.pending.question)
            else:
                self.say("Je n'ai pas compris. Dites par exemple : « on arrive au lac Maho », "
                         "« qu'est-ce qu'on peut faire ? » ou « événement 3 ».")
        self._save()
        return True

    def roll(self, count: int, faces: int) -> None:
        self.body.gesture("dice")
        values = [random.randint(1, faces) for _ in range(count)]
        if count == 1:
            self.say(f"{values[0]} !", gestures=["nod"])
        else:
            listed = ", ".join(map(str, values[:-1])) + f" et {values[-1]}"
            self.say(f"{listed}. Total : {sum(values)} !", gestures=["nod"])

    def answer(self, question: str) -> None:
        if self.llm is None:
            self.say("Bonne question… mais je ne suis qu'un conteur : je ne raconte que ce que dit le livre !",
                     gestures=["smile"])
            return
        self.body.gesture("think")
        reply = self.llm.answer(question, self.transcript())
        self.say(reply or "Hmm… l'histoire ne l'a pas encore révélé.", role=NARRATOR)

    def transcript(self) -> str:
        out = []
        for sid in self.state.read:
            found = self.book.find_section(sid)
            if not found:
                continue
            ch, sec = found
            out.append(f"## {ch.title} — {sec.title}")
            for ln in sec.lines:
                out.append(f"{ln.speaker}: {ln.text}" if ln.speaker else ln.text)
        return "\n".join(out)

    def _route_with_llm(self, utterance: str) -> Intent | None:
        ch = self.book.chapter(self.state.current) if self.state.current else None
        ctx = {
            "lieu_actuel": ch.title if ch else None,
            "lieux": {c.id: c.title for c in self.book.chapters if c.kind == "location"},
            "paragraphes_du_lieu": {s.id: s.title for s in (ch.sections if ch else []) if s.kind in {"action", "cinematic"}},
            "evenements_debloques": self.state.unlocked_events,
            "boss": {c.boss_number: c.title for c in self.book.chapters if c.kind == "boss"},
        }
        r = self.llm.route(utterance, ctx)
        intent, target = r.get("intent"), r.get("target")
        if intent == "location" and self.book.chapter(str(target)):
            return Intent("location", utterance, chapter_id=str(target))
        if intent == "section" and self.book.find_section(str(target)):
            return Intent("section", utterance, section_id=str(target))
        if intent in {"event", "encounter"} and str(target).isdigit():
            return Intent(intent, utterance, number=int(target))
        if intent == "victory":
            return Intent("victory", utterance, number=int(target) if str(target).isdigit() else None)
        if intent == "dice":
            return Intent("dice", utterance, dice=(int(target) if str(target).isdigit() else 1, 6))
        if intent in {"list", "where", "repeat", "help", "question"}:
            return Intent(intent, utterance)
        return None

    def _save(self) -> None:
        try:
            self.state.save(self.save_path)
        except OSError as exc:
            log.debug("Sauvegarde impossible : %s", exc)

    # ----------------------------------------------------------------------------------
    def greet(self) -> None:
        ch = self.book.chapter(self.state.current) if self.state.current else None
        self.body.pose(Look(0, -2), MOODS["energetic"])
        if ch:
            self.say(f"Reprenons l'aventure ! Vous étiez à : {ch.title}.", gestures=["smile"])
            if self.state.pending:
                self.say(self.state.pending.question)
        else:
            self.say("Bonjour, aventuriers ! Je suis Reachy, votre conteur. "
                     "Dites-moi où vous arrivez, par exemple : « on arrive à la tour de Babelico ».",
                     gestures=["smile"])

    def react(self, heard: str) -> bool:
        """Écoute continue : décide si une phrase entendue à la table concerne Reachy.
        Retourne False pour quitter."""
        now = time.monotonic()
        _, woken = self.parser.strip_wake_word(heard)
        if woken or now < self._addressed_until:
            self._addressed_until = 0.0
            keep = self.handle(heard)
        else:
            fresh = self.state.pending is not None and now - self._asked_at < PENDING_FRESH_S
            it = self.parser.spontaneous(heard, self.state, expect_answer=fresh) if self.react_to_keywords else None
            if it is None and fresh and not self.react_to_keywords:
                it = self.parser.parse(heard, self.state)
                it = it if it.name in {"yes", "no"} else None
            if it is None:
                log.debug("Ignoré : %s", heard)
                if self.on_ignored:
                    self.on_ignored(heard)
                return True  # les joueurs discutent entre eux
            keep = self.dispatch(it)
        if self.state.pending is not None:
            self._asked_at = time.monotonic()
        return keep

    def run(self, stop_event: threading.Event | None = None) -> None:
        self.greet()
        if self.state.pending is not None:
            self._asked_at = time.monotonic()
        while not (stop_event is not None and stop_event.is_set()):
            try:
                heard = self.listener.next()
            except KeyboardInterrupt:
                heard = "au revoir"
            if not heard:
                continue
            typed = getattr(self.listener, "last_was_typed", False)
            proceed = self.react if self.listen_mode == "auto" and not typed else self.handle
            if not proceed(heard):
                break
