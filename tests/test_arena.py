"""Ember Arena, and Ashen Deep's abilities as ability effects (realm.looks)."""
import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import CorruptSaveError, RegistryError
from hearthglyph.games import arena, options
from hearthglyph.games.arena import FOE_HP, HEARTH_HP, MAX_MP, SPELLBOOK, ArenaScene, ArenaScores
from hearthglyph.games.title import TitleScene
from hearthglyph.realm.looks import LOOKS, look_for, look_kind, save_looks, worked_out
from hearthglyph.realm.rpg import ABILITIES
from hearthglyph.term import App
from hearthglyph.term.abilityfx import AbilityFX, Cast, Phase
from hearthglyph.term.sound import Player


def run(cast, dt=1 / 30, most=600):
    for _ in range(most):
        if cast.done:
            return cast
        cast.update(dt)
    raise AssertionError("the cast never finished")


# ----------------------------------------------------------------------- looks
def test_every_ability_has_a_look_that_lands_once():
    for key, ab in ABILITIES.items():
        look = look_for(key)
        assert look.name == ab.name
        c = run(Cast(look, (5, 5), (40, 5)))
        assert c.events.count("hit") == 1, key
        AbilityFX.from_data(json.loads(json.dumps(look.to_data())))       # plain data, all the way


def test_looks_follow_what_an_ability_is():
    assert look_kind("ember") == ("fire", "bolt")
    assert look_kind("inferno") == ("fire", "burst")
    assert look_kind("spark") == ("lightning", "beam")
    assert look_kind("smite") == ("light", "strike")
    assert look_kind("attack") == ("steel", "strike")
    assert look_kind("venom_edge") == ("poison", "strike")
    assert look_kind("mend") == ("healing", "aura")
    assert look_kind("aegis") == ("light", "aura")
    assert look_kind("drowse") == ("shadow", "bolt")
    assert look_kind("dread_wail") == ("ice", "burst")
    mend = look_for("mend")                         # healing glows green, on whoever is healed
    cues = [c for ph in mend.phases for c in ph.cues]
    assert all(c.get("at") != "caster" for c in cues)
    assert any(c.get("changes", {}).get("colors", [""])[0] == "#f0fff0" for c in cues)
    quick = look_for("quickstep")                   # one cast on yourself stays on you
    assert any(c.get("at") == "caster" for ph in quick.phases for c in ph.cues)
    aegis = look_for("aegis")                       # a buff glows in its status's colour
    assert any(c.get("tint", {}).get("color") == "#6fb8ff" for ph in aegis.phases for c in ph.cues)


