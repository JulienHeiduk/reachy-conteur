from reachy_conteur.audio import NullSpeaker
from reachy_conteur.game import Storyteller
from reachy_conteur.robot import ConsoleBody
from reachy_conteur.state import GameState
from reachy_conteur.tts import TTS


def make(book, cfg, tmp_path):
    cfg["tts"]["cache_dir"] = str(tmp_path / "cache")
    cfg["book"]["save"] = str(tmp_path / "partie.json")
    return Storyteller(book, cfg, ConsoleBody(), NullSpeaker(), TTS(cfg), state=GameState())


def test_cinematic_once_and_goto(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    t.handle("on arrive au village Pomme")
    st = t.state
    assert "village-pomme/cinematique" in st.read
    assert st.pending is not None and st.pending.event == 1
    assert 1 in st.unlocked_events
    t.handle("oui")
    assert "evenement-1" in st.read
    # la cinématique ne se rejoue pas
    n = len(st.read)
    t.handle("la cinématique")
    assert len(st.read) == n


def test_locked_and_free_events(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    t.handle("événement 1")  # cité par la cinématique, pas encore débloqué
    assert "evenement-1" not in t.state.read
    t.handle("événement 2")  # jamais cité : accessible
    assert "evenement-2" in t.state.read


def test_condition_needs_confirmation_and_once(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    t.handle("on arrive au village Pomme")
    t.handle("non")
    t.handle("on examine le puits")
    assert t.state.pending.kind == "confirm"
    t.handle("oui")
    assert "village-pomme/examiner-le-puits" in t.state.read
    t.state.read.remove("village-pomme/examiner-le-puits")
    t.state.read.append("village-pomme/examiner-le-puits")
    t.handle("on examine le puits")  # « une seule fois »
    assert t.state.pending is None


def test_boss_phases(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    t.handle("on révèle la carte rencontre 3")
    assert t.state.boss == "boss-03"
    t.handle("victoire !")
    assert "boss-03/scene-speciale-2" in t.state.read
    t.handle("on a vaincu grognard")
    assert "boss-03/scene-speciale-3" in t.state.read


def test_save_and_reload(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    t.handle("on va au lac bleu")
    reloaded = GameState.load(tmp_path / "partie.json")
    assert reloaded.current == "lac-bleu"
    assert "lac-bleu/cinematique" in reloaded.read


def test_quit(book, cfg, tmp_path):
    t = make(book, cfg, tmp_path)
    assert t.handle("au revoir") is False
