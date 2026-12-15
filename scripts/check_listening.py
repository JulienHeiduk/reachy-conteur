"""Banc d'essai de l'écoute sur VOTRE livre : une voix de synthèse dit des phrases de joueurs,
Whisper les transcrit, et on vérifie la réaction (ou le silence) de Reachy.

    python scripts/check_listening.py [modèle_whisper]
"""

import sys
import time

from reachy_conteur.audio import resample
from reachy_conteur.config import load_config
from reachy_conteur.intents import IntentParser
from reachy_conteur.models import Book
from reachy_conteur.state import GameState
from reachy_conteur.stt import Transcriber, vocabulary
from reachy_conteur.tts import TTS, Voice

cfg = load_config()
book = Book.from_json(cfg["book"]["json"])
CASES = [(f"On arrive : {c.title}.", None, c.id) for c in book.chapters if c.kind == "location"] + [
    ("On va au lac Maho.", None, "lac-maho"),
    ("On entre dans la grotte de Borolo.", None, "grotte-de-borolo"),
    ("On est dans la pyramide.", None, "pyramide-de-kastera"),
    ("On plonge au fond du lac.", "lac-maho", "fond-du-lac"),
    ("On parle avec les habitants.", "village-ootoro", "village-ootoro/parler-avec-les-habitants"),
    ("On va à la bibliothèque.", "village-ootoro", "village-ootoro/aller-a-la-bibliotheque"),
    ("On lit la pancarte.", "chateau-de-leonie", "chateau-de-leonie/pancarte"),
    ("On parle au prêtre.", "temple-sifflant", "temple-sifflant/parler-au-pretre"),
    ("On entre dans la tente.", "tente", "tente/entrer-dans-la-tente"),
    ("On révèle la carte rencontre deux.", None, "encounter"),
    ("On a vaincu Gonos !", None, "boss-02/scene-speciale-2"),
    ("On affronte Inarisis.", None, "encounter"),
    ("On va à Babelico.", None, "clarify"),
    ("On ira au lac Maho plus tard.", None, None),
    ("Tu veux aller à la tour de Babelico ?", None, None),
    ("Je tente le coup avec mon épée.", None, None),
    ("J'ai perdu trois points de vie.", None, None),
    ("C'est à toi de jouer, lance les dés.", None, None),
    ("Il ne faut pas aller au temple sifflant.", None, None),
    ("On a tué deux monstres, ça fait cinq pièces d'or.", None, None),
]
tts, parser = TTS(cfg), IntentParser(book, cfg["listen"]["wake_words"])
stt = Transcriber(sys.argv[1] if len(sys.argv) > 1 else cfg["listen"]["stt_model"], "cpu", vocabulary(book))
bad, spent = 0, 0.0
for text, here, want in CASES:
    clip = tts.synth(text, Voice(voice="fr_FR-siwis-medium"))
    t0 = time.monotonic()
    heard = stt(resample(clip.samples, clip.rate, 16000))
    spent += time.monotonic() - t0
    it = parser.spontaneous(heard, GameState(current=here))
    got = None if it is None else (it.section_id or it.chapter_id or it.name)
    bad += got != want
    print(f"{'ok  ' if got == want else 'RATÉ'} {text!r} -> entendu {heard!r} -> {got}")
print(f"\n{len(CASES) - bad}/{len(CASES)} corrects, {spent / len(CASES):.1f} s par phrase")
