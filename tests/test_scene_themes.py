"""Scenes that keep their own look (Scene.theme), and see-through panels (panel(glass=))."""
from hearthglyph.term import App, Rect, Scene, Surface, alert, panel
from hearthglyph.term.theme import THEMES, current, set_theme


class Boxed(Scene):
    def __init__(self, theme=None, glass=None, opaque=True):
        self.theme, self.glass, self.opaque = theme, glass, opaque
        self.seen = None

    def draw(self, s: Surface) -> None:
        self.seen = current().name
        if self.opaque:
            s.fill(" ", "on #20a040")                         # a bright green "map"
        panel(s, Rect(2, 1, 20, 5), "Hi", glass=self.glass)


def bg(app, x, y):
    return app.screen.front.styles[y * app.screen.front.width + x].bg.rgb()


def test_a_scene_draws_in_its_own_theme_and_dialogs_take_it_on():
    set_theme("cyber")
    try:
        game = Boxed(theme="ember")
        app = App(game, headless=(40, 12))
        app.step(dt=0)
        assert game.seen == "ember" and current().name == "cyber"     # only while it draws
        assert bg(app, 5, 3) == THEMES["ember"].panel.bg.rgb()
        over = Boxed(opaque=False)
        app.push(over)
        app.step(dt=0)
        assert over.seen == "ember"                                    # a dialog over the game
        plain = Boxed()
        app.push(plain)
        plain.theme = "brass"
        app.step(dt=0)
        assert plain.seen == "brass" and current().name == "cyber"
        assert App.scene_themes([Boxed(), Boxed("frost"), Boxed(), Boxed("ember")]) == [None, "frost", "frost", "ember"]
        alone = App(Boxed(), headless=(40, 12))
        alone.step(dt=0)
        assert alone.scene.seen == "cyber"                             # no theme: the current one
        app.toast("hello")
        app.step(dt=0)
    finally:
        set_theme("ember")


def test_glass_panels_let_what_is_beneath_show_through():
    solid, glass = Boxed(), Boxed(glass=0.8)
    a, b = App(solid, headless=(40, 12)), App(glass, headless=(40, 12))
    a.step(dt=0)
    b.step(dt=0)
    panel_bg, green = THEMES["ember"].panel.bg.rgb(), (0x20, 0xa0, 0x40)
    assert bg(a, 5, 3) == panel_bg
    r, g, _ = bg(b, 5, 3)
    assert bg(b, 5, 3) != panel_bg and g > panel_bg[1] and abs(r - panel_bg[0]) < 12   # mostly panel, a little green
    assert bg(b, 30, 3) == green                                       # outside the box, untouched
    assert "Hi" in b.snapshot()


def test_the_realm_keeps_kindles_ember_look():
    from hearthglyph.realm.ui import GLASS, REALM_THEME, Adventure, ExploreScene, SayScene
    set_theme("cyber")
    try:
        adv = Adventure(7)
        app = App(ExploreScene(adv), headless=(100, 30))
        app.step(dt=0.1)
        app.push(SayScene([("Old Bram", "Mind the dark.")], adv.area))
        app.step(dt=0.1)
        assert REALM_THEME == "ember" and 0 < GLASS < 1 and app.scene.theme == "ember"
        assert "Mind the dark." in app.snapshot() and current().name == "cyber"
        alert(app, "Saved", "All done.")                                        # the toolkit's dialogs look the same
        app.step(dt=0)
        assert App.scene_themes(app.stack)[-1] == "ember"
    finally:
        set_theme("ember")


def test_glass_wipes_letters_beneath_but_keeps_pictures():
    class Busy(Scene):
        def draw(self, s):
            s.text(0, 2, "Potions 4 Battles 0 ▀▄█ 宝箱", "#ffffff on #204060")
            panel(s, Rect(3, 1, 12, 4), None, glass=0.8)
    app = App(Busy(), headless=(30, 6))
    app.step(dt=0)
    row = app.screen.front.text().splitlines()[2]
    assert row.startswith("Pot") and "ions" not in row and "Battles" not in row[:15]
    inside = app.screen.front.chars[2 * 30 + 4: 2 * 30 + 14]
    assert all(c == " " for c in inside)
    app2 = App(type("P", (Scene,), {"draw": lambda self, s: (s.text(0, 2, "▀▄█▀▄█▀▄█▀", "#ff0000 on #0000ff"),
                                                              panel(s, Rect(0, 1, 10, 4), None, glass=0.8))})(),
               headless=(12, 6))
    app2.step(dt=0)
    assert app2.screen.front.chars[2 * 12 + 1: 2 * 12 + 9] == list("▄█▀▄█▀▄█")   # pictures show through


def test_dim_text_on_glass_exports_as_one_run():
    from hearthglyph.term.export import to_svg

    class Dim(Scene):
        def draw(self, s):
            for x in range(30):
                s.text(x, 2, "▀", f"#{x * 8:02x}a040 on #{255 - x * 8:02x}4020")
            inner = panel(s, Rect(0, 1, 30, 4), None, glass=0.8)
            inner.markup(1, 0, "[dim]Phoenix Ash, 2× Potion[/]")
    app = App(Dim(), headless=(30, 6))
    app.step(dt=0)
    assert ">Phoenix Ash, 2" in to_svg(app.screen.front)
