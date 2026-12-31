"""The words on screen in other languages (hearthglyph.term.words) and the games' Spanish."""
import re

import pytest

from hearthglyph.__main__ import main
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Menu, MenuItem, Rect, Scene, key_hints, panel
from hearthglyph.term.app import alert, confirm
from hearthglyph.term.words import (collect_words, known, language, load_words, parse_words, set_language, tr,
                                    use_words, words, words_text)


@pytest.fixture(autouse=True)
def as_written():
    use_words("", {})
    yield
    use_words("", {})


SPANISH = {"Options": "Opciones", "back": "atrás", "Level {n}": "Nivel {n}", "Leave?": "¿Salir?",
           "Your changes won't be kept.": "No se guardarán tus cambios.", "Yes": "Sí", "Saved": "Guardado",
           "Things": "Objetos", "a hint": "una pista"}


class Board(Scene):
    def __init__(self):
        self.menu = Menu([MenuItem("Options", "o", hint="a hint"), MenuItem("Quit", "q")])

    def draw(self, s):
        inner = panel(s, Rect(0, 0, s.width, s.height - 1), "Things")
        inner.text(0, 0, "Saved")
        inner.text(0, 1, tr("Level {n}", n=3))
        self.menu.draw(inner.sub(0, 3, inner.width, 2))
        key_hints(s, s.height - 1, [("esc", "back")])


def test_tr_fills_in_and_translates():
    assert tr("Level {n}", n=3) == "Level 3" and language() == ""
    use_words("es", SPANISH)
    assert tr("Level {n}", n=3) == "Nivel 3" and tr("Not there") == "Not there" and language() == "es"
    assert tr("{missing} stays", other=1) == "{missing} stays"
    assert words()["Options"] == "Opciones"
    with pytest.raises(HearthValueError, match="language code"):
        use_words("Spanish", {})


def test_the_toolkit_draws_words_translated_wherever_they_appear():
    app = App(Board(), headless=(50, 10))
    app.step(dt=0)
    english = app.snapshot()
    assert "Things" in english and "Options" in english and "Level 3" in english
    use_words("es", SPANISH)
    app.dirty = True
    app.step(dt=0)
    shown = app.snapshot()
    for word in ("Objetos", "Guardado", "Nivel 3", "Opciones", "una pista", "atrás", "Quit"):
        assert word in shown, word
    app.toast("Saved")
    assert app.toasts[-1].text == "Guardado"
    confirm(app, "Leave?", "Your changes won't be kept.", lambda: None)
    app.step(dt=0)
    shown = app.snapshot()
    assert "¿Salir?" in shown and "No se guardarán tus cambios." in shown and "Sí" in shown
    app.feed("enter")                                   # the answer is still the program's own
    alert(app, "Saved", "Things")
    app.step(dt=0)
    assert "Guardado" in app.snapshot()


def test_a_long_hint_gives_way_to_the_label():
    class Narrow(Scene):
        def __init__(self):
            self.menu = Menu([MenuItem("Ember Banners", "b", hint="grid tactics · four battles · the black knights")])

        def draw(self, s):
            self.menu.draw(s)
    app = App(Narrow(), headless=(40, 3))
    app.step(dt=0)
    row = app.snapshot().splitlines()[0]
    assert "Ember Banners" in row and "…" in row


def test_words_files_read_and_write():
    text = "# a note\nlanguage: es\n== where.py\nOptions\n= Opciones\nback\n=\n"
    assert parse_words(text) == ("es", {"Options": "Opciones"})
    with pytest.raises(HearthValueError, match="line 2: these words have no translation"):
        parse_words("language: es\nOptions\nback\n= atrás\n")
    with pytest.raises(HearthValueError, match="language"):
        parse_words("Options\n= Opciones\n")
    with pytest.raises(HearthValueError, match="line 2: a translation with no words"):
        parse_words("language: es\n= Opciones\n")
    found = [("a.py", "Options"), ("a.py", "back"), ("b.py", "Quit")]
    out = words_text(found, "es", {"Options": "Opciones", "Gone": "Ido"})
    assert "== a.py\nOptions\n= Opciones\nback\n=\n\n== b.py\nQuit\n=" in out
    assert "# Gone\n#   = Ido" in out
    assert parse_words(out) == ("es", {"Options": "Opciones"})


def test_loading_and_setting_a_language(tmp_path):
    a, b = tmp_path / "a.words", tmp_path / "b.words"
    a.write_text("language: es\nOptions\n= Opciones\nback\n= atrás\n", encoding="utf-8")
    b.write_text("language: es\nback\n= volver\n", encoding="utf-8")
    assert load_words(a, b, tmp_path / "none.words") == ("es", {"Options": "Opciones", "back": "volver"})
    assert set_language("es", a, b) and tr("back") == "volver"
    assert not set_language("fr", tmp_path / "fr.words") and language() == "es"
    assert set_language("") and tr("back") == "back"
    (tmp_path / "c.words").write_text("language: fr\n", encoding="utf-8")
    with pytest.raises(HearthValueError, match="not es"):
        load_words(a, tmp_path / "c.words")


