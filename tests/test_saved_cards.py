"""Saved card games (resume) and win/loss statistics."""
from __future__ import annotations

import json
import random

import pytest

from hearthglyph.cards import REGISTRY
from hearthglyph.cards.saved import CardStats, GameRecord, SavedGames, index_of
from hearthglyph.cards.ui import CardsLauncher, StatsScene, TableScene
from hearthglyph.errors import CorruptSaveError, StateError
from hearthglyph.term import App


def players_for(game):
    if game.min_players == game.max_players:
        return game.make_players("You", None)
    return game.make_players("You", game.max_players - 1)


def play_some(game, seed: int, moves: int, rng_seed: int = 0):
    """Play like the table does: a random person, the computer for everyone else."""
    rec = GameRecord(game.key, seed, [(p.name, p.is_human) for p in players_for(game)])
    st = rec.new_state(game)
    pick = random.Random(rng_seed)
    for _ in range(moves):
        if st.over:
            break
        legal = game.actions(st)
        if st.current.is_human:
            action = pick.choice([a for a in legal if a.kind not in ("leave", "cash", "resign")] or legal)
        else:
            action = game.ai(st)
        rec.add(index_of(legal, action), st.current.is_human)
        game.apply(st, action)
    return rec, st


# ------------------------------------------------------------------ records and replay
@pytest.mark.parametrize("key", sorted(REGISTRY))
def test_every_game_replays_exactly(key):
    game = REGISTRY[key]
    for moves in (1, 7, 40):
        rec, st = play_some(game, 1234, moves, moves)
        if st.over:
            continue
        again = GameRecord.from_data(json.loads(json.dumps(rec.data()))).replay(game)
        assert game.view(again, 0) == game.view(st, 0)
        assert again.log == st.log and again.private == st.private
        assert again.rng.getstate() == st.rng.getstate()


def human_flags(game, rec) -> list[bool]:
    """Whose move each recorded move was."""
    st, out = rec.new_state(game), []
    for m in rec.moves:
        legal = game.actions(st)
        out.append(st.current.is_human)
        game.apply(st, legal[m] if st.current.is_human else game.ai(st))
    return out


def test_replay_notices_when_the_moves_no_longer_fit():
    game = REGISTRY["hearts"]
    rec, _ = play_some(game, 7, 30)
    flags = human_flags(game, rec)
    person = flags.index(True)
    computer = flags.index(False)
    for i, value in ((person, 999), (computer, rec.moves[computer] + 1)):
        broken = GameRecord.from_data(rec.data())
        broken.moves[i] = value
        with pytest.raises(StateError):
            broken.replay(game)
    with pytest.raises(StateError):
        rec.replay(REGISTRY["spades"])                   # the wrong game


def test_replay_refuses_a_finished_game():
    game = REGISTRY["war"]
    rec = GameRecord("war", 3, [("You", True), ("Ash", False)])
    st = rec.new_state(game)
    while not st.over:
        legal = game.actions(st)
        a = legal[0] if st.current.is_human else game.ai(st)
        rec.add(index_of(legal, a), st.current.is_human)
        game.apply(st, a)
    with pytest.raises(StateError):
        rec.replay(game)
    rec.moves.append(0)
    with pytest.raises(StateError):
        rec.replay(game)


@pytest.mark.parametrize("data", [
    {}, {"game": "war"}, {"game": "war", "seed": "x", "players": [], "moves": []},
    {"game": "war", "seed": 1, "players": [], "moves": []},
    {"game": "war", "seed": -1, "players": [["You", True]], "moves": []},
    {"game": "war", "seed": 1, "players": [["You", True]], "moves": [-2]},
    {"game": "war", "seed": 1, "players": [["You", True]], "moves": [], "human": -1},
    {"game": "war", "seed": 1, "players": "You", "moves": []}, [1, 2], None,
])
def test_damaged_records_are_refused(data):
    with pytest.raises(CorruptSaveError):
        GameRecord.from_data(data)


# ------------------------------------------------------------------ the save files
def test_saved_games_round_trip_and_cleanup():
    saves = SavedGames()
    rec, _ = play_some(REGISTRY["spades"], 5, 20)
    assert not saves.has("spades") and saves.load("spades") is None and saves.resume(REGISTRY["spades"]) is None
    saves.save(rec)
    assert saves.has("spades") and saves.load("spades") == rec and saves.saved_at("spades")
    rec2, st = saves.resume(REGISTRY["spades"])
    assert rec2 == rec and not st.over
    saves.delete("spades")
    assert not saves.has("spades") and saves.saved_at("spades") is None


