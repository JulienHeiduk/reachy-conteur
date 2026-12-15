"""Réactions sans mot d'éveil : agir sur ce qui se passe, se taire quand les joueurs discutent."""

import pytest

from reachy_conteur.audio import NullSpeaker
from reachy_conteur.game import Storyteller
from reachy_conteur.intents import IntentParser
from reachy_conteur.robot import ConsoleBody
from reachy_conteur.state import GameState, Pending
from reachy_conteur.tts import TTS


@pytest.fixture
def parser(book):
    return IntentParser(book, ["reachy"])


@pytest.mark.parametrize("text,name,target", [
    ("On arrive au lac Bleu.", "location", "lac-bleu"),
    ("Bon, ok, on arrive au lac bleu !", "location", "lac-bleu"),
    ("Lac Bleu !", "location", "lac-bleu"),
    ("Je suis sur le lac bleu", "location", "lac-bleu"),
    ("On est dans la grotte de Pomme", "location", "grotte-de-pomme"),
    ("Pas mal. On va au lac Bleu.", "location", "lac-bleu"),
    ("On parle aux habitants", "section", "village-pomme/parler-avec-les-habitants"),
    ("On a vaincu Grognard phase 2 !", "victory", "boss-03/scene-speciale-3"),
])
def test_reacts(parser, text, name, target):
    it = parser.spontaneous(text, GameState(current="village-pomme"))
    assert it is not None and it.name == name
    assert target in (it.chapter_id, it.section_id)


@pytest.mark.parametrize("text", [
    "On ira au lac Bleu plus tard", "On va au lac Bleu ?", "On ne va pas au lac Bleu", "Il faut aller au lac Bleu",
    "Tu te souviens du lac Bleu, c'était bien", "On est bien au village Pomme", "Lance un dé", "Oui", "Répète",
    "J'ai gagné deux pièces", "Passe-moi les chips", "Au revoir", "On pourrait affronter Grognard",
    "Village Pomme, Grotte de Pomme, Lac Bleu",
])
def test_stays_silent(parser, text):
    assert parser.spontaneous(text, GameState(current="village-pomme")) is None


def test_boss_by_name(parser):
    assert parser.spontaneous("On affronte Grognard", GameState()).number == 3


def test_answer_only_when_expected(parser):
    st = GameState(pending=Pending("goto", "Voulez-vous goûter la tarte ?", event=1))
    assert parser.spontaneous("oui", st) is None
    assert parser.spontaneous("oui", st, expect_answer=True).name == "yes"
    assert parser.spontaneous("On goûte la tarte", st, expect_answer=True).name == "yes"
    assert parser.spontaneous("Passe-moi le sel", st, expect_answer=True) is None


def test_undo_restores_game(book, cfg, tmp_path):
    cfg["tts"]["cache_dir"], cfg["book"]["save"] = str(tmp_path / "c"), str(tmp_path / "p.json")
    cfg["listen"]["mode"] = "auto"
    t = Storyteller(book, cfg, ConsoleBody(), NullSpeaker(), TTS(cfg), state=GameState())
    t.react("On arrive au lac Bleu")
    assert t.state.current == "lac-bleu"
    t.react("Annule !")
    assert t.state.current is None and "lac-bleu/cinematique" not in t.state.read
    t.react("Reachy")  # interpellé : la phrase suivante est pour lui, même au conditionnel
    t.react("on pourrait aller au lac Bleu")
    assert t.state.current == "lac-bleu"
