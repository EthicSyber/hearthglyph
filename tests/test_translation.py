"""Translating a visual novel: translation files, reading in another language, and the editor."""
import pytest

from hearthglyph.__main__ import _scene, build_parser, main
from hearthglyph.engine.novel import Choice, Reading, StoryError, load_story, parse_story
from hearthglyph.engine.storyedit import STARTER, StoryEditor, storyedit
from hearthglyph.engine.translation import (check_translation, load_translated, original_for,
                                            parse_translation, progress, translate, translation_path,
                                            translation_text, translations_for, untranslated)
from hearthglyph.term import App, Key

SPANISH = {
    "title: A new story": "Una historia nueva",
    "cast guide: The guide": "La guía",
    "guide: You're awake. Good. We haven't much time.": "Ya despiertas. Bien. No tenemos mucho tiempo.",
    "? What do you do?": "¿Qué haces?",
    "* Ask where you are": "Preguntar dónde estás",
    "end together: Together": "Juntos",
}


def _spanish(story, only=SPANISH):
    text = translation_text(story, "es")
    lines = text.splitlines()
    for i, line in enumerate(lines[:-1]):
        if line in only and lines[i + 1] == "=":
            lines[i + 1] = f"= {only[line]}"
    return "\n".join(lines) + "\n"


def test_a_translation_file_lists_every_line_in_order_and_reads_back():
    story = parse_story(STARTER)
    text = translation_text(story, "es", source="story.story")
    assert "language: es" in text and "== opening" in text and "\n* Follow without a word\n=\n" in text
    tr = parse_translation(text)
    assert tr.language == "es" and tr.lines == {}
    done, total = progress(story, tr)
    assert done == 0 and total == len(untranslated(story, tr)) > 10
    tr = parse_translation(_spanish(story))
    assert progress(story, tr)[0] == len(SPANISH)
    assert tr.lines[("opening", "? What do you do?")] == "¿Qué haces?"


def test_reading_in_another_language_changes_only_the_words():
    story = parse_story(STARTER)
    es = translate(story, parse_translation(_spanish(story)))
    assert es.title == "Una historia nueva" and es.cast["guide"].name == "La guía"
    assert list(es.scenes) == list(story.scenes) and es.endings == {"alone": "Walking alone", "together": "Juntos"}
    r = Reading(es)
    now = r.next()
    while not isinstance(now, Choice):
        now = r.next()
    assert now.prompt == "¿Qué haces?" and now.options[0].text == "Preguntar dónde estás"
    assert now.options[1].text == "Follow without a word"           # not translated yet: as written
    assert r.backlog[-1].text.startswith("Ya despiertas")
    plain = Reading(story)                                            # a save carries across languages
    plain.next()
    data = plain.save()
    again = Reading(es)
    assert again.load(data).text.startswith("Ya despiertas")


def test_mistakes_in_a_translation_name_their_line():
    with pytest.raises(StoryError, match="language"):
        parse_translation("== opening\nHello\n= Hola\n")
    with pytest.raises(StoryError, match="line 3: this line has no translation"):
        parse_translation("language: es\n== a\nHello\nGoodbye\n= Adiós\n")
    with pytest.raises(StoryError, match="line 2: a translation with no line"):
        parse_translation("language: es\n= Hola\n")
    with pytest.raises(StoryError, match="isn't a language code"):
        parse_translation("language: Spanish\n")


def test_check_translation_finds_lost_flags_and_old_lines():
    story = parse_story(STARTER.replace("guide: Somewhere between", "guide: You have {trust} trust. Somewhere between"))
    text = _spanish(story)
    text += "\n== where\nguide: A line long gone.\n= Una línea perdida.\n"
    key = "guide: You have {trust} trust. Somewhere between one story and the next."
    text = text.replace(f"{key}\n=\n", f"{key}\n= Tienes confianza.\n")
    problems = check_translation(story, parse_translation(text))
    assert any("should keep {trust}" in p for p in problems)
    assert any("no longer has this line" in p and "long gone" in p for p in problems)
    assert any("aren't translated yet" in p for p in problems)


def test_bringing_a_translation_up_to_date_keeps_the_work():
    story = parse_story(STARTER)
    old = parse_translation(_spanish(story))
    changed = parse_story(STARTER.replace("? What do you do?", "? What now?"))
    text = translation_text(changed, "es", old)
    assert "? What now?\n=\n" in text                                 # the changed line, to translate again
    assert "Preguntar dónde estás" in text                             # the rest kept
    assert "# [opening] ? What do you do?" in text and "#   = ¿Qué haces?" in text   # the old one, as a comment
    assert parse_translation(text).lines[("opening", "* Ask where you are")] == "Preguntar dónde estás"