def test_collect_words_finds_what_a_program_shows(tmp_path):
    src = tmp_path / "game.py"
    src.write_text('''
from hearthglyph.term import MenuItem, key_hints, tr
from hearthglyph.term.words import known

known("slow", "fast")
COLOURS = [("ember", "#ff8040")]

def draw(s, app, auto):
    s.text(0, 0, "Hello there")
    s.text(0, 1, f"Score {app}")
    app.toast("Saved" if auto else "Couldn't save")
    app.say("A warden comes!")
    MenuItem("Play", "play", hint="start a game")
    hints = [("enter", "go on"), ("a", "auto" if auto else "stop auto")]
    key_hints(s, 9, hints + [("esc", "leave")])
    s.text(0, 2, tr("Level {n}", n=3))
    s.text(0, 3, "#ffcf8a")
''', encoding="utf-8")
    got = [w for _f, w in collect_words([tmp_path], root=tmp_path)]
    for word in ("slow", "fast", "Hello there", "Saved", "Couldn't save", "A warden comes!", "Play", "start a game",
                 "go on", "auto", "stop auto", "leave", "Level {n}"):
        assert word in got, word
    assert "play" not in got and "#ffcf8a" not in got and "ember" not in got and not any("Score" in w for w in got)
    assert known("a", "b") == ("a", "b")


def test_the_games_spanish_is_complete_and_keeps_every_brace():
    from hearthglyph.games.options import WORDS
    lang, table = load_words(WORDS / "es.words")
    assert lang == "es" and len(table) > 450
    for key, value in table.items():                     # {n} in the words stays in the Spanish
        assert sorted(re.findall(r"\{\w+\}", key)) == sorted(re.findall(r"\{\w+\}", value)), key
    from pathlib import Path
    import hearthglyph
    package = Path(hearthglyph.__file__).resolve().parent
    found = [w for _f, w in collect_words([p for p in package.iterdir() if p.is_dir() and p.name not in
                                           ("bench", "templates", "__pycache__")], root=package.parent)]
    assert set(table) <= set(found)                       # nothing in it that the games no longer show
    names = {w for w in found if w.startswith("Ember ") or w in ("Lady Talos", "Ashen Deep", "Alien Chase")}
    missing = [w for w in found if w not in table and w not in names]
    assert len(missing) <= 25, missing                    # all but names and test patterns translated


def test_the_language_option_switches_the_games(tmp_path):
    from hearthglyph.games.options import OptionsScene, apply, languages, settings
    assert languages()[:2] == ["en", "es"]
    opts = settings(tmp_path)
    scene = OptionsScene(opts)
    app = App(scene, headless=(80, 26))
    app.step(dt=0)
    for _ in range(12):
        if scene.menu.current.value == "language":
            break
        app.feed("down")
        app.step(dt=0)
    assert scene.menu.current.value == "language"
    app.feed("right")
    app.step(dt=0)
    assert opts["language"] == "es" and language() == "es"
    assert "Idioma" in app.snapshot() and "Español" in app.snapshot()
    use_words("", {})
    apply(opts=opts)                                       # the saved choice comes back
    assert language() == "es"
    app.feed("left")
    app.step(dt=0)
    assert opts["language"] == "en" and language() == ""


def test_lang_on_the_command_line_and_the_games_in_spanish(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hearthglyph.__main__ import build_parser, _language
    args = build_parser().parse_args(["talos", "--lang", "es"])
    _language(args)
    assert language() == "es" and tr("Options") == "Opciones"
    from hearthglyph.games import talos
    assert talos.story().title == "Reino de Hearth: Lady Talos"     # the games' language reaches the story
    from hearthglyph.games.title import TitleScene
    app = App(TitleScene(), headless=(90, 34))
    app.step(dt=0)
    app.scene.choose("adventures")
    app.step(dt=0)
    assert "Aventuras" in app.snapshot() and "elegir" in app.snapshot()
    use_words("", {})
    assert talos.story().title == "Hearth Kingdom: Lady Talos"


def test_translate_words_starts_a_file_outside_the_source(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["translate", "words", "fr"]) == 0
    out = capsys.readouterr().out
    path = tmp_path / "hearthglyph.fr.words"
    assert path.exists() and "wrote" in out and "0 of" in out
    text = path.read_text("utf-8").replace("\nOptions\n=\n", "\nOptions\n= Options (fr)\n", 1)
    path.write_text(text, encoding="utf-8")
    from hearthglyph.games.options import apply_language, languages
    assert "fr" in languages() and apply_language("fr") and tr("Options") == "Options (fr)"
    assert main(["translate", "words", "es"]) == 0                    # starts from hearthglyph's own Spanish
    assert "brought up to date" in capsys.readouterr().out
    assert "= Opciones" in (tmp_path / "hearthglyph.es.words").read_text("utf-8")