def test_a_folder_and_LOOKS_come_first(tmp_path):
    written = save_looks(["ember", ABILITIES["frost"]], tmp_path)
    assert sorted(p.name for p in written) == ["ember.json", "frost.json"]
    assert AbilityFX.load(tmp_path / "ember.json").to_data() == worked_out("ember").to_data()
    mine = AbilityFX("my ember", [Phase("all", 0.1, [{"event": "hit"}])])
    mine.save(tmp_path / "ember.json")
    assert save_looks(["ember"], tmp_path) == []                         # yours are left alone
    assert look_for("ember", folder=tmp_path).name == "my ember"
    assert look_for("frost", folder=tmp_path).name == "Frost"
    assert look_for("spark", folder=tmp_path).name == "Spark"             # not there: worked out
    assert save_looks(["ember"], tmp_path, replace=True)
    assert look_for("ember", folder=tmp_path).name == "Ember"
    LOOKS["ember"] = mine
    try:
        assert look_for("ember").name == "my ember"
        look_for("ember").name = "changed"
        assert LOOKS["ember"].name == "my ember"                          # always a copy
    finally:
        del LOOKS["ember"]
    (tmp_path / "frost.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        look_for("frost", folder=tmp_path)
    with pytest.raises(RegistryError):
        look_for("no_such_spell")


# ----------------------------------------------------------------------- the arena
@pytest.fixture
def heard(monkeypatch):
    got = []
    monkeypatch.setattr(options, "play", lambda name, **kw: got.append(name) or True)
    return got


def make(tmp_path, **kw):
    spells = []
    kw.setdefault("scores", None)
    sc = ArenaScene(seed=1, sounds=Player(command=spells.append, enabled=True, folder=tmp_path / "snd"), **kw)
    app = App(sc, headless=(80, 24))
    app.step()
    return sc, app, spells


def land(sc, app, most=200):
    for _ in range(most):
        if not sc.casts:
            return
        app.step()
    raise AssertionError("the casts never finished")


def test_a_spell_flies_at_the_nearest_foe_in_the_lane_and_hits(tmp_path, heard):
    sc, app, spells = make(tmp_path)
    far = sc.spawn("goblin", lane=sc.mage.lane, x=60)
    near = sc.spawn("goblin", lane=sc.mage.lane, x=40)
    other = sc.spawn("goblin", lane=0, x=20)
    assert sc.target_in_lane() is near
    hp, mp = near.hp, sc.mp
    assert sc.cast(0) is not None and sc.mp == mp - ABILITIES["ember"].mp
    assert sc.cast(0) is None                                             # a moment between casts
    land(sc, app)
    assert near.hp == hp - ABILITIES["ember"].power and far.hp == far.max_hp and other.hp == other.max_hp
    assert spells                                                         # the look's sounds played
    assert "Ember" in app.snapshot()


def test_no_foe_in_the_lane_costs_nothing(tmp_path, heard):
    sc, app, _ = make(tmp_path)
    sc.spawn("goblin", lane=0, x=50)
    sc.mage.lane = 3
    mp = sc.mp
    assert sc.cast(0) is None and sc.mp == mp and "No foe in this lane" in sc.message
    app.feed("up", "up", "up")
    app.step()
    assert sc.mage.lane == 0 and sc.target_in_lane() is not None
    app.feed("1")
    app.step()
    assert sc.casts and sc.mp < mp


def test_weaknesses_slow_stun_absorb_and_the_dead_fear_holy(tmp_path, heard):
    sc, app, _ = make(tmp_path)
    lane = sc.mage.lane
    slime = sc.spawn("slime", lane=lane, x=40)
    slime.hp = 5
    sc.cast(0)                                                            # ember heals an Ember Slime
    land(sc, app)
    assert slime.hp == min(slime.max_hp, 5 + ABILITIES["ember"].power)
    sc.cooldown = 0
    sc.cast(1)                                                            # frost: weak, and slowed
    land(sc, app)
    assert slime.slow > 0 or not slime.alive
    sc.foes.clear()
    skel = sc.spawn("skeleton", lane=lane, x=40)
    sc.cooldown, sc.mp = 0, MAX_MP
    sc.cast(3)
    land(sc, app)
    assert skel.max_hp - skel.hp == 2 * ABILITIES["smite"].power or not skel.alive
    sc.foes.clear()
    ogre = sc.spawn("ogre", lane=lane, x=40)
    sc.cooldown = 0
    sc.cast(2)
    for _ in range(200):                                                  # lightning: stopped where it stands
        app.step()
        if ogre.hp < ogre.max_hp:
            break
    assert ogre.stun > 0 and ogre.max_hp - ogre.hp == 2 * ABILITIES["spark"].power


def test_inferno_hits_every_foe_and_mend_heals_the_hearth(tmp_path, heard):
    sc, app, spells = make(tmp_path)
    foes = [sc.spawn("goblin", lane=n, x=30 + 5 * n) for n in range(4)]
    sc.cast(4)
    assert len(sc.casts) == 4
    land(sc, app)
    assert all(f.hp == f.max_hp - ABILITIES["inferno"].power for f in foes)
    sc.hp = 50
    sc.cooldown = 0
    sc.cast(5)
    land(sc, app)
    assert sc.hp == 50 + ABILITIES["mend"].power
    sc.mp = 1
    sc.cooldown = 0
    assert sc.cast(5) is None and "Not enough MP" in sc.message


def test_foes_fall_and_a_wave_is_held(tmp_path, heard):
    sc, app, _ = make(tmp_path)
    app.step(frames=40)
    assert sc.wave == 1 and sc.to_spawn
    sc.to_spawn.clear()
    for f in sc.foes:
        f.hp = 0
    app.step()
    assert sc.foes == [] and "level_up" in heard and "held" in sc.banner
    app.step(frames=90)
    assert sc.wave == 2 and sc.to_spawn


def test_the_hearth_goes_out_and_the_best_run_is_kept(tmp_path, heard):
    scores = ArenaScores(tmp_path / "scores")
    sc, app, _ = make(tmp_path, scores=scores)
    sc.wave, sc.beaten = 4, 30
    foe = sc.spawn("ogre", lane=0, x=sc.wall)
    for _ in range(600):
        app.step()
        if sc.stage == "over":
            break
    assert sc.stage == "over" and sc.hp == 0 and "hurt" in heard and "defeat" in heard
    assert sc.best and (scores.waves, scores.beaten) == (3, 30)
    assert ArenaScores(tmp_path / "scores").waves == 3
    assert "The hearth has gone out" in app.snapshot() and "A new best" in app.snapshot()
    app.feed("enter")
    app.step()
    assert sc.stage == "play" and sc.hp == HEARTH_HP and sc.wave == 0 and foe not in sc.foes
    assert not ArenaScores(tmp_path / "scores").record(1, 5)


def test_pause_and_leave(tmp_path, heard):
    sc, app, _ = make(tmp_path)
    app.feed("p")
    app.step(frames=60)
    assert sc.stage == "paused" and sc.wave == 0 and "PAUSED" in app.snapshot()
    app.feed("p")
    app.step(frames=40)
    assert sc.wave == 1
    app.feed("escape")
    app.step()
    assert not app.running


def test_a_folder_of_looks_is_written_then_used(tmp_path, heard):
    folder = tmp_path / "looks"
    sc = ArenaScene(seed=1, looks=folder, scores=None, sounds=Player(enabled=False))
    assert sorted(p.stem for p in folder.iterdir()) == sorted(SPELLBOOK)
    data = json.loads((folder / "ember.json").read_text(encoding="utf-8"))
    data["name"] = "Ember, by hand"
    (folder / "ember.json").write_text(json.dumps(data), encoding="utf-8")
    sc = ArenaScene(seed=1, looks=folder, scores=None, sounds=Player(enabled=False))
    assert sc.spells[0].look.name == "Ember, by hand" and sc.spells[0].name == "Ember"
    scene, title = _scene("arena", build_parser().parse_args(["arena", str(folder)]))
    assert isinstance(scene, ArenaScene) and title == "Ember Arena" and scene.looks == folder


def test_the_foes_are_the_deeps_and_the_title_screen_opens_it(tmp_path, heard, monkeypatch):
    sc, app, _ = make(tmp_path)
    golem = sc.spawn("golem", lane=1)
    assert golem.name == "Slag Golem" and golem.glyph == "Q" and golem.max_hp == round(110 * FOE_HP)
    monkeypatch.setattr(arena, "ArenaScores", lambda: None)
    app = App(TitleScene(), headless=(90, 30))
    app.step()
    titles = [it.value for it in app.scene.menu.items]
    app.scene.menu.index = titles.index("arena")
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, ArenaScene)