def test_a_damaged_or_unplayable_save_is_dropped():
    saves = SavedGames()
    saves.store.path("game-hearts").write_text("{ not json", encoding="utf-8")
    assert saves.load("hearts") is None and not saves.has("hearts")
    rec, _ = play_some(REGISTRY["hearts"], 9, 20)
    rec.moves[-1] = 500
    saves.save(rec)
    assert saves.load("hearts") is not None
    assert saves.resume(REGISTRY["hearts"]) is None and not saves.has("hearts")


# ------------------------------------------------------------------ statistics
def test_stats_count_streaks_and_reset():
    stats = CardStats()
    assert stats.get("war") == {k: 0 for k in ("played", "won", "lost", "drawn", "abandoned", "streak", "best")}
    for won in (True, True, False, True, None):
        stats.finished("war", won)
    stats.abandoned("klondike")
    again = CardStats()                                  # it was saved
    row = again.get("war")
    assert (row["played"], row["won"], row["lost"], row["drawn"], row["streak"], row["best"]) == (5, 3, 1, 1, 0, 2)
    assert again.get("klondike")["abandoned"] == 1 and sorted(again.keys()) == ["klondike", "war"]
    assert CardStats.summary(row) == "won 3 of 5 · 1 drawn · best 2"
    assert CardStats.summary(again.get("klondike")) == "not played yet · 1 abandoned"
    again.finished("war", True)
    again.abandoned("war")
    assert again.get("war")["streak"] == 0 and again.get("war")["abandoned"] == 1
    again.reset("war")
    assert again.get("war")["played"] == 0 and CardStats().keys() == ["klondike"]
    again.reset()
    assert CardStats().keys() == []


def test_damaged_stats_start_over():
    stats = CardStats()
    stats.store.path("stats").write_text("garbage", encoding="utf-8")
    assert CardStats().keys() == []
    stats.store.save("stats", {"war": {"played": -3, "won": True, "lost": "x", "best": 2.0}, "bad": 5, "7": []})
    row = CardStats().get("war")
    assert row["played"] == 0 and row["won"] == 0 and row["lost"] == 0 and row["best"] == 2


# ------------------------------------------------------------------ the table
def table_app(key="hearts", **kw):
    game = REGISTRY[key]
    table = TableScene(game, players_for(game), **kw)
    app = App(table, headless=(110, 34))
    app.step()
    return app, table


def play_human_moves(app, table, n):
    for _ in range(400):
        if table.record.human_moves >= n or table.state.over:
            return
        if table.human_turn:
            app.feed("enter")
        app.step(dt=1.0)


def run_to_your_turn(app, table):
    for _ in range(200):
        if table.human_turn or table.state.over:
            return
        app.step(dt=1.0)


def test_the_table_saves_after_each_move_and_resumes():
    app, table = table_app()
    assert not SavedGames().has("hearts")
    play_human_moves(app, table, 3)
    saved = SavedGames().load("hearts")
    assert saved.human_moves == 3 and saved.moves == table.record.moves[:len(saved.moves)]
    app2, table2 = table_app(resume=True)
    assert table2.resumed and table2.record.moves == saved.moves
    # the computer's moves after your last one are played again, exactly as before
    run_to_your_turn(app, table)
    run_to_your_turn(app2, table2)
    assert table2.game.view(table2.state, 0) == table.game.view(table.state, 0)
    assert table2.state.log == table.state.log


def test_leaving_keeps_or_abandons_the_game():
    app, table = table_app()
    play_human_moves(app, table, 2)
    app.feed("escape")
    assert "Save and leave" in app.step()
    app.feed("enter")                                    # save and leave
    app.step()
    assert not app.stack and SavedGames().has("hearts") and CardStats().get("hearts")["abandoned"] == 0
    app, table = table_app(resume=True)
    app.feed("escape", "down", "enter")                  # abandon
    app.step()
    assert not app.stack and not SavedGames().has("hearts") and CardStats().get("hearts")["abandoned"] == 1
    app, table = table_app()
    play_human_moves(app, table, 1)
    app.feed("escape", "down", "down", "enter")          # keep playing
    app.step()
    assert app.stack == [table] and SavedGames().has("hearts")


def test_leaving_before_any_move_just_leaves():
    app, table = table_app()
    app.feed("escape")
    app.step()
    assert not app.stack and not SavedGames().has("hearts") and CardStats().keys() == []