def test_translation_files_sit_beside_their_story(tmp_path):
    src = tmp_path / "tale.story"
    src.write_text(STARTER, encoding="utf-8")
    assert translation_path(src, "es") == tmp_path / "tale.es.story"
    assert translations_for(src) == {} and original_for(tmp_path / "tale.es.story") == src
    (tmp_path / "tale.es.story").write_text(_spanish(load_story(src)), encoding="utf-8")
    (tmp_path / "tale.pt-BR.story").write_text("language: pt-BR\n", encoding="utf-8")
    assert set(translations_for(src)) == {"es", "pt-BR"}
    assert load_translated(src, "es").title == "Una historia nueva"
    assert load_translated(src, None).title == "A new story"
    with pytest.raises(StoryError, match="no fr translation"):
        load_translated(src, "fr")


def test_the_translate_command_writes_and_updates(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tale.story").write_text(STARTER, encoding="utf-8")
    assert main(["translate", "tale.story", "es"]) == 0
    assert "wrote tale.es.story: 0 of" in capsys.readouterr().out
    path = tmp_path / "tale.es.story"
    path.write_text(_spanish(load_story(tmp_path / "tale.story")), encoding="utf-8")
    (tmp_path / "tale.story").write_text(STARTER.replace("? What do you do?", "? What now?"), encoding="utf-8")
    assert main(["translate", "tale.story", "es"]) == 0
    out = capsys.readouterr().out
    assert "brought up to date" in out and "1 the story no longer has" in out
    assert "Preguntar dónde estás" in path.read_text("utf-8")
    scene, title = _scene("novel", build_parser().parse_args(["novel", "tale.story", "--lang", "es"]))
    assert scene.story.title == "Una historia nueva" and title == "Una historia nueva"


def test_lady_talos_in_another_language(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    from hearthglyph.games import talos
    with pytest.raises(StoryError, match="no fr translation of Lady Talos"):
        talos.story("fr")
    assert main(["translate", "talos", "fr"]) == 0
    text = (tmp_path / "talos.fr.story").read_text("utf-8")
    text = text.replace("talos: Report.\n=\n", "talos: Report.\n= Au rapport.\n")
    (tmp_path / "talos.fr.story").write_text(text, encoding="utf-8")
    story = talos.story("fr")                                       # found in this folder
    assert story.title == "Hearth Kingdom: Lady Talos" and len(story.endings) == 4
    r = Reading(story)
    seen = [r.next() for _ in range(4)]
    assert any(getattr(x, "text", "") == "Au rapport." for x in seen)


def test_lady_talos_comes_in_spanish():
    from hearthglyph.games import talos
    from hearthglyph.games.talos import STORY
    base = load_story(STORY)
    tr = parse_translation(translation_path(STORY, "es").read_text("utf-8"))
    assert check_translation(base, tr) == []                         # every line, every {flag}
    es = talos.story("es")
    assert es.title == "Reino de Hearth: Lady Talos" and es.endings["held"] == "La puerta resiste"
    assert list(es.scenes) == list(base.scenes) and es.endings.keys() == base.endings.keys()
    scene, _ = _scene("talos", build_parser().parse_args(["talos", "--lang", "es"]))
    assert scene.story.title == "Reino de Hearth: Lady Talos"
    assert scene.reading.current.text.startswith("Las alarmas")


def test_the_story_editor_edits_a_translation(tmp_path):
    src = tmp_path / "tale.story"
    src.write_text(STARTER, encoding="utf-8")
    ed = storyedit(tmp_path / "tale.es.story")                      # started for you
    assert isinstance(ed, StoryEditor) and ed.translating is not None and not ed.errors
    app = App(ed, headless=(110, 34))
    app.step(dt=0)
    shown = app.snapshot()
    assert "Translation" in shown and "es: 0 of" in shown and "to translate" in shown
    app.feed(Key("ctrl+g"))                                          # the next line to fill in
    app.step(dt=0)
    assert ed.area.lines[ed.area.row] == "="
    above = ed.area.lines[ed.area.row - 1]
    app.feed(Key("end"))
    for ch in " Una historia nueva":
        app.feed(ch)
    app.step(dt=0)
    assert above == "title: A new story" and ed.story.title == "Una historia nueva"
    assert ed.summary().startswith("es: 1 of")
    app.feed(Key("ctrl+t"))                                          # plays in Spanish
    app.step(dt=0)
    assert app.scene.story.title == "Una historia nueva"
    app.scene.leave()
    app.step(dt=0)
    app.feed(Key("ctrl+s"))
    app.step(dt=0)
    assert "= Una historia nueva" in (tmp_path / "tale.es.story").read_text("utf-8")
    ed.area.text = "language: es\n== opening\nA line\nAnother\n"   # a mistake shows like any other
    ed._recheck()
    assert ed.errors and "line 3" in ed.errors[0] and ed.stale
