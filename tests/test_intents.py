import pytest

from reachy_conteur.intents import IntentParser
from reachy_conteur.state import GameState, Pending


@pytest.fixture
def parser(book):
    return IntentParser(book, ["reachy", "richie"])


@pytest.mark.parametrize("text,name,target", [
    ("Reachy, on arrive au village Pomme", "location", "village-pomme"),
    ("on entre dans la grotte de Pomme", "location", "grotte-de-pomme"),
    ("on va au lac Bleu", "location", "lac-bleu"),
    ("le lac", "location", "lac-bleu"),
    ("on parle aux habitants", "section", "village-pomme/parler-avec-les-habitants"),
    ("on examine le puits", "section", "village-pomme/examiner-le-puits"),
])
def test_places_and_sections(parser, text, name, target):
    it = parser.parse(text, GameState(current="village-pomme"))
    assert it.name == name
    assert target in (it.chapter_id, it.section_id)


def test_ambiguous_place_asks(parser):
    it = parser.parse("on va à Pomme", GameState())
    assert it.name == "clarify"
    assert set(it.options) == {"village-pomme", "grotte-de-pomme"}


def test_clarify_answer(parser):
    st = GameState(pending=Pending("clarify", "?", options=["village-pomme", "grotte-de-pomme"]))
    assert parser.parse("la grotte", st).chapter_id == "grotte-de-pomme"


@pytest.mark.parametrize("text,number", [("événement 2", 2), ("lis l'évènement trois", 3), ("evenement un", 1)])
def test_events(parser, text, number):
    it = parser.parse(text, GameState())
    assert (it.name, it.number) == ("event", number)


@pytest.mark.parametrize("text,dice", [("lance deux dés", (2, 6)), ("jette un dé", (1, 6)), ("lance 3d6", (3, 6))])
def test_dice(parser, text, dice):
    it = parser.parse(text, GameState())
    assert it.name == "dice" and it.dice == dice


def test_boss(parser):
    st = GameState()
    assert parser.parse("on révèle la carte rencontre 3", st).name == "encounter"
    it = parser.parse("on a vaincu Grognard phase 2", st)
    assert it.name == "victory" and it.section_id == "boss-03/scene-speciale-3"


def test_yes_no_only_when_pending(parser):
    st = GameState()
    assert parser.parse("oui", st).name != "yes"
    st.pending = Pending("goto", "?", event=1)
    assert parser.parse("ouais vas-y", st).name == "yes"
    assert parser.parse("non merci", st).name == "no"


def test_noise_is_unknown(parser):
    assert parser.parse("blabla machin", GameState()).name == "unknown"


def test_misc(parser):
    st = GameState()
    assert parser.parse("on est où ?", st).name == "where"
    assert parser.parse("qu'est-ce qu'on peut faire ?", st).name == "list"
    assert parser.parse("répète", st).name == "repeat"
    assert parser.parse("au revoir", st).name == "quit"
    assert parser.parse("Reachy", st).name == "wake"