def test_a_finished_game_counts_and_its_save_goes():
    app, table = table_app("war")
    for _ in range(5000):
        if table.state.over:
            break
        if table.human_turn:
            app.feed("enter")
        app.step(dt=1.0)
    assert table.state.over
    screen = app.step()
    won = table.viewer in table.state.winners
    row = CardStats().get("war")
    assert row["played"] == 1 and row["won"] == int(won) and row["lost"] == int(not won)
    assert not SavedGames().has("war") and "War: won" in screen
    app.feed("enter")                                    # play again: a new, unsaved game
    app.step()
    assert not table.state.over and CardStats().get("war")["played"] == 1


def test_resume_with_a_broken_save_starts_fresh():
    rec, _ = play_some(REGISTRY["hearts"], 2, 30)
    rec.moves[-1] = 900
    SavedGames().save(rec)
    app, table = table_app(resume=True)
    assert not table.resumed and not SavedGames().has("hearts") and table.record.moves == []


def test_online_tables_keep_no_history():
    from hearthglyph.cards.online import ClientTable, HostTable
    assert TableScene.keeps_history and not HostTable.keeps_history and not ClientTable.keeps_history


def test_a_full_disk_doesnt_stop_play(monkeypatch):
    def refuse(self, record):
        raise OSError("disk full")
    monkeypatch.setattr(SavedGames, "save", refuse)
    app, table = table_app()
    play_human_moves(app, table, 3)
    assert table.record.human_moves == 3


# ------------------------------------------------------------------ the launcher
def launcher():
    app = App(CardsLauncher(), headless=(110, 34))
    app.step()
    return app


def go_to(app, name):
    keys = list(REGISTRY)
    idx = keys.index(name)
    launcher_scene = app.stack[0]
    launcher_scene.menu.index = idx
    launcher_scene._preview()
    return app.step()


def test_launcher_shows_saved_games_and_records():
    CardStats().finished("hearts", True)
    rec, _ = play_some(REGISTRY["hearts"], 4, 25)
    SavedGames().save(rec)
    app = launcher()
    screen = go_to(app, "hearts")
    assert "saved · 4p" in screen and "won 1 of 1" in screen
    assert f"{rec.human_moves} move" in screen and "Saved game" in screen


def test_launcher_resume_or_start_over():
    rec, _ = play_some(REGISTRY["hearts"], 4, 25)
    SavedGames().save(rec)
    app = launcher()
    go_to(app, "hearts")
    app.feed("enter")
    assert "Resume (" in app.step()
    app.feed("enter")
    app.step()
    table = app.stack[-1]
    assert isinstance(table, TableScene) and table.resumed and table.record.moves == rec.moves
    app.pop(table)
    app.step()
    app.feed("enter", "down", "enter")                   # new game: the saved one is abandoned
    app.step()
    table = app.stack[-1]
    assert isinstance(table, TableScene) and not table.resumed
    assert not SavedGames().has("hearts") and CardStats().get("hearts")["abandoned"] == 1


def test_stats_screen_and_reset():
    CardStats().finished("klondike", True)
    CardStats().finished("klondike", False)
    CardStats().finished("war", False)
    app = launcher()
    go_to(app, "klondike")
    app.feed("s")
    screen = app.step()
    assert isinstance(app.stack[-1], StatsScene) and "All games" in screen and "Klondike" in screen
    line = next(ln for ln in screen.splitlines() if "Klondike (Draw 1)" in ln or "Klondike " in ln)
    assert "50%" in line
    total = next(ln for ln in screen.splitlines() if "All games" in ln)
    assert " 3 " in total and "33%" in total
    app.feed("x")
    assert "Clear your record" in app.step()
    app.feed("enter")
    app.step()
    assert CardStats().get("klondike")["played"] == 0 and CardStats().get("war")["played"] == 1
    app.feed("escape")
    app.step()
    assert isinstance(app.stack[-1], CardsLauncher)


@pytest.mark.parametrize("size", [(40, 12), (64, 20), (200, 60)])
def test_stats_screen_at_any_size(size):
    for key in list(REGISTRY)[:5]:
        CardStats().finished(key, True)
    app = App(StatsScene("war"), headless=size)
    for k in ("down", "up", "pagedown", "end", "home", "x", "escape"):
        app.feed(k)
        app.step()


@pytest.mark.parametrize("name, attr", [("t07_higher", "higher"), ("t08_whist", None)])
def test_tutorial_games_replay_too(name, attr):
    import importlib.util
    from pathlib import Path
    from hearthglyph.cards import CardGame
    path = Path(__file__).resolve().parent.parent / "examples" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"_replay_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    game = getattr(mod, attr) if attr else next(v for v in vars(mod).values() if isinstance(v, CardGame))
    rec, st = play_some(game, 77, 25)
    if not st.over:
        assert game.view(GameRecord.from_data(rec.data()).replay(game), 0) == game.view(st, 0)
